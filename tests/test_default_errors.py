"""Starlette's own HTTPException answers (405 and the like) use the contract error body."""

import json

import pytest
from httpx import AsyncClient
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import Request

from app.api.errors import http_error_handler


async def test_a_wrong_method_answers_json_with_nosniff(migrated_client: AsyncClient) -> None:
    response = await migrated_client.delete("/v1/patterns")
    assert response.status_code == 405
    assert response.headers["content-type"].startswith("application/json")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["code"] == "invalid_request"
    assert response.json()["message"] == "Method Not Allowed."
    assert response.headers["allow"] == "POST"


@pytest.mark.parametrize(
    ("status", "code", "message"),
    [
        (403, "unauthorized", "Forbidden."),
        (409, "invalid_state", "Conflict."),
        (418, "invalid_request", "I'm a Teapot."),
    ],
)
async def test_the_handler_maps_the_status_to_a_code(status: int, code: str, message: str) -> None:
    request = Request({"type": "http", "method": "GET", "path": "/", "headers": []})
    response = await http_error_handler(request, StarletteHTTPException(status, detail="raw"))
    assert response.status_code == status
    assert json.loads(bytes(response.body)) == {"code": code, "message": message}
