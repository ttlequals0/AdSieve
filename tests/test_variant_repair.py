"""
Rows stored over VARIANT_CAP are capped by the scheduled repair, which keeps the original list.
"""

import json
from typing import Any

from httpx import AsyncClient

from app.core.database import SqliteDatabase
from app.models.common import VARIANT_CAP
from app.services import maintenance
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
    held = await put_over_cap(migrated_db, 3, MANY, [], status="hidden")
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
