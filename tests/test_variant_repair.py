"""
Rows stored over VARIANT_CAP are capped by the scheduled repair, which keeps the original list.
"""

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from jobs import mirror

from app.core.database import CountingDatabase, SqliteDatabase
from app.services import maintenance
from app.services.moderation import admin_pattern
from app.utils.variant_rules import VARIANT_CAP
from tests import seed_helpers as seeds
from tests.test_maintenance import BASE, cid
from tests.test_variant_cap import MANY, assert_catalog_within_cap
from tests.write_helpers import NOW


async def put_over_cap(
    db: SqliteDatabase,
    n: int,
    intro: list[str],
    outro: list[str],
    tier: str = "all",
    **kw: Any,
) -> str:
    pattern_row = {
        **BASE,
        "community_id": cid(n),
        "text_template": f"text {n}",
        "intro_variants": intro,
        "outro_variants": outro,
        "tier": tier,
        "network_id": None,
        "ad_platform_id": None,
        "variant_of": None,
    }
    await seeds.put_pattern(db, pattern_row, **kw)
    return cid(n)


async def changes_of(db: SqliteDatabase) -> list[dict[str, Any]]:
    return await db.fetch_all("SELECT seq, op, community_id FROM changes ORDER BY seq")


async def test_repair_caps_an_over_cap_row_and_keeps_the_original(
    migrated_db: SqliteDatabase, migrated_client: AsyncClient
) -> None:
    over = await put_over_cap(migrated_db, 1, MANY, MANY[:2])
    under = await put_over_cap(migrated_db, 2, MANY[:5], MANY[:5])
    await seeds.put_change(migrated_db, 1, "upsert", over)
    await seeds.put_change(migrated_db, 2, "upsert", under)
    assert await maintenance.repair_variant_cap(migrated_db, NOW) == 1
    row = await migrated_db.fetch_one(
        "SELECT intro_variants, outro_variants FROM patterns WHERE community_id = ?", [over]
    )
    assert row and json.loads(row["intro_variants"]) == MANY[:VARIANT_CAP]
    assert json.loads(row["outro_variants"]) == MANY[:2]
    saved = await migrated_db.fetch_all(
        "SELECT community_id, side, original FROM pattern_variant_overflow"
    )
    assert [(r["community_id"], r["side"], json.loads(r["original"])) for r in saved] == [
        (over, "intro", MANY)
    ]
    untouched = await migrated_db.fetch_one(
        "SELECT intro_variants FROM patterns WHERE community_id = ?", [under]
    )
    assert untouched and json.loads(untouched["intro_variants"]) == MANY[:5]
    log = await changes_of(migrated_db)
    assert [(c["community_id"], c["seq"]) for c in log] == [(under, 2), (over, 3)]
    await assert_catalog_within_cap(migrated_client)


SNAPSHOTS = (
    "SELECT * FROM patterns",
    "SELECT * FROM changes",
    "SELECT * FROM pattern_variant_overflow",
)


async def snapshot(db: SqliteDatabase) -> list[list[dict[str, Any]]]:
    return [await db.fetch_all(sql) for sql in SNAPSHOTS]


async def test_repair_is_a_no_op_the_second_time(migrated_db: SqliteDatabase) -> None:
    await put_over_cap(migrated_db, 1, MANY, MANY)
    assert await maintenance.repair_variant_cap(migrated_db, NOW) == 1
    state = await snapshot(migrated_db)
    assert await maintenance.repair_variant_cap(migrated_db, NOW) == 0
    assert await snapshot(migrated_db) == state
    assert len(state[2]) == 2


async def test_repair_logs_no_change_for_show_tier_or_unpublished_rows(
    migrated_db: SqliteDatabase,
) -> None:
    await seeds.put_show(migrated_db, "a" * 64)
    shown = await put_over_cap(migrated_db, 2, MANY, [], tier="show", show_hash="a" * 64)
    held = await put_over_cap(migrated_db, 3, MANY, [], status="removed", removal_reason="strikes")
    assert await maintenance.repair_variant_cap(migrated_db, NOW) == 2
    assert await changes_of(migrated_db) == []
    both = await migrated_db.fetch_all("SELECT community_id FROM pattern_variant_overflow")
    assert {r["community_id"] for r in both} == {shown, held}


async def test_the_scheduler_runs_the_repair(migrated_db: SqliteDatabase) -> None:
    await put_over_cap(migrated_db, 1, MANY, [])
    await maintenance.run_scheduled(migrated_db, maintenance.VARIANT_CAP_CRON, NOW)
    assert await maintenance.repair_variant_cap(migrated_db, NOW) == 0


async def test_purge_and_takedown_erase_the_overflow_copy(migrated_db: SqliteDatabase) -> None:
    gone = await put_over_cap(migrated_db, 1, MANY, [], status="hidden")
    await maintenance.repair_variant_cap(migrated_db, NOW)
    await migrated_db.execute(
        "UPDATE patterns SET hidden_at = '2026-01-01T00:00:00Z' WHERE community_id = ?", [gone]
    )
    await maintenance.purge_hidden(migrated_db, NOW)
    assert await migrated_db.fetch_all("SELECT * FROM pattern_variant_overflow") == []


async def test_a_row_erased_between_the_read_and_the_write_is_not_backed_up(
    migrated_db: SqliteDatabase,
) -> None:
    over = await put_over_cap(migrated_db, 1, MANY, MANY)
    rows = await migrated_db.fetch_all(maintenance.OVER_CAP, [VARIANT_CAP, 10])
    await migrated_db.execute(
        "UPDATE patterns SET text_template = '', intro_variants = '[]', outro_variants = '[]', "
        "status = 'removed', removal_reason = 'takedown', removed_at = ? WHERE community_id = ?",
        ["2026-11-30T00:00:00Z", over],
    )
    await migrated_db.batch(maintenance._repair_statements(rows[0], "2026-11-30T17:40:00Z"))
    assert await migrated_db.fetch_all("SELECT * FROM pattern_variant_overflow") == []
    stored = await migrated_db.fetch_one(
        "SELECT intro_variants, outro_variants FROM patterns WHERE community_id = ?", [over]
    )
    assert stored == {"intro_variants": "[]", "outro_variants": "[]"}


async def test_a_row_edited_between_the_read_and_the_write_is_left_alone(
    migrated_db: SqliteDatabase,
) -> None:
    over = await put_over_cap(migrated_db, 1, MANY, [])
    rows = await migrated_db.fetch_all(maintenance.OVER_CAP, [VARIANT_CAP, 10])
    await migrated_db.execute(
        "UPDATE patterns SET intro_variants = ? WHERE community_id = ?",
        [json.dumps(MANY[:6]), over],
    )
    await migrated_db.batch(maintenance._repair_statements(rows[0], "2026-11-30T17:40:00Z"))
    assert await migrated_db.fetch_all("SELECT * FROM pattern_variant_overflow") == []
    row = await migrated_db.fetch_one("SELECT intro_variants FROM patterns")
    assert row and json.loads(row["intro_variants"]) == MANY[:6]


async def test_hidden_rows_are_repaired_without_a_feed_entry(
    migrated_db: SqliteDatabase,
) -> None:
    held = await put_over_cap(migrated_db, 1, MANY, [], status="hidden")
    assert await maintenance.repair_variant_cap(migrated_db, NOW) == 1
    assert await changes_of(migrated_db) == []
    row = await migrated_db.fetch_one("SELECT intro_variants FROM patterns")
    assert row and json.loads(row["intro_variants"]) == MANY[:VARIANT_CAP]
    saved = await migrated_db.fetch_all("SELECT community_id FROM pattern_variant_overflow")
    assert [r["community_id"] for r in saved] == [held]


async def test_a_guard_miss_logs_no_change(migrated_db: SqliteDatabase) -> None:
    over = await put_over_cap(migrated_db, 1, MANY, [])
    rows = await migrated_db.fetch_all(maintenance.OVER_CAP, [VARIANT_CAP, 10])
    await migrated_db.execute(
        "UPDATE patterns SET intro_variants = ? WHERE community_id = ?",
        [json.dumps(MANY[:6]), over],
    )
    await migrated_db.batch(maintenance._repair_statements(rows[0], "2026-11-30T17:40:00Z"))
    assert await changes_of(migrated_db) == []


async def test_a_row_repaired_twice_keeps_both_originals(migrated_db: SqliteDatabase) -> None:
    over = await put_over_cap(migrated_db, 1, MANY, [])
    await maintenance.repair_variant_cap(migrated_db, NOW)
    second = MANY[::-1]
    await migrated_db.execute(
        "UPDATE patterns SET intro_variants = ? WHERE community_id = ?", [json.dumps(second), over]
    )
    await maintenance.repair_variant_cap(migrated_db, NOW + timedelta(hours=6))
    saved = await migrated_db.fetch_all(
        "SELECT original FROM pattern_variant_overflow ORDER BY repaired_at"
    )
    assert [json.loads(r["original"]) for r in saved] == [MANY, second]


async def test_a_malformed_row_does_not_stop_a_good_one_or_expiry(
    migrated_db: SqliteDatabase, caplog: pytest.LogCaptureFixture
) -> None:
    bad = await put_over_cap(migrated_db, 1, MANY, [])
    junk = await put_over_cap(migrated_db, 2, MANY, [])
    good = await put_over_cap(migrated_db, 3, MANY, [])
    await migrated_db.execute(
        "UPDATE patterns SET intro_variants = ? WHERE community_id = ?",
        [json.dumps([1] * 7), bad],
    )
    await migrated_db.execute(
        "UPDATE patterns SET intro_variants = 'not json' WHERE community_id = ?", [junk]
    )
    old = "2026-01-01T00:00:00Z"
    await migrated_db.execute(
        "INSERT INTO pattern_variant_overflow (community_id, side, original, repaired_at) "
        "VALUES (?, 'intro', '[]', ?)",
        [cid(9), old],
    )
    assert await maintenance.repair_variant_cap(migrated_db, NOW, limit=3) == 1
    capped_rows = await migrated_db.fetch_all(
        "SELECT community_id FROM pattern_variant_overflow ORDER BY community_id"
    )
    assert [r["community_id"] for r in capped_rows] == [good]
    assert MANY[0] not in caplog.text and cid(1) in caplog.text


async def test_a_full_batch_costs_a_few_queries(migrated_db: SqliteDatabase) -> None:
    for n in range(1, 31):
        await put_over_cap(migrated_db, n, MANY, MANY)
    counted = CountingDatabase(migrated_db)
    assert await maintenance.repair_variant_cap(counted, NOW) == maintenance.VARIANT_REPAIR_BATCH
    assert counted.queries == 3
    assert counted.statements <= 2 + maintenance.VARIANT_REPAIR_BATCH * 5
    assert await maintenance.repair_variant_cap(counted, NOW) == maintenance.VARIANT_REPAIR_BATCH


async def test_saved_copies_expire_with_the_hidden_retention_setting(
    migrated_db: SqliteDatabase,
) -> None:
    await put_over_cap(migrated_db, 1, MANY, [])
    await maintenance.repair_variant_cap(migrated_db, NOW)
    await maintenance.repair_variant_cap(migrated_db, NOW + timedelta(days=89))
    assert len(await migrated_db.fetch_all("SELECT * FROM pattern_variant_overflow")) == 1
    await seeds.set_setting(migrated_db, "hidden_retention_days", "30")
    await maintenance.repair_variant_cap(migrated_db, NOW + timedelta(days=31))
    assert await migrated_db.fetch_all("SELECT * FROM pattern_variant_overflow") == []


async def test_the_mirror_catalog_carries_no_saved_variants(
    migrated_db: SqliteDatabase, tmp_path: Path
) -> None:
    await put_over_cap(migrated_db, 1, MANY, [])
    await maintenance.repair_variant_cap(migrated_db, NOW)
    rows = [admin_pattern(r) for r in await migrated_db.fetch_all("SELECT * FROM patterns")]
    mirror.write_catalog(rows, tmp_path)
    published = (tmp_path / "catalog.json").read_text()
    assert MANY[0] in published and MANY[VARIANT_CAP] not in published
