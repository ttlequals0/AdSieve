"""
Admin behavior: auth, removal and takedown, restore, links, listing, shadowban purge and
restore, IP bans and ad scope actions.
"""

from typing import Any

from httpx import AsyncClient

from app.core.database import SqliteDatabase
from tests.test_submit_route import TEXT, body, codes, post
from tests.test_vote_route import D, E, F, vote
from tests.write_helpers import (
    ADMIN_HEADERS,
    INSTANCE_A,
    INSTANCE_B,
    INSTANCE_C,
    IP_A,
    IP_B,
    IP_C,
    iph,
    pub,
)


async def admin(client: AsyncClient, method: str, path: str, json: Any = None, **kw: Any) -> Any:
    return await client.request(method, path, headers=ADMIN_HEADERS, json=json, **kw)


async def publish(
    client: AsyncClient, n: int = 0, who: tuple[str, str] = (INSTANCE_B, IP_B)
) -> str:
    response = await post(client, body(text_template=TEXT + f" Offer {n}."), *who)
    assert response.status_code == 201, response.text
    return str(response.json()["community_id"])


async def row(db: SqliteDatabase, cid: str) -> dict[str, Any]:
    found = await db.fetch_one("SELECT * FROM patterns WHERE community_id = ?", [cid])
    assert found
    return found


async def feed(client: AsyncClient, since: int = 0) -> list[tuple[str, str]]:
    changes = (await client.get("/v1/changes", params={"since": since})).json()["changes"]
    return [(c["op"], c["community_id"]) for c in changes]


async def test_every_admin_route_needs_the_token(migrated_client: AsyncClient) -> None:
    calls = [
        ("GET", "/admin/patterns"),
        ("POST", "/admin/patterns/0b6e5c1a-7d34-4f1e-9a52-3c8d1e6f7a40/restore"),
        ("GET", "/admin/ad-scopes"),
        ("POST", f"/admin/ip-hashes/{'a' * 64}/shadowban"),
    ]
    for method, path in calls:
        for headers in ({}, {"Authorization": "Bearer nope"}, {"Authorization": "Basic abc"}):
            response = await migrated_client.request(
                method, path, headers=headers, json={"banned": True}
            )
            assert response.status_code == 401 and response.json()["code"] == "unauthorized"
    assert (await admin(migrated_client, "GET", "/admin/patterns")).status_code == 200


async def test_takedown_deletes_text_keeps_hash_and_refuses_resubmission(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    digest = (await row(migrated_db, cid))["canonical_hash"]
    response = await admin(
        migrated_client,
        "POST",
        f"/admin/patterns/{cid}/remove",
        {"reason": "takedown", "note": "x"},
    )
    assert response.status_code == 200
    stored = await row(migrated_db, cid)
    assert (stored["text_template"], stored["intro_variants"], stored["status"]) == (
        "",
        "[]",
        "removed",
    )
    assert stored["canonical_hash"] == digest and stored["removal_note"] == "x"
    held = {
        r["canonical_hash"] for r in await migrated_db.fetch_all("SELECT * FROM takedown_hashes")
    }
    assert digest in held and len(held) == 2  # the English and the other-language hash
    again = await post(migrated_client, body(text_template=TEXT + " Offer 0."), INSTANCE_A, IP_A)
    assert codes(again) == ["taken_down"]
    delta = (await migrated_client.get("/v1/changes", params={"since": 1})).json()["changes"]
    assert [(c["op"], c["reason"]) for c in delta] == [("remove", "takedown")]
    restore = await admin(migrated_client, "POST", f"/admin/patterns/{cid}/restore")
    assert restore.status_code == 409


async def test_remove_twice_and_remove_a_hidden_pattern(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    path = f"/admin/patterns/{cid}/remove"
    assert (await admin(migrated_client, "POST", path, {"reason": "abuse"})).status_code == 200
    assert (await admin(migrated_client, "POST", path, {"reason": "abuse"})).status_code == 409
    assert await feed(migrated_client, 1) == [("remove", cid)]
    assert (await admin(migrated_client, "POST", path, {"reason": "strikes"})).status_code == 422


async def test_restore_clears_counted_strikes_and_republishes(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    for who in ((INSTANCE_A, IP_A), D, E):
        await vote(migrated_client, cid, "down", who)
    assert (await row(migrated_db, cid))["status"] == "removed"
    response = await admin(migrated_client, "POST", f"/admin/patterns/{cid}/restore")
    pattern = response.json()["pattern"]
    assert (pattern["status"], pattern["counted_strikes"], pattern["removal_reason"]) == (
        "active",
        0,
        None,
    )
    assert pattern["locked"] is True  # a restore locks, so the same voters cannot undo it
    assert await migrated_db.fetch_all("SELECT counted FROM votes") == [{"counted": 0}] * 3
    assert await feed(migrated_client) == [("upsert", cid)]
    # Unlocked, the earlier downvotes stay cleared: three fresh strikes are needed.
    await admin(migrated_client, "DELETE", f"/admin/patterns/{cid}/lock")
    await vote(migrated_client, cid, "down", F)
    await vote(migrated_client, cid, "down", (INSTANCE_A, IP_A))
    assert (await row(migrated_db, cid))["status"] == "active"
    await vote(migrated_client, cid, "down", D)
    await vote(migrated_client, cid, "down", E)
    assert (await row(migrated_db, cid))["status"] == "removed"


async def test_lock_and_unlock_toggle_strike_immunity(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    locked = await admin(migrated_client, "POST", f"/admin/patterns/{cid}/lock")
    assert locked.json()["pattern"]["locked"] is True
    for who in ((INSTANCE_A, IP_A), D, E):
        await vote(migrated_client, cid, "down", who)
    assert (await row(migrated_db, cid))["status"] == "active"
    unlocked = await admin(migrated_client, "DELETE", f"/admin/patterns/{cid}/lock")
    assert unlocked.json()["pattern"]["locked"] is False
    await vote(migrated_client, cid, "down", F)
    assert (await row(migrated_db, cid))["counted_strikes"] == 1


async def test_link_variant_updates_the_catalog_and_duplicate_does_not(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    first, second, third = [await publish(migrated_client, n) for n in range(3)]
    link = await admin(
        migrated_client,
        "POST",
        f"/admin/patterns/{second}/link",
        {"kind": "variant", "target": first},
    )
    assert link.json()["pattern"]["variant_of"] == first
    assert await feed(migrated_client) == [("upsert", first), ("upsert", third), ("upsert", second)]
    dup = await admin(
        migrated_client,
        "POST",
        f"/admin/patterns/{third}/link",
        {"kind": "duplicate", "target": first},
    )
    assert dup.status_code == 200
    assert (await row(migrated_db, third))["duplicate_of"] == first
    bad = await admin(
        migrated_client,
        "POST",
        f"/admin/patterns/{first}/link",
        {"kind": "variant", "target": first},
    )
    assert bad.status_code == 409
    missing = await admin(
        migrated_client,
        "POST",
        f"/admin/patterns/{first}/link",
        {"kind": "variant", "target": "d84e1a37-62f9-4b05-8d7c-1b3f5a9e0c62"},
    )
    assert missing.status_code == 404


async def test_list_filters_and_keyset_paging(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    ids = sorted([await publish(migrated_client, n) for n in range(5)])
    await migrated_db.execute(
        "UPDATE patterns SET status = 'removed', removal_reason = 'other' WHERE community_id = ?",
        [ids[0]],
    )
    seen: list[str] = []
    after: str | None = None
    while True:
        params: dict[str, Any] = {"limit": 2, "status": "active"}
        if after:
            params["after"] = after
        page = (await admin(migrated_client, "GET", "/admin/patterns", params=params)).json()
        seen += [p["community_id"] for p in page["patterns"]]
        after = page["next_after"]
        if after is None:
            break
    assert seen == ids[1:]
    mine = await admin(
        migrated_client, "GET", "/admin/patterns", params={"submitter": pub(INSTANCE_B)}
    )
    assert len(mine.json()["patterns"]) == 5
    none = await admin(
        migrated_client, "GET", "/admin/patterns", params={"submitter": pub(INSTANCE_A)}
    )
    assert none.json()["patterns"] == []
    unknown = await admin(
        migrated_client, "GET", "/admin/patterns", params={"sponsor_match": "unknown"}
    )
    assert len(unknown.json()["patterns"]) == 5
    await vote(migrated_client, ids[1], "down")
    recent = await admin(
        migrated_client, "GET", "/admin/patterns", params={"downvoted_within_days": 1}
    )
    assert [p["community_id"] for p in recent.json()["patterns"]] == [ids[1]]


async def test_submitter_detail_lists_submissions_and_votes(
    migrated_client: AsyncClient,
) -> None:
    cid = await publish(migrated_client)
    await vote(migrated_client, cid, "down", (INSTANCE_A, IP_A), reason="not_an_ad")
    detail = (await admin(migrated_client, "GET", f"/admin/submitters/{pub(INSTANCE_A)}")).json()
    assert detail["shadowbanned"] is False and detail["submissions"] == []
    assert detail["votes"][0] | {"created_at": ""} == {
        "community_id": cid,
        "value": "down",
        "reason": "not_an_ad",
        "counted": True,
        "hidden": False,
        "created_at": "",
        "ip_hash": iph(IP_A),
    }
    assert (await admin(migrated_client, "GET", f"/admin/submitters/{'1' * 64}")).status_code == 404


async def ban(client: AsyncClient, who: str, **flags: Any) -> Any:
    payload = {"banned": True, **flags}
    return await admin(client, "POST", f"/admin/submitters/{pub(who)}/shadowban", payload)


async def test_ban_stops_strikes_counting_and_restores_a_strike_removal(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    for who in ((INSTANCE_A, IP_A), D, E):
        await vote(migrated_client, cid, "down", who)
    assert (await row(migrated_db, cid))["status"] == "removed"
    response = await ban(migrated_client, INSTANCE_A)
    assert response.json() == {"shadowbanned": True, "purged": 0, "restored": 1}
    pattern = await row(migrated_db, cid)
    assert (pattern["status"], pattern["counted_strikes"], pattern["removal_reason"]) == (
        "active",
        2,
        None,
    )
    assert await feed(migrated_client) == [("upsert", cid)]
    # Their next vote is stored hidden.
    await vote(migrated_client, cid, "down", (INSTANCE_A, IP_C))
    assert (await row(migrated_db, cid))["counted_strikes"] == 2


async def test_ban_with_purge_hides_published_patterns_and_unban_restore_brings_them_back(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    mine = [await publish(migrated_client, n, (INSTANCE_C, IP_C)) for n in range(3)]
    other = await publish(migrated_client, 9)
    banned = await ban(migrated_client, INSTANCE_C, purge=True)
    assert banned.json() == {"shadowbanned": True, "purged": 3, "restored": 0}
    assert {
        r["status"]
        for r in await migrated_db.fetch_all(
            "SELECT status FROM patterns WHERE submitter_id = ?", [pub(INSTANCE_C)]
        )
    } == {"hidden"}
    assert await feed(migrated_client) == [("upsert", other)]  # the full sync no longer lists them
    delta = (await migrated_client.get("/v1/changes", params={"since": 4})).json()["changes"]
    assert sorted((c["op"], c["community_id"], c["reason"]) for c in delta) == sorted(
        ("remove", m, "other") for m in mine
    )
    # While banned, a new write is stored hidden and looks successful.
    held = await post(migrated_client, body(text_template=TEXT + " held"), INSTANCE_C, IP_C)
    assert held.status_code == 201
    plain = await admin(
        migrated_client, "POST", f"/admin/submitters/{pub(INSTANCE_C)}/shadowban", {"banned": False}
    )
    assert plain.json() == {"shadowbanned": False, "purged": 0, "restored": 0}
    assert (await row(migrated_db, mine[0]))["status"] == "hidden"
    restored = await admin(
        migrated_client,
        "POST",
        f"/admin/submitters/{pub(INSTANCE_C)}/shadowban",
        {"banned": False, "restore": True},
    )
    assert restored.json() == {"shadowbanned": False, "purged": 0, "restored": 4}
    assert {
        (r["status"], r["removal_reason"])
        for r in await migrated_db.fetch_all(
            "SELECT status, removal_reason FROM patterns WHERE submitter_id = ?", [pub(INSTANCE_C)]
        )
    } == {("active", None)}
    assert len(await feed(migrated_client)) == 5


async def test_unban_restore_skips_text_published_meanwhile(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    await post(migrated_client, body(), INSTANCE_C, IP_C)
    await ban(migrated_client, INSTANCE_C, purge=True)
    rival = await post(migrated_client, body(), INSTANCE_B, IP_B)
    assert rival.status_code == 201  # the hidden copy does not block it
    restored = await admin(
        migrated_client,
        "POST",
        f"/admin/submitters/{pub(INSTANCE_C)}/shadowban",
        {"banned": False, "restore": True},
    )
    assert restored.json()["restored"] == 0
    assert (await migrated_db.fetch_one("SELECT COUNT(*) AS n FROM patterns WHERE status = 'active'"))["n"] == 1  # type: ignore[index]


async def test_unban_makes_earlier_downvotes_count_again(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    await vote(migrated_client, cid, "down", D)
    await vote(migrated_client, cid, "down", E)
    await vote(migrated_client, cid, "down", (INSTANCE_A, IP_A))
    assert (await row(migrated_db, cid))["status"] == "removed"
    await ban(migrated_client, INSTANCE_A)
    assert (await row(migrated_db, cid))["status"] == "active"
    await admin(
        migrated_client, "POST", f"/admin/submitters/{pub(INSTANCE_A)}/shadowban", {"banned": False}
    )
    pattern = await row(migrated_db, cid)
    assert (pattern["status"], pattern["removal_reason"], pattern["counted_strikes"]) == (
        "removed",
        "strikes",
        3,
    )
    assert await migrated_db.fetch_all("SELECT op FROM changes") == [{"op": "remove"}]


async def test_ip_ban_purges_restores_and_hides_new_writes(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client, 0, (INSTANCE_C, IP_C))
    path = f"/admin/ip-hashes/{iph(IP_C)}/shadowban"
    banned = await admin(migrated_client, "POST", path, {"banned": True, "purge": True})
    assert banned.json() == {"shadowbanned": True, "purged": 1, "restored": 0}
    assert (await row(migrated_db, cid))["status"] == "hidden"
    fresh = await post(migrated_client, body(text_template=TEXT + " via new id"), "9" * 64, IP_C)
    assert fresh.status_code == 201
    assert await feed(migrated_client) == []
    again = await admin(migrated_client, "POST", path, {"banned": True})
    assert again.status_code == 200
    restored = await admin(migrated_client, "POST", path, {"banned": False, "restore": True})
    assert restored.json() == {"shadowbanned": False, "purged": 0, "restored": 2}
    assert len(await feed(migrated_client)) == 2


async def test_ad_scope_actions_bump_the_version_once(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    added = await admin(
        migrated_client,
        "POST",
        "/admin/ad-scopes",
        {
            "action": "add",
            "kind": "ad_platform",
            "id": "adserve_example",
            "name": "AdServe",
            "signatures": ["adserve.example"],
        },
    )
    assert added.json() == {
        "ad_scopes_version": 2,
        "kind": "ad_platform",
        "id": "adserve_example",
        "state": "published",
    }
    served = (await migrated_client.get("/v1/ad-scopes")).json()
    assert served["ad_scopes_version"] == 2 and served["published_at"] == "2026-11-30T17:40:00Z"
    entry = served["ad_platforms"][-1]
    assert (entry["id"], entry["added_in"], entry["retired"]) == ("adserve_example", 2, False)
    candidate = await admin(
        migrated_client,
        "POST",
        "/admin/ad-scopes",
        {
            "action": "add",
            "kind": "network",
            "id": "example_media",
            "name": "Example Media",
            "signatures": ["x"],
            "active_show_count": 41,
        },
    )
    assert candidate.json()["state"] == "candidate" and candidate.json()["ad_scopes_version"] == 2
    assert "example_media" not in {
        n["id"] for n in (await migrated_client.get("/v1/ad-scopes")).json()["networks"]
    }
    listing = (await admin(migrated_client, "GET", "/admin/ad-scopes")).json()
    assert (
        listing["candidates"][0]["id"] == "example_media"
        and listing["candidates"][0]["active_show_count"] == 41
    )
    approved = await admin(
        migrated_client,
        "POST",
        "/admin/ad-scopes",
        {"action": "approve", "kind": "network", "id": "example_media"},
    )
    assert approved.json()["ad_scopes_version"] == 3
    assert "example_media" in {
        n["id"] for n in (await migrated_client.get("/v1/ad-scopes")).json()["networks"]
    }
    retired = await admin(
        migrated_client,
        "POST",
        "/admin/ad-scopes",
        {"action": "retire", "kind": "network", "id": "example_media"},
    )
    assert retired.json() == {
        "ad_scopes_version": 4,
        "kind": "network",
        "id": "example_media",
        "state": "retired",
    }
    for bad in (
        {"action": "approve", "kind": "network", "id": "example_media"},
        {"action": "retire", "kind": "network", "id": "example_media"},
        {"action": "add", "kind": "network", "id": "example_media", "name": "n", "signatures": []},
    ):
        assert (await admin(migrated_client, "POST", "/admin/ad-scopes", bad)).status_code == 409
    missing = await admin(
        migrated_client,
        "POST",
        "/admin/ad-scopes",
        {"action": "retire", "kind": "network", "id": "nope"},
    )
    assert missing.status_code == 404
    assert (
        await migrated_db.fetch_one("SELECT value FROM settings WHERE key = 'ad_scopes_version'")
    ) == {"value": "4"}
    # A retired network stays valid for old patterns but is refused for new ones.
    refused = await post(
        migrated_client, body(tier="network", network_id="example_media", sponsor_tags=[])
    )
    assert codes(refused) == ["tier"]
