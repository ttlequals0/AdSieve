"""Time the write routes on native Python: CPU per request and database statements.

    uv run python scripts/bench_write.py

Calls the ASGI app directly (no HTTP client) with an in-memory SQLite database
behind CountingDatabase. Workers Python is slower than native by an unmeasured
factor, so treat the numbers as a floor. The free tier allows 10 ms of CPU.
"""

import asyncio
import json
import statistics
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from tests.write_helpers import IP_A, IP_B, SETTINGS, IdSource  # noqa: E402

from app.api.deps import get_id_factory, get_now, get_settings  # noqa: E402
from app.core.database import CountingDatabase, SqliteDatabase, get_db  # noqa: E402
from app.core.migrations import apply_migrations  # noqa: E402
from app.main import app  # noqa: E402

RUNS = 150
last: list[bytes] = []
WORDS = (
    "order online get free delivery two days save twenty percent first order go to the site use "
    "code at checkout offer supplies office simple fast reliable shipping returns support team"
).split()
TEXT_CHARS = 3500


def latin_text(n: int) -> str:
    body = f"This episode is brought to you by Acme. Offer number {n}. "
    i = 0
    while len(body) < TEXT_CHARS:
        body += f"{WORDS[(i * 7 + n) % len(WORDS)]} {WORDS[(i * 3 + n * 5) % len(WORDS)]} "
        i += 1
    return body[: TEXT_CHARS - 1].rstrip() + "."


def cjk_text(n: int) -> str:
    unit = "本期节目由 Acme 赞助。使用 Acme 订购办公用品很简单，在线下单，免运费，首单立减。"
    body = f"{n} "
    while len(body) < TEXT_CHARS:
        body += unit + f"{len(body)}号"
    return body[:TEXT_CHARS]


def submission(text: str, lang: str = "en", **extra: Any) -> dict[str, Any]:
    variants = [text[i * 90 : i * 90 + 90] for i in range(5)]
    base = {
        "text_template": text,
        "intro_variants": variants,
        "outro_variants": [text[-(i * 90 + 90) : len(text) - i * 90] for i in range(5)],
        "avg_duration": 38.5,
        "category": "sponsor",
        "sponsor": "Acme",
        "sponsor_aliases": ["acme.example"],
        "sponsor_tags": ["business"],
        "source_language": lang,
        "tier": "all",
    }
    return {**base, **extra}


async def call(
    method: str, path: str, headers: dict[str, str], payload: dict[str, Any]
) -> tuple[int, float]:
    raw = json.dumps(payload, ensure_ascii=False).encode()
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()]
        + [(b"content-type", b"application/json"), (b"content-length", str(len(raw)).encode())],
        "server": ("test", 80),
        "client": ("127.0.0.1", 1),
    }
    status = 0
    last.clear()

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": raw, "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        nonlocal status
        if message["type"] == "http.response.start":
            status = message["status"]
        elif message["type"] == "http.response.body":
            last.append(message["body"])

    start = time.process_time_ns()
    await app(scope, receive, send)
    return status, (time.process_time_ns() - start) / 1e6


async def fresh() -> tuple[SqliteDatabase, CountingDatabase]:
    db = SqliteDatabase()
    await apply_migrations(db)
    for key in ("cap_submissions_per_submitter", "cap_submissions_per_ip_hash"):
        await db.execute("UPDATE settings SET value = '1000000' WHERE key = ?", [key])
    for key in ("cap_votes_per_submitter", "cap_votes_per_ip_hash"):
        await db.execute("UPDATE settings SET value = '1000000' WHERE key = ?", [key])
    counting = CountingDatabase(db)

    async def override() -> CountingDatabase:
        return counting

    app.dependency_overrides[get_db] = override
    app.dependency_overrides[get_settings] = lambda: SETTINGS
    app.dependency_overrides[get_now] = lambda: datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
    ids = IdSource()
    app.dependency_overrides[get_id_factory] = lambda: ids
    return db, counting


def row(name: str, times: list[float], db: CountingDatabase, runs: int) -> None:
    ordered = sorted(times)
    p95 = ordered[int(len(ordered) * 0.95) - 1]
    print(
        f"{name:<44} | {statistics.median(times):7.2f} | {p95:7.2f} | "
        f"{db.queries / runs:5.1f} | {db.statements / runs:5.1f}"
    )


async def bench_submit(name: str, make: Any, expect: int) -> None:
    db, counting = await fresh()
    headers = {"X-Instance-ID": "a" * 64, "CF-Connecting-IP": IP_A}
    for n in range(5):
        await call("POST", "/v1/patterns", headers, make(10_000 + n))
    counting.queries = counting.statements = 0
    times = []
    for n in range(RUNS):
        status, ms = await call("POST", "/v1/patterns", headers, make(n))
        assert status == expect, (name, status, last)
        times.append(ms)
    row(name, times, counting, RUNS)
    db.close()


async def bench_vote() -> None:
    db, counting = await fresh()
    headers = {"X-Instance-ID": "a" * 64, "CF-Connecting-IP": IP_A}
    status, _ = await call(
        "POST",
        "/v1/patterns",
        {**headers, "X-Instance-ID": "b" * 64, "CF-Connecting-IP": IP_B},
        submission(latin_text(1)),
    )
    assert status == 201
    cid = (await db.fetch_one("SELECT community_id FROM patterns"))["community_id"]  # type: ignore[index]
    counting.queries = counting.statements = 0
    times = []
    for n in range(RUNS):
        voter = {
            "X-Instance-ID": f"{n + 1:064x}",
            "CF-Connecting-IP": f"198.51.{n % 250}.{n % 200 + 1}",
        }
        value = "up" if n % 2 else "down"
        status, ms = await call("POST", f"/v1/patterns/{cid}/vote", voter, {"vote": value})
        assert status == 200, status
        times.append(ms)
    row("vote (alternating up and down)", times, counting, RUNS)
    db.close()


async def main() -> None:
    print(
        f"{'case (3,500-character text, 5 variants per side)':<44} | med ms  | p95 ms  | qry   | stmts"
    )
    await bench_submit("submit accepted, English", lambda n: submission(latin_text(n)), 201)
    await bench_submit("submit accepted, Chinese", lambda n: submission(cjk_text(n), "zh"), 201)
    await bench_submit(
        "submit refused at the last gate (tier)",
        lambda n: submission(latin_text(n), tier="network", network_id="no_such_network"),
        422,
    )
    await bench_submit(
        "submit refused at the first gate (characters)",
        lambda n: submission(latin_text(n) + "<b>"),
        422,
    )
    await bench_vote()


asyncio.run(main())
