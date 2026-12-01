"""
Migration 0010 on a database written by the earlier code: banned voters' downvotes on locked or
inactive patterns are voided, and a legacy struck withdrawal keeps its flag only where enough
other-network strikes still count.
"""

import shutil
from pathlib import Path

from app.core.database import SqliteDatabase
from app.core.migrations import MIGRATIONS_DIR, apply_migrations
from tests.test_migration_0006 import NOW, old_vote, pattern, voter


async def test_legacy_rows_are_voided_and_legacy_flags_are_rechecked(tmp_path: Path) -> None:
    old = tmp_path / "old"
    old.mkdir()
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        if path.name < "0010":
            shutil.copy(path, old / path.name)
    db = SqliteDatabase()
    await apply_migrations(db, old)
    await db.execute(
        "INSERT OR IGNORE INTO submitters (public_id, first_seen) VALUES (?, ?)", [voter(1), NOW]
    )
    await db.execute(
        "INSERT INTO submitters (public_id, first_seen, shadowbanned) VALUES (?, ?, 1)",
        [voter(8), NOW],
    )
    # A banned voter's open downvote: voided on a locked and on a removed pattern, kept on an active one.
    await pattern(db, "l" + "0" * 35, locked=1)
    await pattern(db, "r" + "0" * 35, "removed")
    await pattern(db, "a" + "0" * 35)
    for cid in ("l", "r", "a"):
        await old_vote(db, cid + "0" * 35, 8, "a", 0)
    # Withdrawn with the old flag: one other network counts (cleared), two do (kept).
    for cid, strikers in (("w", 1), ("x", 2)):
        await pattern(db, cid + "0" * 35, "removed")
        await db.execute(
            "UPDATE patterns SET removal_reason = 'withdrawn', withdrawn_struck = 1, ip_hash = ? "
            "WHERE community_id = ?",
            ["f" * 64, cid + "0" * 35],
        )
        for n in range(strikers):
            await old_vote(db, cid + "0" * 35, 20 + n, str(n + 1), 1)

    assert "0010_withdrawal_snapshot_and_other_hash.sql" in await apply_migrations(db)

    voided = await db.fetch_all(
        "SELECT community_id, void FROM votes WHERE submitter_id = ? ORDER BY 1", [voter(8)]
    )
    assert [(v["community_id"][0], v["void"]) for v in voided] == [("a", 0), ("l", 1), ("r", 1)]
    flags = await db.fetch_all(
        "SELECT community_id, withdrawn_struck FROM patterns WHERE community_id LIKE 'w%' OR community_id LIKE 'x%' ORDER BY 1"
    )
    assert [(f["community_id"][0], f["withdrawn_struck"]) for f in flags] == [("w", 0), ("x", 1)]
    recorded = await db.fetch_one(
        "SELECT COUNT(*) AS n FROM withdrawal_strikes WHERE community_id LIKE 'x%'"
    )
    assert recorded == {"n": 2}
