"""
Time GET /admin/submitters on native Python (query and shaping): `uv run python scripts/bench_submitters.py`.
Workers Python is slower, so treat the numbers as a floor.
"""

import asyncio
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app.core.database import SqliteDatabase
from app.core.migrations import apply_migrations
from app.services import moderation

SUBMITTERS, PATTERNS, VOTES, LIMIT, RUNS = 2_000, 20_000, 50_000, 200, 200
STATUSES = ("active", "hidden", "removed", "archived")
NOW = "2026-06-19T02:23:13Z"


def pid(i: int) -> str:
    return f"{i + 1:064x}"


async def build() -> SqliteDatabase:
    db = SqliteDatabase()
    await apply_migrations(db)
    db.execute_many(
        "INSERT INTO submitters (public_id, shadowbanned, shadowbanned_at, first_seen) VALUES (?,?,?,?)",
        [(pid(i), int(i % 10 == 0), NOW if i % 10 == 0 else None, NOW) for i in range(SUBMITTERS)],
    )
    db.execute_many(
        "INSERT INTO patterns (community_id, text_template, intro_variants, outro_variants, avg_duration, "
        "category, sponsor, sponsor_key, sponsor_aliases, sponsor_tags, source_language, tier, canonical_hash, "
        "submitter_id, status, removal_reason, created_at, last_confirmed_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            (
                f"{i:08x}-0000-4000-8000-{i:012x}",
                "Acme makes office supplies simple.",
                json.dumps(["Acme"]),
                json.dumps(["Acme"]),
                30.0,
                "sponsor",
                f"Sponsor {i % 500}",
                f"sponsor {i % 500}",
                json.dumps(["acme.example"]),
                json.dumps(["business", "universal"]),
                "en",
                "all",
                f"{i:064x}",
                pid(i % SUBMITTERS),
                STATUSES[i % 4],
                "abuse" if i % 4 == 2 else None,
                NOW,
                NOW,
            )
            for i in range(PATTERNS)
        ],
    )
    db.execute_many(
        "INSERT INTO votes (community_id, submitter_id, ip_hash, value, counted, hidden, created_at) "
        "VALUES (?,?,?,?,?,?,?)",
        [
            (
                f"{i // 3:08x}-0000-4000-8000-{i // 3:012x}",
                pid((i // 3 * 7 + i % 3 * 600) % SUBMITTERS),
                f"{i:064x}",
                "up",
                1,
                0,
                NOW,
            )
            for i in range(VOTES)
        ],
    )
    return db


async def measure(db: SqliteDatabase, shadowbanned: bool | None) -> float:
    times = []
    for _ in range(RUNS):
        t0 = time.perf_counter()
        page = await moderation.list_submitters(db, shadowbanned, None, LIMIT)
        json.dumps(page)
        times.append(time.perf_counter() - t0)
    return statistics.median(times) * 1000


async def main() -> None:
    db = await build()
    print(f"{SUBMITTERS} submitters, {PATTERNS} patterns, {VOTES} votes, page of {LIMIT}")
    for label, flag in (("unfiltered", None), ("shadowbanned=true", True)):
        print(f"{label}: {await measure(db, flag):.2f} ms median of {RUNS} runs")
    db.close()


asyncio.run(main())
