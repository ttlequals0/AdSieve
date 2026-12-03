"""
Votes, strikes and removal. `counted` is derived from the other vote columns by statements
that never read another row's `counted`, so one strike per network holds in any order.

One placeholder layout for every statement built here: ?1 the scope key (a pattern ID, or an
actor's submitter ID or IP hash), ?2 now, ?3 the strike threshold; a vote adds ?4 submitter,
?5 IP hash, ?6 value and ?7 reason.
"""

import re

from app.core.database import Params, Result, Statement
from app.services import refusals

# A shadowbanned submitter or banned IP hash: the write is stored hidden and never counts.
BANNED = refusals.banned("?4", "?5")
CONFIRM_WINDOW = "-1 day"  # an upvote refreshes the published confirmation at most this often
_PARAM = re.compile(r"\?(\d+)")


def numbered(sql: str, params: Params) -> Statement:
    """Bind only the parameters a statement names; sqlite and D1 count the highest index."""
    highest = max((int(m) for m in _PARAM.findall(sql)), default=0)
    return sql, list(params)[:highest]


def _eligible(a: str) -> str:
    """A downvote that can count: visible, not void, not the owner's, from an unbanned source."""
    return (
        f"{a}.value = 'down' AND {a}.hidden = 0 AND {a}.void = 0 "  # noqa: S608 - interpolates fixed constants only, never input
        f"AND NOT EXISTS (SELECT 1 FROM patterns own WHERE own.community_id = {a}.community_id AND own.submitter_id = {a}.submitter_id) "
        "AND " + refusals.not_banned(f"{a}.submitter_id", f"{a}.ip_hash")
    )


# Of the eligible downvotes on one network, the lowest submitter ID counts.
_LOWEST = (
    "votes.submitter_id = (SELECT MIN(o.submitter_id) FROM votes o "  # noqa: S608 - interpolates fixed constants only, never input
    "WHERE o.community_id = votes.community_id AND o.ip_hash = votes.ip_hash AND "
    + _eligible("o")
    + ")"
)
_SHOULD_COUNT = "(" + _eligible("votes") + " AND " + _LOWEST + ")"


def settle(scope: str) -> list[str]:
    """Statements that make `counted` true for exactly the votes that should count in the scope."""
    return [
        f"UPDATE votes SET counted = 0 WHERE counted = 1 AND {scope} AND NOT {_SHOULD_COUNT}",  # noqa: S608 - interpolates fixed constants only, never input
        f"UPDATE votes SET counted = 1 WHERE counted = 0 AND {scope} AND {_SHOULD_COUNT}",  # noqa: S608 - interpolates fixed constants only, never input
    ]


def recount(scope: str, confirm: str = "") -> str:
    """Recount the counters of the patterns in the scope; an upvote is one per network."""
    return (
        "UPDATE patterns SET (upvotes, downvotes, counted_strikes) = ("  # noqa: S608 - interpolates fixed constants only, never input
        "SELECT COUNT(DISTINCT CASE WHEN v.value = 'up' THEN v.ip_hash END), "
        "COALESCE(SUM(v.value = 'down'), 0), COALESCE(SUM(v.counted = 1), 0) FROM votes v "
        "WHERE v.community_id = patterns.community_id AND v.hidden = 0)"
        + confirm
        + " WHERE "
        + scope
    )


def reconcile(patterns: str, confirm: str = "") -> list[str]:
    """Settle and recount every pattern in `patterns`, an SQL list of community IDs."""
    return [
        *settle(f"votes.community_id IN {patterns}"),
        recount(f"patterns.community_id IN {patterns}", confirm),
    ]


def log_change(op: str, where: str) -> str:
    """One change row per pattern, stamped ?2; show-tier patterns are never logged."""
    return (
        "INSERT OR REPLACE INTO changes (op, community_id, changed_at) "  # noqa: S608 - interpolates fixed constants only, never input
        f"SELECT '{op}', community_id, ?2 FROM patterns WHERE tier <> 'show' AND {where}"
    )


def log_upsert(where: str) -> str:
    return log_change("upsert", where)


# One remove row per removal, whichever request (or admin) got there first.
UNLOGGED_REMOVAL = "COALESCE((SELECT op FROM changes c WHERE c.community_id = patterns.community_id), '') <> 'remove'"


def log_remove(where: str) -> str:
    return log_change("remove", f"status = 'removed' AND {UNLOGGED_REMOVAL} AND {where}")


def strike_removal(patterns: str, threshold: str = "?3") -> str:
    """Remove the unlocked active patterns in `patterns` whose counted strikes reach `threshold`."""
    return (
        "UPDATE patterns SET status = 'removed', removal_reason = 'strikes', removed_at = ?2 "  # noqa: S608 - interpolates fixed constants only, never input
        f"WHERE status = 'active' AND locked = 0 AND counted_strikes >= {threshold} AND community_id IN {patterns} "
        "RETURNING community_id"
    )


# Counted strikes from networks other than the one the pattern was written from. By network, not
# submitter as in _eligible: the withdrawal guard asks how many independent networks struck.
OTHER_STRIKES = (
    "(SELECT COUNT(*) FROM votes x WHERE x.community_id = ?1 AND x.counted = 1 AND x.hidden = 0 "
    "AND x.ip_hash <> COALESCE((SELECT ip_hash FROM patterns WHERE community_id = ?1), ''))"
)
THIS_PATTERN = "(SELECT ?1)"
UPSERT_VOTE = (
    "INSERT INTO votes (community_id, submitter_id, ip_hash, value, reason, counted, hidden, void, "  # noqa: S608 - interpolates fixed constants only, never input
    "created_at, hidden_at) VALUES (?1, ?4, ?5, ?6, ?7, 0, "
    "CASE WHEN " + BANNED + " THEN 1 ELSE 0 END, "
    "CASE WHEN ?6 = 'down' AND ((SELECT locked FROM patterns WHERE community_id = ?1) = 1 "
    "OR (SELECT status FROM patterns WHERE community_id = ?1) <> 'active') THEN 1 ELSE 0 END, "
    "?2, CASE WHEN " + BANNED + " THEN ?2 END) "
    "ON CONFLICT (community_id, submitter_id) DO UPDATE SET ip_hash = excluded.ip_hash, "
    "value = excluded.value, reason = excluded.reason, hidden = excluded.hidden, "
    "void = excluded.void, created_at = excluded.created_at, hidden_at = excluded.hidden_at"
)
DELETE_VOTE = "DELETE FROM votes WHERE community_id = ?1 AND submitter_id = ?4"
# A visible upvote on an active pattern whose published confirmation is over a day old.
STALE_CONFIRM = (
    "status = 'active' AND ?6 = 'up' AND NOT "
    + BANNED
    + " AND last_confirmed_at <= strftime('%Y-%m-%dT%H:%M:%SZ', ?2, '"
    + CONFIRM_WINDOW
    + "')"
)
LOG_CONFIRM = log_upsert("community_id = ?1 AND " + STALE_CONFIRM)
RECOUNT = recount(
    "community_id = ?1",
    ", last_confirmed_at = CASE WHEN " + STALE_CONFIRM + " THEN ?2 ELSE last_confirmed_at END",
)
# An owner's downvote withdraws the pattern and frees its text, unless counted strikes from other
# networks are already within one of the threshold; then it is an ordinary vote.
WITHDRAW = (
    "UPDATE patterns SET status = 'removed', removal_reason = 'withdrawn', removed_at = ?2 "  # noqa: S608 - interpolates fixed constants only, never input
    "WHERE community_id = ?1 AND submitter_id = ?4 AND status = 'active' AND "
    + OTHER_STRIKES
    + " < MAX(1, ?3 - 1) RETURNING community_id"
)
WITHDRAW_HIDDEN = (
    "UPDATE patterns SET removal_reason = 'withdrawn', removed_at = ?2 "
    "WHERE community_id = ?1 AND submitter_id = ?4 AND status = 'hidden' AND removal_reason IS NULL "
    "RETURNING community_id"
)
ENSURE_SUBMITTER = "INSERT OR IGNORE INTO submitters (public_id, first_seen) VALUES (?4, ?2)"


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
    params = [community_id, now, threshold, submitter, ip_hash, value, reason]
    sql = [ENSURE_SUBMITTER, DELETE_VOTE if value == "undo" else UPSERT_VOTE]
    if value == "up":
        sql.append(LOG_CONFIRM)
    sql += [*settle("votes.community_id = ?1"), RECOUNT]
    withdraw_at: tuple[int, ...] = ()
    strike_at = None
    if value == "down":
        if is_owner:
            sql += [WITHDRAW, WITHDRAW_HIDDEN]
            withdraw_at = (len(sql) - 2, len(sql) - 1)
        sql.append(strike_removal(THIS_PATTERN))
        strike_at = len(sql) - 1
        sql.append(log_remove("community_id = ?1"))
    return [numbered(s, params) for s in sql], withdraw_at, strike_at


def removed_in(results: list[Result], position: int | tuple[int, ...] | None) -> bool:
    """Whether any statement at the position (or positions) returned a row."""
    if position is None:
        return False
    positions = (position,) if isinstance(position, int) else position
    return any(results[i].rows for i in positions)
