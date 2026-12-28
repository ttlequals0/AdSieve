"""
Time GET /v1/changes and GET /v1/sponsors on native Python over synthetic catalogs: `uv run python scripts/bench_changes.py`.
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
from app.services import catalog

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
        "category, sponsor, sponsor_key, sponsor_aliases, source_language, tier, canonical_hash, "
        "submitter_id, created_at, last_confirmed_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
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
        page = await catalog.get_changes(db, since, limit)
        t1 = time.perf_counter()
        assert page.body is not None
        body = page.body.encode("utf-8")
        t2 = time.perf_counter()
        query.append(t1 - t0)
        shape.append(t2 - t1)
        size = len(body)
    return statistics.median(query) * 1000, statistics.median(shape) * 1000, size


async def build_sponsors(patterns: int, sponsors: int, aliases: int) -> SqliteDatabase:
    db = await build(0, 1)
    db.execute_many(
        "INSERT INTO patterns (community_id, text_template, intro_variants, outro_variants, avg_duration, "
        "category, sponsor, sponsor_key, sponsor_aliases, source_language, tier, canonical_hash, "
        "submitter_id, created_at, last_confirmed_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            (
                f"{i:08x}-0000-4000-8000-{i:012x}",
                BODY,
                "[]",
                "[]",
                30.0,
                "sponsor",
                f"Sponsor {i % sponsors}",
                f"sponsor {i % sponsors}",
                json.dumps([f"alias {a} of {i % sponsors}" for a in range(aliases)]),
                "en",
                "all",
                f"{i:064x}",
                SEED,
                "2026-06-19T02:23:13Z",
                "2026-06-19T02:23:13Z",
            )
            for i in range(patterns)
        ],
    )
    return db


async def measure_sponsors(db: SqliteDatabase) -> tuple[float, int]:
    times, size = [], 0
    for _ in range(RUNS):
        t0 = time.perf_counter()
        body = json.dumps(await catalog.get_sponsors(db))
        times.append(time.perf_counter() - t0)
        size = len(body)
    return statistics.median(times) * 1000, size


async def main() -> None:
    print("patterns | text chars | limit | since | query ms | shape+json ms | total ms | bytes")
    for n, chars in ((197, 1500), (20_000, 1500), (20_000, 3500)):
        db = await build(n, chars)
        for limit in (50, 100):
            for since in (0, n // 2):
                q, s, size = await measure(db, since, min(limit, n - since))
                print(
                    f"{n:>8} | {chars:>5} | {limit:>4} | {since:>6} | {q:7.2f} | {s:7.2f} | {q + s:7.2f} | {size}"
                )
        db.close()
    print("sponsor list: patterns | sponsors | aliases each | ms | bytes")
    for n, sponsors, aliases in ((2_000, 500, 1), (2_000, 2_000, 20)):
        db = await build_sponsors(n, sponsors, aliases)
        ms, size = await measure_sponsors(db)
        print(f"{n:>8} | {sponsors:>5} | {aliases:>3} | {ms:7.2f} | {size}")
        db.close()


asyncio.run(main())
