"""
Admin actions on patterns: list, remove, restore, lock, link, and the submitter view.
See docs/design.md, "Decision: moderation". Each write is one batch.
"""

import json
from typing import Any

from app.api.errors import invalid_state, not_found, rejected
from app.core.database import Database, IntegrityViolation, Result, Row, Statement
from app.models.admin import CorrectRequest, LinkRequest, RemoveRequest
from app.models.common import Category, PatternStatus, RemovalReason, SponsorMatch, Tier
from app.services import catalog, gates, refusals, strikes
from app.utils import shared_rules as rules

GET_SQL = "SELECT * FROM patterns WHERE community_id = ?1"
# ?1 pattern ID, ?2 now, ?3 reason, ?4 note. The batch ends with the row, so one trip answers.
REMOVE_SQL = (
    "UPDATE patterns SET status = 'removed', removal_reason = ?3, removed_at = ?2, removal_note = ?4 "
    "WHERE community_id = ?1 AND status IN ('active', 'archived')"
)
# A hidden pattern stays unpublished when removed.
HIDDEN_REMOVE_SQL = (
    "UPDATE patterns SET removal_reason = ?3, removed_at = ?2, removal_note = ?4 "
    "WHERE community_id = ?1 AND status = 'hidden'"
)
# A takedown (?1 ID, ?2 now, ?3 note, ?4 and ?5 both stopword-mode hashes) reaches every row with
# either hash, any sponsor, language or status. A hidden row stays hidden; the rest become removed
# with a fresh change row so clients learn the reason.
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
TAKEDOWN_OVERFLOW_SQL = (
    "DELETE FROM pattern_variant_overflow WHERE community_id IN "  # noqa: S608 - interpolates fixed constants only, never input
    "(SELECT community_id FROM patterns WHERE " + SAME_HASH + ")"
)
TAKEDOWN_LOG_SQL = strikes.log_change("remove", "status = 'removed' AND " + SAME_HASH)
# A restore (?1 ID, ?2 now) acts on a removed pattern a fresh submission of its text would be
# accepted for. Every statement before RESTORE_SQL tests that state, since RESTORE_SQL changes it.
RESTORABLE_NOW = (
    "EXISTS (SELECT 1 FROM patterns WHERE community_id = ?1 AND status = 'removed' "  # noqa: S608 - interpolates fixed constants only, never input
    "AND removal_reason <> 'takedown' AND " + refusals.republishable() + ")"
)
# A restore clears the strikes for good: earlier downvotes are void and the pattern is locked.
CLEAR_STRIKES_SQL = (
    "UPDATE votes SET counted = 0, void = 1 WHERE community_id = ?1 AND value = 'down' AND "  # noqa: S608 - interpolates fixed constants only, never input
    + RESTORABLE_NOW
)
# A restored variant keeps its link only when the parent is published.
UNLINK_ORPHAN_SQL = (
    "UPDATE patterns SET variant_of = NULL WHERE community_id = ?1 AND variant_of IS NOT NULL "  # noqa: S608 - interpolates fixed constants only, never input
    "AND NOT EXISTS (SELECT 1 FROM patterns v WHERE v.community_id = patterns.variant_of "
    "AND v.status = 'active') AND " + RESTORABLE_NOW
)
LOG_RESTORE_SQL = strikes.log_upsert("community_id = ?1 AND " + RESTORABLE_NOW)
RESTORE_SQL = (
    "UPDATE patterns SET status = 'active', removal_reason = NULL, removed_at = NULL, "  # noqa: S608 - interpolates fixed constants only, never input
    "removal_note = NULL, counted_strikes = 0, locked = 1 WHERE community_id = ?1 "
    "AND status = 'removed' AND removal_reason <> 'takedown' AND "
    + refusals.republishable()
    + " RETURNING community_id"
)
# Why a restore changed nothing (?1 and ?2 the hashes, ?3 ID, ?4 language, ?5 sponsor key).
DIAGNOSE_SQL = (
    "SELECT EXISTS (SELECT 1 FROM takedown_hashes t WHERE "  # noqa: S608 - interpolates fixed constants only, never input
    + refusals.taken_down("?1", "?2")
    + ") AS taken_down, EXISTS (SELECT 1 FROM patterns r WHERE "
    + refusals.removed("?1", "?2", "?3")
    + ") AS removed_elsewhere, EXISTS (SELECT 1 FROM patterns d WHERE "
    + refusals.duplicate("?1", "?4", "?5")
    + " AND d.community_id <> ?3) AS held"
)
HELD_MESSAGE = "Another pattern holds this text; restore is not possible."
LOG_PUBLISHED_SQL = strikes.log_upsert("community_id = ?1 AND status = 'active'")
LOCK_SQL = "UPDATE patterns SET locked = ?2 WHERE community_id = ?1 RETURNING *"
LINK_ROWS_SQL = "SELECT * FROM patterns WHERE community_id IN (?1, ?2)"
LINK_SQL = {
    "variant": "UPDATE patterns SET variant_of = ?2 WHERE community_id = ?1",
    "duplicate": "UPDATE patterns SET duplicate_of = ?2 WHERE community_id = ?1",
}
LINK_ALLOWED = (
    " AND EXISTS (SELECT 1 FROM patterns parent WHERE parent.community_id = ?2 "
    "AND parent.status = 'active' AND parent.sponsor_key = patterns.sponsor_key "
    "AND parent.source_language = patterns.source_language)"
)
# Fixed fragments, one per filter; the values are bound, never joined.
LIST_FILTERS = {
    "status": "p.status = ?",
    "submitter": "p.submitter_id = ?",
    "sponsor_match": "p.sponsor_match = ?",
    "after": "p.community_id > ?",
    "since_downvote": (
        "EXISTS (SELECT 1 FROM votes v WHERE v.community_id = p.community_id "
        "AND v.value = 'down' AND v.hidden = 0 AND v.created_at >= ?)"
    ),
}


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


def _last_row(results: list[Result]) -> dict[str, Any]:
    """The pattern the batch ended with, in the AdminPattern shape."""
    return admin_pattern(results[-1].rows[0])


async def list_patterns(
    db: Database,
    status: PatternStatus | None,
    submitter: str | None,
    sponsor_match: SponsorMatch | None,
    since_downvote: str | None,
    after: str | None,
    limit: int,
) -> dict[str, Any]:
    values = {
        "status": status.value if status else None,
        "submitter": submitter,
        "sponsor_match": sponsor_match.value if sponsor_match else None,
        "after": after,
        "since_downvote": since_downvote,
    }
    present = [k for k, v in values.items() if v is not None]
    where = " AND ".join(LIST_FILTERS[k] for k in present) or "1 = 1"
    rows = await db.fetch_all(
        f"SELECT p.* FROM patterns p WHERE {where} ORDER BY p.community_id LIMIT ?",  # noqa: S608 - interpolates fixed constants only, never input
        [*(values[k] for k in present), limit + 1],
    )
    page, next_after = paged(rows, limit, "community_id")
    return {"patterns": [admin_pattern(r) for r in page], "next_after": next_after}


def paged(rows: list[Row], limit: int, key: str) -> tuple[list[Row], str | None]:
    """Cut a limit + 1 fetch to the page and the cursor for the next one, if any."""
    page = rows[:limit]
    return page, page[-1][key] if len(rows) > limit and page else None


def both_hashes(row: Row) -> tuple[str, str]:
    """The stored hash and the text's hash under the other stopword mode."""
    stored = str(row["canonical_hash"])
    if row["other_hash"]:
        return stored, str(row["other_hash"])
    # Only a row the seed import has not filled yet lacks it; a taken-down row has no text left.
    return stored, (
        rules.hash_canonical(rules.canonical_forms(row["text_template"], row["source_language"])[1])
        if row["text_template"]
        else stored
    )


async def remove_pattern(
    db: Database, community_id: str, request: RemoveRequest, now: str
) -> dict[str, Any]:
    row = await get_pattern(db, community_id)
    takedown = request.reason == RemovalReason.takedown
    if row["status"] == "removed" and not takedown:
        raise invalid_state("The pattern is already removed.")
    params = [community_id, now, request.reason.value, request.note]
    statements: list[Statement]
    if takedown:
        note = [community_id, now, request.note, *both_hashes(row)]
        statements = [
            strikes.numbered(TAKEDOWN_HASH_SQL, note),
            strikes.numbered(TAKEDOWN_ROWS_SQL, note),
            strikes.numbered(TAKEDOWN_OVERFLOW_SQL, note),
            strikes.numbered(TAKEDOWN_LOG_SQL, note),
        ]
    elif row["status"] == "hidden":
        statements = [strikes.numbered(HIDDEN_REMOVE_SQL, params)]
    else:
        statements = [
            strikes.numbered(REMOVE_SQL, params),
            strikes.numbered(strikes.log_remove("community_id = ?1"), params),
        ]
    results = await db.batch([*statements, (GET_SQL, [community_id])])
    return _last_row(results)


async def restore_pattern(db: Database, community_id: str, now: str) -> dict[str, Any]:
    params = [community_id, now]
    try:
        results = await db.batch(
            [
                strikes.numbered(CLEAR_STRIKES_SQL, params),
                strikes.numbered(UNLINK_ORPHAN_SQL, params),
                strikes.numbered(LOG_RESTORE_SQL, params),
                strikes.numbered(RESTORE_SQL, params),
                (GET_SQL, [community_id]),
            ]
        )
    except IntegrityViolation:
        raise invalid_state(HELD_MESSAGE) from None
    if results[3].rows:
        return _last_row(results)
    if not results[-1].rows:
        raise not_found()
    row = results[-1].rows[0]
    if row["status"] != "removed":
        raise invalid_state("Only a removed pattern can be restored.")
    if row["removal_reason"] == "takedown":
        raise invalid_state("A taken-down pattern cannot be restored; its text is gone.")
    hashes = both_hashes(row)
    why = await db.fetch_one(
        DIAGNOSE_SQL, [*hashes, community_id, row["source_language"], row["sponsor_key"]]
    )
    if why and why["taken_down"]:
        raise invalid_state("This text was taken down and cannot be restored.")
    if why and why["removed_elsewhere"]:
        raise invalid_state("The same text is removed under another pattern; clear that one first.")
    if why and why["held"]:
        raise invalid_state(HELD_MESSAGE)
    raise invalid_state("This pattern has no stored hash record yet; run the seed import first.")


async def set_lock(db: Database, community_id: str, locked: bool) -> dict[str, Any]:
    rows = await db.fetch_all(LOCK_SQL, [community_id, int(locked)])
    if not rows:
        raise not_found()
    return admin_pattern(rows[0])


# ?1 ID, ?3 sponsor, ?4 key, ?5 match, ?6 category. A published row only.
CORRECT_SQL = (
    "UPDATE patterns SET sponsor = ?3, sponsor_key = ?4, sponsor_match = ?5, category = ?6 "
    "WHERE community_id = ?1 AND status IN ('active', 'archived')"
)
# ?1 ID, ?2 canonical hash, ?3 new sponsor key, ?4 language. Whether the pattern is a parent of a variant or
# duplicate, and the other pattern the unique index would collide with (status active or archived), if any.
CORRECT_CHECKS_SQL = (
    "SELECT EXISTS (SELECT 1 FROM patterns WHERE variant_of = ?1 OR duplicate_of = ?1) AS parent, "
    "(SELECT community_id FROM patterns WHERE canonical_hash = ?2 AND source_language = ?4 "
    "AND sponsor_key = ?3 AND status IN ('active', 'archived') AND community_id <> ?1 LIMIT 1) AS clash"
)


async def correct_pattern(
    db: Database, community_id: str, request: CorrectRequest, now: str
) -> dict[str, Any]:
    """Change a published pattern's sponsor or category under the submission gates, and log it."""
    row = await get_pattern(db, community_id)
    if row["status"] not in ("active", "archived"):
        raise invalid_state("Only a published pattern can be corrected.")
    fields = request.model_fields_set
    sponsor = request.sponsor if "sponsor" in fields else row["sponsor"]
    category = request.category.value if request.category else row["category"]
    language = row["source_language"]
    aliases = json.loads(row["sponsor_aliases"])
    reasons = gates.sponsor_category_reasons(
        sponsor,
        aliases,
        Category(category or Category.sponsor),
        Tier(row["tier"]),
        row["text_template"],
        language,
    )
    reasons += gates.sponsor_text_reasons(sponsor)
    if reasons:
        raise rejected(reasons)
    key, match = gates.sponsor_identity(sponsor, language)
    if (sponsor, key, category) == (row["sponsor"], row["sponsor_key"], row["category"]):
        return admin_pattern(row)
    if key != row["sponsor_key"]:
        checks = (
            await db.fetch_all(
                CORRECT_CHECKS_SQL, [community_id, row["canonical_hash"], key, language]
            )
        )[0]
        if checks["parent"] or row["variant_of"] or row["duplicate_of"]:
            raise invalid_state("A linked pattern keeps its sponsor; unlink it first.")
        if checks["clash"]:
            raise invalid_state(
                f"Pattern {checks['clash']} already holds this text for that sponsor."
            )
    params = [community_id, now, sponsor, key, match.value, category]
    try:
        results = await db.batch(
            [
                strikes.numbered(CORRECT_SQL, params),
                strikes.numbered(
                    strikes.log_upsert("community_id = ?1 AND status = 'active'"), params
                ),
                (GET_SQL, [community_id]),
            ]
        )
    except IntegrityViolation:
        raise invalid_state("Another pattern holds this text for that sponsor.") from None
    return _last_row(results)


async def archive_show(db: Database, show_hash: str, archived: bool, now: str) -> dict[str, Any]:
    if archived:
        update = (
            "UPDATE patterns SET status = 'archived' WHERE show_hash = ?1 AND status = 'active'"
        )
    else:
        update = (
            "UPDATE patterns SET status = 'active', variant_of = CASE WHEN EXISTS "  # noqa: S608 - interpolates fixed predicates only
            "(SELECT 1 FROM patterns v WHERE v.community_id = patterns.variant_of AND v.status = 'active') "
            "THEN variant_of END WHERE show_hash = ?1 AND status = 'archived' AND removal_reason IS NULL AND "
            + refusals.republishable()
            + " AND "
            + refusals.not_banned("patterns.submitter_id", "patterns.ip_hash")
        )
    results = await db.batch(
        [
            (
                "UPDATE shows SET archived_at = ?2 WHERE show_hash = ?1 RETURNING show_hash",
                [show_hash, now if archived else None],
            ),
            (update, [show_hash]),
        ]
    )
    if not results[0].rows:
        raise not_found("show")
    return {"show_hash": show_hash, "archived": archived, "changed": results[1].changes}


async def link_pattern(
    db: Database, community_id: str, request: LinkRequest, now: str
) -> dict[str, Any]:
    found = {
        r["community_id"]: r
        for r in await db.fetch_all(LINK_ROWS_SQL, [community_id, request.target])
    }
    if community_id not in found or request.target not in found:
        raise not_found()
    row, target = found[community_id], found[request.target]
    noun = request.kind.value
    if target["community_id"] == community_id or (
        (row["sponsor_key"], row["source_language"])
        != (target["sponsor_key"], target["source_language"])
    ):
        raise invalid_state(f"A {noun} needs the same sponsor and language.")
    allowed = LINK_ALLOWED
    if request.remove_duplicate:
        allowed += " AND status = 'active' AND locked = 0"
    statements: list[Statement] = [
        (LINK_SQL[noun] + allowed + " RETURNING community_id", [community_id, request.target])
    ]
    if request.remove_duplicate:
        statements += [
            (
                "UPDATE patterns SET status = 'removed', removal_reason = 'duplicate', removed_at = ?3 "  # noqa: S608 - interpolates a fixed predicate only
                "WHERE community_id = ?1 AND duplicate_of = ?2 AND status = 'active' AND locked = 0"
                + LINK_ALLOWED,
                [community_id, request.target, now],
            ),
            strikes.numbered(strikes.log_remove("community_id = ?1"), [community_id, now]),
        ]
    if noun == "variant":
        statements.append(strikes.numbered(LOG_PUBLISHED_SQL, [community_id, now]))
    results = await db.batch([*statements, (GET_SQL, [community_id])])
    if not results[0].rows:
        raise invalid_state(
            "The target must be active and a duplicate removal must be unlocked and active."
        )
    return _last_row(results)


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


# ?1 cursor ('' for the first page), ?2 limit, ?3 shadowbanned filter when given. The page is cut
# first, so the counts run for that page only, each from an index on its submitter.
def submitters_sql(filtered: bool) -> str:
    flag = " AND shadowbanned = ?3" if filtered else ""
    return (
        "SELECT s.public_id, s.role, s.shadowbanned, s.shadowbanned_at, s.first_seen, "  # noqa: S608 - interpolates a fixed constant only, never input
        "(SELECT count(*) FROM patterns p WHERE p.submitter_id = s.public_id AND p.status = 'active') "
        "AS active, "
        "(SELECT count(*) FROM patterns p WHERE p.submitter_id = s.public_id AND p.status = 'hidden') "
        "AS hidden, "
        "(SELECT count(*) FROM patterns p WHERE p.submitter_id = s.public_id AND p.status = 'removed') "
        "AS removed, "
        "(SELECT count(*) FROM patterns p WHERE p.submitter_id = s.public_id AND p.status = 'archived') "
        "AS archived, "
        "(SELECT count(*) FROM votes v WHERE v.submitter_id = s.public_id) AS votes_cast "
        "FROM (SELECT public_id, role, shadowbanned, shadowbanned_at, first_seen FROM submitters "
        f"WHERE public_id > ?1{flag} ORDER BY public_id LIMIT ?2) s ORDER BY s.public_id"
    )


async def list_submitters(
    db: Database, shadowbanned: bool | None, after: str | None, limit: int
) -> dict[str, Any]:
    params: list[Any] = [after or "", limit + 1]
    if shadowbanned is not None:
        params.append(int(shadowbanned))
    rows = await db.fetch_all(submitters_sql(shadowbanned is not None), params)
    page, next_after = paged(rows, limit, "public_id")
    return {
        "submitters": [
            {
                "public_id": r["public_id"],
                "role": r["role"],
                "shadowbanned": bool(r["shadowbanned"]),
                "shadowbanned_at": r["shadowbanned_at"],
                "first_seen": r["first_seen"],
                "submissions": {k: r[k] for k in ("active", "hidden", "removed", "archived")},
                "votes_cast": r["votes_cast"],
            }
            for r in page
        ],
        "next_after": next_after,
    }
