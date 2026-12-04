"""
Tests for health check endpoints.
"""

import pytest
from httpx import AsyncClient, Response

from app.models.common import CONTRACT_VERSION


async def test_health_check(client: AsyncClient) -> None:
    response = await client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert "environment" in data
    assert "version" in data


async def test_health_reports_the_contract_version(client: AsyncClient) -> None:
    assert (await client.get("/health")).json()["contract_version"] == CONTRACT_VERSION


async def test_readiness_check(client: AsyncClient) -> None:
    response = await client.get("/health/ready")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ready"
    assert data["database"] == "connected"


def assert_uncached(response: Response) -> None:
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"


async def test_health_is_not_cacheable(client: AsyncClient) -> None:
    assert_uncached(await client.get("/health"))


async def test_readiness_is_not_cacheable_when_ready(client: AsyncClient) -> None:
    assert_uncached(await client.get("/health/ready"))


async def test_unknown_route_is_404(client: AsyncClient) -> None:
    response = await client.get("/nope")
    assert response.status_code == 404
    assert response.json() == {"code": "not_found", "message": "Not found."}
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "no-store"


async def test_readiness_failure_does_not_leak_the_error_text(
    client: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    # No migrations: the query on a missing table fails inside the database.
    from app.core.database import Database, get_db
    from app.main import app

    class Broken:
        async def fetch_one(self, sql: str, params: object = ()) -> None:
            raise RuntimeError("secret-table-name is missing at /srv/db")

    async def override() -> Database:
        return Broken()  # type: ignore[return-value]

    app.dependency_overrides[get_db] = override
    response = await client.get("/health/ready")
    assert response.status_code == 503
    assert_uncached(response)
    data = response.json()
    assert data == {
        "status": "not_ready",
        "database": "disconnected",
        "environment": data["environment"],
        "version": data["version"],
        "contract_version": CONTRACT_VERSION,
    }
    assert "RuntimeError" in caplog.text and "secret" not in caplog.text


async def test_a_server_error_answers_with_the_contract_body(client: AsyncClient) -> None:
    from httpx import ASGITransport

    from app.core.database import Database, get_db
    from app.main import app

    async def boom() -> Database:
        raise RuntimeError("secret detail")

    app.dependency_overrides[get_db] = boom
    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test"
    ) as quiet:
        response = await quiet.get("/v1/ad-scopes")
    assert response.status_code == 500
    assert response.json() == {"code": "internal_error", "message": "Internal server error."}
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "no-store"
