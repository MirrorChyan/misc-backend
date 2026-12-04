from fastapi import Request
from fastapi.responses import JSONResponse, Response
from fastapi.routing import APIRoute
from starlette.requests import ClientDisconnect
from starlette.types import Message

MAX_IMAGE_BYTES = 2 * 1024 * 1024
# 表单字段、分隔符和 multipart 头也计入请求体大小。
MAX_UPLOAD_BODY_BYTES = MAX_IMAGE_BYTES + 64 * 1024


def _body_too_large() -> JSONResponse:
    return JSONResponse(
        {"ec": 413, "msg": "upload request body too large"}, status_code=413
    )


class ProjectImageUploadRoute(APIRoute):
    def get_route_handler(self):
        handle_upload = super().get_route_handler()

        async def check_body(request: Request) -> Response:
            try:
                declared_size = int(request.headers.get("content-length", "0"))
            except ValueError:
                return JSONResponse(
                    {"ec": 400, "msg": "invalid Content-Length"}, status_code=400
                )
            if declared_size > MAX_UPLOAD_BODY_BYTES:
                return _body_too_large()

            body: bytearray | None = bytearray()
            try:
                async for chunk in request.stream():
                    if len(body) + len(chunk) > MAX_UPLOAD_BODY_BYTES:
                        return _body_too_large()
                    body.extend(chunk)
            except ClientDisconnect:
                return JSONResponse({"ec": 400, "msg": "incomplete upload"}, status_code=400)

            # 只将已校验的请求体交给 FastAPI 的 multipart 解析器。
            async def receive() -> Message:
                nonlocal body
                if body is None:
                    return await request.receive()
                message = {"type": "http.request", "body": bytes(body), "more_body": False}
                body = None
                return message

            return await handle_upload(Request(request.scope, receive))

        return check_body
