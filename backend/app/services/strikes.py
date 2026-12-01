"""
Votes, strikes and removal. `counted` is derived from the other vote columns by statements
that never read another row's `counted`, so one strike per network holds in any order.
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
CONFIRM_WINDOW = "-1 day"  # an upvote refreshes the published confirmation at most this often
_PARAM = re.compile(r"\?(\d+)")


def numbered(sql: str, params: Params) -> Statement:
    """Bind only the parameters a statement names; sqlite and D1 count the highest index."""
    highest = max((int(m) for m in _PARAM.findall(sql)), default=0)
    return sql, list(params)[:highest]


# A downvote that can count: visible, not void, not the pattern owner's own, from a submitter and
# network that are not banned.
_ELIGIBLE = (
    "{a}.value = 'down' AND {a}.hidden = 0 AND {a}.void = 0 "
    "AND NOT EXISTS (SELECT 1 FROM patterns own WHERE own.community_id = {a}.community_id AND own.submitter_id = {a}.submitter_id) "
    "AND NOT EXISTS (SELECT 1 FROM submitters s WHERE s.public_id = {a}.submitter_id AND s.shadowbanned = 1) "
    "AND NOT EXISTS (SELECT 1 FROM ip_bans b WHERE b.ip_hash = {a}.ip_hash)"
)
# Of the eligible downvotes on one network, the lowest submitter ID counts.
_LOWEST = (
    "votes.submitter_id = (SELECT MIN(o.submitter_id) FROM votes o "  # noqa: S608 - interpolates fixed constants only, never input
    "WHERE o.community_id = votes.community_id AND o.ip_hash = votes.ip_hash AND "
    + _ELIGIBLE.format(a="o")
    + ")"
)
_SHOULD_COUNT = "(" + _ELIGIBLE.format(a="votes") + " AND " + _LOWEST + ")"


def settle(scope: str) -> list[str]:
    """Statements that make `counted` true for exactly the votes that should count in the scope."""
    return [
        f"UPDATE votes SET counted = 0 WHERE counted = 1 AND {scope} AND NOT {_SHOULD_COUNT}",  # noqa: S608 - interpolates fixed constants only, never input
        f"UPDATE votes SET counted = 1 WHERE counted = 0 AND {scope} AND {_SHOULD_COUNT}",  # noqa: S608 - interpolates fixed constants only, never input
    ]


# Counted strikes from networks other than the one recorded on the owner's submission.
OTHER_STRIKES = (
    "(SELECT COUNT(*) FROM votes x WHERE x.community_id = ?1 AND x.counted = 1 AND x.hidden = 0 "
    "AND x.ip_hash <> COALESCE((SELECT ip_hash FROM patterns WHERE community_id = ?1), ''))"
)


def recount(scope: str, confirm: str = "") -> str:
    """Recount the counters of the patterns in the scope; an upvote is one per network."""
    return (
        "UPDATE patterns SET "  # noqa: S608 - interpolates fixed constants only, never input
        "upvotes = (SELECT COUNT(DISTINCT v.ip_hash) FROM votes v WHERE v.community_id = patterns.community_id AND v.value = 'up' AND v.hidden = 0), "
        "downvotes = (SELECT COUNT(*) FROM votes v WHERE v.community_id = patterns.community_id AND v.value = 'down' AND v.hidden = 0), "
        "counted_strikes = (SELECT COUNT(*) FROM votes v WHERE v.community_id = patterns.community_id AND v.counted = 1 AND v.hidden = 0)"
        + confirm
        + " WHERE "
        + scope
    )


VOTE_SCOPE = "votes.community_id = ?1"
UPSERT_VOTE = (
    "INSERT INTO votes (community_id, submitter_id, ip_hash, value, reason, counted, hidden, void, "  # noqa: S608 - interpolates fixed constants only, never input
    "created_at, hidden_at) VALUES (?1, ?2, ?3, ?4, ?5, 0, "
    "CASE WHEN " + BANNED + " THEN 1 ELSE 0 END, "
    "CASE WHEN ?4 = 'down' AND ((SELECT locked FROM patterns WHERE community_id = ?1) = 1 "
    "OR (SELECT status FROM patterns WHERE community_id = ?1) <> 'active') THEN 1 ELSE 0 END, "
    "?6, CASE WHEN " + BANNED + " THEN ?6 END) "
    "ON CONFLICT (community_id, submitter_id) DO UPDATE SET ip_hash = excluded.ip_hash, "
    "value = excluded.value, reason = excluded.reason, hidden = excluded.hidden, "
    "void = excluded.void, created_at = excluded.created_at, hidden_at = excluded.hidden_at"
)
DELETE_VOTE = "DELETE FROM votes WHERE community_id = ?1 AND submitter_id = ?2"
# A visible upvote on an active pattern whose published confirmation is over a day old.
STALE_CONFIRM = (
    "status = 'active' AND ?4 = 'up' AND NOT "
    + BANNED
    + " AND last_confirmed_at <= strftime('%Y-%m-%dT%H:%M:%SZ', ?6, '"
    + CONFIRM_WINDOW
    + "')"
)
LOG_CONFIRM = (
    "INSERT OR REPLACE INTO changes (op, community_id, changed_at) "  # noqa: S608 - interpolates fixed constants only, never input
    "SELECT 'upsert', community_id, ?6 FROM patterns WHERE community_id = ?1 AND tier <> 'show' AND "
    + STALE_CONFIRM
)
RECOUNT = recount(
    "community_id = ?1",
    ", last_confirmed_at = CASE WHEN " + STALE_CONFIRM + " THEN ?6 ELSE last_confirmed_at END",
)
# The owner's downvote withdraws the pattern, and a withdrawal always frees the text. It does not
# while counted strikes from other networks are within one of the removal threshold (at least
# one): the vote is then stored as an ordinary vote and the pattern waits for removal.
# open: this guard against an owner dodging an imminent removal is a proposal, not yet agreed.
WITHDRAW = (
    "UPDATE patterns SET status = 'removed', removal_reason = 'withdrawn', removed_at = ?6 "  # noqa: S608 - interpolates fixed constants only, never input
    "WHERE community_id = ?1 AND submitter_id = ?2 AND status = 'active' AND "
    + OTHER_STRIKES
    + " < MAX(1, ?7 - 1) RETURNING community_id"
)
WITHDRAW_HIDDEN = (
    "UPDATE patterns SET removal_reason = 'withdrawn', removed_at = ?6 "
    "WHERE community_id = ?1 AND submitter_id = ?2 AND status = 'hidden' RETURNING community_id"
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
) -> tuple[list[Statement], tuple[int, ...], int | None]:
    """The batch for one vote and the positions of the withdrawal and strike removal results."""
    params = [community_id, submitter, ip_hash, value, reason, now, threshold]
    sql = [ENSURE_SUBMITTER, DELETE_VOTE if value == "undo" else UPSERT_VOTE]
    if value == "up":
        sql.append(LOG_CONFIRM)
    sql += [*settle(VOTE_SCOPE), RECOUNT]
    withdraw_at: tuple[int, ...] = ()
    strike_at = None
    if value == "down":
        if is_owner:
            sql += [WITHDRAW, WITHDRAW_HIDDEN]
            withdraw_at = (len(sql) - 2, len(sql) - 1)
        sql.append(STRIKE_REMOVAL)
        strike_at = len(sql) - 1
        sql.append(LOG_REMOVAL)
    return [numbered(s, params) for s in sql], withdraw_at, strike_at


def removed_in(results: list[Result], position: int | tuple[int, ...] | None) -> bool:
    """Whether any statement at the position (or positions) returned a row."""
    if position is None:
        return False
    positions = (position,) if isinstance(position, int) else position
    return any(results[i].rows for i in positions)
