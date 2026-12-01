"""
Pytest configuration and fixtures.
"""

from collections.abc import AsyncGenerator

import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.core.database import Database, SqliteDatabase, get_db
from app.core.migrations import apply_migrations
from app.main import app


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


@pytest_asyncio.fixture
async def migrated_client(migrated_db: SqliteDatabase) -> AsyncGenerator[AsyncClient]:
    """An HTTP client bound to the app over the migrated database."""

    async def override_get_db() -> Database:
        return migrated_db

    app.dependency_overrides[get_db] = override_get_db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()
