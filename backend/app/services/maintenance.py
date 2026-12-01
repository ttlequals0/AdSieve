"""
Scheduled cleanup, run by the Worker's cron triggers. See docs/design.md, "Decision: retention
and transparency" and "Decision: abuse limits".

Each task is one bounded batch per run, so it fits a cron invocation's CPU and query limits.
A backlog drains over the next runs.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.core.database import Database
from app.services import strikes
from app.services.limits import load_limits

RETENTION_CRON = "7 * * * *"
RATE_COUNTERS_CRON = "37 * * * *"
PATTERN_BATCH = 100
VOTE_BATCH = 500
RATE_COUNTER_BATCH = 1000

# ?1 cutoff, ?2 pattern limit, ?3 now, ?4 vote limit. The batch deletes the candidates' rows
# first and the patterns last, so every statement sees the same candidates.
CANDIDATES = (
    "(SELECT community_id FROM patterns WHERE status = 'hidden' AND hidden_at IS NOT NULL "
    "AND hidden_at < ?1 ORDER BY hidden_at, community_id LIMIT ?2)"
)
PURGE_HIDDEN = [
    # A deleted tombstone raises the compaction floor so an older cursor gets a 410.
    "UPDATE settings SET value = CAST(MAX(CAST(value AS INTEGER), "  # noqa: S608 - interpolates fixed constants only, never input
    f"(SELECT MAX(seq) FROM changes WHERE community_id IN {CANDIDATES})) AS TEXT), updated_at = ?3 "
    f"WHERE key = 'changes_floor' AND EXISTS (SELECT 1 FROM changes WHERE community_id IN {CANDIDATES})",
    f"DELETE FROM changes WHERE community_id IN {CANDIDATES}",  # noqa: S608 - interpolates fixed constants only, never input
    f"DELETE FROM votes WHERE community_id IN {CANDIDATES}",  # noqa: S608 - interpolates fixed constants only, never input
    f"UPDATE patterns SET variant_of = NULL WHERE variant_of IN {CANDIDATES}",  # noqa: S608 - interpolates fixed constants only, never input
    f"UPDATE patterns SET duplicate_of = NULL WHERE duplicate_of IN {CANDIDATES}",  # noqa: S608 - interpolates fixed constants only, never input
    f"DELETE FROM patterns WHERE community_id IN {CANDIDATES}",  # noqa: S608 - interpolates fixed constants only, never input
    "DELETE FROM votes WHERE (community_id, submitter_id) IN (SELECT community_id, submitter_id "
    "FROM votes WHERE hidden = 1 AND hidden_at IS NOT NULL AND hidden_at < ?1 "
    "ORDER BY hidden_at LIMIT ?4)",
    # A show known only through a deleted hidden pattern is forgotten with it.
    "DELETE FROM shows WHERE show_hash NOT IN (SELECT show_hash FROM patterns WHERE show_hash IS NOT NULL)",
]
PURGE_RATE_COUNTERS = (
    "DELETE FROM rate_counters WHERE (key, window) IN "
    "(SELECT key, window FROM rate_counters WHERE window < ?1 LIMIT ?2)"
)


@dataclass(frozen=True)
class PurgeResult:
    patterns: int
    votes: int


def _stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


async def purge_hidden(
    db: Database,
    now: datetime,
    *,
    pattern_limit: int = PATTERN_BATCH,
    vote_limit: int = VOTE_BATCH,
) -> PurgeResult:
    """Delete hidden patterns, their votes and hidden votes older than the retention period."""
    days = (await load_limits(db)).hidden_retention_days
    params = [_stamp(now - timedelta(days=days)), pattern_limit, _stamp(now), vote_limit]
    results = await db.batch([strikes.numbered(sql, params) for sql in PURGE_HIDDEN])
    return PurgeResult(patterns=results[5].changes, votes=results[2].changes + results[6].changes)


async def purge_rate_counters(
    db: Database, now: datetime, *, limit: int = RATE_COUNTER_BATCH
) -> int:
    """Delete counters from days before today (UTC); return how many went."""
    today = now.astimezone(UTC).strftime("%Y-%m-%d")
    results = await db.batch([(PURGE_RATE_COUNTERS, [today, limit])])
    return results[0].changes


TASKS: dict[str, Callable[[Database, datetime], Awaitable[object]]] = {
    RETENTION_CRON: purge_hidden,
    RATE_COUNTERS_CRON: purge_rate_counters,
}


async def run_scheduled(db: Database, cron: str, now: datetime) -> None:
    """Run the task registered for a cron expression in wrangler.toml."""
    task = TASKS.get(cron)
    if task is None:
        raise ValueError(f"no task is registered for the cron expression {cron!r}")
    await task(db, now)
