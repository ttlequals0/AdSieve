"""
Migration 0006 on a database written by the earlier code: after it and one recount, no vote
counts that did not count before and no pattern changes status.
"""

import shutil
from pathlib import Path

from app.core.database import SqliteDatabase
from app.core.migrations import MIGRATIONS_DIR, apply_migrations
from app.services import strikes

NOW = "2026-11-01T00:00:00Z"
H = "a" * 64


def voter(n: int) -> str:
    return f"{n:064x}"


async def pattern(db: SqliteDatabase, cid: str, status: str = "active", locked: int = 0) -> None:
    reason = "'strikes'" if status == "removed" else "NULL"
    await db.execute(
        "INSERT INTO patterns (community_id, text_template, source_language, tier, "  # noqa: S608 - interpolates fixed constants only, never input
        "canonical_hash, submitter_id, status, removal_reason, locked, created_at, "
        "last_confirmed_at, hidden_at) VALUES (?, 't', 'en', 'all', ?, ?, ?, "
        + reason
        + ", ?, ?, ?, ?)",
        [
            cid,
            f"{cid[0]}" * 64,
            voter(1),
            status,
            locked,
            NOW,
            NOW,
            NOW if status == "hidden" else None,
        ],
    )


async def old_vote(
    db: SqliteDatabase, cid: str, who: int, ip: str, counted: int, hidden: int = 0
) -> None:
    await db.execute(
        "INSERT OR IGNORE INTO submitters (public_id, first_seen) VALUES (?, ?)", [voter(who), NOW]
    )
    await db.execute(
        "INSERT INTO votes (community_id, submitter_id, ip_hash, value, counted, hidden, created_at) "
        "VALUES (?, ?, ?, 'down', ?, ?, ?)",
        [cid, voter(who), ip * 64, counted, hidden, NOW],
    )


async def test_backfill_changes_no_strike_and_no_status(tmp_path: Path) -> None:
    old = tmp_path / "old"
    old.mkdir()
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        if path.name < "0006":
            shutil.copy(path, old / path.name)
    db = SqliteDatabase()
    await apply_migrations(db, old)
    await db.execute(
        "INSERT OR IGNORE INTO submitters (public_id, first_seen) VALUES (?, ?)", [voter(1), NOW]
    )
    # Restored by an admin before restores locked: old downvotes cleared, pattern active.
    await pattern(db, "r" + "0" * 35)
    for who, ip in ((2, "1"), (3, "2"), (4, "3")):
        await old_vote(db, "r" + "0" * 35, who, ip, 0)
    # Several uncounted downvotes from one network beside the counted one.
    await pattern(db, "n" + "0" * 35)
    await old_vote(db, "n" + "0" * 35, 5, "4", 1)
    await old_vote(db, "n" + "0" * 35, 2, "4", 0)
    await old_vote(db, "n" + "0" * 35, 6, "4", 0)
    # Removed by strikes, locked, and hidden patterns.
    await pattern(db, "d" + "0" * 35, "removed")
    for who, ip in ((2, "5"), (3, "6"), (4, "7")):
        await old_vote(db, "d" + "0" * 35, who, ip, 1)
    await old_vote(db, "d" + "0" * 35, 7, "8", 0)
    await pattern(db, "l" + "0" * 35, locked=1)
    for who, ip in ((2, "1"), (3, "2"), (4, "3")):
        await old_vote(db, "l" + "0" * 35, who, ip, 0)
    await pattern(db, "h" + "0" * 35, "hidden")
    await old_vote(db, "h" + "0" * 35, 2, "9", 0)
    # A banned voter's earlier downvote, and an IP-banned one.
    await pattern(db, "b" + "0" * 35)
    await old_vote(db, "b" + "0" * 35, 8, "a", 0)
    await db.execute("UPDATE submitters SET shadowbanned = 1 WHERE public_id = ?", [voter(8)])
    await old_vote(db, "b" + "0" * 35, 9, "b", 0)
    await db.execute("INSERT INTO ip_bans (ip_hash, banned_at) VALUES (?, ?)", ["b" * 64, NOW])
    before = await db.fetch_all(
        "SELECT community_id, submitter_id, counted FROM votes ORDER BY 1, 2"
    )
    statuses = await db.fetch_all("SELECT community_id, status FROM patterns ORDER BY 1")

    assert "0006_vote_void_and_canonical_index.sql" in await apply_migrations(db)
    await db.batch([(sql, []) for sql in strikes.settle("1 = 1")])

    after = await db.fetch_all(
        "SELECT community_id, submitter_id, counted FROM votes ORDER BY 1, 2"
    )
    was = {(v["community_id"], v["submitter_id"]) for v in before if v["counted"]}
    now = {(v["community_id"], v["submitter_id"]) for v in after if v["counted"]}
    assert now == was
    assert await db.fetch_all("SELECT community_id, status FROM patterns ORDER BY 1") == statuses
