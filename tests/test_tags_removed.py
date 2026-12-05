"""Sponsor tags are gone from the wire (contract 0.16.0); a stored value is ignored."""

import json
from pathlib import Path

from httpx import AsyncClient
from jobs import mirror

from app.core.database import SqliteDatabase
from app.models.common import CONTRACT_VERSION
from app.services.moderation import admin_pattern
from tests.test_admin_routes import admin
from tests.test_minor_fixes import show
from tests.test_submit_route import body, codes, post

LEGACY_TAGS = '["business", "universal"]'


async def stored_with_tags(client: AsyncClient, db: SqliteDatabase, **changes: object) -> str:
    created = await post(client, body(**changes))
    assert created.status_code == 201, created.text
    cid = str(created.json()["community_id"])
    await db.execute(
        "UPDATE patterns SET sponsor_tags = ? WHERE community_id = ?", [LEGACY_TAGS, cid]
    )
    return cid


async def test_the_all_tier_needs_no_tags(migrated_client: AsyncClient) -> None:
    assert (await post(migrated_client, body())).status_code == 201


async def test_a_body_with_sponsor_tags_is_an_unknown_field(migrated_client: AsyncClient) -> None:
    response = await post(migrated_client, body(sponsor_tags=["business"]))
    assert response.status_code == 422
    assert codes(response) == ["shape_invalid"]
    assert response.json()["reasons"][0]["field"] == "sponsor_tags"


async def test_the_changes_feed_has_neither_tags_nor_a_vocabulary_version(
    migrated_client: AsyncClient,
) -> None:
    await post(migrated_client, body())
    feed = (await migrated_client.get("/v1/changes", params={"since": 0})).json()
    assert "vocabulary_version" not in feed
    assert "sponsor_tags" not in feed["changes"][0]["pattern"]


async def test_a_row_with_stored_tags_is_served_without_them(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase, tmp_path: Path
) -> None:
    await stored_with_tags(migrated_client, migrated_db)
    feed = await migrated_client.get("/v1/changes", params={"since": 0})
    assert feed.status_code == 200 and "sponsor_tags" not in feed.text
    assert "vocabulary_version" not in feed.text

    listing = await admin(migrated_client, "GET", "/admin/patterns")
    assert listing.status_code == 200 and "sponsor_tags" not in listing.text

    rows = [admin_pattern(r) for r in await migrated_db.fetch_all("SELECT * FROM patterns")]
    mirror.write_catalog(rows, tmp_path)
    public = json.loads((tmp_path / "catalog.json").read_text())["patterns"]
    assert len(public) == 1 and "sponsor_tags" not in public[0]


async def test_the_show_endpoint_serves_a_row_with_stored_tags(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    await stored_with_tags(migrated_client, migrated_db, **show())
    show_hash = (await migrated_db.fetch_one("SELECT show_hash FROM shows"))["show_hash"]
    response = await migrated_client.get(f"/v1/shows/{show_hash[:4]}")
    assert response.status_code == 200 and "sponsor_tags" not in response.text
    assert response.json()["shows"][0]["patterns"]


async def test_health_reports_the_tagless_contract(client: AsyncClient) -> None:
    assert CONTRACT_VERSION == "0.16.0"
    assert (await client.get("/health")).json()["contract_version"] == "0.16.0"
