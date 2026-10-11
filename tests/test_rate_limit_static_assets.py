from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from kokoro_tts.rate_limit import RateLimitMiddleware


def _client() -> TestClient:
    app = FastAPI()
    app.add_middleware(RateLimitMiddleware, qps=0.01, burst=1)

    @app.api_route("/static/example.js", methods=["GET", "HEAD", "POST"])
    @app.api_route("/static", methods=["GET", "HEAD"])
    @app.api_route("/static-evil/example.js", methods=["GET"])
    @app.api_route("/api/static/example.js", methods=["GET"])
    @app.get("/api/ping")
    def endpoint():
        return {"ok": True}

    return TestClient(app)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/static/example.js"),
        ("head", "/static/example.js"),
        ("get", "/static/example.js?v=hash"),
        ("get", "/static"),
    ],
)
def test_static_asset_reads_bypass_the_api_token_bucket(method: str, path: str) -> None:
    client = _client()

    assert getattr(client, method)(path).status_code == 200
    assert client.get("/api/ping").status_code == 200
    assert client.get("/api/ping").status_code == 429


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("post", "/static/example.js"),
        ("get", "/static-evil/example.js"),
        ("get", "/api/static/example.js"),
    ],
)
def test_non_read_or_non_static_paths_still_consume_the_api_token_bucket(method: str, path: str) -> None:
    client = _client()

    assert getattr(client, method)(path).status_code == 200
    assert client.get("/api/ping").status_code == 429


def test_api_rate_limit_response_shape_and_retry_after_are_unchanged() -> None:
    client = _client()

    assert client.get("/api/ping").status_code == 200
    limited = client.get("/api/ping")
    assert limited.status_code == 429
    assert limited.json()["error"] == "rate_limit_exceeded"
    assert limited.json()["message"] == "Too many requests. Please slow down."
    assert isinstance(limited.json()["retry_after"], float)
    retry_after = limited.json()["retry_after"]
    retry_after_header = int(limited.headers["Retry-After"])
    # The JSON value is rounded to two decimals, while Retry-After is derived
    # from the unrounded internal value; do not reconstruct the header here.
    assert retry_after_header >= 1
    assert retry_after_header - 1 <= retry_after <= retry_after_header


def test_registry_reclaims_refilled_buckets_without_a_repeat_request(monkeypatch):
    """已离开的客户端也应按时间回补并回收，不能依赖再次请求。"""
    from kokoro_tts import rate_limit

    now = [0.0]
    monkeypatch.setattr(rate_limit.time, "monotonic", lambda: now[0])
    registry = rate_limit._BucketRegistry(qps=1, burst=2)
    old_bucket = registry.get_bucket("departed-client")
    assert old_bucket.acquire()
    now[0] = 61.0
    new_bucket = registry.get_bucket("new-client")
    assert old_bucket.idle
    assert "departed-client" not in registry._buckets
    assert registry._buckets["new-client"] is new_bucket
    assert new_bucket.acquire()
    assert registry.get_bucket("new-client") is new_bucket


def test_registry_cleanup_preserves_exhausted_active_bucket(monkeypatch):
    """清理不能删除仍欠token的桶，导致请求绕过配额。"""
    from kokoro_tts import rate_limit

    now = [0.0]
    monkeypatch.setattr(rate_limit.time, "monotonic", lambda: now[0])
    registry = rate_limit._BucketRegistry(qps=0.001, burst=1)
    bucket = registry.get_bucket("active-client")
    assert bucket.acquire()
    now[0] = 61.0
    assert registry.get_bucket("active-client") is bucket
    assert not bucket.acquire()


def test_retry_after_reflects_elapsed_time_without_consuming_tokens(monkeypatch):
    """查询诊断时应反映已过去的补充时间，但不消费token。"""
    from kokoro_tts import rate_limit

    now = [0.0]
    monkeypatch.setattr(rate_limit.time, "monotonic", lambda: now[0])
    bucket = rate_limit.TokenBucket(qps=1, burst=1)
    assert bucket.acquire()
    now[0] = 0.75
    assert bucket.retry_after == pytest.approx(0.25)
    now[0] = 1.0
    assert bucket.idle
    assert bucket.retry_after == 0
    assert bucket.acquire()
    assert not bucket.acquire()
