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


# A downvote that can count: visible, not void, from a submitter and network that are not banned.
_ELIGIBLE = (
    "{a}.value = 'down' AND {a}.hidden = 0 AND {a}.void = 0 "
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


def other_strikes(p: str) -> str:
    """Counted strikes on pattern alias `p` from networks other than its owner's (pattern and vote)."""
    return (
        f"(SELECT COUNT(*) FROM votes x WHERE x.community_id = {p}.community_id "  # noqa: S608 - the alias is a fixed constant
        f"AND x.counted = 1 AND x.hidden = 0 AND x.ip_hash <> COALESCE({p}.ip_hash, '') "
        f"AND x.ip_hash NOT IN (SELECT w.ip_hash FROM votes w WHERE w.community_id = {p}.community_id "
        f"AND w.submitter_id = {p}.submitter_id))"
    )


def struck_floor(threshold: str) -> str:
    """Recorded strikes at which a withdrawal counts as dodging a removal: one short of it."""
    return f"MAX(1, {threshold} - 1)"


def struck_flag(threshold: str) -> str:
    """The value of withdrawn_struck: recorded strikes whose striker and network are not banned."""
    return (
        "CASE WHEN status = 'removed' AND removal_reason = 'withdrawn' AND "  # noqa: S608 - interpolates fixed constants only, never input
        "(SELECT COUNT(*) FROM withdrawal_strikes z WHERE z.community_id = patterns.community_id "
        "AND NOT EXISTS (SELECT 1 FROM submitters s WHERE s.public_id = z.submitter_id AND s.shadowbanned = 1) "
        "AND NOT EXISTS (SELECT 1 FROM ip_bans b WHERE b.ip_hash = z.ip_hash)) >= "
        + struck_floor(threshold)
        + " THEN 1 ELSE 0 END"
    )


def recount(scope: str, threshold: str, confirm: str = "") -> str:
    """Recount the counters of the patterns in the scope; an upvote is one per network."""
    return (
        "UPDATE patterns SET "  # noqa: S608 - interpolates fixed constants only, never input
        "upvotes = (SELECT COUNT(DISTINCT v.ip_hash) FROM votes v WHERE v.community_id = patterns.community_id AND v.value = 'up' AND v.hidden = 0), "
        "downvotes = (SELECT COUNT(*) FROM votes v WHERE v.community_id = patterns.community_id AND v.value = 'down' AND v.hidden = 0), "
        "counted_strikes = (SELECT COUNT(*) FROM votes v WHERE v.community_id = patterns.community_id AND v.counted = 1 AND v.hidden = 0), "
        "withdrawn_struck = " + struck_flag(threshold) + confirm + " WHERE " + scope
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
    "?7",
    ", last_confirmed_at = CASE WHEN " + STALE_CONFIRM + " THEN ?6 ELSE last_confirmed_at END",
)
# The owner withdraws at once, banned or not; a hidden pattern is marked withdrawn the same way.
# open: a withdrawal made when counted strikes from other networks were within one of the removal
# threshold (at least one) keeps the text refused (withdrawn_struck), so an owner cannot dodge an
# imminent removal. Those strikes are recorded; only banning a striker or its network frees the
# text, and lifting the ban blocks it again. It stays 'withdrawn' to clients.
WITHDRAW = (
    "UPDATE patterns SET status = 'removed', removal_reason = 'withdrawn', removed_at = ?6, "
    "withdrawn_struck = 0 "
    "WHERE community_id = ?1 AND submitter_id = ?2 AND status = 'active' RETURNING community_id"
)
FORGET_STRIKES = (
    "DELETE FROM withdrawal_strikes WHERE community_id = ?1 AND EXISTS (SELECT 1 FROM patterns "
    "WHERE community_id = ?1 AND removal_reason = 'withdrawn' AND removed_at = ?6)"
)
RECORD_STRIKES = (
    "INSERT OR IGNORE INTO withdrawal_strikes (community_id, submitter_id, ip_hash) "  # noqa: S608 - interpolates fixed constants only, never input
    "SELECT x.community_id, x.submitter_id, x.ip_hash FROM votes x JOIN patterns patterns "
    "ON patterns.community_id = x.community_id WHERE patterns.community_id = ?1 "
    "AND patterns.submitter_id = ?2 AND patterns.status = 'removed' "
    "AND patterns.removal_reason = 'withdrawn' AND patterns.removed_at = ?6 "
    "AND x.counted = 1 AND x.hidden = 0 AND x.ip_hash <> COALESCE(patterns.ip_hash, '') "
    "AND x.ip_hash NOT IN (SELECT w.ip_hash FROM votes w WHERE w.community_id = patterns.community_id "
    "AND w.submitter_id = patterns.submitter_id) AND "
    + other_strikes("patterns")
    + " >= "
    + struck_floor("?7")
)
SET_STRUCK = (
    "UPDATE patterns SET withdrawn_struck = "  # noqa: S608 - interpolates fixed constants only, never input
    + struck_flag("?7")
    + " WHERE community_id = ?1 AND submitter_id = ?2 AND status = 'removed' AND removal_reason = 'withdrawn' "
    "AND removed_at = ?6"
)
WITHDRAW_HIDDEN = (
    "UPDATE patterns SET removal_reason = 'withdrawn', removed_at = ?6 "
    "WHERE community_id = ?1 AND submitter_id = ?2 AND status = 'hidden'"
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
    sql = [ENSURE_SUBMITTER, DELETE_VOTE if value == "undo" else UPSERT_VOTE]
    if value == "up":
        sql.append(LOG_CONFIRM)
    sql += [*settle(VOTE_SCOPE), RECOUNT]
    withdraw_at = strike_at = None
    if value == "down":
        if is_owner:
            sql.append(WITHDRAW)
            withdraw_at = len(sql) - 1
            sql += [FORGET_STRIKES, RECORD_STRIKES, SET_STRUCK]
            sql.append(WITHDRAW_HIDDEN)
        sql.append(STRIKE_REMOVAL)
        strike_at = len(sql) - 1
        sql.append(LOG_REMOVAL)
    return [numbered(s, params) for s in sql], withdraw_at, strike_at


def removed_in(results: list[Result], position: int | None) -> bool:
    return position is not None and bool(results[position].rows)
