"""
Scheduled cleanup: hidden rows past retention and rate counters from past days.
"""

import json
import tomllib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from app.core.database import CountingDatabase, SqliteDatabase
from app.services import maintenance
from tests import seed_helpers as seed
from tests.write_helpers import INSTANCE_A, NOW, WINDOW, pub

ROOT = Path(__file__).resolve().parent.parent
BASE: dict[str, Any] = json.loads(
    (ROOT / "contract/fixtures/get_changes/200_full_page.response.json").read_text()
)["body"]["changes"][0]["pattern"]
DAY = timedelta(days=1)


def stamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def cid(n: int) -> str:
    return f"00000000-0000-4000-8000-{n:012d}"


async def hidden_pattern(
    db: SqliteDatabase, n: int, age_days: float, *, status: str = "hidden", change: bool = False
) -> str:
    pattern = {
        **BASE,
        "community_id": cid(n),
        "text_template": f"hidden text {n}",
        "tier": "all",
        "network_id": None,
        "ad_platform_id": None,
    }
    await seed.put_pattern(
        db, pattern, status=status, removal_reason="strikes" if status == "removed" else None
    )
    await db.execute(
        "UPDATE patterns SET canonical_hash = ?, hidden_at = ? WHERE community_id = ?",
        [f"{n:064x}", stamp(NOW - timedelta(days=age_days)), cid(n)],
    )
    if change:
        await seed.put_change(db, n, "remove", cid(n))
    return cid(n)


async def put_vote(db: SqliteDatabase, community_id: str, who: str, age_days: float | None) -> None:
    await db.execute(
        "INSERT OR IGNORE INTO submitters (public_id, first_seen) VALUES (?, ?)", [who, seed.NOW]
    )
    await db.execute(
        "INSERT INTO votes (community_id, submitter_id, ip_hash, value, counted, hidden, created_at, "
        "hidden_at) VALUES (?, ?, ?, 'up', 0, ?, ?, ?)",
        [
            community_id,
            who,
            "f" * 64,
            int(age_days is not None),
            seed.NOW,
            None if age_days is None else stamp(NOW - timedelta(days=age_days)),
        ],
    )


async def ids(db: SqliteDatabase, table: str) -> set[str]:
    return {
        r["community_id"]
        for r in await db.fetch_all(
            f"SELECT community_id FROM {table}"  # noqa: S608 - interpolates fixed constants only, never input
        )
    }


async def test_hidden_patterns_past_retention_go_with_their_votes_and_change_rows(
    migrated_db: SqliteDatabase,
) -> None:
    old = await hidden_pattern(migrated_db, 1, 91, change=True)
    fresh = await hidden_pattern(migrated_db, 2, 89)
    removed = await hidden_pattern(migrated_db, 3, 200, status="removed")
    await migrated_db.execute(
        "UPDATE patterns SET hidden_at = NULL WHERE community_id = ?", [removed]
    )
    await put_vote(migrated_db, old, pub(INSTANCE_A), None)
    await put_vote(migrated_db, fresh, pub(INSTANCE_A), None)
    result = await maintenance.purge_hidden(migrated_db, NOW)
    assert (result.patterns, result.votes) == (1, 1)
    assert await ids(migrated_db, "patterns") == {fresh, removed}
    assert await ids(migrated_db, "votes") == {fresh}
    assert await ids(migrated_db, "changes") == set()


async def test_deleting_a_logged_tombstone_raises_the_compaction_floor(
    migrated_db: SqliteDatabase,
) -> None:
    await hidden_pattern(migrated_db, 7, 120, change=True)
    await hidden_pattern(migrated_db, 9, 95, change=True)
    await maintenance.purge_hidden(migrated_db, NOW)
    floor = await migrated_db.fetch_one("SELECT value FROM settings WHERE key = 'changes_floor'")
    assert floor == {"value": "9"}


async def test_the_floor_is_left_alone_without_a_logged_change(
    migrated_db: SqliteDatabase,
) -> None:
    await seed.set_setting(migrated_db, "changes_floor", "4")
    await hidden_pattern(migrated_db, 1, 120)
    await maintenance.purge_hidden(migrated_db, NOW)
    floor = await migrated_db.fetch_one(
        "SELECT value, updated_at FROM settings WHERE key = 'changes_floor'"
    )
    assert floor and floor["value"] == "4" and floor["updated_at"].startswith("1970")


async def test_the_floor_never_goes_down(migrated_db: SqliteDatabase) -> None:
    await seed.set_setting(migrated_db, "changes_floor", "50")
    await hidden_pattern(migrated_db, 3, 120, change=True)
    await maintenance.purge_hidden(migrated_db, NOW)
    assert await migrated_db.fetch_one(
        "SELECT value FROM settings WHERE key = 'changes_floor'"
    ) == {"value": "50"}


async def test_links_to_a_deleted_pattern_are_cleared(migrated_db: SqliteDatabase) -> None:
    gone = await hidden_pattern(migrated_db, 1, 100)
    kept = await hidden_pattern(migrated_db, 2, 1, status="active")
    await migrated_db.execute(
        "UPDATE patterns SET variant_of = ?, duplicate_of = ? WHERE community_id = ?",
        [gone, gone, kept],
    )
    await maintenance.purge_hidden(migrated_db, NOW)
    row = await migrated_db.fetch_one(
        "SELECT variant_of, duplicate_of FROM patterns WHERE community_id = ?", [kept]
    )
    assert row == {"variant_of": None, "duplicate_of": None}


async def test_hidden_votes_on_visible_patterns_expire_too(migrated_db: SqliteDatabase) -> None:
    live = await hidden_pattern(migrated_db, 1, 1, status="active")
    await put_vote(migrated_db, live, "1" * 64, 120)
    await put_vote(migrated_db, live, "2" * 64, 10)
    await put_vote(migrated_db, live, "3" * 64, None)
    result = await maintenance.purge_hidden(migrated_db, NOW)
    assert (result.patterns, result.votes) == (0, 1)
    left = await migrated_db.fetch_all("SELECT submitter_id FROM votes ORDER BY submitter_id")
    assert [r["submitter_id"] for r in left] == ["2" * 64, "3" * 64]


async def test_retention_days_come_from_settings(migrated_db: SqliteDatabase) -> None:
    await hidden_pattern(migrated_db, 1, 20)
    await maintenance.purge_hidden(migrated_db, NOW)
    assert await ids(migrated_db, "patterns") == {cid(1)}
    await seed.set_setting(migrated_db, "hidden_retention_days", "14")
    await maintenance.purge_hidden(migrated_db, NOW)
    assert await ids(migrated_db, "patterns") == set()


async def test_one_run_deletes_a_bounded_batch_oldest_first(migrated_db: SqliteDatabase) -> None:
    for n in range(1, 6):
        await hidden_pattern(migrated_db, n, 100 + n)  # 5 is the oldest
    first = await maintenance.purge_hidden(migrated_db, NOW, pattern_limit=2)
    assert first.patterns == 2 and await ids(migrated_db, "patterns") == {cid(1), cid(2), cid(3)}
    await maintenance.purge_hidden(migrated_db, NOW, pattern_limit=2)
    await maintenance.purge_hidden(migrated_db, NOW, pattern_limit=2)
    assert await ids(migrated_db, "patterns") == set()
    again = await maintenance.purge_hidden(migrated_db, NOW, pattern_limit=2)
    assert (again.patterns, again.votes) == (0, 0)


async def test_hidden_votes_are_bounded_per_run(migrated_db: SqliteDatabase) -> None:
    live = await hidden_pattern(migrated_db, 1, 1, status="active")
    for n in range(5):
        await put_vote(migrated_db, live, f"{n}" * 64, 100 + n)
    result = await maintenance.purge_hidden(migrated_db, NOW, vote_limit=3)
    assert result.votes == 3
    assert (await migrated_db.fetch_one("SELECT COUNT(*) AS n FROM votes")) == {"n": 2}


async def test_purge_hidden_is_one_query(migrated_db: SqliteDatabase) -> None:
    await hidden_pattern(migrated_db, 1, 100, change=True)
    counting = CountingDatabase(migrated_db)
    await maintenance.purge_hidden(counting, NOW)
    assert counting.queries == 1


async def test_old_rate_counters_are_deleted_and_today_is_kept(
    migrated_db: SqliteDatabase,
) -> None:
    yesterday = stamp(NOW - DAY)[:10]
    for window, key in ((yesterday, "a"), ("2026-11-01", "b"), (WINDOW, "c"), ("2026-12-01", "d")):
        await migrated_db.execute(
            "INSERT INTO rate_counters (key, window, count) VALUES (?, ?, 1)", [key, window]
        )
    counting = CountingDatabase(migrated_db)
    assert await maintenance.purge_rate_counters(counting, NOW) == 2
    assert counting.queries == 1
    left = await migrated_db.fetch_all("SELECT key FROM rate_counters ORDER BY key")
    assert [r["key"] for r in left] == ["c", "d"]


async def test_rate_counter_batches_are_bounded(migrated_db: SqliteDatabase) -> None:
    for n in range(5):
        await migrated_db.execute(
            "INSERT INTO rate_counters (key, window, count) VALUES (?, '2026-11-01', 1)", [f"k{n}"]
        )
    assert await maintenance.purge_rate_counters(migrated_db, NOW, limit=3) == 3
    assert await maintenance.purge_rate_counters(migrated_db, NOW, limit=3) == 2
    assert await maintenance.purge_rate_counters(migrated_db, NOW, limit=3) == 0


async def test_the_scheduler_dispatches_on_the_cron_expression(
    migrated_db: SqliteDatabase,
) -> None:
    await hidden_pattern(migrated_db, 1, 100)
    await migrated_db.execute(
        "INSERT INTO rate_counters (key, window, count) VALUES ('k', '2026-11-01', 1)"
    )
    await maintenance.run_scheduled(migrated_db, maintenance.RATE_COUNTERS_CRON, NOW)
    assert await ids(migrated_db, "patterns") == {cid(1)}
    assert await migrated_db.fetch_all("SELECT 1 FROM rate_counters") == []
    await maintenance.run_scheduled(migrated_db, maintenance.RETENTION_CRON, NOW)
    assert await ids(migrated_db, "patterns") == set()


async def test_an_unknown_cron_expression_fails_loudly(migrated_db: SqliteDatabase) -> None:
    with pytest.raises(ValueError, match="no task"):
        await maintenance.run_scheduled(migrated_db, "1 2 3 4 5", NOW)


def test_wrangler_registers_exactly_the_scheduled_tasks() -> None:
    config = tomllib.loads((ROOT / "wrangler.toml").read_text())
    assert sorted(config["triggers"]["crons"]) == sorted(maintenance.TASKS)


def test_now_is_utc_in_the_fixture_clock() -> None:
    assert NOW.tzinfo is UTC


async def test_a_show_known_only_through_a_purged_hidden_pattern_is_forgotten(
    migrated_db: SqliteDatabase,
) -> None:
    await seed.put_show(migrated_db, "c" * 64)
    await seed.put_show(migrated_db, "d" * 64)
    await hidden_pattern(migrated_db, 1, 100)
    await migrated_db.execute("UPDATE patterns SET show_hash = ?, tier = 'show'", ["c" * 64])
    await maintenance.purge_hidden(migrated_db, NOW)
    assert await migrated_db.fetch_all("SELECT 1 FROM shows") == []


async def test_shows_are_swept_only_when_the_purge_deleted_patterns(
    migrated_db: SqliteDatabase,
) -> None:
    await seed.put_show(migrated_db, "d" * 64)
    await maintenance.purge_hidden(migrated_db, NOW)
    assert len(await migrated_db.fetch_all("SELECT 1 FROM shows")) == 1
