"""
Migration 0010 leaves no trace of the struck-withdrawal mechanism. A database at 0003 with the seed
patterns, one at 0009 with adversarial content and a fresh one end with the same schema, and the
pattern and change data survive. It also voids a banned voter's open downvote on a locked or
inactive pattern, and no one else's.
"""

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from app.core.database import SqliteDatabase
from app.core.migrations import MIGRATIONS_DIR, apply_migrations
from tests.test_migration_0006 import NOW, old_vote, pattern, voter
from tests.test_seed_import import pattern as seed_pattern
from tests.test_seed_import import seed, write_corpus

DATA = (
    "SELECT community_id, text_template, intro_variants, outro_variants, avg_duration, category, "
    "sponsor, sponsor_key, source_language, status, removal_reason, canonical_hash, created_at, "
    "locked FROM patterns ORDER BY community_id"
)


def upto(tmp_path: Path, last: str) -> Path:
    folder = tmp_path / f"upto{last}"
    folder.mkdir()
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        if path.name[:4] <= last:
            shutil.copy(path, folder / path.name)
    return folder


async def schema(db: SqliteDatabase) -> list[Any]:
    return await db.fetch_all("SELECT type, name, sql FROM sqlite_master ORDER BY name")


async def fingerprint(db: SqliteDatabase) -> tuple[int, str]:
    rows = await db.fetch_all(DATA)
    changes = await db.fetch_all("SELECT seq, op, community_id FROM changes ORDER BY seq")
    blob = json.dumps([rows, changes], default=str).encode()
    return len(rows), hashlib.sha256(blob).hexdigest()


async def test_the_three_routes_end_with_the_same_schema_and_the_data_survives(
    tmp_path: Path,
) -> None:
    fresh = SqliteDatabase()
    await apply_migrations(fresh)

    corpus = write_corpus(tmp_path, [seed_pattern(n) for n in range(1, 198)])
    rows, _ = seed.build_rows(corpus, "en")
    assert len(rows) == 197
    seeded = SqliteDatabase()
    await apply_migrations(seeded, upto(tmp_path, "0003"))
    seeded.execute_script(seed.render_sql(rows))
    before = await fingerprint(seeded)
    await apply_migrations(seeded)
    assert await fingerprint(seeded) == before

    adversarial = SqliteDatabase()
    await apply_migrations(adversarial, upto(tmp_path, "0009"))
    await adversarial.execute(
        "INSERT INTO submitters (public_id, first_seen) VALUES (?, ?)", [voter(1), NOW]
    )
    for cid, status, reason, struck in (
        ("a", "removed", "withdrawn", 1),
        ("b", "removed", "withdrawn", 0),
        ("c", "removed", "strikes", 0),
        ("d", "hidden", None, 0),
        ("e", "active", None, 0),
    ):
        await pattern(adversarial, cid + "0" * 35, status)
        await adversarial.execute(
            "UPDATE patterns SET removal_reason = ?, withdrawn_struck = ?, canonical_hash = ? "
            "WHERE community_id = ?",
            [reason, struck, cid * 64, cid + "0" * 35],
        )
    await adversarial.execute(
        "INSERT INTO changes (op, community_id, changed_at) VALUES ('upsert', ?, ?)",
        ["e" + "0" * 35, NOW],
    )
    kept = await fingerprint(adversarial)
    await apply_migrations(adversarial)
    assert await fingerprint(adversarial) == kept

    assert await schema(seeded) == await schema(fresh) == await schema(adversarial)
    columns = {r["name"] for r in await fresh.fetch_all("PRAGMA table_info(patterns)")}
    assert "withdrawn_struck" not in columns and "other_hash" in columns
    tables = {r["name"] for r in await fresh.fetch_all("SELECT name FROM sqlite_master")}
    assert "withdrawal_strikes" not in tables
    # A struck withdrawal no longer holds its text.
    await adversarial.execute(
        "INSERT INTO patterns (community_id, text_template, source_language, tier, canonical_hash, "
        "submitter_id, status, created_at, last_confirmed_at) VALUES (?, 't', 'en', 'all', ?, ?, "
        "'active', ?, ?)",
        ["f" + "0" * 35, "a" * 64, voter(1), NOW, NOW],
    )


@pytest.mark.parametrize("who", ["banned", "ordinary"])
async def test_only_a_banned_voters_open_downvote_is_voided(tmp_path: Path, who: str) -> None:
    db = SqliteDatabase()
    await apply_migrations(db, upto(tmp_path, "0009"))
    await db.execute(
        "INSERT INTO submitters (public_id, first_seen) VALUES (?, ?)", [voter(1), NOW]
    )
    await pattern(db, "l" + "0" * 35, locked=1)
    await pattern(db, "r" + "0" * 35, "removed")
    await pattern(db, "a" + "0" * 35)
    # Two voters on one network: the lower ID counts, the other stays open and uncounted.
    for cid in ("l", "r", "a"):
        await old_vote(db, cid + "0" * 35, 30, "c", 1)
        await old_vote(db, cid + "0" * 35, 31, "c", 0)
    if who == "banned":
        await db.execute("UPDATE submitters SET shadowbanned = 1 WHERE public_id = ?", [voter(31)])
    await db.execute(
        "INSERT OR IGNORE INTO submitters (public_id, first_seen, shadowbanned) VALUES (?, ?, 0)",
        [voter(31), NOW],
    )
    await apply_migrations(db)
    rows = await db.fetch_all(
        "SELECT community_id, void FROM votes WHERE submitter_id = ? ORDER BY 1", [voter(31)]
    )
    expected = [("a", 0), ("l", 1), ("r", 1)] if who == "banned" else [("a", 0), ("l", 0), ("r", 0)]
    assert [(v["community_id"][0], v["void"]) for v in rows] == expected
