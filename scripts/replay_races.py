"""
Fire concurrent writes at a running local Worker and check the database ends consistent:
`replay_races.py http://127.0.0.1:8787`. Local only, like replay_fixtures.py.
"""

import argparse
import asyncio
import json
import logging
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from replay_fixtures import baseline_sql, d1_execute  # noqa: E402
from tests.test_submit_route import TEXT, body  # noqa: E402


def who(n: int) -> dict[str, str]:
    return {"X-Instance-ID": f"{n:064x}", "CF-Connecting-IP": f"198.51.100.{n}"}


def query(sql: str) -> list[dict[str, Any]]:
    done = subprocess.run(
        [
            "uv",
            "run",
            "pywrangler",
            "d1",
            "execute",
            "adsieve",
            "--local",
            "--command",
            sql,
            "--json",
        ],
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    out = done.stdout
    rows: list[dict[str, Any]] = json.loads(out[out.index("[") :])[0]["results"]
    return rows


def one(sql: str) -> int:
    return int(next(iter(query(sql)[0].values())))


async def submit(client: httpx.AsyncClient, n: int, text: str = TEXT) -> httpx.Response:
    return await client.post("/v1/patterns", json=body(text_template=text), headers=who(n))


async def twin_submissions(client: httpx.AsyncClient) -> list[str]:
    problems = []
    replies = await asyncio.gather(*(submit(client, n) for n in range(1, 7)))
    statuses = Counter(r.status_code for r in replies)
    if statuses != Counter({201: 1, 200: 5}):
        problems.append(f"twin statuses {dict(statuses)}, want one 201 and five 200")
    if one("SELECT COUNT(*) FROM patterns") != 1:
        problems.append("twin submissions left more than one pattern")
    if one("SELECT upvotes FROM patterns") != 5:
        problems.append("the five losers did not each count as an up vote")
    if one("SELECT COUNT(*) FROM changes") != 1:
        problems.append("twin submissions wrote more than one change row")
    if one("SELECT COUNT(*) FROM votes") != 5:
        problems.append("votes rows do not match the duplicates")
    return problems


async def strike_votes(client: httpx.AsyncClient) -> list[str]:
    problems = []
    made = await submit(client, 50)
    cid = made.json()["community_id"]
    payload = {"vote": "down", "reason": "not_an_ad"}
    replies = await asyncio.gather(
        *(
            client.post(f"/v1/patterns/{cid}/vote", json=payload, headers=who(n))
            for n in range(1, 7)
        )
    )
    if any(r.status_code != 200 for r in replies):
        problems.append(f"vote statuses {[r.status_code for r in replies]}")
    row = query("SELECT status, downvotes, counted_strikes FROM patterns")[0]
    if row["status"] != "removed" or row["counted_strikes"] < 3:
        problems.append(f"pattern not removed by strikes: {row}")
    if one("SELECT COUNT(*) FROM changes WHERE op = 'remove'") != 1:
        problems.append("more or fewer than one remove change row")
    if one("SELECT COUNT(*) FROM changes") != 1:
        problems.append("more than one change row for one pattern")
    return problems


async def submitter_cap(client: httpx.AsyncClient) -> list[str]:
    problems = []
    query("UPDATE settings SET value = '3' WHERE key = 'cap_submissions_per_submitter'")
    replies = await asyncio.gather(
        *(
            client.post(
                "/v1/patterns",
                json=body(text_template=TEXT + f" Offer {n}."),
                headers={**who(1)},
            )
            for n in range(10)
        )
    )
    statuses = Counter(r.status_code for r in replies)
    if statuses != Counter({201: 3, 429: 7}):
        problems.append(f"submitter cap statuses {dict(statuses)}, want three 201 and seven 429")
    counts = query("SELECT key, count FROM rate_counters WHERE key NOT LIKE 'attempts:%'")
    if sorted(r["count"] for r in counts) != [3, 3]:
        problems.append(f"counters after the submitter cap: {counts}")
    attempts = one("SELECT count FROM rate_counters WHERE key LIKE 'attempts:%'")
    if attempts != 10:
        problems.append(
            f"attempt counter {attempts}, want 10: every request counts, refused or not"
        )
    return problems


async def ip_cap_keeps_counters_together(client: httpx.AsyncClient) -> list[str]:
    problems = []
    query("UPDATE settings SET value = '4' WHERE key = 'cap_submissions_per_ip_hash'")
    replies = await asyncio.gather(
        *(
            client.post(
                "/v1/patterns",
                json=body(text_template=TEXT + f" Offer {n}."),
                headers={"X-Instance-ID": f"{n + 1:064x}", "CF-Connecting-IP": "198.51.100.200"},
            )
            for n in range(12)
        )
    )
    statuses = Counter(r.status_code for r in replies)
    if statuses != Counter({201: 4, 429: 8}):
        problems.append(f"ip cap statuses {dict(statuses)}, want four 201 and eight 429")
    ip = one("SELECT count FROM rate_counters WHERE key LIKE 'submissions:ip_hash:%'")
    per_submitter = one(
        "SELECT SUM(count) FROM rate_counters WHERE key LIKE 'submissions:submitter:%'"
    )
    if ip != 4 or per_submitter != 4:
        problems.append(f"counters diverged: ip {ip}, submitters {per_submitter}")
    return problems


SCENARIOS = {
    "twin submissions": twin_submissions,
    "strike votes": strike_votes,
    "submitter cap": submitter_cap,
    "ip cap keeps counters together": ip_cap_keeps_counters_together,
}


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("base_url")
    parser.add_argument("--rounds", type=int, default=3)
    args = parser.parse_args()
    logging.getLogger("httpx").setLevel(logging.WARNING)
    base = await baseline_sql()
    failed = 0
    async with httpx.AsyncClient(base_url=args.base_url, timeout=60) as client:
        for name, scenario in SCENARIOS.items():
            for round_ in range(args.rounds):
                d1_execute("adsieve", base)
                problems = await scenario(client)
                label = f"{name} (round {round_ + 1})"
                print(("FAIL " if problems else "ok   ") + label)
                for problem in problems:
                    print(f"     {problem}")
                failed += bool(problems)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
