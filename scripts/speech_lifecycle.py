"""Bounded observations for a single request on an isolated, cache-disabled server."""

import time

from smoke_test import expect_json, request


TERMINAL = ("done", "cancelled", "timeout", "error")
ACTIVE = ("queued", "running", "streaming", "loading", "processing", "cancelling")


# Never copy free-form server messages, request content or arbitrary codes into reports.
PUBLIC_ERROR_CODES = (
    "BAD_REQUEST", "NO_SYNTHESIZABLE_TEXT", "engine_load_failed", "invalid_api_key",
    "handshake_timeout", "queue_timeout", "worker_timeout", "synthesis_timeout",
    "worker_draining", "worker_process_failed",
)


def _server_idle(base, key, model):
    models = expect_json(request(base, "/v1/models", key, timeout=3))["models"]
    current = next(m for m in models if m["id"] == model)
    return current.get("active_count") == 0


def _poll(base, key, model, rid, stream, result):
    records = expect_json(request(base, "/requests", key, timeout=3))["requests"]
    record = next((r for r in records if r.get("id") == rid and r.get("model") == model), None)
    if record is None:
        return None  # Validation and registration can outlast an early client timeout.
    status = record["status"]
    if status not in ACTIVE + TERMINAL:
        raise ValueError("unknown request state")
    result["server_state"] = status
    if status in TERMINAL:
        # WS can publish 'error' before the producer has finished draining.
        if stream and status == "error" and "elapsed_seconds" not in record:
            return False
        return _server_idle(base, key, model)
    if not stream and result.get("client_timeout") and status != "cancelling" and "cancel_sent" not in result:
        # Only a locally generated HTTP ID seen as active, never a server-supplied WS ID.
        result["cancel_sent"] = False
        reply = expect_json(request(base, f"/v1/audio/requests/{rid}/cancel", key, payload={}, timeout=3))
        result["cancel_sent"] = reply.get("request_id") == rid and reply.get("known") is True
    return False


def settle(base, key, model, rid, stream, result):
    """Admission evidence only: a cancelled request need not have stopped hardware execution."""
    start = time.monotonic()
    # An early client timeout can leave an uninterruptible render in its original 300s window.
    deadline = start + max(0, 300 - result["elapsed_s"]) + 40
    result["admission_clear"] = False
    missing = 0
    if rid:
        try:
            while time.monotonic() < deadline:
                clear = _poll(base, key, model, rid, stream, result)
                if clear is None:
                    missing += 1
                    if missing >= 4:
                        result["observation_error"] = "request_not_seen"
                        break
                elif clear:
                    result["admission_clear"] = True
                    break
                time.sleep(1)
        except Exception as exc:
            result["observation_error"] = type(exc).__name__
    result["settle_s"] = round(time.monotonic() - start, 3)
