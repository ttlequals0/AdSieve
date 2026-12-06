"""
Replay every contract fixture against a running local Worker and compare the answers:
`replay_fixtures.py http://127.0.0.1:8787` (state is built like the tests, applied to local D1 only).
"""

import argparse
import asyncio
import json
import logging
import os
import re
import statistics
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from collections.abc import AsyncIterator, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from tests import seed_helpers as seed  # noqa: E402
from tests import write_helpers  # noqa: E402
from tests.test_admin_fixtures import diff  # noqa: E402
from tests.test_admin_fixtures import seed_state as seed_admin  # noqa: E402
from tests.test_contract import ENTRIES, load  # noqa: E402
from tests.test_read_routes import seed_for  # noqa: E402
from tests.test_write_fixtures import seed_state as seed_write  # noqa: E402
from tests.write_helpers import IP_A, NOW, WINDOW, IdSource, RecordingNotifier  # noqa: E402

from app.api.deps import get_id_factory, get_notifier, get_now, get_settings  # noqa: E402
from app.config import Settings  # noqa: E402
from app.core.database import SqliteDatabase, get_db  # noqa: E402
from app.core.migrations import apply_migrations  # noqa: E402
from app.main import app  # noqa: E402

DATE = re.compile(r"(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)")
WRITES = re.compile(r"^\s*(INSERT|UPDATE|DELETE|REPLACE)\b", re.IGNORECASE)
SKIP_TABLES = ("sqlite_sequence", "d1_migrations", "_cf_KV", "schema_migrations")


ENV_VARS = ("ENVIRONMENT", "ADMIN_TOKEN", "IP_HASH_SECRET", "EDGE_CACHE")


def read_env_vars(env: Mapping[str, str] = os.environ) -> Settings:
    """Read the Worker settings from the environment instead of a dev-vars file."""
    return Settings.from_env({k: env[k] for k in ENV_VARS if k in env})


def read_dev_vars(path: Path) -> Settings:
    values = dict(
        line.split("=", 1)
        for line in path.read_text(encoding="ascii").splitlines()
        if "=" in line and not line.startswith("#")
    )
    return Settings.from_env(values)


class Trace:
    """Collects the data-changing statements a sqlite3 connection runs, with parameters inlined."""

    def __init__(self, db: SqliteDatabase) -> None:
        self.statements: list[str] = []
        db._connection.set_trace_callback(self._record)

    def _record(self, sql: str) -> None:
        if WRITES.match(sql):
            self.statements.append(sql.rstrip().rstrip(";") + ";")


async def baseline_sql() -> str:
    """Delete every row, then restore what the migrations insert."""
    db = SqliteDatabase()
    await apply_migrations(db)
    tables = [
        r["name"]
        for r in await db.fetch_all(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )
    ]
    lines = ["PRAGMA defer_foreign_keys = true;", "DELETE FROM sqlite_sequence;"]
    lines += [
        f"DELETE FROM {t};"  # noqa: S608 - interpolates fixed constants only, never input
        for t in tables
        if t not in SKIP_TABLES
    ]
    for line in db._connection.iterdump():
        if line.startswith("INSERT INTO") and not any(s in line[:40] for s in SKIP_TABLES):
            lines.append(line)
    db.close()
    return "\n".join(lines) + "\n"


async def build_state(
    entry: dict[str, Any], settings: Settings, today: str
) -> tuple[list[str], dict[str, Any]]:
    """Run the fixture's seeding in memory and return the statements it needed."""
    db = SqliteDatabase()
    await apply_migrations(db)
    trace = Trace(db)
    ids, notifier = IdSource(), RecordingNotifier()
    request, expected = load(entry["request"]), load(entry["response"])
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_now] = lambda: NOW
    app.dependency_overrides[get_id_factory] = lambda: ids
    app.dependency_overrides[get_notifier] = lambda: notifier
    write_helpers.SETTINGS = settings
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test", headers={"CF-Connecting-IP": IP_A}
        ) as client:
            op = entry["operation_id"]
            if op in ("submit_pattern", "vote_pattern"):
                await seed_write(client, db, ids, entry, request)
            elif op.startswith("admin_"):
                if entry["request_kind"] == "valid":
                    await seed_admin(db, entry)
            elif entry["status"] == 410:
                await seed.set_setting(db, "changes_floor", str(expected["body"]["oldest_seq"]))
            elif entry["status"] == 200 and not op.startswith("get_health"):
                await seed_for(db, entry, request, expected["body"])
    finally:
        app.dependency_overrides.clear()
        db.close()
    seeded = set(DATE.findall("\n".join(trace.statements)))
    expected = json.loads(shift_dates(json.dumps(expected), today, seeded))  # echoed seed dates
    return [shift_dates(s, today) for s in trace.statements], expected


def shift_dates(text: str, today: str, only: set[str] | None = None) -> str:
    """Move dates by the days from the test day to `today`, only those in `only` if given."""
    days = (datetime.strptime(today, "%Y-%m-%d") - datetime.strptime(WINDOW, "%Y-%m-%d")).days

    def move(match: re.Match[str]) -> str:
        if only is not None and match.group() not in only:
            return match.group()
        shifted = datetime.strptime(match.group(), "%Y-%m-%d") + timedelta(days=days)
        return shifted.strftime("%Y-%m-%d")

    return DATE.sub(move, text)


def d1_run(
    name: str, *args: str, persist_to: Path | None = None
) -> subprocess.CompletedProcess[str]:
    """`pywrangler d1 execute <name> --local` with the extra arguments."""
    where = ["--persist-to", str(persist_to)] if persist_to else []
    return subprocess.run(
        ["uv", "run", "pywrangler", "d1", "execute", name, "--local", *where, *args],
        capture_output=True,
        text=True,
        cwd=ROOT,
    )


def d1_execute(name: str, sql: str, persist_to: Path | None = None) -> None:
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "replay.sql"
        path.write_text(sql)
        done = d1_run(name, "--file", str(path), persist_to=persist_to)
    if done.returncode:
        sys.exit(f"d1 execute failed:\n{(done.stdout + done.stderr)[-1500:]}")


def normalise(entry: dict[str, Any], actual: Any, expected: Any, today: str) -> Any:
    """Make the fixture's expected body match what the clock and ID source change."""
    expected = json.loads(json.dumps(expected))
    if not isinstance(actual, dict):
        return expected
    if entry["operation_id"].startswith("get_health"):
        for key in ("environment", "version"):
            if key in actual:
                expected[key] = actual[key]  # the fixture holds example values
    if entry["status"] == 201 and "community_id" in actual:
        expected["community_id"] = actual["community_id"]
    if expected.get("code") == "rate_limited" and "retry_at" in actual:
        expected["retry_at"] = f"{_next_day(today)}T00:00:00Z"
        expected["retry_after"] = actual["retry_after"]
    return expected


def _next_day(today: str) -> str:
    day = datetime.strptime(today, "%Y-%m-%d").replace(tzinfo=UTC)
    return datetime.fromtimestamp(day.timestamp() + 86400, UTC).strftime("%Y-%m-%d")


def check(
    entry: dict[str, Any], response: httpx.Response, expected: dict[str, Any], today: str
) -> list[str]:
    problems: list[str] = []
    if response.status_code != entry["status"]:
        problems.append(
            f"status {response.status_code} != {entry['status']}: {response.text[:200]}"
        )
        return problems
    try:
        body = response.json()
    except ValueError:
        return [f"body is not JSON: {response.text[:200]}"]
    problems += diff(body, normalise(entry, body, expected["body"], today))
    if response.headers.get("x-content-type-options") != "nosniff":
        problems.append("missing x-content-type-options: nosniff")
    for name, value in expected.get("headers", {}).items():
        if name == "Retry-After":
            ok = response.headers.get(name) == str(body.get("retry_after"))
            if not ok or not 0 < int(response.headers[name]) <= 86400:
                problems.append(f"Retry-After {response.headers.get(name)!r}")
        elif response.headers.get(name) != value:
            problems.append(f"header {name}: {response.headers.get(name)!r} != {value!r}")
    if entry["operation_id"].startswith("get_health"):
        if response.headers.get("cache-control") != "no-store":
            problems.append("cache-control is not no-store")
    elif entry["operation_id"].startswith("get_") and entry["status"] == 200:
        if not response.headers.get("cache-control", "").startswith("public, max-age="):
            problems.append("cache-control is not public, max-age=")
    return problems


def skip_reason(entry: dict[str, Any]) -> str:
    """Why a fixture cannot be replayed against a normal local Worker, or an empty string."""
    if entry["operation_id"] == "get_health_ready" and entry["name"] == "not_ready":
        return "needs a Worker whose database is unreachable"
    if entry["name"] == "no_secret":
        return "needs a Worker started without IP_HASH_SECRET"
    return ""


async def chunks() -> AsyncIterator[bytes]:
    yield b"{}"


async def main() -> int:
    logging.getLogger("httpx").setLevel(logging.WARNING)
    parser = argparse.ArgumentParser()
    parser.add_argument("base_url")
    parser.add_argument("--dev-vars", type=Path, default=ROOT / ".dev.vars")
    parser.add_argument("--vars-from-env", action="store_true", help="read the settings from env")
    parser.add_argument("--d1-name", default="adsieve")
    parser.add_argument("--persist-to", type=Path, help="local D1 directory the Worker uses")
    parser.add_argument("--only", default="", help="substring of operation-status-name")
    args = parser.parse_args()
    settings = read_env_vars() if args.vars_from_env else read_dev_vars(args.dev_vars)
    today = datetime.now(UTC).strftime("%Y-%m-%d")
    base = await baseline_sql()
    passed, failed, skipped = 0, [], []
    timings: dict[str, list[float]] = defaultdict(list)
    async with httpx.AsyncClient(
        base_url=args.base_url, headers={"CF-Connecting-IP": IP_A}, timeout=60
    ) as client:
        for entry in ENTRIES:
            label = f"{entry['operation_id']}-{entry['status']}-{entry['name']}"
            if args.only not in label:
                continue
            reason = skip_reason(entry)
            if reason:
                skipped.append(label)
                print(f"SKIPPED {label}: {reason}")
                continue
            statements, expected = await build_state(entry, settings, today)
            d1_execute(args.d1_name, base + "\n".join(statements) + "\n", args.persist_to)
            request = load(entry["request"])
            path = entry["route"].format(**request["path_params"])
            headers = dict(request.get("headers") or {})
            if headers.get("Authorization", "").endswith(write_helpers.ADMIN_TOKEN):
                token = settings.ADMIN_TOKEN.get_secret_value() if settings.ADMIN_TOKEN else ""
                headers["Authorization"] = f"Bearer {token}"
            kwargs: dict[str, Any] = {
                "headers": headers,
                "params": request.get("query") or None,
            }
            if entry["request_kind"] == "oversize":
                kwargs["content"] = b"x" * request["body_size_bytes"]
            elif entry["request_kind"] == "unsized":
                kwargs["content"] = chunks()
            elif request.get("body") is not None:
                kwargs["json"] = request["body"]
            started = time.perf_counter()
            response = await client.request(entry["method"], path, **kwargs)
            timings[f"{entry['method']} {entry['route']}"].append(
                (time.perf_counter() - started) * 1000
            )
            problems = check(entry, response, expected, today)
            if problems:
                failed.append((label, problems))
                print(f"FAIL {label}")
                for problem in problems[:6]:
                    print(f"     {problem}")
            else:
                passed += 1
    print(f"\npassed {passed}, failed {len(failed)}, skipped by name {len(skipped)}")
    print("\nroute | calls | median ms | max ms (one request each, wall clock, includes localhost)")
    for route, values in sorted(timings.items()):
        print(f"{route} | {len(values)} | {statistics.median(values):.0f} | {max(values):.0f}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
