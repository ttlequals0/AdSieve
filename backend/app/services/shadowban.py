"""
Shadowban and unban for a submitter or an IP hash. See docs/design.md, "Decision: moderation".

A ban hides nothing the user can see: their writes keep succeeding, stored
hidden and never counted. `purge` hides what they already published; `restore`
on an unban publishes what was held back. Each action is one batch of set-based
statements, so it holds under concurrent votes. The actor column is one of two
constants, never user input.
"""

from dataclasses import dataclass
from typing import Literal

from app.api.errors import not_found
from app.core.database import Database, Statement
from app.models.admin import ShadowbanRequest, ShadowbanResponse
from app.services import strikes

Actor = Literal["submitter_id", "ip_hash"]

# ?1 actor value, ?2 now, ?3 strike threshold. Patterns an actor has a vote on.
THEIR_PATTERNS = "(SELECT community_id FROM votes WHERE {col} = ?1)"
RECOUNT = (
    "UPDATE patterns SET "
    "upvotes = (SELECT COUNT(*) FROM votes v WHERE v.community_id = patterns.community_id AND v.value = 'up' AND v.hidden = 0), "
    "downvotes = (SELECT COUNT(*) FROM votes v WHERE v.community_id = patterns.community_id AND v.value = 'down' AND v.hidden = 0), "
    "counted_strikes = (SELECT COUNT(*) FROM votes v WHERE v.community_id = patterns.community_id AND v.counted = 1 AND v.hidden = 0) "
    "WHERE community_id IN " + THEIR_PATTERNS
)
# A removal made only of the banned actor's strikes is undone once they stop counting.
UNDO_STRIKE_PREDICATE = (
    "status = 'removed' AND removal_reason = 'strikes' AND counted_strikes < ?3 "
    "AND community_id IN " + THEIR_PATTERNS
)
LOG_UPSERT_WHERE = (
    "INSERT OR REPLACE INTO changes (op, community_id, changed_at) "
    "SELECT 'upsert', community_id, ?2 FROM patterns WHERE tier <> 'show' AND "
)
# Published again where no other published pattern holds the same text; one per text.
RESTORABLE = (
    "{col} = ?1 AND status = 'hidden' AND community_id = ("
    "SELECT MIN(r.community_id) FROM patterns r WHERE r.{col} = ?1 AND r.status = 'hidden' "
    "AND r.canonical_hash = patterns.canonical_hash AND r.source_language = patterns.source_language "
    "AND r.sponsor_key = patterns.sponsor_key) "
    "AND NOT EXISTS (SELECT 1 FROM patterns q WHERE q.canonical_hash = patterns.canonical_hash "
    "AND q.source_language = patterns.source_language AND q.sponsor_key = patterns.sponsor_key "
    "AND q.status <> 'hidden') "
    "AND NOT EXISTS (SELECT 1 FROM submitters s WHERE s.public_id = patterns.submitter_id AND s.shadowbanned = 1) "
    "AND NOT EXISTS (SELECT 1 FROM ip_bans b WHERE b.ip_hash = patterns.ip_hash)"
)
# After an unban a downvote counts again if it passes the same tests as a fresh one.
RECOUNT_VOTES = (
    "UPDATE votes SET counted = 1 WHERE {col} = ?1 AND value = 'down' AND hidden = 0 AND counted = 0 "
    "AND (SELECT status FROM patterns WHERE community_id = votes.community_id) = 'active' "
    "AND (SELECT locked FROM patterns WHERE community_id = votes.community_id) = 0 "
    "AND NOT EXISTS (SELECT 1 FROM submitters s WHERE s.public_id = votes.submitter_id AND s.shadowbanned = 1) "
    "AND NOT EXISTS (SELECT 1 FROM ip_bans b WHERE b.ip_hash = votes.ip_hash) "
    "AND NOT EXISTS (SELECT 1 FROM votes o WHERE o.community_id = votes.community_id "
    "AND o.ip_hash = votes.ip_hash AND o.value = 'down' AND o.counted = 1 AND o.hidden = 0 "
    "AND o.submitter_id <> votes.submitter_id)"
)
STRIKE_REMOVAL = (
    "UPDATE patterns SET status = 'removed', removal_reason = 'strikes', removed_at = ?2 "
    "WHERE status = 'active' AND locked = 0 AND counted_strikes >= ?3 AND community_id IN "
    + THEIR_PATTERNS
)
LOG_STRIKE_REMOVAL = (
    "INSERT OR REPLACE INTO changes (op, community_id, changed_at) "
    "SELECT 'remove', community_id, ?2 FROM patterns WHERE status = 'removed' "
    "AND removal_reason = 'strikes' AND removed_at = ?2 AND tier <> 'show' AND community_id IN "
    + THEIR_PATTERNS
)


@dataclass(frozen=True)
class Outcome:
    purged: int
    restored: int


def _sql(template: str, col: Actor) -> str:
    return template.replace("{col}", col)


async def ensure_submitter(db: Database, public_id: str) -> None:
    row = await db.fetch_one("SELECT 1 AS found FROM submitters WHERE public_id = ?1", [public_id])
    if row is None:
        raise not_found("submitter")


def _ban(
    col: Actor, ident: str, now: str, threshold: int, purge: bool
) -> tuple[list[Statement], dict[str, int]]:
    stamp: Statement
    if col == "submitter_id":
        stamp = (
            "UPDATE submitters SET shadowbanned = 1, shadowbanned_at = ?2 WHERE public_id = ?1",
            [ident, now],
        )
    else:
        stamp = ("INSERT OR IGNORE INTO ip_bans (ip_hash, banned_at) VALUES (?1, ?2)", [ident, now])
    params = [ident, now, threshold]
    statements: list[Statement] = [
        stamp,
        strikes.numbered(
            _sql("UPDATE votes SET counted = 0 WHERE {col} = ?1 AND counted = 1", col), params
        ),
        strikes.numbered(_sql(RECOUNT, col), params),
        strikes.numbered(LOG_UPSERT_WHERE + _sql(UNDO_STRIKE_PREDICATE, col), params),
        strikes.numbered(
            "UPDATE patterns SET status = 'active', removal_reason = NULL, removed_at = NULL WHERE "
            + _sql(UNDO_STRIKE_PREDICATE, col)
            + " RETURNING community_id",
            params,
        ),
    ]
    positions = {"restored": len(statements) - 1}
    if purge:
        statements.append(
            strikes.numbered(
                "INSERT OR REPLACE INTO changes (op, community_id, changed_at) "
                f"SELECT 'remove', community_id, ?2 FROM patterns WHERE {col} = ?1 "
                "AND status = 'active' AND tier <> 'show'",
                params,
            )
        )
        statements.append(
            strikes.numbered(
                "UPDATE patterns SET status = 'hidden', removal_reason = 'abuse', hidden_at = ?2 "
                f"WHERE {col} = ?1 AND status = 'active' RETURNING community_id",
                params,
            )
        )
        positions["purged"] = len(statements) - 1
    return statements, positions


def _unban(
    col: Actor, ident: str, now: str, threshold: int, restore: bool
) -> tuple[list[Statement], dict[str, int]]:
    params = [ident, now, threshold]
    statements: list[Statement] = []
    if col == "submitter_id":
        statements.append(
            (
                "UPDATE submitters SET shadowbanned = 0, shadowbanned_at = NULL WHERE public_id = ?1",
                [ident],
            )
        )
    else:
        statements.append(("DELETE FROM ip_bans WHERE ip_hash = ?1", [ident]))
    positions: dict[str, int] = {}
    if restore:
        statements.append(
            strikes.numbered(
                _sql(
                    "UPDATE votes SET hidden = 0, hidden_at = NULL WHERE {col} = ?1 AND hidden = 1 "
                    "AND NOT EXISTS (SELECT 1 FROM submitters s WHERE s.public_id = votes.submitter_id AND s.shadowbanned = 1) "
                    "AND NOT EXISTS (SELECT 1 FROM ip_bans b WHERE b.ip_hash = votes.ip_hash)",
                    col,
                ),
                params,
            )
        )
        statements.append(strikes.numbered(LOG_UPSERT_WHERE + _sql(RESTORABLE, col), params))
        statements.append(
            strikes.numbered(
                "UPDATE patterns SET status = 'active', removal_reason = NULL, hidden_at = NULL WHERE "
                + _sql(RESTORABLE, col)
                + " RETURNING community_id",
                params,
            )
        )
        positions["restored"] = len(statements) - 1
    statements += [
        strikes.numbered(_sql(RECOUNT_VOTES, col), params),
        strikes.numbered(_sql(RECOUNT, col), params),
        strikes.numbered(_sql(STRIKE_REMOVAL, col), params),
        strikes.numbered(_sql(LOG_STRIKE_REMOVAL, col), params),
    ]
    return statements, positions


async def apply(
    db: Database,
    col: Actor,
    ident: str,
    request: ShadowbanRequest,
    now: str,
    threshold: int,
) -> ShadowbanResponse:
    if request.banned:
        statements, positions = _ban(col, ident, now, threshold, request.purge)
    else:
        statements, positions = _unban(col, ident, now, threshold, request.restore)
    results = await db.batch(statements)
    return ShadowbanResponse(
        shadowbanned=request.banned,
        purged=len(results[positions["purged"]].rows) if "purged" in positions else 0,
        restored=len(results[positions["restored"]].rows) if "restored" in positions else 0,
    )
