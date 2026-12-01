"""
Daily caps per submitter and per IP hash. See docs/design.md, "Decision: abuse limits".

Both counters charge in one statement, so a write counts against both scopes or
neither, and the database enforces the caps even under concurrency.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.core.database import Database
from app.models.common import RateKind, RateScope
from app.services.limits import Limits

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


def window_of(now: datetime) -> str:
    return now.astimezone(UTC).strftime("%Y-%m-%d")


def caps(limits: Limits, kind: RateKind) -> tuple[int, int]:
    """The (per submitter, per IP hash) caps for a kind."""
    if kind == RateKind.submissions:
        return limits.cap_submissions_per_submitter, limits.cap_submissions_per_ip_hash
    return limits.cap_votes_per_submitter, limits.cap_votes_per_ip_hash


async def charge(
    db: Database, kind: RateKind, public_id: str, ip_hash: str, now: datetime, limits: Limits
) -> Refusal | None:
    """Count one write against both scopes; return the refusal naming the scope that is over."""
    window = window_of(now)
    submitter_cap, ip_cap = caps(limits, kind)
    submitter_key, ip_key = (
        f"{kind}:{RateScope.submitter}:{public_id}",
        f"{kind}:{RateScope.ip_hash}:{ip_hash}",
    )
    rows = await db.fetch_all(CHARGE_SQL, [submitter_key, ip_key, window, submitter_cap, ip_cap])
    if rows:
        return None
    counts = {
        r["key"]: r["count"]
        for r in await db.fetch_all(COUNTS_SQL, [window, submitter_key, ip_key])
    }
    over_submitter = submitter_cap <= 0 or counts.get(submitter_key, 0) >= submitter_cap
    scope, cap = (
        (RateScope.submitter, submitter_cap) if over_submitter else (RateScope.ip_hash, ip_cap)
    )
    return refusal_until_midnight(kind, scope, cap, now)


# ?1 key, ?2 window, ?3 default cap. Always counts, and returns the count with the cap in force,
# so one query both charges and decides; a refused attempt stays counted.
ATTEMPT_SQL = (
    "INSERT INTO rate_counters (key, window, count) VALUES (?1, ?2, 1) "
    "ON CONFLICT (key, window) DO UPDATE SET count = count + 1 "
    "RETURNING count, COALESCE((SELECT CAST(value AS INTEGER) FROM settings "
    "WHERE key = 'cap_attempts_per_ip_hash'), ?3) AS cap"
)


async def charge_attempt(db: Database, ip_hash: str, now: datetime) -> Refusal | None:
    """Count one write request from a network before any gate; refuse it over the cap."""
    key = f"{RateKind.attempts}:{RateScope.ip_hash}:{ip_hash}"
    rows = await db.fetch_all(ATTEMPT_SQL, [key, window_of(now), Limits().cap_attempts_per_ip_hash])
    count, cap = int(rows[0]["count"]), int(rows[0]["cap"])
    if count <= cap:
        return None
    return refusal_until_midnight(RateKind.attempts, RateScope.ip_hash, cap, now)


def refusal_until_midnight(kind: RateKind, scope: RateScope, cap: int, now: datetime) -> Refusal:
    midnight = (now.astimezone(UTC) + timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    return Refusal(kind, scope, cap, midnight, max(1, int((midnight - now).total_seconds())))
