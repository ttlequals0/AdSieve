"""
GET /v1/sponsors: which patterns count, how sponsors are grouped and named, and the bounds.
"""

import json
from typing import Any

from httpx import AsyncClient

from app import seed_data
from app.core.database import SqliteDatabase
from app.models.admin import ShadowbanRequest
from app.services import catalog, gates, shadowban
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
    for n in range(1, 9):
        await put(
            migrated_db, n, f"Sponsor {n % 5}", key=f"sponsor {n % 5}", aliases=["Shared Alias"]
        )
    sponsors = await listed(migrated_db)
    assert [s["name"] for s in sponsors] == ["Sponsor 0", "Sponsor 1", "Sponsor 2"]
    assert all(s["aliases"] == ["Shared Alias"] for s in sponsors)
    assert sponsors == (await old_get_sponsors(migrated_db))["sponsors"]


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


# Reference grouping query for the equivalence test.
OLD_SPONSORS_SQL = (
    "WITH v AS MATERIALIZED (SELECT p.sponsor_key, p.sponsor, p.sponsor_aliases, p.created_at FROM patterns p "  # noqa: S608 - interpolates fixed constants only, never input
    f"WHERE {catalog.VISIBLE_SQL} AND {catalog.SPONSOR_ROW_SQL}), "
    "k AS MATERIALIZED (SELECT sponsor_key FROM v GROUP BY sponsor_key ORDER BY sponsor_key LIMIT ?1), "
    "sp AS (SELECT sponsor_key, sponsor, COUNT(*) AS n, MIN(created_at) AS first FROM v "
    "WHERE sponsor_key IN (SELECT sponsor_key FROM k) GROUP BY sponsor_key, sponsor), "
    "al AS (SELECT sponsor_key, json_group_array(value) AS aliases FROM (SELECT DISTINCT v.sponsor_key, "
    "j.value AS value FROM v, json_each(v.sponsor_aliases) j WHERE v.sponsor_key IN (SELECT sponsor_key FROM k) "
    "AND j.type = 'text' ORDER BY 1, 2) GROUP BY sponsor_key) "
    "SELECT sp.sponsor_key AS key, sp.sponsor AS name, sp.n AS n, sp.first AS first, "
    "COALESCE(al.aliases, '[]') AS aliases FROM sp LEFT JOIN al USING (sponsor_key)"
)


async def old_get_sponsors(db: SqliteDatabase) -> dict[str, Any]:
    spellings: dict[str, list[tuple[int, str, str]]] = {}
    aliases: dict[str, str] = {}
    for row in await db.fetch_all(OLD_SPONSORS_SQL, [catalog.SPONSORS_MAX]):
        spellings.setdefault(row["key"], []).append((row["n"], row["first"], row["name"]))
        aliases[row["key"]] = row["aliases"]
    sponsors: list[dict[str, Any]] = []
    for key, found in spellings.items():
        name = min(found, key=lambda s: (-s[0], s[1], s[2]))[2]
        listed = next((seed for _, _, v in found if (seed := gates.seed_spelling(v))), None)
        sponsors.append(
            {
                "name": listed or name,
                "aliases": sorted(json.loads(aliases[key]))[: catalog.SPONSOR_ALIASES_MAX],
                "patterns": sum(s[0] for s in found),
                "seed": listed is not None,
            }
        )
    folded = {s["name"]: s["name"].lower() for s in sponsors}
    sponsors.sort(key=lambda s: (folded[s["name"]], s["name"]))
    return {"sponsors": sponsors}


async def test_the_flat_read_matches_the_grouping_statement(migrated_db: SqliteDatabase) -> None:
    db = migrated_db
    await put(
        db,
        1,
        "Acme Corp",
        key="acme corp",
        aliases=["Acme Inc", "Zeta"],
        created="2026-10-03T00:00:00Z",
    )
    await put(
        db,
        2,
        "ACME Corp",
        key="acme corp",
        aliases=["Zeta", "acme two"],
        created="2026-10-01T00:00:00Z",
    )
    await put(db, 3, "Acme Corp", key="acme corp", aliases=[], created="2026-10-04T00:00:00Z")
    await put(
        db, 4, "Beta", key="beta", aliases=[f"Many {c}{d}" for c in "abcdefghij" for d in "123"]
    )
    await put(db, 5, "Beta", key="beta", aliases=["Many a1", "Beta Two"])
    await put(db, 6, SEED_NAME.upper(), key=SEED_NAME.lower(), aliases=["seed alias"])
    await put(db, 7, SEED_NAME, key=SEED_NAME.lower())
    await put(db, 8, "Solo", aliases=[])
    await put(db, 9, "Gamma", key="gamma", category=None, aliases=["g"])
    await put(db, 10, "Not A Sponsor", category="cross_promo", aliases=["x"])
    await put(db, 11, "Hidden Co", status="hidden", aliases=["hidden"])
    await put(
        db,
        12,
        "Acme Corp",
        key="acme corp",
        status="removed",
        removal_reason="strikes",
        aliases=["gone"],
    )
    await put(db, 13, "No Key", key="", aliases=["nk"])
    await seed.put_show(db, seed.sha("show"))
    await put(db, 14, "Show Tier Co", tier="show", show_hash=seed.sha("show"), aliases=["st"])
    expected = await old_get_sponsors(db)
    assert len(expected["sponsors"]) == 5
    assert await catalog.get_sponsors(db) == expected


async def test_malformed_aliases_add_none_and_do_not_raise(migrated_db: SqliteDatabase) -> None:
    ids = [await put(migrated_db, n, "Acme", aliases=["Good"]) for n in range(1, 5)]
    # Raw writes bypass the pattern schema; D1 stores whatever text arrives.
    for cid, raw in zip(
        ids[1:], ["not json", '{"a": "b"}', '[1, null, ["x"], "Kept"]'], strict=True
    ):
        await migrated_db.execute(
            "UPDATE patterns SET sponsor_aliases = ? WHERE community_id = ?", [raw, cid]
        )
    [acme] = await listed(migrated_db)
    assert acme["aliases"] == ["Good", "Kept"] and acme["patterns"] == 4


async def test_the_row_cap_bounds_the_read(migrated_db: SqliteDatabase, monkeypatch: Any) -> None:
    monkeypatch.setattr(catalog, "SPONSORS_MAX_ROWS", 2)
    for n in range(1, 5):
        await put(migrated_db, n, f"Sponsor {n}")
    assert [s["name"] for s in await listed(migrated_db)] == ["Sponsor 1"]


async def test_the_sponsor_read_needs_no_sort(migrated_db: SqliteDatabase) -> None:
    # The index order is the key order; the plan itself is pinned in test_read_routes.
    rows = await migrated_db.fetch_all(
        "EXPLAIN QUERY PLAN " + catalog.SPONSORS_SQL, [catalog.SPONSORS_MAX_ROWS]
    )
    assert not [r for r in rows if "TEMP B-TREE" in r["detail"]]


async def test_a_sponsor_cut_by_the_row_cap_is_left_out(
    migrated_db: SqliteDatabase, monkeypatch: Any
) -> None:
    monkeypatch.setattr(catalog, "SPONSORS_MAX_ROWS", 5)
    for n, key in enumerate(["a", "a", "b", "b", "c", "c", "c"], start=1):
        await put(migrated_db, n, key.upper(), key=key, aliases=[f"alias {n}"])
    assert [(s["name"], s["patterns"]) for s in await listed(migrated_db)] == [("A", 2), ("B", 2)]


async def test_the_last_sponsor_is_kept_when_the_rows_fit_under_the_cap(
    migrated_db: SqliteDatabase, monkeypatch: Any
) -> None:
    monkeypatch.setattr(catalog, "SPONSORS_MAX_ROWS", 6)
    for n, key in enumerate(["a", "a", "b", "b", "c"], start=1):
        await put(migrated_db, n, key.upper(), key=key)
    assert [(s["name"], s["patterns"]) for s in await listed(migrated_db)] == [
        ("A", 2),
        ("B", 2),
        ("C", 1),
    ]


async def test_the_sponsor_cap_and_the_row_cap_together(
    migrated_db: SqliteDatabase, monkeypatch: Any
) -> None:
    monkeypatch.setattr(catalog, "SPONSORS_MAX", 2)
    monkeypatch.setattr(catalog, "SPONSORS_MAX_ROWS", 5)
    for n, key in enumerate(["a", "a", "b", "c", "c"], start=1):
        await put(migrated_db, n, key.upper(), key=key)
    assert [(s["name"], s["patterns"]) for s in await listed(migrated_db)] == [("A", 2), ("B", 1)]
