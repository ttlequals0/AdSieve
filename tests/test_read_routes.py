"""
The read routes against a migrated, seeded database: every fixture end to end,
plus paging, the compaction floor, filtering and query plans.
"""

import json
import re
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient

from app.core.database import SqliteDatabase
from app.services import catalog
from tests import seed_helpers as seed
from tests.test_submit_route import TEXT, body, post
from tests.write_helpers import INSTANCE_A, IP_A

FIXTURES = Path(__file__).resolve().parent.parent / "contract" / "fixtures"
INDEX = json.loads((FIXTURES / "index.json").read_text(encoding="ascii"))["fixtures"]
READ_OPS = {"get_changes", "get_ad_scopes", "get_shows"}
READ = [e for e in INDEX if e["operation_id"] in READ_OPS and e["request_kind"] == "valid"]


def load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / name).read_text(encoding="ascii"))
    return data


async def scopes_for(db: SqliteDatabase, patterns: list[dict[str, Any]]) -> None:
    for i, p in enumerate(patterns):
        if p["network_id"]:
            entry = {
                "id": p["network_id"],
                "name": "Example Network",
                "signatures": [],
                "added_in": 1,
                "retired": False,
            }
            await seed.put_scope(db, "network", entry, i)


async def seed_changes(db: SqliteDatabase, body: dict[str, Any]) -> None:
    await seed.set_setting(db, "ad_scopes_version", str(body["ad_scopes_version"]))
    await seed.set_setting(db, "vocabulary_version", str(body["vocabulary_version"]))
    patterns = [c["pattern"] for c in body["changes"] if c["op"] == "upsert"]
    await scopes_for(db, patterns)
    template = {**load("get_changes/200_full_page.response.json")["body"]["changes"][0]["pattern"]}
    for change in body["changes"]:
        if change["op"] == "upsert":
            await seed.put_pattern(db, change["pattern"])
        else:
            gone = {**template, "community_id": change["community_id"], "text_template": ""}
            await seed.put_pattern(db, gone, status="removed", removal_reason=change["reason"])
        await seed.put_change(db, change["seq"], change["op"], change["community_id"])
    if body["has_more"]:
        extra = {
            **template,
            "community_id": "ffffffff-0000-4000-8000-000000000001",
            "tier": "all",
            "network_id": None,
        }
        await seed.put_pattern(db, extra)
        await seed.put_change(db, body["next"] + 1, "upsert", extra["community_id"])


async def seed_for(
    db: SqliteDatabase, entry: dict[str, Any], request: dict[str, Any], body: dict[str, Any]
) -> None:
    op = entry["operation_id"]
    if op == "get_changes":
        await seed_changes(db, body)
    elif op == "get_shows":
        for show in body["shows"]:
            await seed.put_show(db, show["show_hash"])
            for p in show["patterns"]:
                await seed.put_pattern(db, p, show_hash=show["show_hash"])
    else:
        await seed.set_setting(db, "ad_scopes_version", str(body["ad_scopes_version"]))
        await seed.set_setting(db, "ad_scopes_published_at", body["published_at"])
        await db.execute("DELETE FROM ad_scope_platforms")
        await db.execute("DELETE FROM ad_scope_networks")
        for kind, key in (("ad_platform", "ad_platforms"), ("network", "networks")):
            for i, item in enumerate(body[key]):
                await seed.put_scope(db, kind, item, i)


@pytest.mark.parametrize(
    "entry", READ, ids=[f"{e['operation_id']}-{e['status']}-{e['name']}" for e in READ]
)
async def test_fixture_end_to_end(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase, entry: dict[str, Any]
) -> None:
    request, expected = load(entry["request"]), load(entry["response"])
    if entry["status"] == 410:
        floor = expected["body"]["oldest_seq"]
        await seed.set_setting(migrated_db, "changes_floor", str(floor))
        await migrated_db.execute(
            "INSERT INTO sqlite_sequence (name, seq) VALUES ('changes', ?)", [floor + 10]
        )
    elif entry["status"] == 200:
        await seed_for(migrated_db, entry, request, expected["body"])
    path = entry["route"].format(**request["path_params"])
    response = await migrated_client.get(path, params=request["query"])
    assert response.status_code == entry["status"]
    assert response.json() == expected["body"]
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["content-type"] == "application/json"
    control = response.headers["cache-control"]
    assert control.startswith("public, max-age=") if entry["status"] != 422 else True


async def test_invalid_read_requests_are_refused(migrated_client: AsyncClient) -> None:
    for path, params in (
        ("/v1/changes", {"since": -1}),
        ("/v1/changes", {"since": 0, "limit": 101}),
        ("/v1/changes", {"since": 0, "limit": 0}),
        ("/v1/shows/zz", {}),
    ):
        response = await migrated_client.get(path, params=params)
        assert response.status_code == 422 and response.json()["code"] == "invalid_request"


async def test_changes_pages_and_filters(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    base = load("get_changes/200_full_page.response.json")["body"]["changes"][0]["pattern"]
    ids = [f"00000000-0000-4000-8000-{i:012d}" for i in range(7)]
    for i, cid in enumerate(ids):
        pattern = {**base, "community_id": cid, "text_template": f"text {i}"}
        status = {3: "hidden", 4: "removed"}.get(i, "active")
        tier = "show" if i == 5 else "all"
        show = None
        if tier == "show":
            await seed.put_show(migrated_db, seed.sha("show"))
            show = seed.sha("show")
        pattern["tier"] = tier
        await seed.put_pattern(
            migrated_db,
            pattern,
            status=status,
            removal_reason="strikes" if status == "removed" else None,
            show_hash=show,
        )
        await seed.put_change(
            migrated_db, i + 1, "remove" if status == "removed" else "upsert", cid
        )
    seen: list[tuple[str, str]] = []
    since = 0
    while True:
        body = (
            await migrated_client.get("/v1/changes", params={"since": since, "limit": 2})
        ).json()
        seen += [(c["community_id"], c["op"]) for c in body["changes"]]
        since = body["next"]
        if not body["has_more"]:
            break
    # Hidden (3) and show-tier (5) rows never appear. The first page, since=0, has no tombstones;
    # later pages are deltas and carry the removal (4).
    assert seen == [
        (ids[0], "upsert"),
        (ids[1], "upsert"),
        (ids[2], "upsert"),
        (ids[4], "remove"),
        (ids[6], "upsert"),
    ]
    full = (await migrated_client.get("/v1/changes", params={"since": 0})).json()
    assert [c["community_id"] for c in full["changes"]] == [ids[0], ids[1], ids[2], ids[6]]


async def test_empty_catalog_and_stale_cursor(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    body = (await migrated_client.get("/v1/changes", params={"since": 0})).json()
    assert body == {
        "changes": [],
        "next": 0,
        "has_more": False,
        "vocabulary_version": 1,
        "ad_scopes_version": 1,
    }
    await migrated_db.execute("INSERT INTO sqlite_sequence (name, seq) VALUES ('changes', 80)")
    await seed.set_setting(migrated_db, "changes_floor", "50")
    assert (await migrated_client.get("/v1/changes", params={"since": 0})).status_code == 200
    assert (await migrated_client.get("/v1/changes", params={"since": 50})).status_code == 200
    stale = await migrated_client.get("/v1/changes", params={"since": 49})
    assert stale.status_code == 410 and stale.json()["oldest_seq"] == 50


async def test_full_sync_advances_past_removed_and_compacted_rows(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = (await post(migrated_client, body())).json()["community_id"]
    await migrated_db.execute("UPDATE patterns SET status = 'removed', removal_reason = 'other'")
    await migrated_db.execute("DELETE FROM changes")
    await seed.set_setting(migrated_db, "changes_floor", "1")
    page = (await migrated_client.get("/v1/changes", params={"since": 0})).json()
    assert page["changes"] == [] and page["next"] == 1
    await migrated_db.execute("UPDATE patterns SET status = 'active', removal_reason = NULL")
    await seed.put_change(migrated_db, 2, "upsert", cid)
    delta = await migrated_client.get("/v1/changes", params={"since": page["next"]})
    assert delta.status_code == 200 and len(delta.json()["changes"]) == 1


async def test_cache_headers(migrated_client: AsyncClient, migrated_db: SqliteDatabase) -> None:
    await migrated_db.execute("INSERT INTO sqlite_sequence (name, seq) VALUES ('changes', 9)")
    full = await migrated_client.get("/v1/changes", params={"since": 0})
    delta = await migrated_client.get("/v1/changes", params={"since": 5})
    assert full.headers["cache-control"] == "public, max-age=300"
    assert delta.headers["cache-control"] == "public, max-age=60"
    scopes = await migrated_client.get("/v1/ad-scopes")
    assert scopes.headers["cache-control"] == "public, max-age=300"
    assert scopes.json()["ad_scopes_version"] == 1


async def test_candidate_scopes_are_not_published(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    entry = {
        "id": "example_media",
        "name": "Example Media",
        "signatures": ["x"],
        "added_in": 1,
        "retired": False,
    }
    await seed.put_scope(migrated_db, "network", entry, 99)
    await migrated_db.execute(
        "UPDATE ad_scope_networks SET status = 'candidate' WHERE id = 'example_media'"
    )
    served = (await migrated_client.get("/v1/ad-scopes")).json()["networks"]
    assert "example_media" not in {n["id"] for n in served} and len(served) == 16


PLANS = {
    "changes_full": (
        catalog.CHANGES_FULL_SQL,
        [0, 101, 100],
        "SEARCH c USING INTEGER PRIMARY KEY (rowid>?)",
    ),
    "changes_delta": (
        catalog.CHANGES_DELTA_SQL,
        [5, 101, 100],
        "SEARCH c USING INTEGER PRIMARY KEY (rowid>?)",
    ),
    "shows": (
        catalog.SHOWS_SQL,
        ["a" * 64, "b" * 64],
        "SEARCH p USING INDEX idx_patterns_show (show_hash>? AND show_hash<?)",
    ),
    "ad_scopes": (
        catalog.AD_SCOPES_SQL,
        [],
        "SEARCH ad_scope_networks USING INDEX idx_ad_scope_networks_status_position",
    ),
}


@pytest.mark.parametrize("name", PLANS)
async def test_query_plans_use_an_index(migrated_db: SqliteDatabase, name: str) -> None:
    sql, params, expected = PLANS[name]
    rows = await migrated_db.fetch_all("EXPLAIN QUERY PLAN " + sql, params)
    plan = " | ".join(r["detail"] for r in rows)
    print(name, "::", plan)
    assert expected in plan
    scans = plan
    for harmless in ("SCAN CONSTANT ROW", "SCAN page", "SCAN sqlite_sequence"):
        scans = scans.replace(harmless, "")
    scans = re.sub(
        r"SCAN \(subquery-\d+\)", "", scans
    )  # a scan of a derived result is not a table scan
    assert "SCAN" not in scans


async def test_negative_cursor_is_422_on_every_spelling_the_app_routes(
    migrated_client: AsyncClient,
) -> None:
    for url in ("/v1/changes?since=-1", "/v1/changes?since=-1&r=1", "/v1/changes?since=-1&limit=5"):
        response = await migrated_client.get(url)
        assert response.status_code == 422
    # A trailing slash redirects, it never answers 404; the app's own 404 is the contract error body.
    slash = await migrated_client.get("/v1/changes/?since=-1")
    assert slash.status_code == 307 and slash.headers["location"].endswith("/v1/changes?since=-1")
    missing = await migrated_client.get("//v1/changes?since=-1")
    assert missing.status_code == 404 and missing.json() == {
        "code": "not_found",
        "message": "Not found.",
    }


def test_a_whole_number_duration_stays_a_float_whatever_the_driver_returns() -> None:
    # D1 hands back 30.0 as the integer 30; the response must still carry a float.
    row = {**load("get_changes/200_full_page.response.json")["body"]["changes"][0]["pattern"]}
    for stored in (30, 30.0):
        shaped = catalog.pattern_dict(
            {
                **row,
                "intro_variants": "[]",
                "outro_variants": "[]",
                "sponsor_aliases": "[]",
                "sponsor_tags": "[]",
                "avg_duration": stored,
            }
        )
        assert (
            isinstance(shaped["avg_duration"], float)
            and json.dumps(shaped["avg_duration"]) == "30.0"
        )
    nothing = catalog.pattern_dict(
        {
            **row,
            "intro_variants": "[]",
            "outro_variants": "[]",
            "sponsor_aliases": "[]",
            "sponsor_tags": "[]",
            "avg_duration": None,
        }
    )
    assert nothing["avg_duration"] is None


async def test_a_cursor_ahead_of_the_log_is_expired_like_a_stale_one(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    await migrated_db.execute("INSERT INTO sqlite_sequence (name, seq) VALUES ('changes', 7)")
    assert (await migrated_client.get("/v1/changes", params={"since": 7})).status_code == 200
    ahead = await migrated_client.get("/v1/changes", params={"since": 8})
    assert ahead.status_code == 410 and ahead.json()["code"] == "cursor_expired"
    assert (await migrated_client.get("/v1/changes", params={"since": 0})).status_code == 200


async def test_a_show_with_no_active_pattern_is_not_listed(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    await migrated_db.execute(
        "INSERT INTO shows (show_hash, first_seen) VALUES (?, 'x')", ["ab" * 32]
    )
    assert (await migrated_client.get("/v1/shows/abab")).json()["shows"] == []


async def test_avg_duration_is_pinned_in_both_builders(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    """SQLite writes a float with 15 significant digits, Python with the shortest round trip."""
    durations = [0.1 + 0.2, 38.123456789012345, 1e-7, 123.0]
    for n, value in enumerate(durations):
        sent = body(text_template=TEXT + f" Offer {n}.", avg_duration=value)
        assert (await post(migrated_client, sent, INSTANCE_A, IP_A)).status_code == 201
    page = await catalog.get_changes(migrated_db, 0, 100)
    assert page.body is not None
    raw = page.body
    for text in ("0.3,", "38.1234567890123,", "1.0e-07,", "123.0,"):
        assert f'"avg_duration":{text}' in raw
    from_sql = [c["pattern"]["avg_duration"] for c in json.loads(raw)["changes"]]
    rows = await migrated_db.fetch_all(
        f"SELECT {catalog.PATTERN_COLUMNS} FROM patterns p ORDER BY p.created_at, p.community_id"  # noqa: S608 - interpolates fixed constants only, never input
    )
    from_python = [catalog.pattern_dict(r)["avg_duration"] for r in rows]
    assert from_python == durations
    for sql_value, exact in zip(from_sql, durations, strict=True):
        assert abs(sql_value - exact) <= 1e-9 * max(1.0, exact)


async def test_a_flooded_show_is_cut_without_crowding_out_another(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    template = load("get_changes/200_full_page.response.json")["body"]["changes"][0]["pattern"]
    flooded, honest = "abab" + "0" * 60, "abab" + "f" * 60
    for show in (flooded, honest):
        await seed.put_show(migrated_db, show)

    async def add(show: str, n: int, prefix: str) -> None:
        pattern = {
            **template,
            "community_id": f"{prefix}0000000-0000-4000-8000-{n:012x}",
            "tier": "show",
            "network_id": None,
            "created_at": f"2026-01-01T00:{n // 3600:02d}:{n % 3600 // 60:02d}Z",
        }
        await seed.put_pattern(migrated_db, pattern, show_hash=show)

    for n in range(catalog.SHOWS_MAX_PER_SHOW + 5):
        await add(flooded, n, "0")
    for n in range(3):
        await add(honest, n, "1")
    shows = (await migrated_client.get("/v1/shows/abab")).json()["shows"]
    assert [s["show_hash"] for s in shows] == [flooded, honest]
    ids = [p["community_id"][-12:] for p in shows[0]["patterns"]]
    assert ids == [f"{n:012x}" for n in range(catalog.SHOWS_MAX_PER_SHOW)]
    assert [p["community_id"][-12:] for p in shows[1]["patterns"]] == [
        f"{n:012x}" for n in range(3)
    ]


async def seed_show(db: SqliteDatabase, show: str, count: int, tag: int, **cols: int) -> None:
    """Active show-tier patterns, 12-hex ID suffix = index, one minute apart; `cols` set counters."""
    template = load("get_changes/200_full_page.response.json")["body"]["changes"][0]["pattern"]
    await seed.put_show(db, show)
    for n in range(count):
        pattern = {
            **template,
            "community_id": f"{tag:08x}-0000-4000-8000-{n:012x}",
            "tier": "show",
            "network_id": None,
            "created_at": f"2026-01-01T00:{n // 60:02d}:{n % 60:02d}Z",
            "upvotes": 0,
        }
        await seed.put_pattern(db, pattern, show_hash=show)
    for col, value in cols.items():
        await db.execute(
            f"UPDATE patterns SET {col} = ? WHERE show_hash = ?", [value, show]
        )  # noqa: S608 - test-controlled column


def served(body: dict[str, Any]) -> dict[str, list[str]]:
    return {s["show_hash"]: [p["community_id"][-12:] for p in s["patterns"]] for s in body["shows"]}


async def test_honest_patterns_with_standing_outrank_earlier_junk(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(catalog, "SHOWS_SQL", catalog.shows_sql(per_show=3, total=100))
    show = "abab" + "0" * 60
    await seed_show(migrated_db, show, 6, 1)
    ids = [f"{1:08x}-0000-4000-8000-{n:012x}" for n in range(6)]
    await migrated_db.execute("UPDATE patterns SET upvotes = 4 WHERE community_id = ?", [ids[5]])
    await migrated_db.execute("UPDATE patterns SET upvotes = 2 WHERE community_id = ?", [ids[4]])
    await migrated_db.execute(
        "UPDATE patterns SET upvotes = 3, counted_strikes = 2 WHERE community_id = ?", [ids[3]]
    )
    got = served((await migrated_client.get("/v1/shows/abab")).json())
    # Standing is upvotes minus counted strikes; equal standing falls back to age.
    assert got[show] == [f"{n:012x}" for n in (5, 4, 3)]
    await migrated_db.execute("UPDATE patterns SET upvotes = 0, counted_strikes = 0")
    got = served((await migrated_client.get("/v1/shows/abab")).json())
    assert got[show] == [f"{n:012x}" for n in (0, 1, 2)]


async def test_many_flooded_shows_are_thinned_evenly_and_none_vanishes(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(catalog, "SHOWS_SQL", catalog.shows_sql(per_show=10, total=50))
    shows = [f"abab{n:02x}" + "0" * 58 for n in range(20)]
    for tag, show in enumerate(shows):
        await seed_show(migrated_db, show, 10, tag)
    got = served((await migrated_client.get("/v1/shows/abab")).json())
    assert list(got) == shows  # every show is present, in hash order
    counts = [len(v) for v in got.values()]
    assert sum(counts) == 50 and max(counts) - min(counts) <= 1
    assert all(v == [f"{n:012x}" for n in range(len(v))] for v in got.values())


async def test_an_honest_bucket_is_returned_in_full_in_age_order(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    low, high = "abab" + "0" * 60, "abab" + "f" * 60
    await seed_show(migrated_db, high, 4, 2)
    await seed_show(migrated_db, low, 5, 1)
    got = served((await migrated_client.get("/v1/shows/abab")).json())
    assert got == {low: [f"{n:012x}" for n in range(5)], high: [f"{n:012x}" for n in range(4)]}
