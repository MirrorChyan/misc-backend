import json
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from fastapi import APIRouter, FastAPI, Form, UploadFile
from starlette.formparsers import MultiPartParser

from src.upload_limit import ProjectImageUploadRoute


class UploadLimitTests(IsolatedAsyncioTestCase):
    def setUp(self):
        async def upload(file: UploadFile, filename: str = Form(...)):
            return {"filename": filename, "size": file.size}

        router = APIRouter(route_class=ProjectImageUploadRoute)
        router.post("/upload")(upload)
        self.app = FastAPI()
        self.app.include_router(router)

    async def post(self, receive, content_length=None):
        headers = [(b"content-type", b"multipart/form-data; boundary=test")]
        if content_length is not None:
            headers.append((b"content-length", str(content_length).encode()))
        scope = {
            "type": "http",
            "method": "POST",
            "path": "/upload",
            "headers": headers,
            "query_string": b"",
        }
        send = AsyncMock()
        await self.app(scope, receive, send)
        start, body = [call.args[0] for call in send.await_args_list]
        return start["status"], json.loads(body["body"])

    async def test_oversized_content_length_skips_body_and_parser(self):
        receive = AsyncMock(side_effect=AssertionError("unexpected body read"))
        with (
            patch("src.upload_limit.MAX_UPLOAD_BODY_BYTES", 8),
            patch.object(MultiPartParser, "parse") as parse,
        ):
            status, body = await self.post(receive, content_length=9)
        self.assertEqual((status, body["ec"]), (413, 413))
        receive.assert_not_awaited()
        parse.assert_not_awaited()

    async def test_stream_stops_at_limit_before_parsing(self):
        for length in (None, 4):
            with self.subTest(content_length=length):
                receive = AsyncMock(
                    side_effect=[
                        {"type": "http.request", "body": b"1234", "more_body": True},
                        {"type": "http.request", "body": b"56789", "more_body": True},
                    ]
                )
                with (
                    patch("src.upload_limit.MAX_UPLOAD_BODY_BYTES", 8),
                    patch.object(MultiPartParser, "parse") as parse,
                ):
                    status, body = await self.post(receive, content_length=length)
                self.assertEqual((status, body["ec"]), (413, 413))
                self.assertEqual(receive.await_count, 2)
                parse.assert_not_awaited()

    async def test_incomplete_stream_skips_parser(self):
        receive = AsyncMock(
            side_effect=[
                {"type": "http.request", "body": b"abc", "more_body": True},
                {"type": "http.disconnect"},
            ]
        )
        with patch.object(MultiPartParser, "parse") as parse:
            status, body = await self.post(receive)
        self.assertEqual((status, body["ec"]), (400, 400))
        parse.assert_not_awaited()

    async def test_body_at_limit_reaches_multipart_parser_intact(self):
        fields = b'--test\r\nContent-Disposition: form-data; name="filename"\r\n\r\nicon.png\r\n'
        file_part = (
            b'--test\r\nContent-Disposition: form-data; name="file"; filename="local.png"\r\n'
            b"\r\nabc\r\n--test--\r\n"
        )
        receive = AsyncMock(
            side_effect=[
                {"type": "http.request", "body": fields, "more_body": True},
                {"type": "http.request", "body": file_part, "more_body": False},
            ]
        )
        with patch("src.upload_limit.MAX_UPLOAD_BODY_BYTES", len(fields) + len(file_part)):
            status, body = await self.post(receive)
        self.assertEqual(status, 200)
        self.assertEqual(body, {"filename": "icon.png", "size": 3})
