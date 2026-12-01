"""
Refuse a request body over the cap before anything parses it.
"""

import json
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

from app.models.common import BODY_MAX_BYTES, ErrorCode, ErrorResponse

Scope = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[MutableMapping[str, Any]]]
Send = Callable[[MutableMapping[str, Any]], Awaitable[None]]


class _TooLarge(BaseException):
    """A BaseException so FastAPI's body parsing does not turn it into a 400."""


class BodyLimitMiddleware:
    """Checks Content-Length up front and counts streamed bytes when there is none."""

    def __init__(
        self, app: Callable[..., Awaitable[None]], max_bytes: int = BODY_MAX_BYTES
    ) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in ("POST", "PUT", "PATCH"):
            await self.app(scope, receive, send)
            return
        declared = dict(scope["headers"]).get(b"content-length", b"")
        if declared.isdigit() and int(declared) > self.max_bytes:
            await self._refuse(send)
            return
        seen = 0
        started = False

        async def counted_receive() -> MutableMapping[str, Any]:
            nonlocal seen
            message = await receive()
            if message["type"] == "http.request":
                seen += len(message.get("body", b""))
                if seen > self.max_bytes:
                    raise _TooLarge
            return message

        async def tracked_send(message: MutableMapping[str, Any]) -> None:
            nonlocal started
            started = started or message["type"] == "http.response.start"
            await send(message)

        try:
            await self.app(scope, counted_receive, tracked_send)
        except _TooLarge:
            if not started:
                await self._refuse(send)

    async def _refuse(self, send: Send) -> None:
        body = ErrorResponse(
            code=ErrorCode.payload_too_large,
            message=f"Request body is over {self.max_bytes // 1024} KB.",
        )
        raw = json.dumps(body.model_dump(mode="json", exclude_none=True)).encode()
        headers = [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(raw)).encode()),
            (b"cache-control", b"no-store"),
            (b"x-content-type-options", b"nosniff"),
        ]
        await send({"type": "http.response.start", "status": 413, "headers": headers})
        await send({"type": "http.response.body", "body": raw})
