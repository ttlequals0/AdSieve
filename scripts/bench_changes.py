"""Time GET /v1/changes on native Python over synthetic catalogs.

    uv run python scripts/bench_changes.py

Reports query time, shaping plus JSON time and response size per page. Workers
Python is slower than native, so treat the numbers as a floor.
"""

import asyncio
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app.api.errors import cached_json  # noqa: E402
from app.core.database import SqliteDatabase  # noqa: E402
from app.core.migrations import apply_migrations  # noqa: E402
from app.services import catalog  # noqa: E402

SEED = "0" * 64
BODY = "Acme makes office supplies simple: order online, get free delivery in two days. "
RUNS = 200


def synthetic(n: int, chars: int) -> list[tuple[object, ...]]:
    rows = []
    for i in range(n):
        text = (BODY * (chars // len(BODY) + 1))[:chars]
        cid = f"{i:08x}-0000-4000-8000-{i:012x}"
        rows.append(
            (
                cid,
                text,
                json.dumps([text[:90]]),
                json.dumps([text[-90:]]),
                30.0,
                "sponsor",
                f"Sponsor {i % 500}",
                f"sponsor {i % 500}",
                json.dumps(["acme.example"]),
                json.dumps(["business", "universal"]),
                "en",
                "all",
                f"{i:064x}",
                SEED,
                "2026-06-19T02:23:13Z",
                "2026-06-19T02:23:13Z",
            )
        )
    return rows


async def build(n: int, chars: int) -> SqliteDatabase:
    db = SqliteDatabase()
    await apply_migrations(db)
    db.execute_many(
        "INSERT INTO patterns (community_id, text_template, intro_variants, outro_variants, avg_duration, "
        "category, sponsor, sponsor_key, sponsor_aliases, sponsor_tags, source_language, tier, canonical_hash, "
        "submitter_id, created_at, last_confirmed_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        synthetic(n, chars),
    )
    db.execute_many(
        "INSERT INTO changes (op, community_id, changed_at) VALUES ('upsert', ?, '2026-06-19T02:23:13Z')",
        [(r[0],) for r in synthetic(n, 1)],
    )
    return db


async def measure(db: SqliteDatabase, since: int, limit: int) -> tuple[float, float, int]:
    query, shape, size = [], [], 0
    for _ in range(RUNS):
        t0 = time.perf_counter()
        settings = await db.fetch_all(catalog.SETTINGS_SQL)
        rows = await db.fetch_all(
            catalog.CHANGES_DELTA_SQL if since else catalog.CHANGES_FULL_SQL, [since, limit + 1]
        )
        t1 = time.perf_counter()
        page = rows[:limit]
        body = {
            "changes": [
                {
                    "seq": r["seq"],
                    "op": r["op"],
                    "community_id": r["community_id"],
                    "pattern": catalog.pattern_dict(r),
                }
                for r in page
            ],
            "next": page[-1]["seq"],
            "has_more": len(rows) > limit,
            "vocabulary_version": 1,
            "ad_scopes_version": int(settings[0]["value"]),
        }
        response = cached_json(body, 300)
        t2 = time.perf_counter()
        query.append(t1 - t0)
        shape.append(t2 - t1)
        size = len(response.body)
    return statistics.median(query) * 1000, statistics.median(shape) * 1000, size


async def main() -> None:
    print("patterns | text chars | limit | since | query ms | shape+json ms | total ms | bytes")
    for n, chars in ((197, 1500), (20_000, 1500), (20_000, 3500)):
        db = await build(n, chars)
        for limit in (100, 500):
            for since in (0, n // 2):
                q, s, size = await measure(db, since, min(limit, n - since))
                print(
                    f"{n:>8} | {chars:>5} | {limit:>4} | {since:>6} | {q:7.2f} | {s:7.2f} | {q + s:7.2f} | {size}"
                )
        db.close()


asyncio.run(main())
