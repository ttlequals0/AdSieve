"""
Cast, change or undo a vote. See docs/design.md, "Decision: votes and strikes".
"""

from datetime import datetime

from app.api.errors import not_found, rate_limited
from app.core.database import Database
from app.models.common import RateKind, VoteValue
from app.models.votes import VoteRequest, VoteResponse
from app.services import notifications as events
from app.services import rate_limits, strikes
from app.services.limits import LIMIT_COLUMNS, limits_from_row
from app.services.notifications import Notifier
from app.services.submit import Writer
from app.utils.clock import hour_window, iso

PATTERN_SQL = (
    "SELECT p.status, p.removal_reason, p.submitter_id, p.sponsor, p.source_language, "  # noqa: S608 - interpolates fixed constants only, never input
    + LIMIT_COLUMNS
    + " FROM (SELECT ?1 AS id) q LEFT JOIN patterns p ON p.community_id = q.id"
)


async def cast_vote(
    db: Database,
    community_id: str,
    request: VoteRequest,
    writer: Writer,
    *,
    now: datetime,
    notifier: Notifier,
) -> VoteResponse:
    row = (await db.fetch_all(PATTERN_SQL, [community_id]))[0]
    limits = limits_from_row(row)
    pattern = row if row["status"] is not None else None  # no such pattern otherwise
    owner = pattern is not None and pattern["submitter_id"] == writer.public_id
    # Taken-down and hidden patterns do not exist for anyone but a hidden pattern's own submitter.
    if (
        pattern is None
        or pattern["removal_reason"] == "takedown"
        or (pattern["status"] == "hidden" and not owner)
    ):
        raise not_found()
    refusal = await rate_limits.charge(
        db, RateKind.votes, writer.public_id, writer.ip_hash, now, limits
    )
    if refusal:
        raise rate_limited(refusal)
    value = request.vote.value
    statements, withdraw_at, strike_at = strikes.vote_statements(
        community_id,
        writer.public_id,
        writer.ip_hash,
        value,
        request.reason.value if request.reason else None,
        iso(now),
        limits.strike_threshold,
        owner,
    )
    results = await db.batch(statements)
    if strikes.removed_in(results, strike_at) and notifier.enabled:
        notifier.schedule(
            events.notify_limited(
                db,
                notifier,
                events.EVENT_REMOVED,
                {
                    "pattern_id": community_id,
                    "sponsor": pattern["sponsor"] or "",
                    "language": pattern["source_language"],
                    "reason": "strikes",
                    "strikes": limits.strike_threshold,
                },
                hour_window(now),
            )
        )
    return VoteResponse(
        community_id=community_id,
        vote=request.vote,
        withdrawn=owner
        and request.vote == VoteValue.down
        and strikes.removed_in(results, withdraw_at),
    )
