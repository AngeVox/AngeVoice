"""AngeVoice 运行时模型选择与生命周期管理。"""

from __future__ import annotations

import importlib.util
import inspect
import logging
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator

from fastapi import HTTPException

from .config import TTSConfig
from .workers.ownership import admitted
from .config_ids import moss_voice_catalog
from .engines import EngineRegistry, EngineSpec
from .engines.base import EngineAdapter, ModelResolution
from .zipvoice.runtime_common import upstream_path as zipvoice_upstream_path

logger = logging.getLogger(__name__)


class EngineManager:
    """统一管理 Kokoro/MOSS/ZipVoice 引擎的懒加载、切换与空闲释放。"""

    def __init__(self, cfg: TTSConfig, initial_engine=None):
        self.cfg = cfg
        self.registry = EngineRegistry(
            enable_cosyvoice3="cosyvoice3" in getattr(cfg, "enabled_models", ()),
            enable_ming_omni="ming-omni" in getattr(cfg, "enabled_models", ()),
            profile=cfg.deployment_profile,
            parameter_config=cfg,
        )
        self._voice_profile_service = None
        # 生命周期转换有意在持有回滚边界时重入公共辅助方法
        # （切换 -> 加载/卸载/丢弃）。RLock 保持该事务原子性；
        # 替换为 Lock 会导致死锁。
        self._lock = threading.RLock()
        self._engines: dict[str, object] = {}
        self._current_model_id = self.normalize_model_id(cfg.default_model)
        self._last_used: dict[str, float] = {}
        self._active_counts: dict[str, int] = {}
        self._pending_rebuild: set[str] = set()
        self._idle_unload_callback = None
        self._closed = False
        self._closing = False
        self._close_condition = threading.Condition(self._lock)
        if initial_engine is not None:
            self._engines["kokoro"] = initial_engine
            self._current_model_id = "kokoro"
            self._last_used["kokoro"] = time.monotonic()
        self._idle_timer: threading.Timer | None = None
        self._idle_timer_stop = threading.Event()
        self._start_idle_timer()

    @property
    def current_model_id(self) -> str:
        return self._current_model_id

    def _ensure_open(self) -> None:
        if self._closed:
            raise RuntimeError("EngineManager is closed")

    def bind_voice_profile_service(self, service) -> None:
        """绑定支持配置档案适配器使用的唯一配置档案所有者。"""
        with self._lock:
            self._voice_profile_service = service
            existing = self._engines.get("zipvoice")
            if existing is not None and hasattr(existing, "profiles") and service.supports_profiles("zipvoice"):
                existing.profiles = service.store_for("zipvoice")

    def set_idle_unload_callback(self, callback) -> None:
        """注册空闲卸载完成后的轻量回调。"""
        with self._lock:
            self._idle_unload_callback = callback

    def _touch_model(self, model_id: str) -> None:
        with self._lock:
            self._last_used[model_id] = time.monotonic()

    def _active_count(self, model_id: str) -> int:
        with self._lock:
            return int(self._active_counts.get(model_id, 0) or 0)

    def _start_idle_timer(self) -> None:
        timeout = float(getattr(self.cfg, "model_idle_timeout_seconds", 0) or 0)
        if timeout <= 0:
            return
        interval = max(5.0, float(getattr(self.cfg, "model_idle_check_interval", 30) or 30))
        unload_current = bool(getattr(self.cfg, "model_idle_unload_current", True))
        logger.info("空闲卸载已启用：闲置 %.0fs 后释放模型（检查间隔 %.0fs，释放当前模型=%s）", timeout, interval, unload_current)
        self._idle_timer_stop.clear()
        self._schedule_idle_check(interval)

    def _schedule_idle_check(self, interval: float) -> None:
        if self._idle_timer_stop.is_set():
            return
        self._idle_timer = threading.Timer(interval, self._run_idle_check, args=(interval,))
        self._idle_timer.daemon = True
        self._idle_timer.start()

    def refresh_idle_timer(self) -> None:
        """Re-arm a disabled or rescheduled timer without starting a second chain."""
        with self._lock:
            self.stop_idle_timer()
            if not self._closed:
                self._start_idle_timer()

    def _run_idle_check(self, interval: float) -> None:
        timer = threading.current_thread()
        try:
            if self._idle_timer is timer:
                self._check_and_unload_idle_models()
        except Exception:
            logger.debug("空闲卸载检查失败", exc_info=True)
        finally:
            with self._lock:
                # A timer already inside the callback can outlive cancel().
                if self._idle_timer is timer:
                    self._schedule_idle_check(interval)

    @staticmethod
    def _has_runtime(engine) -> bool:
        # A replacement may have started but failed before it could report its first frame.
        return bool(getattr(engine, "is_loaded", False)) or getattr(engine, "owns_process", False) is True

    def _check_and_unload_idle_models(self) -> None:
        unloaded: list[str] = []
        with self._lock:
            timeout = float(getattr(self.cfg, "model_idle_timeout_seconds", 0) or 0)
            if timeout <= 0 or self._closed:
                return
            now = time.monotonic()
            unload_current = bool(getattr(self.cfg, "model_idle_unload_current", True))
            for model_id in list(self._engines.keys()):
                if model_id == self._current_model_id and not unload_current:
                    continue
                engine = self._engines.get(model_id)
                if engine is None or not self._has_runtime(engine):
                    continue
                active = self._active_count(model_id)
                if active > 0:
                    logger.debug("跳过忙碌模型 %s：active_count=%d", model_id, active)
                    continue
                last = self._last_used.get(model_id, 0)
                idle_for = now - last
                if idle_for >= timeout and self.unload_model(model_id, force=False, raise_if_busy=False):
                    unloaded.append(model_id)
                    logger.info("空闲卸载：模型 %s 闲置 %.0fs 后已释放", model_id, idle_for)
        if unloaded:
            logger.info("空闲卸载完成：%s", ", ".join(unloaded))
            callback = None
            with self._lock:
                callback = self._idle_unload_callback
            if callable(callback):
                try:
                    callback(list(unloaded))
                except Exception:
                    logger.warning("空闲卸载回调失败", exc_info=True)

    def stop_idle_timer(self) -> None:
        with self._lock:
            self._idle_timer_stop.set()
            if self._idle_timer is not None:
                self._idle_timer.cancel()
                self._idle_timer = None

    @staticmethod
    def _unload_accepts_force(unload) -> bool:
        """判断卸载方法是否接受 force 关键字参数。"""

        try:
            signature = inspect.signature(unload)
        except (TypeError, ValueError):
            # 无法检查签名时按当前协议调用一次，不能用运行异常推断旧签名。
            return True
        try:
            signature.bind(force=False)
        except TypeError:
            return False
        return True

    def _invoke_unload(self, engine, *, force: bool) -> None:
        """调用前适配旧签名；运行中的异常不触发第二次卸载。"""
        unload = getattr(engine, "unload", None)
        if not callable(unload):
            if self._has_runtime(engine):
                raise RuntimeError("Model has no release method")
            return
        result = unload(force=force) if self._unload_accepts_force(unload) else unload()
        if result is False or getattr(engine, "owns_process", False) is True:
            raise RuntimeError("Model runtime was not released")

    def _close_engine(self, model_id: str, engine, *, force: bool) -> bool:
        try:
            self._invoke_unload(engine, force=force)
            return True
        except Exception:
            logger.warning("应用关闭时模型释放失败：%s", model_id, exc_info=True)
        return False

    def _begin_close_all(self) -> tuple[list[tuple[str, object]], set[str]]:
        with self._close_condition:
            self._closed = True
            while self._closing:
                self._close_condition.wait()
            if not self._engines:
                self.stop_idle_timer()
                return [], set()
            self._closing = True
            self.stop_idle_timer()
            self._idle_unload_callback = None
            self._pending_rebuild.clear()
            engines = list(self._engines.items())
            active = {
                model_id
                for model_id, _engine in engines
                if self._active_count(model_id) > 0
            }
            return engines, active

    def _request_shutdown_cancellation(
        self,
        engines: list[tuple[str, object]],
        active: set[str],
    ) -> None:
        for model_id, engine in engines:
            if model_id not in active:
                continue
            soft_cancel = getattr(engine, "soft_cancel", None)
            if not callable(soft_cancel):
                continue
            try:
                soft_cancel()
            except Exception:
                logger.warning("应用关闭时模型取消失败：%s", model_id, exc_info=True)

    def _shutdown_drain_seconds(self) -> float:
        try:
            return max(
                0.0,
                float(
                    getattr(
                        self.cfg,
                        "engine_process_stream_drain_seconds",
                        0.0,
                    )
                    or 0.0
                ),
            )
        except (TypeError, ValueError):
            return 0.0

    def _wait_for_shutdown_drain(self, active: set[str]) -> set[str]:
        deadline = time.monotonic() + self._shutdown_drain_seconds()
        while active:
            with self._lock:
                active = {
                    model_id
                    for model_id in active
                    if self._active_count(model_id) > 0
                }
            remaining = deadline - time.monotonic()
            if not active or remaining <= 0:
                break
            time.sleep(min(0.05, remaining))
        return active

    def _release_shutdown_snapshot(
        self,
        engines: list[tuple[str, object]],
    ) -> tuple[set[str], set[str]]:
        succeeded: set[str] = set()
        failed: set[str] = set()
        for model_id, engine in engines:
            with self._lock:
                force = self._active_count(model_id) > 0
            released = self._close_engine(model_id, engine, force=force)
            (succeeded if released else failed).add(model_id)
        return succeeded, failed

    def _finish_close_all(
        self,
        engines: list[tuple[str, object]],
        succeeded: set[str],
    ) -> None:
        with self._close_condition:
            for model_id, engine in engines:
                if model_id not in succeeded:
                    continue
                if self._engines.get(model_id) is engine:
                    self._engines.pop(model_id, None)
                self._active_counts.pop(model_id, None)
                self._last_used.pop(model_id, None)
            self._closing = False
            self._close_condition.notify_all()

    def close_all(self) -> bool:
        """等待活动请求退出并释放本管理器拥有的引擎。

        仅在所有引擎均已释放时返回 True；释放失败的实例仍由管理器持有，供后续重试。"""

        engines, active = self._begin_close_all()
        if not engines:
            return True
        succeeded: set[str] = set()
        failed: set[str] = set()
        try:
            self._request_shutdown_cancellation(engines, active)
            self._wait_for_shutdown_drain(active)
            succeeded, failed = self._release_shutdown_snapshot(engines)
        except Exception:
            failed.update(model_id for model_id, _engine in engines if model_id not in succeeded)
            logger.exception("应用关闭屏障发生未预期清理异常")
        finally:
            self._finish_close_all(engines, succeeded)

        if failed:
            logger.error(
                "应用关闭屏障未能释放全部模型，保留所有权以便重试：%s",
                ", ".join(sorted(failed)),
            )
        with self._lock:
            return not failed and not self._engines

    def resolve_model_id(self, model_id: str | None):
        """将公共和旧版模型标识符解析为一个规范的产品 ID。"""
        default_id = getattr(self, "_current_model_id", "") or self.cfg.default_model or "kokoro"
        return self.registry.resolve(model_id, default_id=default_id)

    def normalize_model_id(self, model_id: str | None) -> str:
        return self.resolve_model_id(model_id).canonical_id

    def resolve_batch_model_ids(self, model_ids: Iterable[str | None]) -> list[str]:
        """Use one snapshot of the current model for all items in a batch."""
        default_id = self.resolve_model_id(None).runtime_id
        return [self.registry.resolve(model_id, default_id=default_id).runtime_id for model_id in model_ids]

    def resolve_enabled_model(self, model_id: str | None) -> ModelResolution:
        """Validate the model and provider selection without loading an engine."""
        resolution = self.resolve_model_id(model_id)
        self._ensure_resolution_enabled(resolution)
        return resolution

    def default_voice_for(self, model_id: str) -> str:
        """Return the configured preset for a canonical model ID without loading it."""
        if model_id == "moss":
            return self.cfg.moss_default_voice
        if model_id == "kokoro":
            return self.cfg.default_voice
        return ""

    def list_specs(self) -> list[EngineSpec]:
        """仅返回适合公共 UI/目录 API 的产品级模型。"""
        return self.registry.list_specs(self.cfg)

    def list_models(self, *, include_runtime_metadata: bool = True) -> list[dict]:
        specs = self.list_specs()
        with self._lock:
            return [self._model_snapshot(spec, include_runtime_metadata=include_runtime_metadata) for spec in specs]

    def current_snapshot(self, *, include_runtime_metadata: bool = True) -> dict:
        with self._lock:
            spec = self._spec_for(self._current_model_id)
            return self._model_snapshot(spec, include_runtime_metadata=include_runtime_metadata)

    def health_snapshot(self) -> tuple[dict, list[dict]]:
        """Read the selected model and its catalog from the same lifecycle state."""
        with self._lock:
            current_id = self._current_model_id
            models = [self._model_snapshot(spec, include_runtime_metadata=False) for spec in self.list_specs()]
            current = next((model for model in models if model["id"] == current_id), None)
            if current is None:
                current = self._model_snapshot(self._spec_for(current_id), include_runtime_metadata=False)
            return current, models

    def catalog_snapshot(self, model_id: str) -> dict[str, Any]:
        """在生命周期锁内采集目录信息，不加载模型权重。"""
        with self._lock:
            target_id = self.normalize_model_id(model_id)
            engine = self._engines.get(target_id)
            try:
                if target_id != self._current_model_id:
                    engine = self.get_engine(target_id, load=False)
                snapshot = self._model_snapshot(self._spec_for(target_id))
            except HTTPException:
                raise
            except Exception:
                snapshot = self._model_snapshot(self._spec_for(target_id), include_runtime_metadata=False)
            snapshot["voices"] = self._catalog_voices(target_id, snapshot, engine)
            return snapshot

    def _catalog_voices(self, model_id, snapshot, engine) -> list[str]:
        voices = snapshot.get("voices") or []
        if not voices:
            try:
                if engine is None:
                    engine = self.get_engine(model_id, load=False)
                get_voices = getattr(engine, "get_voices", None)
                if callable(get_voices):
                    voices = get_voices()
            except Exception:
                voices = []
        if not isinstance(voices, list):
            voices = [str(voices)]
        return [str(item) for item in voices]

    def switch_model(self, model_id: str, *, unload_previous: bool | None = None, load: bool = True) -> dict[str, Any]:
        resolution = self.resolve_model_id(model_id)
        target_id = resolution.canonical_id
        self._ensure_resolution_enabled(resolution)
        unload_previous = self.cfg.model_unload_on_switch if unload_previous is None else bool(unload_previous)
        with self._lock:
            self._ensure_open()
            self._touch_model(target_id)
            previous_id = self._current_model_id
            unloaded_previous = False
            previous_busy = False
            if unload_previous and previous_id != target_id:
                previous_busy = self._active_count(previous_id) > 0
                if previous_busy:
                    logger.info("切换模型时保留忙碌旧模型：%s -> %s", previous_id, target_id)
                else:
                    unloaded_previous = self.unload_model(previous_id, force=False, raise_if_busy=False)
            try:
                engine = self.get_engine(target_id, load=load, provider_hint=resolution.provider_hint)
            except Exception:
                self._current_model_id = previous_id
                if unloaded_previous:
                    try:
                        self.get_engine(previous_id, load=True)
                    except Exception:
                        logger.exception("切换失败后恢复旧模型失败：%s", previous_id)
                raise
            self._current_model_id = target_id
            model_snapshot = self._engine_metadata(engine) or self._model_snapshot(self._spec_for(target_id))
            return {
                "ok": True,
                "previous_model": previous_id,
                "current_model": target_id,
                "unloaded_previous": unloaded_previous,
                "previous_busy": previous_busy,
                "requested_model": resolution.original_id,
                "canonical_model": target_id,
                "deprecated_alias": resolution.deprecated_alias,
                "provider_hint": resolution.provider_hint,
                "model": model_snapshot,
            }

    @contextmanager
    def borrow(self, model_id: str | None = None) -> Iterator[EngineAdapter]:
        resolution = self.resolve_enabled_model(model_id)
        target_id = resolution.canonical_id
        # 保持 switch/load/active-count 注册原子性。switch_model 和
        # get_engine 可能重入上方的 RLock。
        with admitted(self._lock):
            self._ensure_open()
            self._touch_model(target_id)
            if target_id != self._current_model_id and self.cfg.model_unload_on_switch:
                self.switch_model(resolution.runtime_id, unload_previous=True, load=True)
            engine = self.get_engine(target_id, load=True, provider_hint=resolution.provider_hint)
            if getattr(engine, "is_healthy", True) is False:
                logger.info("模型 %s 状态异常，丢弃旧实例并创建干净的新实例", target_id)
                try:
                    self._retire_for_replacement(target_id, force=True)
                    engine = self.get_engine(target_id, load=True, provider_hint=resolution.provider_hint)
                except Exception:
                    logger.exception("替换异常模型失败：%s", target_id)
                    raise
            self._active_counts[target_id] = self._active_count(target_id) + 1
        try:
            yield engine
        finally:
            with self._lock:
                if self._closed and target_id not in self._engines:
                    # A force close may finish before the borrower reaches this
                    # finally block. Do not resurrect bookkeeping for ownership
                    # that the shutdown barrier already released.
                    self._active_counts.pop(target_id, None)
                    self._last_used.pop(target_id, None)
                    self._pending_rebuild.discard(target_id)
                else:
                    current = self._active_count(target_id)
                    self._active_counts[target_id] = max(0, current - 1)
                    if not self._closed:
                        self._touch_model(target_id)
                        if self._active_counts[target_id] == 0 and target_id in self._pending_rebuild:
                            logger.info("模型 %s 请求结束，执行待重建", target_id)
                            self._pending_rebuild.discard(target_id)
                            try:
                                self.drop_model(target_id, force=True, raise_if_busy=False)
                            except Exception:
                                self._pending_rebuild.add(target_id)
                                logger.warning("执行待重建失败，保留待重建标记：%s", target_id, exc_info=True)

    def _unload_other_loaded_models(self, target_id: str) -> None:
        """默认保留一个热运行时以保护 NAS 内存/显存预算。"""
        for model_id, other in list(self._engines.items()):
            if model_id == target_id:
                continue
            if self._active_count(model_id) > 0:
                raise HTTPException(status_code=409, detail=f"Model {model_id} is busy; cannot wake {target_id} yet")
            if model_id in self._pending_rebuild:
                self._retire_for_replacement(model_id, force=False)
                continue
            if not self._has_runtime(other):
                continue
            if not self.unload_model(model_id, force=False, raise_if_busy=False):
                raise HTTPException(status_code=503, detail=f"Model {model_id} could not be released; cannot wake {target_id} yet")

    def _prepare_cold_load(self, target_id: str) -> None:
        # An active owner may be replacing its worker. A second cold loader's
        # failure handler must never force-close that owner's replacement.
        if self._active_count(target_id):
            raise HTTPException(status_code=409, detail=f"Model {target_id} is recovering")
        self._unload_other_loaded_models(target_id)

    def _retire_for_replacement(self, target_id: str, *, force: bool) -> None:
        """Never replace a borrowed engine or overwrite a failed release."""
        if self._active_count(target_id):
            raise HTTPException(status_code=409, detail=f"Model {target_id} is busy")
        if not self.drop_model(target_id, force=force, raise_if_busy=True):
            raise HTTPException(status_code=503, detail=f"Model {target_id} could not be released")

    def get_engine(self, model_id: str | None = None, *, load: bool = True, provider_hint: str | None = None):
        resolution = self.resolve_enabled_model(model_id)
        target_id = resolution.canonical_id
        effective_provider_hint = self._provider_hint_for_engine(resolution, provider_hint, load)
        with admitted(self._lock):
            self._ensure_open()
            engine = self._engines.get(target_id)
            retry_drop = target_id in self._pending_rebuild and not self._active_count(target_id)
            if retry_drop or self._needs_provider_replacement(target_id, engine, effective_provider_hint):
                self._retire_for_replacement(target_id, force=False)
                engine = None
            if load and not getattr(engine, "is_loaded", False):
                self._prepare_cold_load(target_id)

            if engine is not None and (getattr(engine, "is_healthy", True) is False):
                logger.info("丢弃异常模型实例后重新创建：%s", target_id)
                self._retire_for_replacement(target_id, force=True)
                engine = None
            if engine is None:
                engine = self._create_engine(target_id, provider_hint=effective_provider_hint)
                self._engines[target_id] = engine
            if load and not bool(getattr(engine, "is_loaded", False)):
                self._load_engine(target_id, engine)
            return engine

    def _provider_hint_for_engine(self, resolution: ModelResolution, provider_hint: str | None, load: bool) -> str | None:
        explicit_hint = provider_hint or resolution.provider_hint
        if resolution.canonical_id == "moss" and load and not explicit_hint:
            return self.registry.provider_policy.requested_provider(resolution.canonical_id, self.cfg, self.cfg.enabled_models)
        return explicit_hint

    @staticmethod
    def _needs_provider_replacement(target_id, engine, provider_hint) -> bool:
        """只解析 provider 身份；实例替换由持锁的调用方负责。"""
        if engine is None or target_id != "moss" or not provider_hint:
            return False
        current = str(getattr(engine, "requested_provider", "") or "").strip().lower()
        return bool(current and current != provider_hint)

    def _load_engine(self, target_id, engine) -> None:
        """在 get_engine 已持有的锁内加载，并保留原始异常。"""
        try:
            engine.load()
        except Exception:
            self._discard_failed_load(target_id, engine)
            raise
        self._touch_model(target_id)

    def _discard_failed_load(self, target_id, engine) -> None:
        """在同一锁域清理加载失败的实例，不覆盖原始加载异常。"""
        self._active_counts[target_id] = 0
        try:
            self._invoke_unload(engine, force=True)
        except Exception:
            logger.warning("加载失败后的模型清理失败：%s", target_id, exc_info=True)
            if self._has_runtime(engine):
                self._pending_rebuild.add(target_id)
                return
        self._engines.pop(target_id, None)

    def warm_model(self, model_id: str, *, provider_hint: str | None = None) -> dict[str, Any]:
        """将模型加载到内存中，不更改选定的运行时模型。"""
        resolution = self.resolve_model_id(model_id)
        target_id = resolution.canonical_id
        self._ensure_resolution_enabled(resolution)
        engine = self.get_engine(
            target_id,
            load=True,
            provider_hint=provider_hint or resolution.provider_hint,
        )
        return self._engine_metadata(engine)

    def unload_model(self, model_id: str, *, force: bool = False, raise_if_busy: bool = True) -> bool:
        target_id = self.normalize_model_id(model_id)
        with self._lock:
            active = self._active_count(target_id)
            if active > 0 and not force:
                message = f"Model {target_id} is busy: active_count={active}"
                if raise_if_busy:
                    raise HTTPException(status_code=409, detail=message)
                logger.info("跳过忙碌模型卸载：%s active_count=%d", target_id, active)
                return False
            engine = self._engines.get(target_id)
            if engine is None:
                return False
            try:
                self._invoke_unload(engine, force=force)
            except Exception:
                logger.warning("模型卸载失败：%s", target_id, exc_info=True)
                return False
            if force:
                self._active_counts[target_id] = 0
            return True

    def cancel_model_request(self, model_id: str | None, *, force: bool = False) -> dict[str, Any]:
        """将请求取消信号传递给对应运行时。

        请求生命周期由 ServiceState 管理；此处只负责通知引擎，使隔离 worker 能及时停止，
        避免长时间合成持续占用请求锁。"""

        target_id = self.normalize_model_id(model_id)
        with self._lock:
            engine = self._engines.get(target_id)
            active = self._active_count(target_id)
            if engine is None:
                return {
                    "model": target_id,
                    "active_count": active,
                    "soft_cancelled": False,
                    "force_killed": False,
                    "reason": "engine_not_loaded",
                }
            soft_cancelled = False
            soft_cancel = getattr(engine, "soft_cancel", None)
            if callable(soft_cancel):
                try:
                    soft_cancel()
                    soft_cancelled = True
                except Exception:
                    logger.warning("模型取消信号发送失败：%s", target_id, exc_info=True)
            process_isolated = bool(getattr(engine, "_process_isolated", False)) or bool(
                getattr(self.cfg, f"{target_id}_process_isolation_enabled", False)
            )
            force_killed = False
            if force and process_isolated:
                force_killed = self.drop_model(target_id, force=True, raise_if_busy=False)
            return {
                "model": target_id,
                "active_count": active,
                "soft_cancelled": soft_cancelled,
                "force_killed": force_killed,
                "process_isolated": process_isolated,
            }


    def drop_model(self, model_id: str, *, force: bool = False, raise_if_busy: bool = True) -> bool:
        """卸载并移除引擎对象，使下次加载使用当前配置重新构建。"""
        target_id = self.normalize_model_id(model_id)
        with self._lock:
            active = self._active_count(target_id)
            if active > 0 and not force:
                message = f"Model {target_id} is busy: active_count={active}"
                if raise_if_busy:
                    raise HTTPException(status_code=409, detail=message)
                logger.info("跳过忙碌模型重建：%s active_count=%d，已标记为待重建", target_id, active)
                self._pending_rebuild.add(target_id)
                return False
            engine = self._engines.get(target_id)
            if engine is None:
                self._pending_rebuild.discard(target_id)
                return False
            try:
                self._invoke_unload(engine, force=force)
            except Exception:
                logger.warning("模型重建前卸载失败：%s", target_id, exc_info=True)
                self._pending_rebuild.add(target_id)
                return False
            self._pending_rebuild.discard(target_id)
            self._engines.pop(target_id, None)
            if force:
                self._active_counts[target_id] = 0
            return True

    def drop_matching(self, predicate, *, force: bool = False) -> list[str]:
        """移除所有符合 predicate（谓词）(model_id) 的缓存引擎对象。"""
        dropped: list[str] = []
        with self._lock:
            model_ids = list(self._engines)
        for model_id in model_ids:
            if predicate(model_id) and self.drop_model(model_id, force=force, raise_if_busy=False):
                dropped.append(model_id)
        return dropped

    def unload_inactive(self, *, force: bool = False, include_current: bool = True) -> list[str]:
        unloaded: list[str] = []
        with self._lock:
            for model_id in list(self._engines):
                if model_id == self._current_model_id and not include_current:
                    continue
                if self.unload_model(model_id, force=force, raise_if_busy=False):
                    unloaded.append(model_id)
        return unloaded

    def _create_engine(self, model_id: str, *, provider_hint: str | None = None):
        profile_store = None
        if self._voice_profile_service is not None and self._voice_profile_service.supports_profiles(model_id):
            profile_store = self._voice_profile_service.store_for(model_id)
        return self.registry.create_engine(model_id, self.cfg, provider_hint=provider_hint, voice_profile_store=profile_store)

    def _ensure_enabled(self, model_id: str) -> None:
        enabled = {spec.id for spec in self.list_specs()}
        if model_id not in enabled:
            raise HTTPException(status_code=404, detail=f"Model is not enabled: {model_id}")

    def _ensure_resolution_enabled(self, resolution) -> None:
        """保持旧版提供商别名兼容，而不会静默启用另一个提供商。"""
        self._ensure_enabled(resolution.canonical_id)
        if resolution.canonical_id != "moss" or not resolution.provider_hint:
            return
        enabled_hints = {
            item.provider_hint
            for configured in self.cfg.enabled_models
            for item in [self.registry.resolve(configured, default_id=self.cfg.default_model)]
            if item.canonical_id == "moss" and item.provider_hint
        }
        if resolution.provider_hint == "cuda" and not bool(getattr(self.cfg, "moss_cuda_enabled", True)):
            raise HTTPException(status_code=404, detail="MOSS CUDA provider is disabled")
        if enabled_hints and resolution.provider_hint not in enabled_hints:
            raise HTTPException(status_code=404, detail=f"Legacy MOSS provider is not enabled: {resolution.original_id}; use model=moss")

    def _spec_for(self, model_id: str) -> EngineSpec:
        for spec in self.list_specs():
            if spec.id == model_id:
                return spec
        return EngineSpec(model_id, model_id, "unknown", "unknown")

    def _model_snapshot(self, spec: EngineSpec, *, include_runtime_metadata: bool = True) -> dict[str, Any]:
        engine = self._engines.get(spec.id)
        loaded = bool(getattr(engine, "is_loaded", False)) if engine is not None else False
        healthy = bool(getattr(engine, "is_healthy", True)) if engine is not None else True
        # 在空闲/手动卸载后保持最后的运行时/提供者指标可观察。
        # 产品引擎的 metadata() 无副作用，不会重新加载权重。
        runtime = self._engine_metadata(engine) if include_runtime_metadata and engine is not None else {}
        active_count = self._active_count(spec.id)
        idle_timeout = float(getattr(self.cfg, "model_idle_timeout_seconds", 0) or 0)
        idle_unloaded = bool(engine is not None and not loaded and idle_timeout > 0 and spec.id in self._last_used)

        process_isolated = spec.process_isolated or bool(getattr(self.cfg, f"{spec.id}_process_isolation_enabled", False))
        snapshot: dict[str, Any] = {
            "id": spec.id,
            "name": spec.name,
            "backend": spec.backend,
            "provider": spec.provider,
            "requested_provider": spec.provider,
            "actual_provider": None,
            "fallback": False,
            "fallback_reason": "",
            "experimental": spec.experimental,
            "enabled": True,
            "current": spec.id == self._current_model_id,
            "loaded": loaded,
            "healthy": healthy,
            **self._availability_fields(spec),
            "active_count": active_count,
            "pending_rebuild": spec.id in self._pending_rebuild,
            "idle_timeout_seconds": idle_timeout,
            "idle_unload_current": bool(getattr(self.cfg, "model_idle_unload_current", True)),
            "idle_unloaded": idle_unloaded,
            "wakeable": True,
            "process_isolated": process_isolated,
            "process_alive": False,
            "worker_pid": None,
            "release_guarantee": "worker_exit" if process_isolated else "in_process_best_effort",
            "last_generation_seconds": None,
            "last_audio_seconds": None,
            "last_rtf": None,
        }

        # 静态能力字段先合入，运行时 metadata（元数据）再合入。运行时字段允许覆盖
        # loaded/device/voices 等动态值，但基础 id/name/backend 不应被静默改写。
        snapshot.update(self._static_capabilities(spec))
        snapshot["parameter_schema"] = self.registry.parameter_schema_for(spec.id)
        snapshot["provider_policy"] = self.registry.provider_policy.as_dict(spec.id, spec.provider, self.cfg)
        protected_keys = {"id", "name", "backend", "provider", "experimental", "enabled"}
        runtime_metadata = {key: value for key, value in runtime.items() if key not in protected_keys}
        snapshot.update(runtime_metadata)
        snapshot.update(self.registry.provider_policy.status_from_snapshot(spec.provider, runtime, loaded=loaded).as_dict())
        return snapshot

    def _static_capabilities(self, spec: EngineSpec) -> dict[str, Any]:
        capabilities = self.registry.capabilities_for(spec, self.cfg).as_dict()
        capabilities["default_voice"] = self.default_voice_for(spec.id)
        if spec.id == "kokoro":
            capabilities["voices"] = self.cfg.get_voices()
        if spec.id == "moss":
            capabilities["voices"] = moss_voice_catalog(self.cfg.moss_default_voice)
        return capabilities

    def _engine_metadata(self, engine) -> dict[str, Any]:
        metadata = getattr(engine, "metadata", None)
        if not callable(metadata):
            return {}
        try:
            value = metadata()
        except Exception:
            logger.debug("读取模型元数据失败", exc_info=True)
            return {}
        return value if isinstance(value, dict) else {}

    def _availability_fields(self, spec: EngineSpec) -> dict[str, Any]:
        native_assets = self.registry.native_asset_status(spec.id)
        if native_assets is None:
            return {"available": self._runtime_available(spec)}
        return {
            "available": native_assets["ready"],
            "availability_reason": native_assets["reason"],
            "asset_repair_supported": native_assets["repair_supported"],
        }

    def _runtime_available(self, spec: EngineSpec) -> bool:
        if spec.id == "kokoro":
            return True
        if spec.id == "zipvoice":
            runtime_path = zipvoice_upstream_path(self.cfg) / "zipvoice"
            return runtime_path.is_dir() or bool(getattr(self.cfg, "zipvoice_download_enabled", True))
        if spec.id == "moss" and spec.provider == "cuda" and not self.cfg.moss_cuda_enabled:
            return False
        if spec.backend != "moss-tts-nano-onnx":
            return False
        repo_path = self.cfg.moss_repo_path
        if repo_path:
            candidate = Path(repo_path).expanduser().resolve() / "onnx_tts_runtime.py"
            if candidate.exists():
                return True
        return importlib.util.find_spec("onnx_tts_runtime") is not None or "onnx_tts_runtime" in sys.modules
