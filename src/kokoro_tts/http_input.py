"""HTTP表单的流字节预算及临时文件生命周期，不包含模型或鉴权策略。"""

from contextlib import asynccontextmanager

from fastapi import HTTPException, Request
from fastapi.routing import APIRoute
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.formparsers import MultiPartException

# 文件接口为边界、字段及头部预留开销，文件本身仍使用各模型的既有上限。
FORM_OVERHEAD_BYTES = 64 * 1024


def bounded_body_route(authorize, byte_limit):
    """Authenticate before FastAPI parses the typed body; preserve its schema and 422s."""
    class BoundedBodyRoute(APIRoute):
        def get_route_handler(self):
            handle = super().get_route_handler()

            async def bounded(request: Request):
                await authorize(request)
                limit = byte_limit()
                declared = request.headers.get("content-length")
                if declared is not None:
                    try:
                        length = int(declared)
                    except ValueError as exc:
                        raise HTTPException(400, "Content-Length 非法") from exc
                    if length < 0:
                        raise HTTPException(400, "Content-Length 非法")
                    if length > limit:
                        raise HTTPException(413, "请求体过大")
                received = 0

                async def receive():
                    nonlocal received
                    message = await request.receive()
                    if message["type"] == "http.request":
                        received += len(message.get("body", b""))
                        if received > limit:
                            raise HTTPException(413, "请求体过大")
                    return message

                return await handle(Request(request.scope, receive))

            return bounded

    return BoundedBodyRoute


@asynccontextmanager
async def limited_form(request: Request, max_bytes: int):
    """计数进入解析器的流，并在正常退出/业务失败时关闭全部上传文件。"""
    declared = request.headers.get("content-length")
    if declared is not None:
        try:
            length = int(declared)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Content-Length 非法") from exc
        if length < 0:
            raise HTTPException(status_code=400, detail="Content-Length 非法")
        if length > max_bytes:
            raise HTTPException(status_code=413, detail="表单请求体过大")

    received = 0
    exceeded = False

    async def receive():
        nonlocal received, exceeded
        message = await request.receive()
        if message["type"] == "http.request":
            received += len(message.get("body", b""))
            if received > max_bytes:
                exceeded = True
                # 走解析器公开的失败路径，让它关闭已创建但未完成的文件。
                raise MultiPartException("表单请求体过大")
        return message

    bounded = Request(request.scope, receive)
    try:
        async with bounded.form() as form:
            yield form
    except (MultiPartException, StarletteHTTPException):
        if exceeded:
            raise HTTPException(status_code=413, detail="表单请求体过大") from None
        raise
