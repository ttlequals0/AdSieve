"""
Edge caching of the three public reads: hits, misses, key normalisation, errors left out, and
how long a write can stay invisible (one lifetime).
"""

from collections.abc import AsyncGenerator

import pytest_asyncio
from httpx import AsyncClient

from app.api.v1 import ad_scopes, shows, sync
from app.core.database import CountingDatabase, SqliteDatabase, get_db
from app.core.runtime import MemoryCache, runtime
from app.main import app
from tests.test_vote_route import publish
from tests.write_helpers import INSTANCE_C, IP_C


class Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest_asyncio.fixture
async def clock() -> AsyncGenerator[Clock]:
    ticking = Clock()
    previous = runtime.cache
    runtime.cache = MemoryCache(ticking)
    yield ticking
    runtime.cache = previous


@pytest_asyncio.fixture
async def counting(migrated_db: SqliteDatabase, migrated_client: AsyncClient) -> CountingDatabase:
    wrapped = CountingDatabase(migrated_db)

    async def override() -> CountingDatabase:
        return wrapped

    app.dependency_overrides[get_db] = override
    return wrapped


async def test_a_second_read_is_a_hit_and_the_key_ignores_unknown_parameters_and_headers(
    migrated_client: AsyncClient, counting: CountingDatabase, clock: Clock
) -> None:
    first = await migrated_client.get("/v1/changes", params={"since": 0, "limit": 100})
    assert counting.queries == 1
    spellings = [
        ("/v1/changes?limit=100&since=0&cachebust=1", {}),
        ("/v1/changes?since=0", {"X-Instance-ID": "1" * 64}),  # limit defaults to 100
        ("/v1/changes?since=0&limit=100&utm=2", {"Authorization": "Bearer x"}),
    ]
    for url, extra in spellings:
        again = await migrated_client.get(url, headers=extra)
        assert again.status_code == 200 and again.content == first.content
        assert again.headers["cache-control"] == first.headers["cache-control"]
    assert counting.queries == 1
    await migrated_client.get("/v1/changes", params={"since": 0, "limit": 50})
    assert counting.queries == 2  # a different real parameter is a different key


async def test_the_stale_cursor_answer_is_cached_and_other_errors_are_not(
    migrated_client: AsyncClient,
    migrated_db: SqliteDatabase,
    counting: CountingDatabase,
    clock: Clock,
) -> None:
    await migrated_db.execute("INSERT INTO sqlite_sequence (name, seq) VALUES ('changes', 3)")
    await migrated_db.execute("UPDATE settings SET value = '3' WHERE key = 'changes_floor'")
    for _ in range(3):
        assert (await migrated_client.get("/v1/changes", params={"since": 1})).status_code == 410
    assert counting.queries == 1
    for _ in range(3):
        assert (await migrated_client.get("/v1/changes", params={"since": -1})).status_code == 422
    assert counting.queries == 1 and (await runtime.cache.get("changes:-1:100")) is None


async def test_a_write_is_visible_within_one_lifetime_of_each_read(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase, clock: Clock
) -> None:
    prefix = "ab" * 2
    guid_hash = "abab" + "0" * 60
    await migrated_db.execute(
        "INSERT INTO shows (show_hash, first_seen) VALUES (?, 'x')", [guid_hash]
    )
    assert (await migrated_client.get(f"/v1/shows/{prefix}")).json()["shows"] == []
    before = (await migrated_client.get("/v1/ad-scopes")).json()["networks"]
    await migrated_db.execute(
        "INSERT INTO ad_scope_networks (id, name, position, added_in) VALUES ('new_net', 'N', 99, 1)"
    )
    await publish(migrated_client)
    assert (await migrated_client.get("/v1/ad-scopes")).json()["networks"] == before  # still cached
    clock.now += sync.DELTA_MAX_AGE_S
    assert (await migrated_client.get("/v1/ad-scopes")).json()["networks"] == before
    clock.now += max(shows.SHOWS_MAX_AGE_S, ad_scopes.AD_SCOPES_MAX_AGE_S)
    fresh = (await migrated_client.get("/v1/ad-scopes")).json()["networks"]
    assert "new_net" in {n["id"] for n in fresh} and fresh != before
    delta = await migrated_client.get("/v1/changes", params={"since": 0})
    assert len(delta.json()["changes"]) == 1


async def test_without_a_working_cache_every_read_goes_to_the_database(
    migrated_client: AsyncClient, counting: CountingDatabase
) -> None:
    for _ in range(3):
        await migrated_client.get("/v1/ad-scopes")
    assert counting.queries == 3
    assert INSTANCE_C and IP_C
