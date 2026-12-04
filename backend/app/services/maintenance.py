"""
Scheduled cleanup on the Worker's cron triggers. Each task is one bounded batch per run, so it
fits the invocation limits; a backlog drains over later runs.
"""

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.core.database import Database, Row, Statement
from app.models.common import VARIANT_CAP
from app.services import strikes, variants
from app.services.limits import settings_value
from app.utils.clock import day_window, iso

RETENTION_CRON = "7 * * * *"
RATE_COUNTERS_CRON = "37 * * * *"
VARIANT_CAP_CRON = "47 */6 * * *"
VARIANT_REPAIR_BATCH = 50
PATTERN_BATCH = 100
VOTE_BATCH = 500
RATE_COUNTER_BATCH = 1000

# ?1 now, ?2 pattern limit, ?3 vote limit. The batch deletes the candidates' rows first and the
# patterns last, so every statement sees the same candidates.
CUTOFF = f"strftime('%Y-%m-%dT%H:%M:%SZ', ?1, '-' || {settings_value('hidden_retention_days')} || ' days')"
CANDIDATES = (
    "(SELECT community_id FROM patterns WHERE status = 'hidden' AND hidden_at IS NOT NULL "  # noqa: S608 - interpolates fixed constants only, never input
    f"AND hidden_at < {CUTOFF} ORDER BY hidden_at, community_id LIMIT ?2)"
)
# A deleted tombstone raises the compaction floor so an older cursor gets a 410. The show sweep
# runs right after the pattern delete and only when that deleted something.
_PURGE_STEPS = {
    "floor": (
        "UPDATE settings SET value = CAST(MAX(CAST(value AS INTEGER), "  # noqa: S608 - interpolates fixed constants only, never input
        f"(SELECT MAX(seq) FROM changes WHERE community_id IN {CANDIDATES})) AS TEXT), updated_at = ?1 "
        f"WHERE key = 'changes_floor' AND EXISTS (SELECT 1 FROM changes WHERE community_id IN {CANDIDATES})"
    ),
    "changes": f"DELETE FROM changes WHERE community_id IN {CANDIDATES}",  # noqa: S608 - interpolates fixed constants only, never input
    "votes": f"DELETE FROM votes WHERE community_id IN {CANDIDATES}",  # noqa: S608 - interpolates fixed constants only, never input
    "variant_links": f"UPDATE patterns SET variant_of = NULL WHERE variant_of IN {CANDIDATES}",  # noqa: S608 - interpolates fixed constants only, never input
    "duplicate_links": f"UPDATE patterns SET duplicate_of = NULL WHERE duplicate_of IN {CANDIDATES}",  # noqa: S608 - interpolates fixed constants only, never input
    "expired_votes": (
        "DELETE FROM votes WHERE (community_id, submitter_id) IN (SELECT community_id, submitter_id "  # noqa: S608 - interpolates fixed constants only, never input
        f"FROM votes WHERE hidden = 1 AND hidden_at IS NOT NULL AND hidden_at < {CUTOFF} "
        "ORDER BY hidden_at LIMIT ?3)"
    ),
    "overflow": f"DELETE FROM pattern_variant_overflow WHERE community_id IN {CANDIDATES}",  # noqa: S608 - interpolates fixed constants only, never input
    "patterns": f"DELETE FROM patterns WHERE community_id IN {CANDIDATES}",  # noqa: S608 - interpolates fixed constants only, never input
    "shows": (
        "DELETE FROM shows WHERE changes() > 0 AND show_hash NOT IN "
        "(SELECT show_hash FROM patterns WHERE show_hash IS NOT NULL)"
    ),
}
PURGE_HIDDEN = list(_PURGE_STEPS.values())
_AT = {name: i for i, name in enumerate(_PURGE_STEPS)}
PURGE_RATE_COUNTERS = (
    "DELETE FROM rate_counters WHERE (key, window) IN "
    "(SELECT key, window FROM rate_counters WHERE window < ?1 LIMIT ?2)"
)


@dataclass(frozen=True)
class PurgeResult:
    patterns: int
    votes: int


async def purge_hidden(
    db: Database,
    now: datetime,
    *,
    pattern_limit: int = PATTERN_BATCH,
    vote_limit: int = VOTE_BATCH,
) -> PurgeResult:
    """Delete hidden patterns, their votes and hidden votes older than the retention period."""
    params = [iso(now), pattern_limit, vote_limit]
    results = await db.batch([strikes.numbered(sql, params) for sql in PURGE_HIDDEN])
    return PurgeResult(
        patterns=results[_AT["patterns"]].changes,
        votes=results[_AT["votes"]].changes + results[_AT["expired_votes"]].changes,
    )


async def purge_rate_counters(
    db: Database, now: datetime, *, limit: int = RATE_COUNTER_BATCH
) -> int:
    """Delete counters from days before today (UTC); return how many went."""
    results = await db.batch([(PURGE_RATE_COUNTERS, [day_window(now), limit])])
    return results[0].changes


OVERFLOW_RETENTION_DAYS = 90  # same window as hidden_retention_days
# Not hidden (never published) and not erased by a takedown.
REPAIRABLE = "status <> 'hidden' AND text_template <> ''"
OVER_CAP = (
    "SELECT community_id, source_language, intro_variants, outro_variants FROM patterns "  # noqa: S608 - interpolates fixed constants only, never input
    "WHERE (json_array_length(intro_variants) > ?1 OR json_array_length(outro_variants) > ?1) "
    f"AND {REPAIRABLE} "
    "ORDER BY community_id LIMIT ?2"
)


def _repair_statements(row: Row, now: str) -> list[Statement]:
    """Back up each over-cap side, store the capped list, then log one upsert for the pattern."""
    cid = row["community_id"]
    out: list[Statement] = []
    for side in ("intro", "outro"):
        column = f"{side}_variants"
        original = row[column]
        items = json.loads(original)
        if len(items) <= VARIANT_CAP:
            continue
        kept = json.dumps(variants.capped(items, row["source_language"]), ensure_ascii=False)
        out.append(
            (
                "INSERT OR IGNORE INTO pattern_variant_overflow (community_id, side, original, repaired_at) "  # noqa: S608 - the column is one of two fixed names
                f"SELECT ?1, ?2, ?3, ?4 FROM patterns WHERE community_id = ?1 AND {column} = ?3 AND {REPAIRABLE}",
                [cid, side, original, now],
            )
        )
        out.append(
            (
                f"UPDATE patterns SET {column} = ?2 WHERE community_id = ?1 AND {column} = ?3 AND {REPAIRABLE}",  # noqa: S608 - the column is one of two fixed names
                [cid, kept, original],
            )
        )
    out.append(
        strikes.numbered(strikes.log_upsert("community_id = ?1 AND status = 'active'"), [cid, now])
    )
    return out


async def repair_variant_cap(
    db: Database, now: datetime, *, limit: int = VARIANT_REPAIR_BATCH
) -> int:
    """Cap stored variant lists over VARIANT_CAP, saving the originals, then expire old saved copies."""
    rows = await db.fetch_all(OVER_CAP, [VARIANT_CAP, limit])
    for row in rows:
        await db.batch(_repair_statements(row, iso(now)))
    cutoff = iso(now - timedelta(days=OVERFLOW_RETENTION_DAYS))
    await db.execute("DELETE FROM pattern_variant_overflow WHERE repaired_at < ?1", [cutoff])
    return len(rows)


TASKS: dict[str, Callable[[Database, datetime], Awaitable[object]]] = {
    RETENTION_CRON: purge_hidden,
    RATE_COUNTERS_CRON: purge_rate_counters,
    VARIANT_CAP_CRON: repair_variant_cap,
}


async def run_scheduled(db: Database, cron: str, now: datetime) -> None:
    """Run the task registered for a cron expression in wrangler.toml."""
    task = TASKS.get(cron)
    if task is None:
        raise ValueError(f"no task is registered for the cron expression {cron!r}")
    await task(db, now)
