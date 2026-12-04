"""
Scheduled cleanup on the Worker's cron triggers. Each task is one bounded batch per run, so it
fits the invocation limits; a backlog drains over later runs.
"""

import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime

from app.core.database import Database, Row, Statement
from app.services import strikes
from app.services.limits import settings_value
from app.utils.clock import day_window, iso
from app.utils.variant_rules import VARIANT_CAP, capped

RETENTION_CRON = "7 * * * *"
RATE_COUNTERS_CRON = "37 * * * *"
VARIANT_CAP_CRON = "47 */6 * * *"
VARIANT_REPAIR_BATCH = 20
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


# The repair acts on every pattern that still holds text; a takedown blanks the text.
REPAIRABLE = "text_template <> ''"
SIDES = ("intro", "outro")  # fixed names: the columns are interpolated, never input
VARIANT_REPAIR_PAGES = 3  # candidate pages read per run, so unrepairable rows cannot starve it
_OVER = " OR ".join(
    f"CASE WHEN json_valid({s}_variants) THEN json_array_length({s}_variants) ELSE 0 END > ?1"
    for s in SIDES
)
OVER_CAP = (
    "SELECT community_id, source_language, intro_variants, outro_variants FROM patterns "  # noqa: S608 - interpolates fixed constants only, never input
    f"WHERE community_id > ?3 AND ({_OVER}) AND {REPAIRABLE} ORDER BY community_id LIMIT ?2"
)
# ?1 pattern, ?2 side, ?3 original list, ?4 repair time, ?5 capped list. The saved copy and the
# update test the same text and state, and the update also needs the copy, so no original is lost.
SAVE_ORIGINAL = (
    "INSERT OR IGNORE INTO pattern_variant_overflow (community_id, side, original, repaired_at) "  # noqa: S608 - interpolates fixed constants only, never input
    "SELECT ?1, ?2, ?3, ?4 FROM patterns WHERE community_id = ?1 AND {column} = ?3 AND "
    + REPAIRABLE
)
STORE_CAPPED = (
    "UPDATE patterns SET {column} = ?5 WHERE community_id = ?1 AND {column} = ?3 AND "  # noqa: S608 - interpolates fixed constants only, never input
    + REPAIRABLE
    + " AND EXISTS (SELECT 1 FROM pattern_variant_overflow WHERE community_id = ?1 AND side = ?2 "
    "AND original = ?3 AND repaired_at = ?4)"
)
EXPIRE_OVERFLOW = f"DELETE FROM pattern_variant_overflow WHERE repaired_at < {CUTOFF}"  # noqa: S608 - interpolates fixed constants only, never input
logger = logging.getLogger(__name__)


def _repair_statements(row: Row, now: str) -> list[Statement]:
    """Save and cap each over-cap side, then log one upsert if every capped side was stored."""
    cid = row["community_id"]
    out: list[Statement] = []
    stored: list[str] = []
    log_params: list[str] = [cid, now]
    for side in SIDES:
        column = f"{side}_variants"
        original = row[column]
        items = json.loads(original)
        if not isinstance(items, list) or len(items) <= VARIANT_CAP:
            continue
        kept, _, _ = capped(items, row["source_language"])
        params = [cid, side, original, now, json.dumps(kept, ensure_ascii=False)]
        out.append((SAVE_ORIGINAL.format(column=column), params[:4]))
        out.append((STORE_CAPPED.format(column=column), params))
        log_params.append(params[4])
        stored.append(f"{column} = ?{len(log_params)}")
    if stored:
        where = "community_id = ?1 AND status = 'active' AND " + " AND ".join(stored)
        out.append(strikes.numbered(strikes.log_upsert(where), log_params))
    return out


async def repair_variant_cap(
    db: Database, now: datetime, *, limit: int = VARIANT_REPAIR_BATCH
) -> int:
    """Expire old saved lists, then cap up to `limit` stored lists over VARIANT_CAP in one batch."""
    stamp = iso(now)
    await db.execute(EXPIRE_OVERFLOW, [stamp])
    statements: list[Statement] = []
    repaired = 0
    after = ""
    for _ in range(VARIANT_REPAIR_PAGES):
        rows = await db.fetch_all(OVER_CAP, [VARIANT_CAP, limit, after])
        for row in rows:
            after = row["community_id"]
            try:
                one = _repair_statements(row, stamp)
            except Exception as exc:
                logger.warning("variant repair skipped %s: %s", after, type(exc).__name__)
                continue
            statements += one
            repaired += 1
        if repaired >= limit or len(rows) < limit:
            break
    if statements:
        await db.batch(statements)
    return repaired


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
