"""
Shadowban and unban for a submitter or an IP hash. Writes keep succeeding but are stored
hidden and never count; `purge` hides what was published, `restore` publishes it back.
"""

from dataclasses import dataclass
from typing import Literal

from app.api.errors import not_found
from app.core.database import Database, Statement
from app.models.admin import ShadowbanRequest, ShadowbanResponse
from app.services import refusals, strikes
from app.services.limits import settings_value

Actor = Literal["submitter_id", "ip_hash"]

# ?1 actor value, ?2 now. The threshold is read inside the statements, so a ban is one round trip.
THRESHOLD = settings_value("strike_threshold")
THEIR_PATTERNS = "(SELECT community_id FROM votes WHERE {col} = ?1)"
# A removal made only of the banned actor's strikes is undone once they stop counting.
UNDO_STRIKE_PREDICATE = (
    f"status = 'removed' AND removal_reason = 'strikes' AND counted_strikes < {THRESHOLD} "
    f"AND {refusals.republishable()} "
    f"AND {refusals.not_banned('patterns.submitter_id', 'patterns.ip_hash')} "
    f"AND community_id IN {THEIR_PATTERNS}"
)
# Published again where a fresh submission of the same text would be accepted; one per text.
RESTORABLE = (
    "{col} = ?1 AND status = 'hidden' AND community_id = ("  # noqa: S608 - interpolates fixed constants only, never input
    "SELECT MIN(r.community_id) FROM patterns r WHERE r.{col} = ?1 AND r.status = 'hidden' "
    "AND r.removed_at IS NULL AND r.other_hash IS NOT NULL AND "
    + refusals.not_banned("r.submitter_id", "r.ip_hash")
    + " "
    "AND r.canonical_hash = patterns.canonical_hash AND r.source_language = patterns.source_language "
    "AND r.sponsor_key = patterns.sponsor_key) "
    f"AND {refusals.republishable()} "
    f"AND {refusals.not_banned('patterns.submitter_id', 'patterns.ip_hash')} "
    "AND patterns.removed_at IS NULL"
)
# A row just published keeps its variant link only when the parent is published too.
UNLINK_ORPHANS = (
    "UPDATE patterns SET variant_of = NULL WHERE variant_of IS NOT NULL AND status = 'active' "  # noqa: S608 - interpolates a fixed predicate only
    "AND (community_id IN (SELECT community_id FROM changes WHERE op = 'upsert' AND changed_at = ?2) "
    f"OR (tier = 'show' AND ({{col}} = ?1 OR community_id IN {THEIR_PATTERNS}))) AND NOT EXISTS "
    "(SELECT 1 FROM patterns v WHERE v.community_id = patterns.variant_of AND v.status = 'active')"
)
UNHIDE_VOTES = (
    "UPDATE votes SET hidden = 0, hidden_at = NULL WHERE {col} = ?1 AND hidden = 1 AND "  # noqa: S608 - interpolates fixed constants only, never input
    + refusals.not_banned("votes.submitter_id", "votes.ip_hash")
)


@dataclass(frozen=True)
class Outcome:
    purged: int
    restored: int


def _sql(template: str, col: Actor) -> str:
    return template.replace("{col}", col)


def _ban(col: Actor, ident: str, now: str, purge: bool) -> tuple[list[Statement], dict[str, int]]:
    stamp: Statement
    if col == "submitter_id":
        stamp = (
            "UPDATE submitters SET shadowbanned = 1, shadowbanned_at = ?2 WHERE public_id = ?1",
            [ident, now],
        )
    else:
        stamp = ("INSERT OR IGNORE INTO ip_bans (ip_hash, banned_at) VALUES (?1, ?2)", [ident, now])
    undo = _sql(UNDO_STRIKE_PREDICATE, col)
    sql = [
        *strikes.reconcile(_sql(THEIR_PATTERNS, col)),
        strikes.log_upsert(undo),
        "UPDATE patterns SET status = 'active', removal_reason = NULL, removed_at = NULL WHERE "  # noqa: S608 - interpolates fixed constants only, never input
        + undo
        + " RETURNING community_id",
        _sql(UNLINK_ORPHANS, col),
    ]
    positions = {"restored": len(sql) - 2}
    if purge:
        sql += [
            strikes.log_change("remove", f"{col} = ?1 AND status = 'active'"),
            "UPDATE patterns SET status = 'hidden', removal_reason = 'abuse', hidden_at = ?2 "  # noqa: S608 - interpolates fixed constants only, never input
            f"WHERE {col} = ?1 AND status = 'active' RETURNING community_id",
        ]
        positions["purged"] = len(sql) - 1
    params = [ident, now]
    return [stamp, *[strikes.numbered(q, params) for q in sql]], positions


def _unban(
    col: Actor, ident: str, now: str, restore: bool
) -> tuple[list[Statement], dict[str, int]]:
    stamp: Statement
    if col == "submitter_id":
        stamp = (
            "UPDATE submitters SET shadowbanned = 0, shadowbanned_at = NULL WHERE public_id = ?1",
            [ident],
        )
    else:
        stamp = ("DELETE FROM ip_bans WHERE ip_hash = ?1", [ident])
    sql: list[str] = []
    positions: dict[str, int] = {}
    if restore:
        restorable = _sql(RESTORABLE, col)
        sql += [
            _sql(UNHIDE_VOTES, col),
            strikes.log_upsert(restorable),
            "UPDATE patterns SET status = 'active', removal_reason = NULL, hidden_at = NULL WHERE "  # noqa: S608 - interpolates fixed constants only, never input
            + restorable
            + " RETURNING community_id",
        ]
        positions["restored"] = len(sql) - 1
        sql.append(_sql(UNLINK_ORPHANS, col))
    theirs = _sql(THEIR_PATTERNS, col)
    removed_now = f"removal_reason = 'strikes' AND removed_at = ?2 AND community_id IN {theirs}"
    sql += [
        *strikes.reconcile(theirs),
        strikes.strike_removal(theirs, THRESHOLD),
        strikes.log_remove(removed_now),
    ]
    params = [ident, now]
    return [stamp, *[strikes.numbered(q, params) for q in sql]], positions


async def apply(
    db: Database, col: Actor, ident: str, request: ShadowbanRequest, now: str
) -> ShadowbanResponse:
    """Ban or unban in one batch; the first statement stamps the actor, 404 when a submitter is unknown."""
    if request.banned:
        statements, positions = _ban(col, ident, now, request.purge)
    else:
        statements, positions = _unban(col, ident, now, request.restore)
    results = await db.batch(statements)
    if col == "submitter_id" and not results[0].changes:
        raise not_found("submitter")
    return ShadowbanResponse(
        shadowbanned=request.banned,
        purged=len(results[positions["purged"] + 1].rows) if "purged" in positions else 0,
        restored=len(results[positions["restored"] + 1].rows) if "restored" in positions else 0,
    )
