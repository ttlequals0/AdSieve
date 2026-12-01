"""
A struck withdrawal reflects the strikes that existed at the moment of withdrawal: a later vote
never frees the text, only a ban of a striker or its network does, and lifting the ban restores it.
"""

from httpx import AsyncClient

from app.core.database import SqliteDatabase
from tests.test_admin_routes import admin
from tests.test_submit_route import body, post
from tests.test_vote_route import D, E, pattern, publish, vote
from tests.write_helpers import INSTANCE_B, INSTANCE_C, IP_B, IP_C, pub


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
