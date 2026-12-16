"""Request id, request registry, and cancellation state."""

from __future__ import annotations

import re
import time
import uuid
from contextlib import contextmanager

from fastapi import HTTPException

_CLIENT_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{5,63}$")
_ACTIVE_REQUEST_STATUSES = {"queued", "running", "streaming", "loading", "processing", "cancelling"}
_TERMINAL_REQUEST_STATUSES = {"done", "error", "timeout", "cancelled"}


def normalize_client_request_id(value) -> str | None:
    """Return a safe caller-supplied request id, or None when invalid."""

    text = str(value or "").strip()
    return text if _CLIENT_REQUEST_ID_RE.fullmatch(text) else None


class RequestRegistryMixin:
    def new_request_id(self) -> str:
        return uuid.uuid4().hex[:12]

    def request_id_from_client(self, value) -> str:
        return normalize_client_request_id(value) or self.new_request_id()

    @contextmanager
    def reserve_request_id(self, request_id: str):
        with self.request_lock:
            record = self.active_requests.get(request_id, {})
            if request_id in self.reserved_request_ids or record.get("status") in _ACTIVE_REQUEST_STATUSES - {"cancelling"}:
                raise HTTPException(status_code=409, detail="Request ID is already active")
            self.reserved_request_ids.add(request_id)
        try:
            yield
        finally:
            with self.request_lock:
                self.reserved_request_ids.discard(request_id)

    reserve_batch_id = reserve_request_id

    def mark_request(self, request_id: str, status: str, **extra) -> None:
        with self.request_lock:
            self._mark_request_locked(request_id, status, **extra)

    def _mark_request_locked(self, request_id: str, status: str, **extra) -> None:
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
            return dict(item) if item is not None else None

    def has_inflight_requests(self) -> bool:
        """A reservation protects admission even when public queue tracking is off."""
        with self.request_lock:
            return bool(self.reserved_request_ids) or any(
                str(item.get("status", "")).lower() in _ACTIVE_REQUEST_STATUSES
                for item in self.active_requests.values()
            )

    def request_is_active(self, request_id: str) -> bool:
        item = self.request_info(request_id)
        return bool(item and str(item.get("status", "")).lower() in _ACTIVE_REQUEST_STATUSES)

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

    def commit_synthesis(self, request_id: str, *, parent_id: str, deadline: float) -> None:
        """Cancellation and publishing share one decision point. Never hold this lock for disk I/O."""
        with self.request_lock:
            if request_id in self.cancelled_requests or (parent_id and parent_id in self.cancelled_requests):
                raise HTTPException(status_code=499, detail="请求已取消")
            if time.monotonic() >= deadline:
                raise TimeoutError("合成请求已过期")
            self._mark_request_locked(request_id, "done")

    def finish_request(self, request_id: str, status: str, **extra) -> None:
        with self.request_lock:
            self._mark_request_locked(request_id, status, **extra)
            if status in _TERMINAL_REQUEST_STATUSES:
                self.cancelled_requests.discard(request_id)
        self._prune_request_history()

    def is_cancelled(self, request_id: str) -> bool:
        with self.request_lock:
            return request_id in self.cancelled_requests

    def request_cancel(self, request_id: str) -> bool:
        with self.request_lock:
            item = self.active_requests.get(request_id)
            if item is not None and item.get("status") in _TERMINAL_REQUEST_STATUSES:
                return True
            self.cancelled_requests.add(request_id)
            self._mark_request_locked(request_id, "cancelling")
        self.inc_stat("ws_cancelled_total")
        return item is not None

