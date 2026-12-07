"""
GET /v1/stats: totals over the sync feed only, and nothing about people.
"""

from typing import Any

import pytest
from httpx import AsyncClient

from app.core.database import SqliteDatabase
from app.models.admin import ShadowbanRequest
from app.models.common import CONTRACT_VERSION
from app.services import catalog, shadowban
from app.version import __version__
from tests import seed_helpers as seed
from tests.seeders import seed_stats

PRIVATE = ("submitter", "ip", "instance", "shadow", "strike", "hidden", "removed")


async def test_an_empty_catalog_has_zero_totals(migrated_client: AsyncClient) -> None:
    response = await migrated_client.get("/v1/stats")
    body = response.json()
    assert (
        response.status_code == 200 and response.headers["cache-control"] == "public, max-age=300"
    )
    assert body["patterns"] == 0 and body["sponsors"] == 0 and body["shows"] == 0
    assert body["contributors"] == 0 and body["active_users"] == 0
    assert body["latest_change"] == {"seq": 0, "at": None}
    assert [d["date"] for d in body["added_per_day"]][-1] == "2026-11-30"
    assert (body["version"], body["contract_version"]) == (__version__, CONTRACT_VERSION)


async def test_totals_leave_out_what_the_feed_does_not_expose(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    await seed_stats(migrated_db)
    body = (await migrated_client.get("/v1/stats")).json()
    assert body["patterns"] == 5 == sum(body["by_tier"].values())
    assert body["by_category"]["sponsor"] == 4  # the NULL category counts as a sponsor
    assert body["sponsors"] == 3 and body["shows"] == 1
    assert sum(d["patterns"] for d in body["added_per_day"]) == 3  # only the last 7 days


async def test_no_field_names_a_person_or_a_hidden_total(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    await seed_stats(migrated_db)
    text = (await migrated_client.get("/v1/stats")).text.lower()
    assert not [word for word in PRIVATE if word in text]


async def _add(
    db: SqliteDatabase, n: int, submitter: str, *, tier: str = "all", status: str = "active"
) -> None:
    show = seed.sha("show") if tier == "show" else None
    if show:
        await seed.put_show(db, show)
    await seed.put_pattern(
        db,
        seed.build_pattern(n, tier=tier),
        status=status,
        removal_reason="strikes" if status == "removed" else None,
        show_hash=show,
        submitter=seed.sha(submitter),
    )


async def _contributors(client: AsyncClient) -> int:
    return int((await client.get("/v1/stats")).json()["contributors"])


async def test_one_submitter_counts_once_however_many_patterns(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    for n in (1, 2, 3):
        await _add(migrated_db, n, "a")
    assert await _contributors(migrated_client) == 1


async def test_several_submitters_are_counted_across_tiers(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    await _add(migrated_db, 1, "a")
    await _add(migrated_db, 2, "b")
    await _add(migrated_db, 3, "c", tier="show")  # show tier only, still a contributor
    assert await _contributors(migrated_client) == 3


async def test_the_seed_importer_is_not_a_contributor(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    await _add(migrated_db, 1, "a")
    await seed.put_pattern(migrated_db, seed.build_pattern(2))
    assert await _contributors(migrated_client) == 1


async def test_only_active_patterns_make_a_contributor(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    await _add(migrated_db, 1, "a")
    await _add(migrated_db, 2, "b", status="removed")
    await _add(
        migrated_db, 3, "c", status="hidden"
    )  # a shadowbanned writer's rows are stored hidden
    await _add(migrated_db, 4, "d", status="archived")
    await _add(migrated_db, 5, "e", status="hidden")
    await _add(migrated_db, 6, "e", tier="show")
    assert await _contributors(migrated_client) == 2


async def test_the_sponsor_total_equals_the_sponsor_list_below_its_cap(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    await seed_stats(migrated_db)
    listed = (await migrated_client.get("/v1/sponsors")).json()["sponsors"]
    assert len(listed) < catalog.SPONSORS_MAX
    assert (await migrated_client.get("/v1/stats")).json()["sponsors"] == len(listed)


async def _totals(client: AsyncClient) -> tuple[int, int]:
    body = (await client.get("/v1/stats")).json()
    return body["active_users"], body["contributors"]


async def _vote(db: SqliteDatabase, target: int, submitter: str, **kwargs: Any) -> None:
    await seed.put_vote(
        db, seed.build_pattern(target)["community_id"], seed.sha(submitter), **kwargs
    )


# One submitter "x" with the given pattern statuses and vote kwargs, next to an unrelated active "a".
SHAPES = [
    ("submit only", ["active"], [], 2, 2),
    ("vote only", [], [{}], 2, 1),
    ("submit and vote, counted once", ["active", "active"], [{}, {"value": "down"}], 2, 2),
    ("hidden pattern only", ["hidden"], [], 1, 1),
    ("removed pattern only", ["removed"], [], 2, 1),
    ("archived pattern only", ["archived"], [], 2, 1),
    ("hidden vote only", [], [{"hidden": 1}], 1, 1),
    ("void vote only", [], [{"void": 1, "value": "down"}], 2, 1),
    ("hidden pattern and visible vote", ["hidden"], [{}], 2, 1),
]


@pytest.mark.parametrize(
    ("statuses", "votes", "active", "contributors"),
    [s[1:] for s in SHAPES],
    ids=[s[0] for s in SHAPES],
)
async def test_active_users_and_contributors_by_shape(
    migrated_client: AsyncClient,
    migrated_db: SqliteDatabase,
    statuses: list[str],
    votes: list[dict[str, Any]],
    active: int,
    contributors: int,
) -> None:
    await _add(migrated_db, 1, "a")
    await _add(migrated_db, 2, "a")
    for n, status in enumerate(statuses, start=10):
        await _add(migrated_db, n, "x", status=status)
    for target, kwargs in enumerate(votes, start=1):  # one vote per (pattern, submitter)
        await _vote(migrated_db, target, "x", **kwargs)
    assert await _totals(migrated_client) == (active, contributors)


async def test_the_seed_importer_is_not_an_active_user(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    await seed.put_pattern(migrated_db, seed.build_pattern(1))
    await seed.put_vote(migrated_db, seed.build_pattern(1)["community_id"], seed.SEED_SUBMITTER)
    assert await _totals(migrated_client) == (0, 0)


async def test_a_shadowbanned_submitter_with_earlier_patterns_still_counts(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    await _add(migrated_db, 1, "a")
    await migrated_db.execute("UPDATE submitters SET shadowbanned = 1")
    assert await _totals(migrated_client) == (1, 1)


async def _purge(db: SqliteDatabase, submitter: str) -> None:
    request = ShadowbanRequest(banned=True, purge=True)
    await shadowban.apply(db, "submitter_id", seed.sha(submitter), request, seed.NOW)


async def test_a_ban_with_purge_lowers_the_totals_only_for_a_submitter_with_nothing_else(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    await _add(migrated_db, 1, "a")
    await _add(migrated_db, 2, "only-active")
    await _add(migrated_db, 3, "with-removed")
    await _add(migrated_db, 4, "with-removed", status="removed")
    await _add(migrated_db, 5, "with-vote")
    await _vote(migrated_db, 1, "with-vote")
    assert await _totals(migrated_client) == (4, 4)
    for name in ("only-active", "with-removed", "with-vote"):
        await _purge(migrated_db, name)
    # "only-active" leaves both; the others keep active_users and leave contributors.
    assert await _totals(migrated_client) == (3, 1)


async def test_the_active_user_query_uses_the_visible_vote_index_and_scans_no_table(
    migrated_db: SqliteDatabase,
) -> None:
    # Guards against a table scan in sqlite; it does not prove the plan D1 picks.
    plan = [
        r["detail"]
        for r in await migrated_db.fetch_all("EXPLAIN QUERY PLAN " + catalog.STATS_HEAD_SQL)
    ]
    assert any("idx_votes_submitter_visible" in line for line in plan)
    assert not [line for line in plan if line.startswith(("SCAN v", "SCAN p"))]
