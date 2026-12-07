"""
POST /admin/patterns/{id}/correct: the submission gates, derived columns, the change row and conflicts.
"""

from typing import Any

from httpx import AsyncClient

from app import seed_data
from app.core.database import SqliteDatabase
from tests.test_admin_routes import admin, publish, row
from tests.test_submit_route import TEXT, body, post
from tests.write_helpers import INSTANCE_B, IP_B

SEED_NAME = seed_data.SPONSORS[0][0]


async def correct(client: AsyncClient, cid: str, **changes: Any) -> Any:
    return await admin(client, "POST", f"/admin/patterns/{cid}/correct", changes)


async def changes_for(db: SqliteDatabase, cid: str) -> list[dict[str, Any]]:
    return await db.fetch_all("SELECT op, changed_at FROM changes WHERE community_id = ?", [cid])


async def test_a_sponsor_correction_recomputes_what_derives_from_it_and_logs_an_upsert(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    before = await row(migrated_db, cid)
    await migrated_db.execute("UPDATE patterns SET sponsor = 'Acm', sponsor_key = 'acm'")
    await migrated_db.execute("DELETE FROM changes")
    response = await correct(migrated_client, cid, sponsor="Acme")
    assert response.status_code == 200, response.text
    after = await row(migrated_db, cid)
    assert (after["sponsor"], after["sponsor_key"], after["sponsor_match"]) == (
        "Acme",
        "acme",
        "unknown",
    )
    kept = {k: v for k, v in before.items() if k not in ("sponsor", "sponsor_key", "sponsor_match")}
    assert {k: after[k] for k in kept} == kept
    assert [c["op"] for c in await changes_for(migrated_db, cid)] == ["upsert"]
    feed = (await migrated_client.get("/v1/changes", params={"since": 0})).json()
    assert feed["changes"][0]["pattern"]["sponsor"] == "Acme"


async def test_a_seed_sponsor_is_classified_like_a_submission(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    text = f"{TEXT} Thanks to {SEED_NAME} too."
    created = await post(migrated_client, body(text_template=text), INSTANCE_B, IP_B)
    cid = created.json()["community_id"]
    response = await correct(migrated_client, cid, sponsor=SEED_NAME)
    assert response.status_code == 200, response.text
    assert (await row(migrated_db, cid))["sponsor_match"] == "exact"


async def test_a_category_can_be_set_where_none_was(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    await migrated_db.execute("UPDATE patterns SET category = NULL")
    response = await correct(migrated_client, cid, category="self_promo")
    assert response.status_code == 200
    assert (await row(migrated_db, cid))["category"] == "self_promo"


async def test_the_submission_gates_apply(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    named = await correct(migrated_client, cid, sponsor="Nowhere Inc")
    assert named.status_code == 200  # the alias in the text still names it
    await migrated_db.execute("UPDATE patterns SET sponsor_aliases = '[]'")
    refused = await correct(migrated_client, cid, sponsor="Nowhere Inc")
    assert refused.status_code == 422 and refused.json()["reasons"][0]["code"] == "category_rule"
    show_only = await correct(migrated_client, cid, category="intro")
    assert show_only.status_code == 422
    assert {r["field"] for r in show_only.json()["reasons"]} == {"sponsor", "tier"}
    common = await correct(migrated_client, cid, sponsor="Today")
    assert common.status_code == 422
    assert "sponsor_name" in [r["code"] for r in common.json()["reasons"]]


async def test_nothing_changes_when_the_values_match(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    await migrated_db.execute("DELETE FROM changes")
    assert (await correct(migrated_client, cid, sponsor="Acme")).status_code == 200
    assert await changes_for(migrated_db, cid) == []


async def test_a_correction_that_collides_names_the_holder_and_changes_nothing(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    holder = await publish(migrated_client)
    other = await publish(migrated_client, 1)
    await migrated_db.execute(
        "UPDATE patterns SET sponsor = 'Acme Corp', sponsor_key = 'acme corp', canonical_hash = "
        "(SELECT canonical_hash FROM patterns WHERE community_id = ?) WHERE community_id = ?",
        [holder, other],
    )
    before = await row(migrated_db, other)
    response = await correct(migrated_client, other, sponsor="Acme")
    assert response.status_code == 409 and response.json()["code"] == "invalid_state"
    assert holder in response.json()["message"]
    assert await row(migrated_db, other) == before


async def _collide(
    client: AsyncClient, db: SqliteDatabase, holder_status: str
) -> tuple[str, str, Any]:
    holder = await publish(client)
    other = await publish(client, 1)
    reason = "'strikes'" if holder_status == "removed" else "NULL"
    await db.execute(
        "UPDATE patterns SET sponsor = 'Acme Corp', sponsor_key = 'acme corp', canonical_hash = "
        "(SELECT canonical_hash FROM patterns WHERE community_id = ?) WHERE community_id = ?",
        [holder, other],
    )
    await db.execute(
        f"UPDATE patterns SET status = ?, removal_reason = {reason} WHERE community_id = ?",  # noqa: S608 - fixed constants only
        [holder_status, holder],
    )
    return holder, other, await correct(client, other, sponsor="Acme")


async def test_a_removed_pattern_does_not_block_a_correction(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    _, other, response = await _collide(migrated_client, migrated_db, "removed")
    assert response.status_code == 200
    assert (await row(migrated_db, other))["sponsor"] == "Acme"


async def test_an_archived_pattern_blocks_a_correction(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    holder, _, response = await _collide(migrated_client, migrated_db, "archived")
    assert response.status_code == 409 and holder in response.json()["message"]


async def test_a_linked_pattern_keeps_its_sponsor(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    parent = await publish(migrated_client)
    child = await publish(migrated_client, 1)
    await migrated_db.execute(
        "UPDATE patterns SET variant_of = ? WHERE community_id = ?", [parent, child]
    )
    assert (await correct(migrated_client, child, sponsor="ACME Co")).status_code == 409
    assert (await correct(migrated_client, parent, sponsor="ACME Co")).status_code == 409
    assert (await correct(migrated_client, child, sponsor="ACME")).status_code == 200  # same key


async def test_only_a_published_pattern_can_be_corrected(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    await migrated_db.execute("UPDATE patterns SET status = 'removed', removal_reason = 'other'")
    assert (await correct(migrated_client, cid, sponsor="ACME")).status_code == 409
    missing = await correct(migrated_client, "00000000-0000-4000-8000-000000000000", sponsor="A")
    assert missing.status_code == 404


async def test_a_locked_pattern_can_still_be_corrected_and_the_request_needs_a_field(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    await admin(migrated_client, "POST", f"/admin/patterns/{cid}/lock")
    assert (await correct(migrated_client, cid, sponsor="ACME")).status_code == 200
    assert (await correct(migrated_client, cid)).status_code == 422
    assert (await correct(migrated_client, cid, category=None)).status_code == 422
    assert (
        await migrated_client.post(f"/admin/patterns/{cid}/correct", json={})
    ).status_code == 401
