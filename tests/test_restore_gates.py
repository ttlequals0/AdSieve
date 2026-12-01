"""
An unban restore, a ban-time strike undo and an admin restore never publish text a fresh
submission would be refused for: removed or taken-down text, in both stopword modes.
"""

import pytest
from httpx import AsyncClient

from app.core.database import SqliteDatabase
from tests.test_admin_routes import admin, ban
from tests.test_submit_route import TEXT, body, post
from tests.test_vote_route import D, E, pattern, publish, vote
from tests.write_helpers import INSTANCE_A, INSTANCE_B, INSTANCE_C, IP_A, IP_B, IP_C, iph, pub


async def hidden_copy(client: AsyncClient, **change: object) -> str:
    """INSTANCE_C publishes once, is banned, then submits the text (stored hidden)."""
    await post(client, body(text_template=TEXT + " Zero."), INSTANCE_C, IP_C)
    await ban(client, INSTANCE_C)
    made = await post(client, body(**change), INSTANCE_C, IP_C)
    assert made.status_code == 201
    return str(made.json()["community_id"])


async def unban(client: AsyncClient) -> None:
    path = f"/admin/submitters/{pub(INSTANCE_C)}/shadowban"
    await admin(client, "POST", path, {"banned": False, "restore": True})


async def test_unban_restore_keeps_text_removed_under_another_language_hidden(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    hidden = await hidden_copy(migrated_client)
    other = await post(migrated_client, body(source_language="de"), INSTANCE_B, IP_B)
    await admin(
        migrated_client,
        "POST",
        f"/admin/patterns/{other.json()['community_id']}/remove",
        {"reason": "other"},
    )
    await unban(migrated_client)
    assert (await pattern(migrated_db, hidden))["status"] == "hidden"


async def test_unban_restore_keeps_taken_down_text_hidden_in_both_hash_modes(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    hidden = await hidden_copy(migrated_client, source_language="de")
    other = await post(migrated_client, body(), INSTANCE_B, IP_B)
    await admin(
        migrated_client,
        "POST",
        f"/admin/patterns/{other.json()['community_id']}/remove",
        {"reason": "takedown"},
    )
    await unban(migrated_client)
    assert (await pattern(migrated_db, hidden))["status"] == "hidden"


async def test_unban_restore_still_publishes_clean_text(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    hidden = await hidden_copy(migrated_client)
    await unban(migrated_client)
    assert (await pattern(migrated_db, hidden))["status"] == "active"


async def test_a_withdrawn_hidden_copy_does_not_block_restoring_its_replacement(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    old = await hidden_copy(migrated_client)
    assert (await vote(migrated_client, old, "down", (INSTANCE_C, IP_C))).json()["withdrawn"]
    replacement = await post(migrated_client, body(), INSTANCE_C, IP_C)
    assert replacement.status_code == 201
    await unban(migrated_client)
    assert (await pattern(migrated_db, replacement.json()["community_id"]))["status"] == "active"
    assert (await pattern(migrated_db, old))["status"] == "hidden"


async def test_a_ban_does_not_republish_a_banned_owners_strike_removed_pattern(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    owner = ("d" * 64, "192.0.2.200")
    cid = (await post(migrated_client, body(), *owner)).json()["community_id"]
    voters = [("1" * 64, "198.51.100.1"), ("2" * 64, "198.51.100.2"), ("3" * 64, "198.51.100.3")]
    for who in voters:
        await vote(migrated_client, cid, "down", who)
    assert (await pattern(migrated_db, cid))["status"] == "removed"
    await ban(migrated_client, owner[0], purge=True)
    path = f"/admin/ip-hashes/{iph(voters[0][1])}/shadowban"
    await admin(migrated_client, "POST", path, {"banned": True})
    assert (await pattern(migrated_db, cid))["status"] == "removed"


async def test_admin_restore_of_a_withdrawn_pattern_after_its_text_was_resubmitted_is_409(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    await vote(migrated_client, cid, "down", (INSTANCE_B, IP_B))
    assert (await post(migrated_client, body(), INSTANCE_A, IP_A)).status_code == 201
    done = await admin(migrated_client, "POST", f"/admin/patterns/{cid}/restore")
    assert done.status_code == 409 and done.json()["code"] == "invalid_state"
    assert (await pattern(migrated_db, cid))["status"] == "removed"


async def test_a_takedown_between_the_gates_and_the_insert_refuses_the_submission(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    from tests.test_vote_route import armed

    cid = await publish(migrated_client)
    wrapper = await armed(migrated_db)

    async def takedown() -> None:
        await admin(
            migrated_client, "POST", f"/admin/patterns/{cid}/remove", {"reason": "takedown"}
        )

    wrapper.arm(takedown)
    late = await post(migrated_client, body(source_language="de"), INSTANCE_C, IP_C)
    assert late.status_code == 422 and late.json()["reasons"][0]["code"] == "taken_down"
    stored = await migrated_db.fetch_one("SELECT COUNT(*) AS n FROM patterns")
    assert stored == {"n": 1}
    assert await migrated_db.fetch_all("SELECT 1 FROM changes WHERE op = 'upsert'") == []


async def test_a_purged_pattern_reaches_clients_with_a_neutral_reason(
    migrated_client: AsyncClient,
) -> None:
    await publish(migrated_client)
    await ban(migrated_client, INSTANCE_B, purge=True)
    delta = (await migrated_client.get("/v1/changes", params={"since": 1})).json()["changes"]
    assert [(c["op"], c["reason"]) for c in delta] == [("remove", "other")]


async def test_an_admin_removal_for_abuse_keeps_its_reason(migrated_client: AsyncClient) -> None:
    cid = await publish(migrated_client)
    await admin(migrated_client, "POST", f"/admin/patterns/{cid}/remove", {"reason": "abuse"})
    delta = (await migrated_client.get("/v1/changes", params={"since": 1})).json()["changes"]
    assert [(c["op"], c["reason"]) for c in delta] == [("remove", "abuse")]


async def strike_removed_with_a_removed_copy_elsewhere(client: AsyncClient) -> tuple[str, str]:
    """A pattern removed by strikes, and the same text under another sponsor removed by an admin."""
    p = await publish(client)
    other = await post(
        client, body(sponsor="Acme Supplies", sponsor_aliases=["Acme"]), INSTANCE_C, IP_C
    )
    q = str(other.json()["community_id"])
    for who in ((INSTANCE_A, IP_A), D, E):
        await vote(client, p, "down", who)
    await admin(client, "POST", f"/admin/patterns/{q}/remove", {"reason": "abuse"})
    return p, q


async def test_a_ban_does_not_undo_a_strike_removal_when_the_text_was_removed_elsewhere(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    p, _ = await strike_removed_with_a_removed_copy_elsewhere(migrated_client)
    assert (await pattern(migrated_db, p))["status"] == "removed"
    await ban(migrated_client, INSTANCE_A)
    assert (await pattern(migrated_db, p))["status"] == "removed"


async def test_a_ban_undoes_a_strike_removal_only_when_the_other_hash_is_known(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    p = await publish(migrated_client)
    for who in ((INSTANCE_A, IP_A), D, E):
        await vote(migrated_client, p, "down", who)
    known = (await pattern(migrated_db, p))["other_hash"]
    await migrated_db.execute("UPDATE patterns SET other_hash = NULL")
    await ban(migrated_client, INSTANCE_A)
    assert (await pattern(migrated_db, p))["status"] == "removed"
    await migrated_db.execute("UPDATE patterns SET other_hash = ?", [known])
    await admin(
        migrated_client, "POST", f"/admin/submitters/{pub(D[0])}/shadowban", {"banned": True}
    )
    assert (await pattern(migrated_db, p))["status"] == "active"


async def test_an_admin_restore_waits_for_the_other_hash(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    p = await publish(migrated_client)
    await admin(migrated_client, "POST", f"/admin/patterns/{p}/remove", {"reason": "abuse"})
    known = (await pattern(migrated_db, p))["other_hash"]
    await migrated_db.execute("UPDATE patterns SET other_hash = NULL")
    refused = await admin(migrated_client, "POST", f"/admin/patterns/{p}/restore")
    assert refused.status_code == 409 and "seed import" in refused.json()["message"]
    assert (await pattern(migrated_db, p))["status"] == "removed"
    await migrated_db.execute("UPDATE patterns SET other_hash = ?", [known])
    assert (await admin(migrated_client, "POST", f"/admin/patterns/{p}/restore")).status_code == 200


async def test_an_admin_restore_does_not_publish_text_removed_elsewhere(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    p, q = await strike_removed_with_a_removed_copy_elsewhere(migrated_client)
    refused = await admin(migrated_client, "POST", f"/admin/patterns/{p}/restore")
    assert refused.status_code == 409 and refused.json()["code"] == "invalid_state"
    assert (await pattern(migrated_db, p))["status"] == "removed"
    # The admin clears the blocking row first, as the rule says.
    await migrated_db.execute(
        "UPDATE patterns SET removal_reason = 'withdrawn' WHERE community_id = ?", [q]
    )
    done = await admin(migrated_client, "POST", f"/admin/patterns/{p}/restore")
    assert done.status_code == 200


@pytest.mark.parametrize("show_tier", [False, True])
async def test_a_restored_variant_whose_parent_stays_unpublished_loses_its_link(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase, show_tier: bool
) -> None:
    await post(migrated_client, body(text_template=TEXT + " Seed row."), INSTANCE_C, IP_C)
    await ban(migrated_client, INSTANCE_C)
    parent = (await post(migrated_client, body(), INSTANCE_C, IP_C)).json()["community_id"]
    scope = (
        {"tier": "show", "show_guid": "917393e3-1b1e-5cef-ace4-edaa54e1f810"} if show_tier else {}
    )
    child = await post(
        migrated_client,
        body(text_template=TEXT + " Use code PODCAST for more.", variant_of=parent, **scope),
        INSTANCE_C,
        IP_C,
    )
    assert child.json()["result"] == "variant"
    other = await post(
        migrated_client, body(sponsor="Acme Supplies", sponsor_aliases=["Acme"]), INSTANCE_B, IP_B
    )
    await admin(
        migrated_client,
        "POST",
        f"/admin/patterns/{other.json()['community_id']}/remove",
        {"reason": "abuse"},
    )
    await unban(migrated_client)
    assert (await pattern(migrated_db, parent))["status"] == "hidden"
    assert (await pattern(migrated_db, child.json()["community_id"]))["variant_of"] is None
    if show_tier:
        return
    feed = (await migrated_client.get("/v1/changes", params={"since": 0})).json()["changes"]
    linked = {c["community_id"]: c["pattern"]["variant_of"] for c in feed}
    assert linked[child.json()["community_id"]] is None
