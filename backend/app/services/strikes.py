"""
Votes, strikes and removal. See docs/design.md, "Decision: votes and strikes".

One vote is one batch that the database decides. A downvote's `counted` flag,
the vote counters, the removal and the change row are all computed in SQL from
the committed state, so two requests cannot both pass a check that only one
should. Counters are recounted from `votes` every time, never incremented.
"""

import re
from dataclasses import dataclass

from app.core.database import Params, Result, Statement

# ?1 pattern, ?2 submitter, ?3 IP hash, ?4 value, ?5 reason, ?6 now, ?7 strike threshold.
# A shadowbanned submitter or banned IP hash: the write is stored hidden and never counts.
BANNED = (
    "(EXISTS (SELECT 1 FROM submitters WHERE public_id = ?2 AND shadowbanned = 1) "
    "OR EXISTS (SELECT 1 FROM ip_bans WHERE ip_hash = ?3))"
)
_PARAM = re.compile(r"\?(\d+)")


def numbered(sql: str, params: Params) -> Statement:
    """Bind only the parameters a statement names; sqlite and D1 count the highest index."""
    highest = max(int(m) for m in _PARAM.findall(sql))
    return sql, list(params)[:highest]


UPSERT_VOTE = (
    "INSERT INTO votes (community_id, submitter_id, ip_hash, value, reason, counted, hidden, "
    "created_at, hidden_at) VALUES (?1, ?2, ?3, ?4, ?5, "
    "CASE WHEN ?4 = 'down' AND NOT " + BANNED + " "
    "AND (SELECT locked FROM patterns WHERE community_id = ?1) = 0 "
    "AND (SELECT status FROM patterns WHERE community_id = ?1) = 'active' "
    "AND NOT EXISTS (SELECT 1 FROM votes v WHERE v.community_id = ?1 AND v.ip_hash = ?3 "
    "AND v.value = 'down' AND v.counted = 1 AND v.hidden = 0 AND v.submitter_id <> ?2) "
    "THEN 1 ELSE 0 END, "
    "CASE WHEN " + BANNED + " THEN 1 ELSE 0 END, ?6, "
    "CASE WHEN " + BANNED + " THEN ?6 END) "
    "ON CONFLICT (community_id, submitter_id) DO UPDATE SET ip_hash = excluded.ip_hash, "
    "value = excluded.value, reason = excluded.reason, counted = excluded.counted, "
    "hidden = excluded.hidden, created_at = excluded.created_at, hidden_at = excluded.hidden_at"
)
DELETE_VOTE = "DELETE FROM votes WHERE community_id = ?1 AND submitter_id = ?2"
RECOUNT = (
    "UPDATE patterns SET "
    "upvotes = (SELECT COUNT(*) FROM votes WHERE community_id = ?1 AND value = 'up' AND hidden = 0), "
    "downvotes = (SELECT COUNT(*) FROM votes WHERE community_id = ?1 AND value = 'down' AND hidden = 0), "
    "counted_strikes = (SELECT COUNT(*) FROM votes WHERE community_id = ?1 AND counted = 1 AND hidden = 0), "
    "last_confirmed_at = CASE WHEN status = 'active' AND ?4 = 'up' AND NOT "
    + BANNED
    + " THEN ?6 ELSE last_confirmed_at END WHERE community_id = ?1"
)
WITHDRAW = (
    "UPDATE patterns SET status = 'removed', removal_reason = 'withdrawn', removed_at = ?6 "
    "WHERE community_id = ?1 AND submitter_id = ?2 AND status = 'active' AND NOT "
    + BANNED
    + " RETURNING community_id"
)
STRIKE_REMOVAL = (
    "UPDATE patterns SET status = 'removed', removal_reason = 'strikes', removed_at = ?6 "
    "WHERE community_id = ?1 AND status = 'active' AND locked = 0 AND counted_strikes >= ?7 "
    "RETURNING community_id"
)
# One remove row per removal, whichever request (or admin) got there first.
LOG_REMOVAL = (
    "INSERT OR REPLACE INTO changes (op, community_id, changed_at) "
    "SELECT 'remove', community_id, ?6 FROM patterns WHERE community_id = ?1 "
    "AND status = 'removed' AND tier <> 'show' "
    "AND COALESCE((SELECT op FROM changes WHERE community_id = ?1), '') <> 'remove'"
)
ENSURE_SUBMITTER = "INSERT OR IGNORE INTO submitters (public_id, first_seen) VALUES (?2, ?6)"


@dataclass(frozen=True)
class VoteOutcome:
    withdrawn: bool
    struck_out: bool


def vote_statements(
    community_id: str,
    submitter: str,
    ip_hash: str,
    value: str,
    reason: str | None,
    now: str,
    threshold: int,
    is_owner: bool,
) -> tuple[list[Statement], int | None, int | None]:
    """The batch for one vote and the positions of the withdrawal and strike removal results."""
    params = [community_id, submitter, ip_hash, value, reason, now, threshold]
    sql = [ENSURE_SUBMITTER, DELETE_VOTE if value == "undo" else UPSERT_VOTE, RECOUNT]
    withdraw_at = strike_at = None
    if value == "down":
        if is_owner:
            sql.append(WITHDRAW)
            withdraw_at = len(sql) - 1
        sql.append(STRIKE_REMOVAL)
        strike_at = len(sql) - 1
        sql.append(LOG_REMOVAL)
    return [numbered(s, params) for s in sql], withdraw_at, strike_at


def removed_in(results: list[Result], position: int | None) -> bool:
    return position is not None and bool(results[position].rows)
