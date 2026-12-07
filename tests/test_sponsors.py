"""
GET /v1/sponsors: which patterns count, how sponsors are grouped and named, and the bounds.
"""

from typing import Any

from httpx import AsyncClient

from app import seed_data
from app.core.database import SqliteDatabase
from app.models.admin import ShadowbanRequest
from app.services import catalog, shadowban
from tests import seed_helpers as seed

SEED_NAME = seed_data.SPONSORS[0][0]
BANNED = "b" * 64


async def put(
    db: SqliteDatabase,
    n: int,
    sponsor: str | None,
    *,
    key: str | None = None,
    aliases: list[str] | None = None,
    created: str = "2026-10-01T00:00:00Z",
    **kwargs: Any,
) -> str:
    fields = {k: kwargs.pop(k) for k in ("category", "tier") if k in kwargs}
    pattern = seed.build_pattern(
        n, sponsor=sponsor, sponsor_aliases=aliases or [], created_at=created, **fields
    )
    await seed.put_pattern(db, pattern, **kwargs)
    if key is not None:
        await db.execute(
            "UPDATE patterns SET sponsor_key = ? WHERE community_id = ?",
            [key, pattern["community_id"]],
        )
    return str(pattern["community_id"])


async def listed(db: SqliteDatabase) -> list[dict[str, Any]]:
    sponsors: list[dict[str, Any]] = (await catalog.get_sponsors(db))["sponsors"]
    return sponsors


async def test_an_empty_database_lists_nothing(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    response = await migrated_client.get("/v1/sponsors")
    assert response.status_code == 200 and response.json() == {"sponsors": []}
    assert response.headers["cache-control"] == "public, max-age=300"
    assert response.headers["x-content-type-options"] == "nosniff"


async def test_only_patterns_a_client_can_see_count(migrated_db: SqliteDatabase) -> None:
    await put(migrated_db, 1, "Acme")
    await put(migrated_db, 2, "Removed Co", status="removed", removal_reason="strikes")
    await put(migrated_db, 3, "Taken Down Co", status="removed", removal_reason="takedown")
    await put(migrated_db, 4, "Hidden Co", status="hidden")
    await put(migrated_db, 5, "Archived Co", status="archived")
    await seed.put_show(migrated_db, seed.sha("show"))
    await put(migrated_db, 6, "Show Tier Co", tier="show", show_hash=seed.sha("show"))
    assert [s["name"] for s in await listed(migrated_db)] == ["Acme"]


async def test_a_shadowbanned_submitters_patterns_do_not_count(
    migrated_db: SqliteDatabase,
) -> None:
    await put(migrated_db, 1, "Acme")
    await put(migrated_db, 2, "Banned Co", submitter=BANNED)
    result = await shadowban.apply(
        migrated_db, "submitter_id", BANNED, ShadowbanRequest(banned=True, purge=True), seed.NOW
    )
    assert result.purged == 1
    assert [s["name"] for s in await listed(migrated_db)] == ["Acme"]


async def test_a_sponsor_with_a_visible_and_a_removed_pattern_counts_the_visible_one(
    migrated_db: SqliteDatabase,
) -> None:
    await put(migrated_db, 1, "Acme")
    await put(migrated_db, 2, "Acme", status="removed", removal_reason="strikes")
    assert [s["patterns"] for s in await listed(migrated_db)] == [1]


async def test_only_sponsor_and_uncategorised_patterns_name_a_sponsor(
    migrated_db: SqliteDatabase,
) -> None:
    await put(migrated_db, 1, "Acme", category="sponsor")
    await put(migrated_db, 2, "Example Co", category=None)
    await put(migrated_db, 3, "Our Network", category="cross_promo")
    await put(migrated_db, 4, "Our Show", category="self_promo")
    await put(migrated_db, 5, None, category="intro")
    await put(migrated_db, 6, "", category="sponsor")
    await put(migrated_db, 7, "   ", category="sponsor", key="x")
    assert [s["name"] for s in await listed(migrated_db)] == ["Acme", "Example Co"]


async def test_spellings_of_one_key_are_one_sponsor_named_by_use_then_age(
    migrated_db: SqliteDatabase,
) -> None:
    await put(migrated_db, 1, "Acme Corp", key="acme corp", created="2026-10-03T00:00:00Z")
    await put(migrated_db, 2, "ACME Corp", key="acme corp", created="2026-10-01T00:00:00Z")
    await put(migrated_db, 3, "Acme Corp", key="acme corp", created="2026-10-04T00:00:00Z")
    await put(migrated_db, 4, "Zed", key="zed", created="2026-10-02T00:00:00Z")
    await put(migrated_db, 5, "ZED", key="zed", created="2026-10-01T00:00:00Z")
    assert [(s["name"], s["patterns"]) for s in await listed(migrated_db)] == [
        ("Acme Corp", 3),  # two uses beat one earlier use
        ("ZED", 2),  # a tie goes to the earliest pattern
    ]


async def test_aliases_are_the_sorted_deduplicated_union_of_visible_patterns(
    migrated_db: SqliteDatabase,
) -> None:
    await put(migrated_db, 1, "Acme", aliases=["Zeta Acme", "Acme Inc"])
    await put(migrated_db, 2, "Acme", aliases=["Acme Inc", "acme two"])
    await put(migrated_db, 3, "Acme", aliases=["Hidden Alias"], status="hidden")
    [acme] = await listed(migrated_db)
    assert acme["aliases"] == ["Acme Inc", "Zeta Acme", "acme two"]


async def test_aliases_are_capped(migrated_db: SqliteDatabase) -> None:
    for n in range(1, 6):
        await put(migrated_db, n, "Acme", aliases=[f"Alias {n}{c}" for c in "abcdefghij"])
    [acme] = await listed(migrated_db)
    assert len(acme["aliases"]) == catalog.SPONSOR_ALIASES_MAX == 20
    assert acme["aliases"] == sorted(acme["aliases"])


async def test_a_seed_sponsor_takes_the_seed_spelling_and_is_flagged(
    migrated_db: SqliteDatabase,
) -> None:
    await put(migrated_db, 1, SEED_NAME.upper(), key=SEED_NAME.lower())
    await put(migrated_db, 2, SEED_NAME.upper(), key=SEED_NAME.lower())
    await put(migrated_db, 3, "Acme")
    by_name = {s["name"]: s for s in await listed(migrated_db)}
    assert by_name[SEED_NAME]["seed"] is True and by_name[SEED_NAME]["patterns"] == 2
    assert by_name["Acme"]["seed"] is False


async def test_names_sort_case_insensitively(migrated_db: SqliteDatabase) -> None:
    for n, name in enumerate(["beta Co", "Alpha Co", "alpha Cob", "Charlie Co"], start=1):
        await put(migrated_db, n, name)
    assert [s["name"] for s in await listed(migrated_db)] == [
        "Alpha Co",
        "alpha Cob",
        "beta Co",
        "Charlie Co",
    ]


async def test_the_list_is_bounded(migrated_db: SqliteDatabase, monkeypatch: Any) -> None:
    monkeypatch.setattr(catalog, "SPONSORS_MAX", 3)
    for n in range(1, 8):
        await put(migrated_db, n, f"Sponsor {n}", aliases=["Shared Alias"])
    sponsors = await listed(migrated_db)
    assert [s["name"] for s in sponsors] == ["Sponsor 1", "Sponsor 2", "Sponsor 3"]
    assert all(s["aliases"] == ["Shared Alias"] for s in sponsors)


async def test_the_route_serves_the_list(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    await put(migrated_db, 1, "Acme", aliases=["Acme Corp"])
    response = await migrated_client.get("/v1/sponsors")
    assert response.json() == {
        "sponsors": [{"name": "Acme", "aliases": ["Acme Corp"], "patterns": 1, "seed": False}]
    }
    assert (
        await migrated_client.get("/v1/sponsors", params={"x": "1"})
    ).content == response.content
