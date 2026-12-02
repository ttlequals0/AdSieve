"""
An owner's downvote withdraws the pattern unless counted strikes from other networks are within
one of the removal threshold; then it is an ordinary vote that never counts, and the pattern
waits for removal or an admin. A withdrawal always frees the text.
"""

from httpx import AsyncClient

from app.core.database import SqliteDatabase
from tests.test_admin_routes import admin
from tests.test_submit_route import body, post
from tests.test_vote_route import D, E, F, pattern, publish, vote
from tests.write_helpers import INSTANCE_B, INSTANCE_C, IP_B, IP_C, pub

OWNER = (INSTANCE_B, IP_B)


async def two_strikes(client: AsyncClient) -> str:
    cid = await publish(client)
    await vote(client, cid, "down", D)
    await vote(client, cid, "down", E)
    return cid


async def test_with_two_other_networks_counted_the_owners_vote_does_not_withdraw(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await two_strikes(migrated_client)
    answer = await vote(migrated_client, cid, "down", OWNER)
    assert answer.status_code == 200 and answer.json()["withdrawn"] is False
    row = await pattern(migrated_db, cid)
    assert (row["status"], row["counted_strikes"], row["downvotes"]) == ("active", 2, 3)
    stored = await migrated_db.fetch_one(
        "SELECT counted FROM votes WHERE submitter_id = ?", [pub(INSTANCE_B)]
    )
    assert stored == {"counted": 0}
    await vote(migrated_client, cid, "down", F)
    assert (await pattern(migrated_db, cid))["removal_reason"] == "strikes"


async def test_with_one_other_network_the_owner_withdraws_and_the_text_is_free(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    await vote(migrated_client, cid, "down", D)
    answer = await vote(migrated_client, cid, "down", OWNER)
    assert answer.json()["withdrawn"] is True
    assert (await pattern(migrated_db, cid))["removal_reason"] == "withdrawn"
    assert (await post(migrated_client, body(), INSTANCE_C, IP_C)).status_code == 201


async def test_the_threshold_comes_from_the_settings(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    await migrated_db.execute("UPDATE settings SET value = '5' WHERE key = 'strike_threshold'")
    cid = await two_strikes(migrated_client)
    assert (await vote(migrated_client, cid, "down", OWNER)).json()["withdrawn"] is True


async def test_the_owner_cannot_pick_a_network_by_where_the_request_comes_from(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await two_strikes(migrated_client)
    from_a_strikers_network = await vote(migrated_client, cid, "down", (INSTANCE_B, E[1]))
    assert from_a_strikers_network.json()["withdrawn"] is False
    assert (await pattern(migrated_db, cid))["status"] == "active"


async def test_an_earlier_vote_from_another_network_changes_nothing(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await two_strikes(migrated_client)
    await vote(migrated_client, cid, "up", (INSTANCE_B, E[1]))
    assert (await vote(migrated_client, cid, "down", OWNER)).json()["withdrawn"] is False


async def test_a_banned_strikers_vote_does_not_block_a_withdrawal(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await two_strikes(migrated_client)
    await admin(
        migrated_client, "POST", f"/admin/submitters/{pub(D[0])}/shadowban", {"banned": True}
    )
    assert (await vote(migrated_client, cid, "down", OWNER)).json()["withdrawn"] is True


async def test_unban_after_the_owner_resubmitted_freed_text_is_not_an_error(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await two_strikes(migrated_client)
    path = f"/admin/submitters/{pub(D[0])}/shadowban"
    await admin(migrated_client, "POST", path, {"banned": True})
    await vote(migrated_client, cid, "down", OWNER)
    again = await post(migrated_client, body(), INSTANCE_B, IP_B)
    assert again.status_code == 201
    done = await admin(migrated_client, "POST", path, {"banned": False, "restore": True})
    assert done.status_code == 200
    assert (await pattern(migrated_db, cid))["status"] == "removed"
    assert (await pattern(migrated_db, again.json()["community_id"]))["status"] == "active"


async def test_two_networks_cannot_make_text_unsubmittable(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await two_strikes(migrated_client)
    await vote(migrated_client, cid, "down", OWNER)
    assert (await pattern(migrated_db, cid))["status"] == "active"
    assert (await post(migrated_client, body(), INSTANCE_C, IP_C)).json()["result"] == "duplicate"
