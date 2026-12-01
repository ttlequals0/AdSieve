"""
Refuse a request body that is over the cap or of unknown length before anything reads it.

The Worker entry point calls `length_refusal` on the incoming request before the ASGI adapter
buffers a byte; `BodyLimitMiddleware` repeats the check and counts streamed bytes as a second line.
"""

import json
from collections.abc import Awaitable, Callable, Mapping, MutableMapping
from typing import Any

from app.models.common import BODY_MAX_BYTES, ErrorCode, ErrorResponse

Scope = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[MutableMapping[str, Any]]]
Send = Callable[[MutableMapping[str, Any]], Awaitable[None]]
BODY_METHODS = ("POST", "PUT", "PATCH")
Refusal = tuple[int, bytes, dict[str, str]]


def _refusal(status: int, code: ErrorCode, message: str) -> Refusal:
    body = ErrorResponse(code=code, message=message)
    raw = json.dumps(body.model_dump(mode="json", exclude_none=True)).encode()
    headers = {
        "content-type": "application/json",
        "content-length": str(len(raw)),
        "cache-control": "no-store",
        "x-content-type-options": "nosniff",
    }
    return status, raw, headers


def length_refusal(
    method: str,
    content_length: str | None,
    transfer_encoding: str | None,
    max_bytes: int = BODY_MAX_BYTES,
) -> Refusal | None:
    """413 over the cap, 411 for a body of unknown or invalid length, else None.

    A request with neither Content-Length nor Transfer-Encoding has no body, so a bodiless
    admin POST passes.
    """
    if method.upper() not in BODY_METHODS:
        return None
    if content_length is None and not transfer_encoding:
        return None
    if (
        content_length is None
        or not content_length.strip().isascii()
        or not content_length.strip().isdigit()
    ):
        return _refusal(
            411, ErrorCode.length_required, "A request body needs a valid Content-Length."
        )
    if int(content_length) > max_bytes:
        return _refusal(
            413, ErrorCode.payload_too_large, f"Request body is over {max_bytes // 1024} KB."
        )
    return None


class _TooLarge(BaseException):
    """A BaseException so FastAPI's body parsing does not turn it into a 400."""


class BodyLimitMiddleware:
    """Checks the declared length up front and counts streamed bytes as a second line."""

    def __init__(
        self, app: Callable[..., Awaitable[None]], max_bytes: int = BODY_MAX_BYTES
    ) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in BODY_METHODS:
            await self.app(scope, receive, send)
            return
        headers: Mapping[bytes, bytes] = dict(scope["headers"])
        declared = headers.get(b"content-length")
        refusal = length_refusal(
            scope["method"],
            declared.decode("latin-1") if declared is not None else None,
            headers.get(b"transfer-encoding", b"").decode("latin-1"),
            self.max_bytes,
        )
        if refusal:
            await self._send(send, refusal)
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
                too_large = length_refusal("POST", str(self.max_bytes + 1), None, self.max_bytes)
                assert too_large
                await self._send(send, too_large)

    @staticmethod
    async def _send(send: Send, refusal: Refusal) -> None:
        status, raw, headers = refusal
        await send(
            {
                "type": "http.response.start",
                "status": status,
                "headers": [(k.encode(), v.encode()) for k, v in headers.items()],
            }
        )
        await send({"type": "http.response.body", "body": raw})
