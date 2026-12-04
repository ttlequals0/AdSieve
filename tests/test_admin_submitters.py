"""
GET /admin/submitters: auth, paging, counts, shadowban state, the seed row and vote-only rows.
"""

import json
from typing import Any

import pytest
from httpx import AsyncClient

from app.core.database import SqliteDatabase
from app.services import moderation
from tests.seed_helpers import SEED_SUBMITTER
from tests.write_helpers import ADMIN_HEADERS

STATUSES = ("active", "hidden", "removed", "archived")
CIDS = [f"00000000-0000-4000-8000-{n:012d}" for n in range(40)]


def sid(n: int) -> str:
    return f"{n:064x}"


async def add_submitter(db: SqliteDatabase, n: int, banned_at: str | None = None) -> str:
    await db.execute(
        "INSERT INTO submitters (public_id, shadowbanned, shadowbanned_at, first_seen) "
        "VALUES (?, ?, ?, ?)",
        [sid(n), int(banned_at is not None), banned_at, f"2026-10-{n:02d}T12:00:00Z"],
    )
    return sid(n)


async def add_pattern(db: SqliteDatabase, n: int, owner: str, status: str) -> str:
    cid = CIDS[n]
    reason = "other" if status == "removed" else None
    await db.execute(
        "INSERT INTO patterns (community_id, text_template, source_language, tier, "
        "canonical_hash, submitter_id, status, removal_reason, created_at, last_confirmed_at) "
        "VALUES (?, ?, 'en', 'all', ?, ?, ?, ?, '2026-11-01T00:00:00Z', '2026-11-01T00:00:00Z')",
        [cid, f"Text {n}", f"{n:064x}", owner, status, reason],
    )
    return cid


async def add_vote(db: SqliteDatabase, cid: str, voter: str, n: int) -> None:
    await db.execute(
        "INSERT INTO votes (community_id, submitter_id, ip_hash, value, created_at) "
        "VALUES (?, ?, ?, 'up', '2026-11-02T00:00:00Z')",
        [cid, voter, f"{n:064x}"],
    )


async def listing(client: AsyncClient, **params: Any) -> Any:
    return await client.get("/admin/submitters", headers=ADMIN_HEADERS, params=params)


async def test_needs_the_admin_token(migrated_client: AsyncClient) -> None:
    for headers in ({}, {"Authorization": "Bearer wrong-token-0123456789abcdef0123456789"}):
        response = await migrated_client.get("/admin/submitters", headers=headers)
        assert response.status_code == 401
        assert response.json()["code"] == "unauthorized"


async def test_empty_database_lists_only_the_seed(migrated_client: AsyncClient) -> None:
    response = await listing(migrated_client)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.json() == {
        "submitters": [
            {
                "public_id": SEED_SUBMITTER,
                "role": "seed",
                "shadowbanned": False,
                "shadowbanned_at": None,
                "first_seen": "1970-01-01T00:00:00Z",
                "submissions": dict.fromkeys(STATUSES, 0),
                "votes_cast": 0,
            }
        ],
        "next_after": None,
    }


async def test_counts_by_status_and_votes(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    owner = await add_submitter(migrated_db, 1)
    other = await add_submitter(migrated_db, 2)
    cids = [await add_pattern(migrated_db, n, owner, s) for n, s in enumerate(STATUSES)]
    cids.append(await add_pattern(migrated_db, 4, owner, "active"))
    foreign = await add_pattern(migrated_db, 5, other, "hidden")
    for n, cid in enumerate([*cids[:3], foreign]):
        await add_vote(migrated_db, cid, owner, n)
    await add_vote(migrated_db, cids[0], other, 9)

    body = (await listing(migrated_client)).json()
    by_id = {s["public_id"]: s for s in body["submitters"]}
    assert by_id[owner]["submissions"] == {"active": 2, "hidden": 1, "removed": 1, "archived": 1}
    assert by_id[owner]["votes_cast"] == 4
    assert by_id[other]["submissions"] == {"active": 0, "hidden": 1, "removed": 0, "archived": 0}
    assert by_id[other]["votes_cast"] == 1
    assert by_id[SEED_SUBMITTER]["votes_cast"] == 0


async def test_vote_only_submitter_has_a_row(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    owner = await add_submitter(migrated_db, 1)
    voter = await add_submitter(migrated_db, 2)
    await add_vote(migrated_db, await add_pattern(migrated_db, 0, owner, "active"), voter, 1)
    body = (await listing(migrated_client)).json()
    row = next(s for s in body["submitters"] if s["public_id"] == voter)
    assert row["submissions"] == dict.fromkeys(STATUSES, 0)
    assert row["votes_cast"] == 1


async def test_shadowban_state(migrated_client: AsyncClient, migrated_db: SqliteDatabase) -> None:
    banned = await add_submitter(migrated_db, 1, banned_at="2026-11-20T09:30:00Z")
    clear = await add_submitter(migrated_db, 2)
    by_id = {s["public_id"]: s for s in (await listing(migrated_client)).json()["submitters"]}
    assert by_id[banned]["shadowbanned"] is True
    assert by_id[banned]["shadowbanned_at"] == "2026-11-20T09:30:00Z"
    assert by_id[clear]["shadowbanned"] is False
    assert by_id[clear]["shadowbanned_at"] is None
    only_banned = (await listing(migrated_client, shadowbanned="true")).json()["submitters"]
    assert [s["public_id"] for s in only_banned] == [banned]
    others = (await listing(migrated_client, shadowbanned="false")).json()["submitters"]
    assert [s["public_id"] for s in others] == [SEED_SUBMITTER, clear]


async def test_seed_is_listed_first_with_its_role(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    await add_submitter(migrated_db, 1)
    submitters = (await listing(migrated_client)).json()["submitters"]
    assert submitters[0]["public_id"] == SEED_SUBMITTER
    assert submitters[0]["role"] == "seed"
    assert submitters[1]["role"] is None


async def test_paging_covers_every_submitter_once_in_a_stable_order(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    for n in (7, 3, 12, 1, 9):
        await add_submitter(migrated_db, n)
    everyone = [SEED_SUBMITTER, *(sid(n) for n in (1, 3, 7, 9, 12))]
    seen: list[str] = []
    after: str | None = None
    pages = 0
    while True:
        params: dict[str, Any] = {"limit": 2, **({"after": after} if after else {})}
        body = (await listing(migrated_client, **params)).json()
        seen += [s["public_id"] for s in body["submitters"]]
        pages += 1
        after = body["next_after"]
        if after is None:
            break
        assert len(body["submitters"]) == 2
    assert seen == everyone
    assert pages == 3
    again = (await listing(migrated_client, limit=2)).json()
    assert [s["public_id"] for s in again["submitters"]] == everyone[:2]


async def test_exact_page_has_no_cursor(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    await add_submitter(migrated_db, 1)
    body = (await listing(migrated_client, limit=2)).json()
    assert len(body["submitters"]) == 2
    assert body["next_after"] is None


async def test_limit_bounds(migrated_client: AsyncClient, migrated_db: SqliteDatabase) -> None:
    for limit in (0, 201, -1, "x"):
        response = await listing(migrated_client, limit=limit)
        assert response.status_code == 422
        assert response.json()["code"] == "invalid_request"
    assert (await listing(migrated_client, limit=1)).status_code == 200
    assert (await listing(migrated_client, limit=200)).status_code == 200


async def test_bad_cursor_and_filter_are_refused(migrated_client: AsyncClient) -> None:
    assert (await listing(migrated_client, after="not-hex")).status_code == 422
    assert (await listing(migrated_client, shadowbanned="maybe")).status_code == 422


async def test_response_holds_no_address_or_raw_id(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    owner = await add_submitter(migrated_db, 1)
    await add_vote(migrated_db, await add_pattern(migrated_db, 0, owner, "active"), owner, 1)
    submitter = json.loads((await listing(migrated_client)).text)["submitters"][1]
    assert set(submitter) == {
        "public_id",
        "role",
        "shadowbanned",
        "shadowbanned_at",
        "first_seen",
        "submissions",
        "votes_cast",
    }


@pytest.mark.parametrize(
    ("filtered", "params", "page_scan"),
    [
        (True, ["", 51, 1], "USING INDEX idx_submitters_shadowbanned"),
        (False, ["", 51], "USING PRIMARY KEY"),
    ],
)
async def test_query_plan_uses_an_index_for_the_page_and_each_count(
    migrated_db: SqliteDatabase, filtered: bool, params: list[Any], page_scan: str
) -> None:
    rows = await migrated_db.fetch_all(
        "EXPLAIN QUERY PLAN " + moderation.submitters_sql(filtered), params
    )
    plan = [str(r["detail"]) for r in rows]
    assert [d for d in plan if d.startswith("SEARCH submitters")] == [
        f"SEARCH submitters {page_scan} ({'shadowbanned=? AND ' if filtered else ''}public_id>?)"
    ]
    joined = " ".join(plan)
    assert "idx_patterns_submitter" in joined and "idx_votes_submitter" in joined
    assert "SCAN p" not in joined and "SCAN v" not in joined
