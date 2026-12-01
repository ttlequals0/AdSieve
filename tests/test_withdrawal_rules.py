"""
Removed text is refused on its hash, except text its owner withdrew: that blocks nobody, and a
withdrawal cannot be used to shed strikes that had started counting.
"""

from httpx import AsyncClient

from app.core.database import SqliteDatabase
from tests.test_admin_routes import admin, ban
from tests.test_submit_route import body, post
from tests.test_vote_route import D, E, pattern, publish, vote
from tests.write_helpers import INSTANCE_A, INSTANCE_B, INSTANCE_C, IP_A, IP_B, IP_C, pub


async def withdraw(client: AsyncClient, cid: str) -> None:
    done = await vote(client, cid, "down", (INSTANCE_B, IP_B))
    assert done.json()["withdrawn"] is True


async def strike_out(client: AsyncClient, cid: str) -> None:
    for who in ((INSTANCE_A, IP_A), D, E):
        await vote(client, cid, "down", who)


async def test_strike_removed_text_stays_refused_under_another_language_or_sponsor(
    migrated_client: AsyncClient,
) -> None:
    cid = await publish(migrated_client)
    await strike_out(migrated_client, cid)
    for change in (
        {},
        {"source_language": "de"},
        {"sponsor": "Acme Supplies", "sponsor_aliases": ["Acme"]},
    ):
        refused = await post(migrated_client, body(**change), INSTANCE_C, IP_C)
        assert refused.status_code == 422
        assert refused.json()["reasons"][0]["code"] == "previously_removed"


async def test_withdrawn_text_is_accepted_from_another_instance_and_from_the_owner(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    await withdraw(migrated_client, cid)
    other = await post(migrated_client, body(), INSTANCE_C, IP_C)
    assert other.status_code == 201 and other.json()["community_id"] != cid
    owner = await post(migrated_client, body(source_language="de"), INSTANCE_B, IP_B)
    assert owner.status_code == 201
    feed = (await migrated_client.get("/v1/changes", params={"since": 0})).json()["changes"]
    assert len(feed) == 2


async def test_withdraw_and_resubmit_starts_a_new_pattern_and_cannot_dodge_strikes(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    await vote(migrated_client, cid, "down", D)
    await vote(migrated_client, cid, "down", E)
    await withdraw(migrated_client, cid)
    row = await pattern(migrated_db, cid)
    assert (row["status"], row["removal_reason"], row["withdrawn_struck"]) == (
        "removed",
        "withdrawn",
        1,
    )
    again = await post(migrated_client, body(), INSTANCE_B, IP_B)
    assert again.status_code == 422 and again.json()["reasons"][0]["code"] == "previously_removed"
    # Banning and unbanning a striker never restores it; clients see an ordinary removal.
    await ban(migrated_client, INSTANCE_A)
    for who in (D, E):
        path = f"/admin/submitters/{pub(who[0])}/shadowban"
        await admin(migrated_client, "POST", path, {"banned": True})
        await admin(migrated_client, "POST", path, {"banned": False})
    assert (await pattern(migrated_db, cid))["status"] == "removed"
    delta = (await migrated_client.get("/v1/changes", params={"since": 0})).json()["changes"]
    assert delta == []
    delta = (await migrated_client.get("/v1/changes", params={"since": 1})).json()["changes"]
    assert [(c["op"], c["reason"]) for c in delta] == [("remove", "withdrawn")]


async def test_a_plain_withdrawal_keeps_its_votes_on_the_old_row(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    await vote(migrated_client, cid, "up", D)
    await withdraw(migrated_client, cid)
    assert (await pattern(migrated_db, cid))["removal_reason"] == "withdrawn"
    fresh = (await post(migrated_client, body(), INSTANCE_B, IP_B)).json()["community_id"]
    new = await pattern(migrated_db, fresh)
    assert (new["upvotes"], new["counted_strikes"], new["status"]) == (0, 0, "active")
    assert (await pattern(migrated_db, cid))["upvotes"] == 1


async def test_a_banned_writers_withdrawn_hidden_text_blocks_nobody(
    migrated_client: AsyncClient,
) -> None:
    await post(
        migrated_client, body(text_template=body()["text_template"] + " x"), INSTANCE_A, IP_A
    )
    await ban(migrated_client, INSTANCE_A)
    hidden = (await post(migrated_client, body(), INSTANCE_A, IP_A)).json()["community_id"]
    await vote(migrated_client, hidden, "down", (INSTANCE_A, IP_A))
    other = await post(migrated_client, body(), INSTANCE_C, IP_C)
    assert other.status_code == 201


async def test_takedown_wins_over_an_earlier_withdrawal(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    await withdraw(migrated_client, cid)
    done = await admin(
        migrated_client, "POST", f"/admin/patterns/{cid}/remove", {"reason": "takedown"}
    )
    assert done.status_code == 200
    refused = await post(migrated_client, body(), INSTANCE_C, IP_C)
    assert refused.json()["reasons"][0]["code"] == "taken_down"
    assert (await pattern(migrated_db, cid))["removal_reason"] == "takedown"


async def test_a_sockpuppet_on_the_owners_network_cannot_make_the_text_unsubmittable(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    # Two instance IDs on one network; the voter has the lower public ID and so is the counted one.
    owner, voter = (
        (INSTANCE_B, INSTANCE_C) if pub(INSTANCE_C) < pub(INSTANCE_B) else (INSTANCE_C, INSTANCE_B)
    )
    cid = (await post(migrated_client, body(), owner, IP_B)).json()["community_id"]
    await vote(migrated_client, cid, "down", (voter, IP_B))
    await vote(migrated_client, cid, "down", (owner, IP_B))
    row = await pattern(migrated_db, cid)
    assert (row["status"], row["removal_reason"], row["withdrawn_struck"]) == (
        "removed",
        "withdrawn",
        0,
    )
    again = await post(migrated_client, body(), INSTANCE_A, IP_A)
    assert again.status_code == 201


async def test_one_other_network_below_the_threshold_is_a_plain_withdrawal(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    await vote(migrated_client, cid, "down", D)
    await withdraw(migrated_client, cid)
    assert (await pattern(migrated_db, cid))["withdrawn_struck"] == 0
    assert (await post(migrated_client, body(), INSTANCE_C, IP_C)).status_code == 201


async def test_strikes_one_short_of_the_threshold_make_the_withdrawal_struck(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    await vote(migrated_client, cid, "down", D)
    await vote(migrated_client, cid, "down", E)
    await withdraw(migrated_client, cid)
    assert (await pattern(migrated_db, cid))["withdrawn_struck"] == 1


async def test_the_threshold_is_read_from_the_settings(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    await migrated_db.execute("UPDATE settings SET value = '5' WHERE key = 'strike_threshold'")
    cid = await publish(migrated_client)
    await vote(migrated_client, cid, "down", D)
    await vote(migrated_client, cid, "down", E)
    await withdraw(migrated_client, cid)
    assert (await pattern(migrated_db, cid))["withdrawn_struck"] == 0


async def test_banning_a_striker_frees_a_struck_withdrawal(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    await vote(migrated_client, cid, "down", D)
    await vote(migrated_client, cid, "down", E)
    await withdraw(migrated_client, cid)
    assert (await post(migrated_client, body(), INSTANCE_C, IP_C)).status_code == 422
    await admin(
        migrated_client, "POST", f"/admin/submitters/{pub(D[0])}/shadowban", {"banned": True}
    )
    assert (await pattern(migrated_db, cid))["withdrawn_struck"] == 0
    assert (await post(migrated_client, body(), INSTANCE_C, IP_C)).status_code == 201
