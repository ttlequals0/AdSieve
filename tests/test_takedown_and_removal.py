"""
Takedown reaches every copy of the text and every status, and nothing republishes it; removing
a hidden duplicate is not an error.
"""

import pytest
from httpx import AsyncClient

from app.core.database import SqliteDatabase
from tests.test_admin_routes import admin, ban
from tests.test_submit_route import TEXT, body, post
from tests.test_vote_route import pattern, publish, vote
from tests.write_helpers import INSTANCE_A, INSTANCE_B, INSTANCE_C, IP_A, IP_B, IP_C, pub


async def takedown(client: AsyncClient, cid: str) -> None:
    done = await admin(client, "POST", f"/admin/patterns/{cid}/remove", {"reason": "takedown"})
    assert done.status_code == 200, done.text


@pytest.mark.parametrize("target_old", [False, True])
async def test_takedown_after_withdrawal_and_resubmission_erases_both_copies(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase, target_old: bool
) -> None:
    old = await publish(migrated_client)
    assert (await vote(migrated_client, old, "down", (INSTANCE_B, IP_B))).json()["withdrawn"]
    new = await publish(migrated_client)
    await takedown(migrated_client, old if target_old else new)
    rows = await migrated_db.fetch_all("SELECT status, removal_reason, text_template FROM patterns")
    assert len(rows) == 2
    assert all(
        r == {"status": "removed", "removal_reason": "takedown", "text_template": ""} for r in rows
    )
    assert (await post(migrated_client, body())).json()["reasons"][0]["code"] == "taken_down"


async def test_takedown_works_on_an_already_removed_pattern_and_tells_clients(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    await vote(migrated_client, cid, "down", (INSTANCE_B, IP_B))  # withdrawn
    first = (await migrated_db.fetch_one("SELECT seq FROM changes"))["seq"]  # type: ignore[index]
    await takedown(migrated_client, cid)
    row = await pattern(migrated_db, cid)
    assert (row["text_template"], row["status"], row["removal_reason"]) == (
        "",
        "removed",
        "takedown",
    )
    assert (await migrated_db.fetch_one("SELECT seq FROM changes"))["seq"] > first  # type: ignore[index,operator]
    delta = (await migrated_client.get("/v1/changes", params={"since": first})).json()["changes"]
    assert [(c["op"], c["reason"]) for c in delta] == [("remove", "takedown")]


async def test_takedown_blanks_a_hidden_copy_without_publishing_anything(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    await post(migrated_client, body(), INSTANCE_A, IP_A)
    await ban(migrated_client, INSTANCE_A, purge=True)
    hidden = (await migrated_db.fetch_one("SELECT community_id FROM patterns"))["community_id"]  # type: ignore[index]
    await takedown(migrated_client, hidden)
    row = await pattern(migrated_db, hidden)
    assert (row["status"], row["text_template"], row["removal_reason"]) == (
        "hidden",
        "",
        "takedown",
    )
    again = await post(migrated_client, body(), INSTANCE_C, IP_C)
    assert again.json()["reasons"][0]["code"] == "taken_down"


async def test_takedown_blanks_every_row_with_the_hash(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    other_language = (
        await post(
            migrated_client,
            body(sponsor="Acme Supplies", sponsor_aliases=["Acme"]),
            INSTANCE_C,
            IP_C,
        )
    ).json()["community_id"]
    await post(migrated_client, body(), INSTANCE_A, IP_A)  # exists, then banned: hidden copy
    await ban(migrated_client, INSTANCE_A)
    hidden = await post(migrated_client, body(text_template=TEXT + " zz"), INSTANCE_A, IP_A)
    await migrated_db.execute(
        "UPDATE patterns SET canonical_hash = (SELECT canonical_hash FROM patterns WHERE community_id = ?) "
        "WHERE community_id = ?",
        [cid, hidden.json()["community_id"]],
    )
    await takedown(migrated_client, cid)
    rows = await migrated_db.fetch_all("SELECT community_id, status, text_template FROM patterns")
    assert {r["text_template"] for r in rows} == {""}
    by_id = {r["community_id"]: r["status"] for r in rows}
    assert by_id[cid] == by_id[other_language] == "removed"
    assert by_id[hidden.json()["community_id"]] == "hidden"
    feed = (await migrated_client.get("/v1/changes", params={"since": 0})).json()["changes"]
    assert feed == []
    delta = (await migrated_client.get("/v1/changes", params={"since": 1})).json()["changes"]
    assert {c["community_id"] for c in delta} == {cid, other_language}


async def test_no_restore_path_republishes_taken_down_text(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    await post(migrated_client, body(text_template=TEXT + " other"), INSTANCE_C, IP_C)
    await ban(migrated_client, INSTANCE_C, purge=True)
    row = await migrated_db.fetch_one(
        "SELECT community_id FROM patterns WHERE submitter_id = ?", [pub(INSTANCE_C)]
    )
    held = row["community_id"]  # type: ignore[index]
    await takedown(migrated_client, cid)
    # A hidden row that slipped past the blanket update: the hash alone must still block it.
    await migrated_db.execute(
        "UPDATE patterns SET removal_reason = NULL, removed_at = NULL, text_template = 'x', "
        "canonical_hash = (SELECT canonical_hash FROM patterns WHERE community_id = ?) "
        "WHERE community_id = ?",
        [cid, held],
    )
    restored = await admin(
        migrated_client,
        "POST",
        f"/admin/submitters/{pub(INSTANCE_C)}/shadowban",
        {"banned": False, "restore": True},
    )
    assert restored.json()["restored"] == 0
    assert (await pattern(migrated_db, held))["status"] == "hidden"
    await migrated_db.execute(
        "UPDATE patterns SET status='removed', removal_reason='other', sponsor_key='zz' WHERE community_id = ?",
        [held],
    )
    assert (
        await admin(migrated_client, "POST", f"/admin/patterns/{held}/restore")
    ).status_code == 409


async def test_removing_a_hidden_duplicate_is_not_an_error(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    await post(migrated_client, body(), INSTANCE_A, IP_A)
    await ban(migrated_client, INSTANCE_A, purge=True)
    hidden = (await migrated_db.fetch_one("SELECT community_id FROM patterns"))["community_id"]  # type: ignore[index]
    await post(migrated_client, body(), INSTANCE_B, IP_B)  # the text is published meanwhile
    done = await admin(
        migrated_client, "POST", f"/admin/patterns/{hidden}/remove", {"reason": "abuse"}
    )
    assert done.status_code == 200
    row = await pattern(migrated_db, hidden)
    assert (row["status"], row["removal_reason"]) == ("hidden", "abuse")
    restored = await admin(
        migrated_client,
        "POST",
        f"/admin/submitters/{pub(INSTANCE_A)}/shadowban",
        {"banned": False, "restore": True},
    )
    assert restored.json()["restored"] == 0
