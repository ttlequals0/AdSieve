"""
The 16 KB body cap holds before anything buffers the body: the pure check the Worker entry point
runs, and the in-app middleware behind it.
"""

import json

import pytest
from httpx import AsyncClient

from app.api.body_limit import length_refusal
from tests.write_helpers import headers


@pytest.mark.parametrize(
    ("method", "length", "encoding", "status"),
    [
        ("POST", "16384", None, None),
        ("POST", "16385", None, 413),
        ("POST", None, "chunked", 411),
        ("POST", "abc", None, 411),
        ("POST", "-5", None, 411),
        ("POST", "1e3", None, 411),
        ("POST", "", None, 411),
        ("POST", None, None, None),  # no body: a bodiless admin POST
        ("GET", "99999", None, None),
        ("PUT", "99999", None, 413),
    ],
)
def test_length_refusal(
    method: str, length: str | None, encoding: str | None, status: int | None
) -> None:
    refusal = length_refusal(method, length, encoding)
    assert (refusal[0] if refusal else None) == status
    if refusal:
        body = json.loads(refusal[1])
        assert body["code"] in ("payload_too_large", "length_required")
        assert (
            refusal[2]["cache-control"] == "no-store"
            and refusal[2]["x-content-type-options"] == "nosniff"
        )


async def test_the_app_refuses_a_chunked_body_and_a_bad_length(
    migrated_client: AsyncClient,
) -> None:
    async def chunks():  # type: ignore[no-untyped-def]
        yield b'{"vote": "up"}'

    path = "/v1/patterns/0b6e5c1a-7d34-4f1e-9a52-3c8d1e6f7a40/vote"
    chunked = await migrated_client.post(path, content=chunks(), headers=headers())
    assert chunked.status_code == 411 and chunked.json()["code"] == "length_required"
    big = await migrated_client.post(path, content=b"x" * 16385, headers=headers())
    assert big.status_code == 413 and big.json()["code"] == "payload_too_large"


async def test_the_streamed_count_is_a_second_line_when_the_declared_length_lies() -> None:
    from app.api.body_limit import BodyLimitMiddleware

    sent: list[dict[str, object]] = []
    chunks = [{"type": "http.request", "body": b"x" * 9000, "more_body": True}] * 2

    async def receive() -> dict[str, object]:
        return chunks.pop(0) if chunks else {"type": "http.disconnect"}

    async def send(message: dict[str, object]) -> None:
        sent.append(message)

    async def app(scope: object, receive: object, send: object) -> None:
        while True:
            await receive()  # type: ignore[operator]

    scope = {"type": "http", "method": "POST", "headers": [(b"content-length", b"10")]}
    await BodyLimitMiddleware(app)(scope, receive, send)
    assert sent[0]["status"] == 413
