"""
Pytest configuration and fixtures.
"""

from collections.abc import AsyncGenerator
from typing import Any

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.api.deps import get_id_factory, get_notifier, get_now, get_settings
from app.core.database import Database, SqliteDatabase, get_db
from app.core.migrations import apply_migrations
from app.main import app
from tests.write_helpers import IP_A, NOW, SETTINGS, IdSource, RecordingNotifier


@pytest_asyncio.fixture
async def db() -> AsyncGenerator[SqliteDatabase]:
    """An empty in-memory SQLite database standing in for D1."""
    database = SqliteDatabase()
    yield database
    database.close()


@pytest_asyncio.fixture
async def client(db: SqliteDatabase) -> AsyncGenerator[AsyncClient]:
    """An HTTP client bound to the app, with the database dependency overridden."""

    async def override_get_db() -> Database:
        return db

    app.dependency_overrides[get_db] = override_get_db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def migrated_db(db: SqliteDatabase) -> SqliteDatabase:
    """The in-memory database with every migration applied."""
    await apply_migrations(db)
    return db


@pytest.fixture
def notifier() -> RecordingNotifier:
    return RecordingNotifier()


@pytest.fixture
def ids() -> IdSource:
    return IdSource()


@pytest_asyncio.fixture
async def migrated_client(
    migrated_db: SqliteDatabase, notifier: RecordingNotifier, ids: IdSource
) -> AsyncGenerator[AsyncClient]:
    """A client over the migrated database with a fixed clock, ID source, secrets and notifier."""

    async def override_get_db() -> Database:
        return migrated_db

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: SETTINGS
    app.dependency_overrides[get_now] = lambda: NOW
    app.dependency_overrides[get_id_factory] = lambda: ids
    app.dependency_overrides[get_notifier] = lambda: notifier
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test", headers={"CF-Connecting-IP": IP_A}
    ) as c:
        yield c
    app.dependency_overrides.clear()


def pytest_terminal_summary(terminalreporter: Any) -> None:
    """Name every skipped check, so a check that did not run is never silent."""
    skipped = terminalreporter.stats.get("skipped", [])
    if skipped:
        terminalreporter.section("checks that did NOT run")
        for report in skipped:
            reason = report.longrepr[2] if isinstance(report.longrepr, tuple) else report.longrepr
            terminalreporter.write_line(f"{report.nodeid}: {reason}")
