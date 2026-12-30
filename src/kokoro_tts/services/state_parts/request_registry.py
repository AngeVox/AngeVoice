"""Request id, request registry, and cancellation state."""

from __future__ import annotations

import re
import time
import uuid
from contextlib import contextmanager

from fastapi import HTTPException

from ...synthesis_log import lifecycle

_CLIENT_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{5,63}$")
# An HTTP stop may arrive before its submission. These short-lived markers
# have no runtime owner, so they must never count as active jobs.
_PRE_CANCEL_TTL_SECONDS = 30.0
_MAX_PRE_CANCELS = 256
_ACTIVE_REQUEST_STATUSES = {"queued", "running", "streaming", "loading", "processing", "cancelling"}
_TERMINAL_REQUEST_STATUSES = {"done", "error", "timeout", "cancelled"}


def normalize_client_request_id(value) -> str | None:
    """Return a safe caller-supplied request id, or None when invalid."""

    text = str(value or "").strip()
    return text if _CLIENT_REQUEST_ID_RE.fullmatch(text) else None


def valid_cancel_request_id(value: str) -> bool:
    """Allow a public request ID or its server-generated batch item suffix."""
    if _CLIENT_REQUEST_ID_RE.fullmatch(value):
        return True
    parent, _, index = value.rpartition("-")
    return bool(_CLIENT_REQUEST_ID_RE.fullmatch(parent) and re.fullmatch(r"[0-9]{3,19}", index))


class RequestRegistryMixin:
    def _expire_pre_cancels_locked(self) -> None:
        # All entries have the same TTL; repeat cancellation never extends it.
        pending = self.pending_cancellations
        while pending and next(iter(pending.values())) <= time.monotonic():
            pending.popitem(last=False)

    def _claim_pre_cancel_locked(self, request_id: str) -> None:
        self._expire_pre_cancels_locked()
        if self.pending_cancellations.pop(request_id, None) is not None:
            self.cancelled_requests.add(request_id)

    def new_request_id(self) -> str:
        return uuid.uuid4().hex[:12]

    def request_id_from_client(self, value) -> str:
        return normalize_client_request_id(value) or self.new_request_id()

    @contextmanager
    def reserve_request_id(self, request_id: str):
        with self.request_lock:
            record = self.active_requests.get(request_id, {})
            if request_id in self.reserved_request_ids or record.get("status") in _ACTIVE_REQUEST_STATUSES:
                raise HTTPException(status_code=409, detail="Request ID is already active")
            self.reserved_request_ids.add(request_id)
            self._claim_pre_cancel_locked(request_id)
        try:
            yield
        finally:
            with self.request_lock:
                self.reserved_request_ids.discard(request_id)
                self.cancelled_requests.discard(request_id)

    reserve_batch_id = reserve_request_id

    def mark_request(self, request_id: str, status: str, **extra) -> None:
        with self.request_lock:
            self._mark_request_locked(request_id, status, **extra)
        if status == "queued":
            lifecycle(request_id, status, extra)

    def _mark_request_locked(self, request_id: str, status: str, **extra) -> None:
        if status in _ACTIVE_REQUEST_STATUSES:
            self._claim_pre_cancel_locked(request_id)
            if request_id in self.cancelled_requests:
                status = "cancelling"
        if not self.cfg.queue_status_enabled:
            return
        item = self.active_requests.setdefault(
            request_id,
            {"id": request_id, "created_at": time.time(), "status": status},
        )
        item.update({"status": status, "updated_at": time.time(), **extra})

    def request_snapshot(self, *, limit: int | None = None, recent_first: bool = True) -> list[dict]:
        """返回稳定请求快照，不暴露实时共享映射。"""
        with self.request_lock:
            values = [dict(item) for item in self.active_requests.values()]
        values.sort(key=lambda item: float(item.get("updated_at", 0) or 0), reverse=recent_first)
        return values[:limit] if limit is not None else values

    def request_info(self, request_id: str) -> dict | None:
        with self.request_lock:
            item = self.active_requests.get(request_id)
            if item is not None:
                return dict(item)
            self._expire_pre_cancels_locked()
            if request_id in self.pending_cancellations:
                return {"id": request_id, "status": "cancelling"}
            return None

    def has_inflight_requests(self) -> bool:
        """A reservation protects admission even when public queue tracking is off."""
        with self.request_lock:
            return bool(self.reserved_request_ids) or any(
                str(item.get("status", "")).lower() in _ACTIVE_REQUEST_STATUSES
                for item in self.active_requests.values()
            )

    def request_is_active(self, request_id: str) -> bool:
        with self.request_lock:
            item = self.active_requests.get(request_id)
            if item is None:
                return request_id in self.reserved_request_ids
            return str(item.get("status", "")).lower() in _ACTIVE_REQUEST_STATUSES

    def _prune_request_history(self, *, maximum: int = 100, remove_count: int = 20) -> None:
        """清理已完成的历史记录条目，不移除正在运行的请求。"""
        with self.request_lock:
            if not self.cfg.queue_status_enabled or len(self.active_requests) <= maximum:
                return
            candidates = [
                (key, float(item.get("updated_at", 0) or 0))
                for key, item in self.active_requests.items()
                if item.get("status") in _TERMINAL_REQUEST_STATUSES
            ]
            for key, _updated_at in sorted(candidates, key=lambda pair: pair[1])[:remove_count]:
                self.active_requests.pop(key, None)

    def commit_synthesis(self, request_id: str, *, parent_id: str, deadline: float | None) -> None:
        """Cancellation and publishing share one decision point. Never hold this lock for disk I/O."""
        with self.request_lock:
            if request_id in self.cancelled_requests or (parent_id and parent_id in self.cancelled_requests):
                raise HTTPException(status_code=499, detail="请求已取消")
            if deadline is not None and time.monotonic() >= deadline:
                raise TimeoutError("合成请求已过期")
            self._mark_request_locked(request_id, "done")

    def finish_request(self, request_id: str, status: str, **extra) -> None:
        with self.request_lock:
            self._mark_request_locked(request_id, status, **extra)
            if status in _TERMINAL_REQUEST_STATUSES:
                self.cancelled_requests.discard(request_id)
                self.pending_cancellations.pop(request_id, None)
        if not extra.get("items"):
            lifecycle(request_id, status, extra)
        self._prune_request_history()

    def is_cancelled(self, request_id: str) -> bool:
        with self.request_lock:
            self._expire_pre_cancels_locked()
            return request_id in self.cancelled_requests or request_id in self.pending_cancellations

    def request_cancel(self, request_id: str) -> bool:
        with self.request_lock:
            item = self.active_requests.get(request_id)
            if item is not None and item.get("status") in _TERMINAL_REQUEST_STATUSES:
                return True
            if item is not None or request_id in self.reserved_request_ids:
                known = True
                self.cancelled_requests.add(request_id)
                if item is not None:
                    self._mark_request_locked(request_id, "cancelling")
            else:
                self._expire_pre_cancels_locked()
                pending = self.pending_cancellations
                known = request_id in pending
                if not known:
                    if len(pending) >= _MAX_PRE_CANCELS:
                        pending.popitem(last=False)
                    pending[request_id] = time.monotonic() + _PRE_CANCEL_TTL_SECONDS
        self.inc_stat("ws_cancelled_total")
        return known

