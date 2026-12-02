"""
The migration files apply cleanly, once, and leave the expected schema.
"""

import json
import shutil
from pathlib import Path

import pytest

from app.core.database import IntegrityViolation, SqliteDatabase
from app.core.migrations import MIGRATIONS_DIR, apply_migrations, split_statements
from app.services.limits import Limits
from tests.schema_dump import dump_schema
from tests.test_seed_import import pattern as seed_pattern
from tests.test_seed_import import seed, write_corpus

SNAPSHOT = Path(__file__).parent / "schema_snapshot.json"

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


async def test_a_fresh_database_has_the_pinned_schema(migrated_db: SqliteDatabase) -> None:
    assert await dump_schema(migrated_db) == json.loads(SNAPSHOT.read_text())


async def test_the_deployed_route_ends_with_the_same_schema_and_keeps_the_seed_rows(
    tmp_path: Path,
) -> None:
    """A database at 0003 holding the 197 seed patterns, then every later migration."""
    deployed = tmp_path / "deployed"
    deployed.mkdir()
    for path in MIGRATIONS_DIR.glob("*.sql"):
        if path.name[:4] <= "0003":
            shutil.copy(path, deployed / path.name)
    db = SqliteDatabase()
    await apply_migrations(db, deployed)
    corpus = write_corpus(tmp_path, [seed_pattern(n) for n in range(1, 198)])
    rows, _ = seed.build_rows(corpus, "en")
    assert len(rows) == 197
    # The seed script as it stood before 0005: no canonical text, no other-mode hash.
    legacy = [
        {k: v for k, v in r.items() if k not in ("canonical_text", "other_hash")} for r in rows
    ]
    columns = [
        c.strip()
        for c in seed.COLUMNS.split(",")
        if c.strip() not in ("canonical_text", "other_hash")
    ]
    for row in legacy:
        await db.execute(
            f"INSERT INTO patterns ({', '.join(columns)}) VALUES ({', '.join('?' for _ in columns)})",  # noqa: S608 - fixed column names
            [row[c] for c in columns],
        )
        await db.execute(
            "INSERT INTO changes (op, community_id, changed_at) VALUES ('upsert', ?, ?)",
            [row["community_id"], row["created_at"]],
        )
    before = await db.fetch_all("SELECT * FROM patterns ORDER BY community_id")
    changes = await db.fetch_all("SELECT * FROM changes ORDER BY seq")
    await apply_migrations(db)
    assert await dump_schema(db) == json.loads(SNAPSHOT.read_text())
    after = await db.fetch_all("SELECT * FROM patterns ORDER BY community_id")
    assert [
        {k: v for k, v in r.items() if k in b} for r, b in zip(after, before, strict=True)
    ] == before
    assert all(r["canonical_text"] is None and r["other_hash"] is None for r in after)
    assert await db.fetch_all("SELECT * FROM changes ORDER BY seq") == changes


async def test_seeded_settings_equal_the_dataclass_defaults(migrated_db: SqliteDatabase) -> None:
    stored = {r["key"]: r["value"] for r in await migrated_db.fetch_all("SELECT * FROM settings")}
    for key, field in Limits.__dataclass_fields__.items():
        assert int(stored[key]) == field.default
