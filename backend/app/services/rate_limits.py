"""
Daily caps per submitter and per IP hash. See docs/design.md, "Decision: abuse limits".

Each cap is one conditional upsert on `rate_counters` that returns a row only
when it counted, so the database enforces the cap even under concurrency.
A refused request can leave the first scope charged when the second is over.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.core.database import Database
from app.models.common import RateKind, RateScope
from app.services.limits import Limits

CHARGE_SQL = (
    "INSERT INTO rate_counters (key, window, count) SELECT ?1, ?2, 1 WHERE ?3 > 0 "
    "ON CONFLICT (key, window) DO UPDATE SET count = count + 1 WHERE count < ?3 "
    "RETURNING count"
)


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
    """Count one write against both scopes; return the refusal for the first scope over its cap."""
    window = window_of(now)
    midnight = (now.astimezone(UTC) + timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    submitter_cap, ip_cap = caps(limits, kind)
    for scope, ident, cap in (
        (RateScope.submitter, public_id, submitter_cap),
        (RateScope.ip_hash, ip_hash, ip_cap),
    ):
        rows = await db.fetch_all(CHARGE_SQL, [f"{kind}:{scope}:{ident}", window, cap])
        if not rows:
            return Refusal(
                kind, scope, cap, midnight, max(1, int((midnight - now).total_seconds()))
            )
    return None
