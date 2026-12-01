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


async def test_a_cursor_ahead_of_the_log_plants_nothing_and_becomes_valid_when_the_log_grows(
    migrated_client: AsyncClient, counting: CountingDatabase, clock: Clock
) -> None:
    head = 0
    ahead = await migrated_client.get("/v1/changes", params={"since": head + 1})
    assert ahead.status_code == 410 and ahead.headers["cache-control"] == "no-store"
    assert await runtime.cache.get(f"changes:{head + 1}:100") is None
    await publish(migrated_client)  # the log grows: cursor 1 is now the head
    now_valid = await migrated_client.get("/v1/changes", params={"since": head + 1})
    assert now_valid.status_code == 200 and now_valid.json()["changes"] == []


async def test_an_empty_delta_page_is_stale_for_one_lifetime_at_most(
    migrated_client: AsyncClient, clock: Clock
) -> None:
    await publish(migrated_client)
    empty = await migrated_client.get("/v1/changes", params={"since": 1})
    assert empty.json()["changes"] == []
    from tests.test_admin_routes import publish as publish_n

    await publish_n(migrated_client, 5)
    assert (await migrated_client.get("/v1/changes", params={"since": 1})).json()["changes"] == []
    clock.now += sync.DELTA_MAX_AGE_S
    assert (
        len((await migrated_client.get("/v1/changes", params={"since": 1})).json()["changes"]) >= 1
    )


async def test_out_of_range_cursors_and_limits_create_no_entries(
    migrated_client: AsyncClient, clock: Clock
) -> None:
    await publish(migrated_client)
    for params in (
        {"since": 500},
        {"since": 1, "limit": 0},
        {"since": 1, "limit": 101},
        {"since": -3},
    ):
        await migrated_client.get("/v1/changes", params=params)
    cache = runtime.cache
    assert isinstance(cache, MemoryCache)
    assert list(cache._items) == []  # noqa: SLF001


async def test_the_below_floor_410_is_cached_with_the_short_lifetime(
    migrated_client: AsyncClient,
    migrated_db: SqliteDatabase,
    counting: CountingDatabase,
    clock: Clock,
) -> None:
    await migrated_db.execute("INSERT INTO sqlite_sequence (name, seq) VALUES ('changes', 9)")
    await migrated_db.execute("UPDATE settings SET value = '5' WHERE key = 'changes_floor'")
    first = await migrated_client.get("/v1/changes", params={"since": 2})
    assert first.status_code == 410 and first.headers["cache-control"] == "public, max-age=60"
    await migrated_client.get("/v1/changes", params={"since": 2})
    assert counting.queries == 1


async def test_a_failing_cache_is_a_miss_not_a_failed_request(migrated_client: AsyncClient) -> None:
    class Broken:
        async def get(self, key: str) -> str | None:
            raise RuntimeError("cache down")

        async def put(self, key: str, body: str, ttl: int) -> None:
            raise RuntimeError("cache down")

    previous = runtime.cache
    runtime.cache = Broken()
    try:
        assert (await migrated_client.get("/v1/ad-scopes")).status_code == 200
        assert (await migrated_client.get("/v1/changes", params={"since": 0})).status_code == 200
    finally:
        runtime.cache = previous


async def test_the_cache_can_be_switched_off_for_replay_runs(
    migrated_client: AsyncClient, counting: CountingDatabase, clock: Clock
) -> None:
    from app.api.deps import get_settings
    from app.config import Settings
    from tests.write_helpers import SETTINGS

    app.dependency_overrides[get_settings] = lambda: Settings(
        IP_HASH_SECRET=SETTINGS.IP_HASH_SECRET, EDGE_CACHE="off"
    )
    for _ in range(3):
        await migrated_client.get("/v1/ad-scopes")
    assert counting.queries == 3
