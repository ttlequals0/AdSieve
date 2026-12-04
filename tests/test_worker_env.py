"""
Settings reach the app through the Worker env in the ASGI scope, and production hides the docs.
"""

from collections.abc import AsyncGenerator, Callable
from typing import Any

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.config import Settings
from app.core.database import Database, SqliteDatabase, get_db
from app.core.migrations import apply_migrations
from app.main import app
from app.models.common import ADMIN_CONTRACT_VERSION, CONTRACT_VERSION
from app.services.notifications import WebhookNotifier
from tests.test_submit_route import body, post
from tests.write_helpers import ADMIN_TOKEN, INSTANCE_A, IP_A

SECRET = "s" * 40


class WorkerEnv:
    """Attribute access only, like the env object the Workers SDK hands the app."""

    def __init__(self, **values: str) -> None:
        for name, value in values.items():
            setattr(self, name, value)


def with_env(inner: Any, env: WorkerEnv) -> Callable[..., Any]:
    async def asgi(scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] == "http":
            scope = {**scope, "env": env}
        await inner(scope, receive, send)

    return asgi


@pytest_asyncio.fixture
async def worker_db() -> AsyncGenerator[SqliteDatabase]:
    database = SqliteDatabase()
    await apply_migrations(database)
    yield database
    database.close()


def worker_client(env: WorkerEnv, database: SqliteDatabase) -> AsyncClient:
    async def override_get_db() -> Database:
        return database

    app.dependency_overrides[get_db] = override_get_db
    return AsyncClient(
        transport=ASGITransport(app=with_env(app, env), raise_app_exceptions=False),
        base_url="http://test",
    )


@pytest.fixture(autouse=True)
def _clean_overrides() -> Any:
    yield
    app.dependency_overrides.clear()


async def test_health_reports_the_worker_environment(worker_db: SqliteDatabase) -> None:
    async with worker_client(WorkerEnv(ENVIRONMENT="production"), worker_db) as client:
        assert (await client.get("/health")).json()["environment"] == "production"
        assert (await client.get("/health/ready")).json()["environment"] == "production"


async def test_a_worker_env_without_environment_counts_as_production(
    worker_db: SqliteDatabase,
) -> None:
    async with worker_client(WorkerEnv(), worker_db) as client:
        assert (await client.get("/health")).json()["environment"] == "production"
        assert (await client.get("/docs")).status_code == 404


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
async def test_production_does_not_serve_docs_or_schema(
    worker_db: SqliteDatabase, path: str
) -> None:
    async with worker_client(WorkerEnv(ENVIRONMENT="production"), worker_db) as client:
        assert (await client.get(path)).status_code == 404


async def test_development_serves_docs_and_schema(worker_db: SqliteDatabase) -> None:
    async with worker_client(WorkerEnv(ENVIRONMENT="development"), worker_db) as client:
        schema = await client.get("/openapi.json")
        assert schema.status_code == 200 and "/v1/changes" in schema.json()["paths"]
        assert (
            schema.json()["info"]["version"]
            == f"{CONTRACT_VERSION} client, {ADMIN_CONTRACT_VERSION} admin"
        )
        docs = await client.get("/docs")
        assert docs.status_code == 200 and "swagger" in docs.text.lower()


async def test_plain_python_still_serves_docs(client: AsyncClient) -> None:
    assert (await client.get("/openapi.json")).status_code == 200


async def test_secrets_from_the_worker_env_drive_admin_and_hashing(
    worker_db: SqliteDatabase,
) -> None:
    env = WorkerEnv(ENVIRONMENT="production", ADMIN_TOKEN=ADMIN_TOKEN, IP_HASH_SECRET=SECRET)
    async with worker_client(env, worker_db) as client:
        good = {"Authorization": f"Bearer {ADMIN_TOKEN}"}
        assert (await client.get("/admin/patterns", headers=good)).status_code == 200
        assert (await client.get("/admin/patterns")).status_code == 401
        assert (await post(client, body(), INSTANCE_A, IP_A)).status_code == 201


async def test_missing_or_short_secrets_fail_closed(worker_db: SqliteDatabase) -> None:
    for env in (
        WorkerEnv(ENVIRONMENT="production"),
        WorkerEnv(ENVIRONMENT="production", ADMIN_TOKEN="short", IP_HASH_SECRET="short"),
    ):
        async with worker_client(env, worker_db) as client:
            auth = {"Authorization": "Bearer short"}
            assert (await client.get("/admin/patterns", headers=auth)).status_code == 401
            assert (await post(client, body(), INSTANCE_A, IP_A)).status_code >= 400
        app.dependency_overrides.clear()
    count = await worker_db.fetch_one("SELECT COUNT(*) AS n FROM patterns WHERE status = 'active'")
    assert count is not None and count["n"] == 0


def test_every_setting_is_readable_from_a_worker_env() -> None:
    env = WorkerEnv(
        ENVIRONMENT="production",
        ADMIN_TOKEN=ADMIN_TOKEN,
        IP_HASH_SECRET=SECRET,
        WEBHOOK_URL="https://hooks.example.com/x",
        WEBHOOK_SECRET="w" * 32,
    )
    loaded = Settings.from_env(env)
    assert loaded.production
    assert loaded.WEBHOOK_URL == "https://hooks.example.com/x"
    for secret in (loaded.ADMIN_TOKEN, loaded.IP_HASH_SECRET, loaded.WEBHOOK_SECRET):
        assert secret is not None and secret.get_secret_value()
    assert "production" not in repr(loaded.ADMIN_TOKEN)


async def test_webhook_settings_from_the_worker_env_build_a_notifier() -> None:
    from app.api.deps import get_notifier

    loaded = Settings.from_env(
        WorkerEnv(WEBHOOK_URL="https://hooks.example.com/x", WEBHOOK_SECRET="w" * 32)
    )
    assert isinstance(get_notifier(loaded), WebhookNotifier)
