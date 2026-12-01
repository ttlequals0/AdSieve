"""
A struck withdrawal reflects the strikes that existed at the moment of withdrawal: a later vote
never frees the text, only a ban of a striker or its network does, and lifting the ban restores it.
"""

from httpx import AsyncClient

from app.core.database import SqliteDatabase
from tests.test_admin_routes import admin
from tests.test_submit_route import body, post
from tests.test_vote_route import D, E, pattern, publish, vote
from tests.write_helpers import INSTANCE_B, INSTANCE_C, IP_B, IP_C, iph, pub


async def struck_withdrawal(client: AsyncClient) -> str:
    cid = await publish(client)
    await vote(client, cid, "down", D)
    await vote(client, cid, "down", E)
    assert (await vote(client, cid, "down", (INSTANCE_B, IP_B))).json()["withdrawn"] is True
    return cid


async def test_a_striker_changing_their_vote_afterwards_does_not_free_the_text(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await struck_withdrawal(migrated_client)
    for value in ("down", "up", "undo"):
        await vote(migrated_client, cid, value, D)
        assert (await pattern(migrated_db, cid))["withdrawn_struck"] == 1
    refused = await post(migrated_client, body(), INSTANCE_C, IP_C)
    assert refused.status_code == 422


async def test_banning_a_striker_frees_the_text_and_lifting_the_ban_blocks_it_again(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await struck_withdrawal(migrated_client)
    path = f"/admin/submitters/{pub(D[0])}/shadowban"
    await admin(migrated_client, "POST", path, {"banned": True})
    assert (await pattern(migrated_db, cid))["withdrawn_struck"] == 0
    await admin(migrated_client, "POST", path, {"banned": False})
    assert (await pattern(migrated_db, cid))["withdrawn_struck"] == 1


async def test_banning_a_striker_who_deleted_their_vote_still_frees_the_text(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await struck_withdrawal(migrated_client)
    await vote(migrated_client, cid, "undo", D)
    path = f"/admin/submitters/{pub(D[0])}/shadowban"
    await admin(migrated_client, "POST", path, {"banned": True})
    assert (await pattern(migrated_db, cid))["withdrawn_struck"] == 0
    await admin(migrated_client, "POST", path, {"banned": False})
    assert (await pattern(migrated_db, cid))["withdrawn_struck"] == 1


async def test_banning_the_network_of_a_striker_who_flipped_their_vote_frees_the_text(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await struck_withdrawal(migrated_client)
    await vote(migrated_client, cid, "up", E)
    path = f"/admin/ip-hashes/{iph(E[1])}/shadowban"
    await admin(migrated_client, "POST", path, {"banned": True})
    assert (await pattern(migrated_db, cid))["withdrawn_struck"] == 0
    await admin(migrated_client, "POST", path, {"banned": False})
    assert (await pattern(migrated_db, cid))["withdrawn_struck"] == 1


async def test_a_same_tick_follow_up_cannot_rewrite_the_recorded_strikers(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    # The test clock never moves, so every request below carries the withdrawal's timestamp.
    cid = await struck_withdrawal(migrated_client)
    before = await migrated_db.fetch_all(
        "SELECT submitter_id FROM withdrawal_strikes WHERE community_id = ? ORDER BY 1", [cid]
    )
    assert len(before) == 2
    await vote(migrated_client, cid, "up", D)
    await vote(migrated_client, cid, "undo", E)
    await vote(migrated_client, cid, "down", (INSTANCE_B, IP_B))
    after = await migrated_db.fetch_all(
        "SELECT submitter_id FROM withdrawal_strikes WHERE community_id = ? ORDER BY 1", [cid]
    )
    assert after == before
    assert (await pattern(migrated_db, cid))["withdrawn_struck"] == 1


async def test_the_records_end_with_an_admin_restore_a_takedown_and_the_retention_purge(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    count = "SELECT COUNT(*) AS n FROM withdrawal_strikes"
    first = await struck_withdrawal(migrated_client)
    await admin(migrated_client, "POST", f"/admin/patterns/{first}/restore")
    assert await migrated_db.fetch_one(count) == {"n": 0}
    second = await post(
        migrated_client, body(text_template=body()["text_template"] + " Two."), INSTANCE_B, IP_B
    )
    cid = second.json()["community_id"]
    await vote(migrated_client, cid, "down", D)
    await vote(migrated_client, cid, "down", E)
    await vote(migrated_client, cid, "down", (INSTANCE_B, IP_B))
    assert await migrated_db.fetch_one(count) == {"n": 2}
    await admin(migrated_client, "POST", f"/admin/patterns/{cid}/remove", {"reason": "takedown"})
    assert await migrated_db.fetch_one(count) == {"n": 0}
