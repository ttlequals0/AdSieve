"""
GET /v1/stats: totals over the sync feed only, and nothing about people.
"""

from httpx import AsyncClient

from app.core.database import SqliteDatabase
from app.models.common import CONTRACT_VERSION
from app.services import catalog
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
    assert body["contributors"] == 0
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
