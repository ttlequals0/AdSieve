"""
The migration files apply cleanly, once, and leave the expected schema.
"""

import pytest

from app.core.database import IntegrityViolation, SqliteDatabase
from app.core.migrations import MIGRATIONS_DIR, apply_migrations, split_statements

TABLES = {
    "ad_scope_networks",
    "ad_scope_platforms",
    "changes",
    "ip_bans",
    "patterns",
    "rate_counters",
    "schema_migrations",
    "settings",
    "shows",
    "submitters",
    "takedown_hashes",
    "votes",
    "withdrawal_strikes",
}


async def names(db: SqliteDatabase, kind: str) -> set[str]:
    rows = await db.fetch_all(
        "SELECT name FROM sqlite_master WHERE type = ? AND name NOT LIKE 'sqlite_%'", [kind]
    )
    return {r["name"] for r in rows}


async def test_applies_in_order_then_is_idempotent(db: SqliteDatabase) -> None:
    files = sorted(p.name for p in MIGRATIONS_DIR.glob("*.sql"))
    assert files and files == [f"{i:04d}" + n[4:] for i, n in enumerate(files, 1)]
    assert await apply_migrations(db) == files
    before = await db.fetch_all("SELECT type, name, sql FROM sqlite_master ORDER BY name")
    assert await apply_migrations(db) == []
    assert await db.fetch_all("SELECT type, name, sql FROM sqlite_master ORDER BY name") == before
    assert await names(db, "table") == TABLES


async def test_schema_shape(migrated_db: SqliteDatabase) -> None:
    columns = {r["name"] for r in await migrated_db.fetch_all("PRAGMA table_info(patterns)")}
    assert {
        "community_id",
        "canonical_hash",
        "sponsor_key",
        "status",
        "locked",
        "hidden_at",
        "ip_hash",
        "removal_note",
    } <= columns
    indexes = await names(migrated_db, "index")
    assert {"idx_patterns_duplicate", "idx_votes_counted_ip", "idx_changes_tombstones"} <= indexes
    settings = {r["key"]: r["value"] for r in await migrated_db.fetch_all("SELECT * FROM settings")}
    assert settings["changes_floor"] == "0" and settings["cap_submissions_per_submitter"] == "50"
    seed = await migrated_db.fetch_one("SELECT role FROM submitters")
    assert seed == {"role": "seed"}


async def test_foreign_keys_are_enforced(migrated_db: SqliteDatabase) -> None:
    with pytest.raises(IntegrityViolation):
        await migrated_db.execute(
            "INSERT INTO changes (op, community_id, changed_at) VALUES ('upsert', 'x', 'y')"
        )


def test_split_statements_rejects_a_dangling_statement() -> None:
    assert split_statements("-- c\nSELECT 1;\n\nSELECT 2;") == ["SELECT 1;", "SELECT 2;"]
    with pytest.raises(ValueError):
        split_statements("SELECT 1")


def test_files_respect_d1_statement_limit() -> None:
    for path in MIGRATIONS_DIR.glob("*.sql"):
        assert all(len(s.encode()) < 100_000 for s in split_statements(path.read_text()))
