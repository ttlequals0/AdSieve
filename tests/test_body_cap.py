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
    ("length", "encoding", "has_body", "status"),
    [
        ("16384", None, True, None),
        ("16385", None, True, 413),
        (None, "chunked", True, 411),
        ("16", "chunked", True, 411),
        ("abc", None, True, 411),
        ("-5", None, True, 411),
        ("+5", None, True, 411),
        (" 5", None, True, 411),
        ("5 ", None, True, 411),
        ("1e3", None, True, 411),
        ("", None, True, 411),
        ("9" * 5000, None, True, 413),  # no integer conversion of a huge number
        ("0" * 5000 + "5", None, True, None),
        ("\u0663", None, True, 411),  # a non-ASCII digit
        (None, None, False, None),  # no body: a bodiless admin POST or DELETE
        (None, None, True, 411),  # a body with no length
        (None, None, None, None),  # unknown: no header says there is a body
        ("99999", None, False, 413),  # over the cap, whatever the method or body flag
        ("0", None, False, None),
    ],
)
def test_length_refusal(
    length: str | None, encoding: str | None, has_body: bool | None, status: int | None
) -> None:
    refusal = length_refusal(length, encoding, has_body)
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


async def test_a_delete_with_a_chunked_or_oversize_body_is_refused(
    migrated_client: AsyncClient,
) -> None:
    async def chunks():  # type: ignore[no-untyped-def]
        yield b"x"

    path = "/admin/patterns/0b6e5c1a-7d34-4f1e-9a52-3c8d1e6f7a40/lock"
    chunked = await migrated_client.request("DELETE", path, content=chunks())
    assert chunked.status_code == 411
    big = await migrated_client.request("DELETE", path, content=b"x" * 16385)
    assert big.status_code == 413


async def test_a_huge_content_length_is_a_413_not_a_500(migrated_client: AsyncClient) -> None:
    path = "/v1/patterns/0b6e5c1a-7d34-4f1e-9a52-3c8d1e6f7a40/vote"
    response = await migrated_client.post(
        path, content=b"{}", headers={**headers(), "content-length": "9" * 5000}
    )
    assert response.status_code == 413


async def test_a_cursor_past_the_integer_range_is_a_422(migrated_client: AsyncClient) -> None:
    response = await migrated_client.get("/v1/changes", params={"since": 2**63})
    assert response.status_code == 422
    assert (
        await migrated_client.get("/v1/changes", params={"since": 2**63 - 1})
    ).status_code == 410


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


async def test_the_cap_counts_utf8_bytes_not_characters(migrated_client: AsyncClient) -> None:
    def body(chars: int) -> bytes:
        return json.dumps({"text": "\u5e7f" * chars}, ensure_ascii=False).encode("utf-8")

    # 3,500 CJK characters are 10.5 KB as UTF-8 and 21 KB as \uXXXX escapes
    inside = body(3500)
    assert 3 * 3500 < len(inside) < 16384 < len(json.dumps({"text": "\u5e7f" * 3500}))
    sent = {**headers(), "content-type": "application/json"}
    passed = await migrated_client.post("/v1/patterns", content=inside, headers=sent)
    assert passed.status_code not in (411, 413)
    # 5,500 characters are under 16,384 as characters but over it as bytes
    over = body(5500)
    assert 5500 < 16384 < len(over)
    refused = await migrated_client.post("/v1/patterns", content=over, headers=sent)
    assert refused.status_code == 413
