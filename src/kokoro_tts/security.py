"""Authentication helpers for AngeVoice."""

import hashlib
import hmac
import secrets
import time
from http.cookies import SimpleCookie

from fastapi import HTTPException, Request, WebSocket
from starlette.concurrency import run_in_threadpool

from .config import TTSConfig
from .config_api_key import ApiKeyStoreError, effective_api_key
from .browser_origins import http_origin as _http_origin, normalize_browser_origins

API_SESSION_COOKIE = "angevoice_api_session"
API_SESSION_MAX_AGE_SECONDS = 30 * 24 * 60 * 60


def _browser_origin_error() -> HTTPException:
    return HTTPException(status_code=403, detail={
        "code": "browser_origin_forbidden",
        "message": "Browser request origin is not allowed. Configure exact browser origins in Security settings for HTTPS reverse proxies.",
    })


def _browser_origin_allowed(cfg: TTSConfig, connection) -> bool:
    """自动凭据仅供本站或显式配置的来源使用；无浏览器线索的旧客户端兼容。"""
    origin = connection.headers.get("origin")
    referer = connection.headers.get("referer")
    if origin is not None:
        source = _http_origin(origin)
    elif referer:
        source = _http_origin(referer, origin_header=False)
    else:
        return connection.headers.get("sec-fetch-site", "") in {"", "none", "same-origin"}
    if source is None:
        return False
    # 外部协议来自 ASGI 的受信代理配置，不读取客户端自行提供的转发头。
    target_url = str(connection.url).replace("wss:", "https:", 1).replace("ws:", "http:", 1)
    target = _http_origin(target_url, origin_header=False)
    # An explicit browser policy is independent of CORS. Empty preserves the
    # pre-existing exact CORS allowlist for upgrades; '*' never grants access.
    configured = cfg.browser_allowed_origins
    try:
        allowed_origins = normalize_browser_origins(configured).split(",") if configured else cfg.cors_origins
    except ValueError:
        return False
    return source == target or any(
        source == _http_origin(allowed)
        for allowed in allowed_origins
        if allowed != "*"
    )


def verify_browser_request_origin(cfg: TTSConfig, request: Request) -> None:
    """阻止浏览器借用 Cookie 或已缓存的 Basic 凭据发起跨来源写请求。"""
    if request.method not in {"GET", "HEAD", "OPTIONS"} and not _browser_origin_allowed(cfg, request):
        raise _browser_origin_error()


def _extract_bearer_token(auth: str) -> str:
    """从 Authorization 头提取 Bearer token，支持大小写混合、前导/尾部空白。"""
    value = str(auth or "").strip()
    prefix = "bearer"
    if value.lower().startswith(prefix):
        rest = value[len(prefix):]
        # 必须有空白分隔符，防止 Bearerxxx 误通过
        if rest and rest[0].isspace():
            return rest[1:].strip()
    return ""


def _constant_time_equal(left: object, right: object) -> bool:
    """支持 Unicode 输入的 timing-safe 比较；非法值一律视为不匹配。"""
    try:
        return hmac.compare_digest(str(left if left is not None else "").encode("utf-8"), str(right if right is not None else "").encode("utf-8"))
    except Exception:
        return False


def _api_session_signature(expected_key: str, expires_at: int, nonce: str) -> str:
    payload = f"{expires_at}.{nonce}".encode("utf-8")
    return hmac.new(str(expected_key).encode("utf-8"), payload, hashlib.sha256).hexdigest()


def create_api_session_cookie(expected_key: str, *, now: float | None = None) -> str:
    """Create a browser session token without storing the API key in JavaScript."""

    current = time.time() if now is None else float(now)
    expires_at = int(current + API_SESSION_MAX_AGE_SECONDS)
    nonce = secrets.token_urlsafe(18)
    signature = _api_session_signature(expected_key, expires_at, nonce)
    return f"v1.{expires_at}.{nonce}.{signature}"


def verify_api_session_cookie(value: str, expected_key: str, *, now: float | None = None) -> bool:
    parts = str(value or "").split(".")
    if len(parts) != 4 or parts[0] != "v1":
        return False
    try:
        expires_at = int(parts[1])
    except ValueError:
        return False
    current = time.time() if now is None else float(now)
    if expires_at <= int(current):
        return False
    nonce = parts[2]
    signature = parts[3]
    if not nonce or not signature:
        return False
    return _constant_time_equal(signature, _api_session_signature(expected_key, expires_at, nonce))


def _cookie_from_header(header_value: str, name: str) -> str:
    if not header_value:
        return ""
    try:
        cookie = SimpleCookie()
        cookie.load(header_value)
        morsel = cookie.get(name)
        return morsel.value if morsel is not None else ""
    except Exception:
        return ""


async def request_api_key(cfg: TTSConfig) -> str:
    """Resolve credentials off the event loop; storage failure is not anonymous mode."""
    try:
        return await run_in_threadpool(effective_api_key, cfg)
    except ApiKeyStoreError:
        raise HTTPException(status_code=503, detail={
            "code": "api_key_unavailable", "message": "API credentials are temporarily unavailable.",
        }) from None


def make_verify_api_key(cfg: TTSConfig):
    """Return a FastAPI dependency that enforces Bearer auth when configured."""

    async def verify_api_key(request: Request):
        expected_key = await request_api_key(cfg)
        if expected_key:
            auth = request.headers.get("Authorization", "")
            token = _extract_bearer_token(auth)
            if _constant_time_equal(token, expected_key):
                return
            cookies = getattr(request, "cookies", {}) or {}
            if verify_api_session_cookie(cookies.get(API_SESSION_COOKIE, ""), expected_key):
                verify_browser_request_origin(cfg, request)
                return
            raise HTTPException(status_code=401, detail="Invalid or missing API key")

    return verify_api_key


async def verify_ws_key(
    cfg: TTSConfig, websocket: WebSocket, token: str = "", *, report_origin_error: bool = False,
) -> bool:
    """Validate WebSocket credentials against ``KOKORO_API_KEY``.

    Query-string tokens and Authorization Bearer tokens are treated as
    alternative credentials so mixed clients/proxies remain compatible during
    token rotation and reconnect flows.
    """
    try:
        expected_key = await request_api_key(cfg)
    except HTTPException:
        if report_origin_error:
            raise
        return False
    if not expected_key:
        return True

    auth = websocket.headers.get("authorization", "")
    header_token = _extract_bearer_token(auth)

    supplied_tokens = []
    if token:
        supplied_tokens.append(token)
    if header_token and header_token not in supplied_tokens:
        supplied_tokens.append(header_token)

    if supplied_tokens and any(_constant_time_equal(candidate, expected_key) for candidate in supplied_tokens):
        return True

    cookie_value = _cookie_from_header(websocket.headers.get("cookie", ""), API_SESSION_COOKIE)
    if not verify_api_session_cookie(cookie_value, expected_key):
        return False
    if _browser_origin_allowed(cfg, websocket):
        return True
    if report_origin_error:
        raise _browser_origin_error()
    return False
