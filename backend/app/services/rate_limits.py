"""
Daily caps per submitter and per IP hash, and the per-network attempt counter. Both write
counters charge in one statement, so a write counts against both scopes or neither.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.core.database import Database, Row
from app.models.common import RateKind, RateScope
from app.services.limits import LIMIT_COLUMNS, Limits, limits_from_row, settings_value
from app.utils.clock import day_window

# ?1 submitter key, ?2 IP key, ?3 window, ?4 submitter cap, ?5 IP cap. The WHERE
# runs once before any row is written, so one over-cap scope charges neither.
CHARGE_SQL = (
    "INSERT INTO rate_counters (key, window, count) "
    "SELECT k, ?3, 1 FROM (SELECT ?1 AS k UNION ALL SELECT ?2) "
    "WHERE ?4 > 0 AND ?5 > 0 AND NOT EXISTS ("
    "SELECT 1 FROM rate_counters WHERE window = ?3 AND "
    "((key = ?1 AND count >= ?4) OR (key = ?2 AND count >= ?5))) "
    "ON CONFLICT (key, window) DO UPDATE SET count = count + 1 "
    "RETURNING count"
)
COUNTS_SQL = "SELECT key, count FROM rate_counters WHERE window = ?1 AND key IN (?2, ?3)"


@dataclass(frozen=True)
class Refusal:
    kind: RateKind
    scope: RateScope
    limit: int
    retry_at: datetime
    retry_after: int


def caps(limits: Limits, kind: RateKind) -> tuple[int, int]:
    """The (per submitter, per IP hash) caps for a kind."""
    if kind == RateKind.submissions:
        return limits.cap_submissions_per_submitter, limits.cap_submissions_per_ip_hash
    return limits.cap_votes_per_submitter, limits.cap_votes_per_ip_hash


def counter_keys(kind: RateKind, public_id: str, ip_hash: str) -> tuple[str, str]:
    """The submitter and IP hash counter keys of a kind."""
    return (
        f"{kind}:{RateScope.submitter}:{public_id}",
        f"{kind}:{RateScope.ip_hash}:{ip_hash}",
    )


def attempt_key(ip_hash: str) -> str:
    """The per-network attempt counter key."""
    return f"{RateKind.attempts}:{RateScope.ip_hash}:{ip_hash}"


def over_cap(
    kind: RateKind, limits: Limits, now: datetime, submitter_count: int | None, ip_count: int | None
) -> Refusal | None:
    """The refusal when today's counts leave no room for one more write, else None."""
    submitter_cap, ip_cap = caps(limits, kind)
    if submitter_cap <= 0 or (submitter_count or 0) >= submitter_cap:
        return refusal_until_midnight(kind, RateScope.submitter, submitter_cap, now)
    if ip_cap <= 0 or (ip_count or 0) >= ip_cap:
        return refusal_until_midnight(kind, RateScope.ip_hash, ip_cap, now)
    return None


async def charge(
    db: Database, kind: RateKind, public_id: str, ip_hash: str, now: datetime, limits: Limits
) -> Refusal | None:
    """Count one write against both scopes; return the refusal naming the scope that is over."""
    window = day_window(now)
    submitter_cap, ip_cap = caps(limits, kind)
    submitter_key, ip_key = counter_keys(kind, public_id, ip_hash)
    rows = await db.fetch_all(CHARGE_SQL, [submitter_key, ip_key, window, submitter_cap, ip_cap])
    if rows:
        return None
    counts = {
        r["key"]: r["count"]
        for r in await db.fetch_all(COUNTS_SQL, [window, submitter_key, ip_key])
    }
    refusal = over_cap(kind, limits, now, counts.get(submitter_key), counts.get(ip_key))
    return refusal or refusal_until_midnight(kind, RateScope.ip_hash, ip_cap, now)


# ?1 key, ?2 window. Counts one event and returns the new count.
BUMP_SQL = (
    "INSERT INTO rate_counters (key, window, count) VALUES (?1, ?2, 1) "
    "ON CONFLICT (key, window) DO UPDATE SET count = count + 1 RETURNING count"
)
ATTEMPT_CAP_SQL = BUMP_SQL + ", " + settings_value("cap_attempts_per_ip_hash") + " AS cap"


async def bump(db: Database, key: str, window: str, sql: str = BUMP_SQL) -> Row:
    """Count one event under `key` for the window; the row holds the new `count`."""
    return (await db.fetch_all(sql, [key, window]))[0]


async def charge_attempt(db: Database, ip_hash: str, now: datetime) -> Refusal | None:
    """Count one write request from a network before any gate; refuse it over the cap."""
    row = await bump(db, attempt_key(ip_hash), day_window(now), ATTEMPT_CAP_SQL)
    count, cap = int(row["count"]), int(row["cap"])
    if count <= cap:
        return None
    return refusal_until_midnight(RateKind.attempts, RateScope.ip_hash, cap, now)


def refusal_until_midnight(kind: RateKind, scope: RateScope, cap: int, now: datetime) -> Refusal:
    midnight = (now.astimezone(UTC) + timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    return Refusal(kind, scope, cap, midnight, max(1, int((midnight - now).total_seconds())))


# ?1 window, ?2 to ?6 the five counter keys of `quota_keys`. Read-only: no counter or submitter row is made.
# One row per counter found, or one row with a NULL key when there is none, so the settings always come back.
QUOTA_SQL = (
    "SELECT c.key AS key, c.count AS count, "  # noqa: S608 - interpolates fixed constants only, never input
    + LIMIT_COLUMNS
    + " FROM (SELECT 1) LEFT JOIN rate_counters c ON c.window = ?1 AND c.key IN (?2, ?3, ?4, ?5, ?6)"
)


def quota_keys(public_id: str, ip_hash: str) -> list[tuple[RateKind, RateScope, str]]:
    """Every counter that can refuse the caller's writes, in the order the quota lists them."""
    keys = []
    for kind in (RateKind.submissions, RateKind.votes):
        submitter_key, ip_key = counter_keys(kind, public_id, ip_hash)
        keys += [(kind, RateScope.submitter, submitter_key), (kind, RateScope.ip_hash, ip_key)]
    keys.append((RateKind.attempts, RateScope.ip_hash, attempt_key(ip_hash)))
    return keys


def cap_of(limits: Limits, kind: RateKind, scope: RateScope) -> int:
    """The cap of one (kind, scope) counter."""
    if kind == RateKind.attempts:
        return limits.cap_attempts_per_ip_hash
    return caps(limits, kind)[0 if scope == RateScope.submitter else 1]


async def quota(
    db: Database, public_id: str, ip_hash: str, now: datetime
) -> list[dict[str, object]]:
    """Today's cap, use and remaining room per limit, and when the window resets (UTC midnight)."""
    window = day_window(now)
    keys = quota_keys(public_id, ip_hash)
    rows = await db.fetch_all(QUOTA_SQL, [window, *[k for _, _, k in keys]])
    limits = limits_from_row(rows[0])
    counts = {r["key"]: int(r["count"]) for r in rows if r["key"] is not None}
    resets_at = datetime.fromisoformat(window).replace(tzinfo=UTC) + timedelta(days=1)
    out: list[dict[str, object]] = []
    for kind, scope, key in keys:
        cap, used = cap_of(limits, kind, scope), counts.get(key, 0)
        out.append(
            {
                "kind": kind,
                "scope": scope,
                "limit": cap,
                "used": used,
                "remaining": max(cap - used, 0),
                "resets_at": resets_at,
            }
        )
    return out
