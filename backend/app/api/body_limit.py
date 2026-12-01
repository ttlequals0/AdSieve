"""
Refuse a body that is oversize or of unknown length. The Worker entry point calls
`length_refusal` before the adapter buffers a byte; the middleware repeats it and counts streamed bytes.
"""

import json
import re
from collections.abc import Awaitable, Callable, Mapping, MutableMapping
from typing import Any

from app.models.common import BODY_MAX_BYTES, ErrorCode, ErrorResponse

Scope = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[MutableMapping[str, Any]]]
Send = Callable[[MutableMapping[str, Any]], Awaitable[None]]
_DECIMAL = re.compile("[0-9]+", re.ASCII)
MAX_DIGITS = 12  # more digits than any cap: refused without converting the number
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
    content_length: str | None,
    transfer_encoding: str | None,
    has_body: bool | None = None,
    max_bytes: int = BODY_MAX_BYTES,
) -> Refusal | None:
    """413 over the cap, 411 for a body of unknown or invalid length, else None, for any method.

    `has_body` is whether the request carries a body; None means only the headers say so.
    """
    if content_length is not None:
        if not _DECIMAL.fullmatch(content_length):
            return _refusal(
                411, ErrorCode.length_required, "A request body needs a valid Content-Length."
            )
        digits = content_length.lstrip("0")
        if len(digits) > MAX_DIGITS or int(digits or "0") > max_bytes:
            return _refusal(
                413, ErrorCode.payload_too_large, f"Request body is over {max_bytes // 1024} KB."
            )
    if transfer_encoding or (content_length is None and has_body):
        return _refusal(
            411, ErrorCode.length_required, "A request body needs a valid Content-Length."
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
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers: Mapping[bytes, bytes] = dict(scope["headers"])
        declared = headers.get(b"content-length")
        refusal = length_refusal(
            declared.decode("latin-1") if declared is not None else None,
            headers.get(b"transfer-encoding", b"").decode("latin-1"),
            None,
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
                too_large = length_refusal(str(self.max_bytes + 1), None, True, self.max_bytes)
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
