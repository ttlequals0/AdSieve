"""
Admin actions on patterns: list, remove, restore, lock, link, and the submitter view.
See docs/design.md, "Decision: moderation". Each write is one batch.
"""

from typing import Any

from app.api.errors import invalid_state, not_found
from app.core.database import Database, IntegrityViolation, Row, Statement
from app.models.admin import LinkRequest, RemoveRequest
from app.models.common import PatternStatus, RemovalReason, SponsorMatch
from app.services import catalog, refusals, strikes
from app.services.gates import other_hash

GET_SQL = "SELECT * FROM patterns WHERE community_id = ?1"
LIST_SQL = (
    "SELECT p.* FROM patterns p WHERE (?1 IS NULL OR p.status = ?1) "
    "AND (?2 IS NULL OR p.submitter_id = ?2) AND (?3 IS NULL OR p.sponsor_match = ?3) "
    "AND (?4 IS NULL OR p.community_id > ?4) "
    "AND (?5 IS NULL OR EXISTS (SELECT 1 FROM votes v WHERE v.community_id = p.community_id "
    "AND v.value = 'down' AND v.hidden = 0 AND v.created_at >= ?5)) "
    "ORDER BY p.community_id LIMIT ?6"
)
REMOVE_SQL = (
    "UPDATE patterns SET status = 'removed', removal_reason = ?2, removed_at = ?3, removal_note = ?4 "
    "WHERE community_id = ?1 AND status = 'active' RETURNING community_id"
)
# A takedown reaches every row with the hash, any sponsor, language or status. A hidden row
# stays hidden; the rest become removed and get a fresh change row so clients learn the reason.
# One text has two hashes: the English path drops stopwords and dates, every other language
# keeps them. A takedown records and matches both, so no language tag reaches the text again.
SAME_HASH = "canonical_hash IN (?4, ?5)"
TAKEDOWN_HASH_SQL = (
    "INSERT OR IGNORE INTO takedown_hashes (canonical_hash, taken_down_at) "
    "SELECT ?4, ?2 UNION SELECT ?5, ?2"
)
TAKEDOWN_ROWS_SQL = (
    "UPDATE patterns SET status = CASE WHEN status = 'hidden' THEN 'hidden' ELSE 'removed' END, "  # noqa: S608 - interpolates fixed constants only, never input
    "removal_reason = 'takedown', removed_at = ?2, removal_note = ?3, text_template = '', "
    "intro_variants = '[]', outro_variants = '[]', canonical_text = NULL WHERE " + SAME_HASH
)
TAKEDOWN_LOG_SQL = (
    "INSERT OR REPLACE INTO changes (op, community_id, changed_at) "  # noqa: S608 - interpolates fixed constants only, never input
    "SELECT 'remove', community_id, ?2 FROM patterns WHERE status = 'removed' "
    "AND tier <> 'show' AND " + SAME_HASH
)
# A hidden pattern stays hidden: it is already unpublished, and a status of removed could
# collide with a published copy of the same text.
HIDDEN_REMOVE_SQL = (
    "UPDATE patterns SET removal_reason = ?2, removed_at = ?3, removal_note = ?4 "
    "WHERE community_id = ?1 AND status = 'hidden'"
)
TAKEDOWN_HASH_CHECK = (
    "SELECT 1 AS found FROM takedown_hashes t WHERE "  # noqa: S608 - interpolates fixed constants only, never input
    + refusals.taken_down("?1", "?2")
)
# Removed text elsewhere (any sponsor or language), as a fresh submission would be refused for.
REMOVED_ELSEWHERE_CHECK = (
    "SELECT 1 AS found FROM patterns r WHERE "  # noqa: S608 - interpolates fixed constants only, never input
    + refusals.removed("?1", "?2", "?3")
)
# A restored variant keeps its link only when the parent is published.
UNLINK_ORPHAN_SQL = (
    "UPDATE patterns SET variant_of = NULL WHERE community_id = ?1 AND variant_of IS NOT NULL "
    "AND NOT EXISTS (SELECT 1 FROM patterns v WHERE v.community_id = patterns.variant_of "
    "AND v.status = 'active')"
)
# A row the unique duplicate index would collide with on restore.
PUBLISHED_COPY_CHECK = (
    "SELECT 1 AS found FROM patterns WHERE community_id <> ?4 AND canonical_hash = ?1 "
    "AND source_language = ?2 AND sponsor_key = ?3 AND status <> 'hidden' "
    "AND NOT (status = 'removed' AND removal_reason = 'withdrawn')"
)
LOG_REMOVAL_SQL = strikes.LOG_REMOVAL.replace("?6", "?2")
RESTORE_SQL = (
    "UPDATE patterns SET status = 'active', removal_reason = NULL, removed_at = NULL, "
    "removal_note = NULL, counted_strikes = 0, locked = 1 WHERE community_id = ?1 AND status = 'removed' "
    "AND removal_reason <> 'takedown' RETURNING community_id"
)
# A restore clears the strikes for good: earlier downvotes are void and the pattern is locked.
CLEAR_STRIKES_SQL = (
    "UPDATE votes SET counted = 0, void = 1 WHERE community_id = ?1 AND value = 'down' "
    "AND (SELECT status FROM patterns WHERE community_id = ?1) = 'active'"
)
LOG_UPSERT_SQL = (
    "INSERT OR REPLACE INTO changes (op, community_id, changed_at) "
    "SELECT 'upsert', community_id, ?2 FROM patterns WHERE community_id = ?1 "
    "AND status = 'active' AND tier <> 'show'"
)


def admin_pattern(row: Row) -> dict[str, Any]:
    """A stored row in the AdminPattern shape."""
    body = catalog.pattern_dict(row)
    body.update(
        {
            "status": row["status"],
            "removal_reason": row["removal_reason"],
            "locked": bool(row["locked"]),
            "submitter": row["submitter_id"],
            "sponsor_match": row["sponsor_match"],
            "canonical_hash": row["canonical_hash"],
            "show_hash": row["show_hash"],
            "counted_strikes": row["counted_strikes"],
            "downvotes": row["downvotes"],
        }
    )
    return body


async def get_pattern(db: Database, community_id: str) -> Row:
    row = await db.fetch_one(GET_SQL, [community_id])
    if row is None:
        raise not_found()
    return row


async def list_patterns(
    db: Database,
    status: PatternStatus | None,
    submitter: str | None,
    sponsor_match: SponsorMatch | None,
    since_downvote: str | None,
    after: str | None,
    limit: int,
) -> dict[str, Any]:
    rows = await db.fetch_all(
        LIST_SQL,
        [
            status.value if status else None,
            submitter,
            sponsor_match.value if sponsor_match else None,
            after,
            since_downvote,
            limit + 1,
        ],
    )
    page = rows[:limit]
    return {
        "patterns": [admin_pattern(r) for r in page],
        "next_after": page[-1]["community_id"] if len(rows) > limit and page else None,
    }


def _both_hashes(row: Row) -> tuple[str, str]:
    """The stored hash and the text's hash under the other stopword mode (same when blank)."""
    stored = str(row["canonical_hash"])
    if not row["text_template"]:
        return stored, stored
    return stored, other_hash(row["text_template"], row["source_language"])


async def remove_pattern(
    db: Database, community_id: str, request: RemoveRequest, now: str
) -> dict[str, Any]:
    row = await get_pattern(db, community_id)
    takedown = request.reason == RemovalReason.takedown
    if row["status"] == "removed" and not takedown:
        raise invalid_state("The pattern is already removed.")
    params = [community_id, request.reason.value, now, request.note]
    statements: list[Statement]
    if takedown:
        note = [community_id, now, request.note, *_both_hashes(row)]
        statements = [
            strikes.numbered(TAKEDOWN_HASH_SQL, note),
            strikes.numbered(TAKEDOWN_ROWS_SQL, note),
            strikes.numbered(TAKEDOWN_LOG_SQL, note),
        ]
    elif row["status"] == "hidden":
        statements = [strikes.numbered(HIDDEN_REMOVE_SQL, params)]
    else:
        statements = [strikes.numbered(REMOVE_SQL, params), (LOG_REMOVAL_SQL, [community_id, now])]
    await db.batch(statements)
    return admin_pattern(await get_pattern(db, community_id))


async def restore_pattern(db: Database, community_id: str, now: str) -> dict[str, Any]:
    row = await get_pattern(db, community_id)
    if row["status"] != "removed":
        raise invalid_state("Only a removed pattern can be restored.")
    if row["removal_reason"] == "takedown":
        raise invalid_state("A taken-down pattern cannot be restored; its text is gone.")
    if await db.fetch_one(TAKEDOWN_HASH_CHECK, list(_both_hashes(row))):
        raise invalid_state("This text was taken down and cannot be restored.")
    if await db.fetch_one(REMOVED_ELSEWHERE_CHECK, [*_both_hashes(row), community_id]):
        raise invalid_state("The same text is removed under another pattern; clear that one first.")
    holder = [row["canonical_hash"], row["source_language"], row["sponsor_key"], community_id]
    if await db.fetch_one(PUBLISHED_COPY_CHECK, holder):
        raise invalid_state("Another pattern holds this text; restore is not possible.")
    try:
        await _restore(db, community_id, now)
    except IntegrityViolation:
        raise invalid_state("Another pattern holds this text; restore is not possible.") from None
    return admin_pattern(await get_pattern(db, community_id))


async def _restore(db: Database, community_id: str, now: str) -> None:
    await db.batch(
        [
            (RESTORE_SQL, [community_id]),
            (CLEAR_STRIKES_SQL, [community_id]),
            (UNLINK_ORPHAN_SQL, [community_id]),
            (LOG_UPSERT_SQL, [community_id, now]),
        ]
    )


async def set_lock(db: Database, community_id: str, locked: bool) -> dict[str, Any]:
    await get_pattern(db, community_id)
    await db.execute(
        "UPDATE patterns SET locked = ?2 WHERE community_id = ?1", [community_id, int(locked)]
    )
    return admin_pattern(await get_pattern(db, community_id))


async def link_pattern(
    db: Database, community_id: str, request: LinkRequest, now: str
) -> dict[str, Any]:
    row = await get_pattern(db, community_id)
    target = await get_pattern(db, request.target)
    noun = request.kind.value
    if target["community_id"] == community_id or (
        (row["sponsor_key"], row["source_language"])
        != (target["sponsor_key"], target["source_language"])
    ):
        raise invalid_state(f"A {noun} needs the same sponsor and language.")
    column = "variant_of" if noun == "variant" else "duplicate_of"
    statements: list[tuple[str, list[Any]]] = [
        (
            f"UPDATE patterns SET {column} = ?2 WHERE community_id = ?1",  # noqa: S608 - interpolates fixed constants only, never input
            [community_id, request.target],
        )
    ]
    if noun == "variant":
        statements.append((LOG_UPSERT_SQL, [community_id, now]))
    await db.batch(statements)
    return admin_pattern(await get_pattern(db, community_id))


async def submitter_detail(db: Database, public_id: str, limit: int = 200) -> dict[str, Any]:
    submitter = await db.fetch_one(
        "SELECT public_id, role, shadowbanned, first_seen FROM submitters WHERE public_id = ?1",
        [public_id],
    )
    if submitter is None:
        raise not_found("submitter")
    submissions = await db.fetch_all(
        "SELECT community_id, status, created_at FROM patterns WHERE submitter_id = ?1 "
        "ORDER BY created_at DESC, community_id LIMIT ?2",
        [public_id, limit],
    )
    votes = await db.fetch_all(
        "SELECT community_id, value, reason, counted, hidden, created_at, ip_hash FROM votes "
        "WHERE submitter_id = ?1 ORDER BY created_at DESC, community_id LIMIT ?2",
        [public_id, limit],
    )
    return {
        "public_id": submitter["public_id"],
        "role": submitter["role"],
        "shadowbanned": bool(submitter["shadowbanned"]),
        "first_seen": submitter["first_seen"],
        "submissions": submissions,
        "votes": [{**v, "counted": bool(v["counted"]), "hidden": bool(v["hidden"])} for v in votes],
    }
