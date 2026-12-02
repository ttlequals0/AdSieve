"""
One text has two canonical hashes, the English stopword path and the other languages' path. A
takedown and the removed-text refusal must hold under every language tag, both ways round.
"""

import pytest
from httpx import AsyncClient

from app.core.database import SqliteDatabase
from tests.test_admin_routes import admin
from tests.test_submit_route import TEXT, body, post
from tests.write_helpers import INSTANCE_A, INSTANCE_B, INSTANCE_C, IP_A, IP_B, IP_C


def tagged(lang: str) -> dict[str, object]:
    return body(source_language=lang)


@pytest.mark.parametrize(
    ("first", "later"), [("en", "de"), ("en", "zh"), ("de", "en"), ("zh", "en"), ("de", "zh")]
)
async def test_a_takedown_holds_under_every_language_tag(
    migrated_client: AsyncClient, first: str, later: str
) -> None:
    made = await post(migrated_client, tagged(first), INSTANCE_B, IP_B)
    cid = made.json()["community_id"]
    done = await admin(
        migrated_client, "POST", f"/admin/patterns/{cid}/remove", {"reason": "takedown"}
    )
    assert done.status_code == 200
    again = await post(migrated_client, tagged(later), INSTANCE_C, IP_C)
    assert again.status_code == 422 and again.json()["reasons"][0]["code"] == "taken_down"


@pytest.mark.parametrize(("first", "other"), [("en", "de"), ("de", "en"), ("zh", "en")])
async def test_a_takedown_blanks_the_copy_kept_under_the_other_hash(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase, first: str, other: str
) -> None:
    cid = (await post(migrated_client, tagged(first), INSTANCE_B, IP_B)).json()["community_id"]
    copy = (await post(migrated_client, tagged(other), INSTANCE_A, IP_A)).json()["community_id"]
    assert copy != cid
    await admin(migrated_client, "POST", f"/admin/patterns/{cid}/remove", {"reason": "takedown"})
    rows = await migrated_db.fetch_all("SELECT status, text_template, removal_reason FROM patterns")
    assert rows == [{"status": "removed", "text_template": "", "removal_reason": "takedown"}] * 2


@pytest.mark.parametrize(("first", "later"), [("en", "de"), ("de", "en"), ("zh", "en")])
async def test_strike_removed_text_is_refused_under_the_other_hash_too(
    migrated_client: AsyncClient, first: str, later: str
) -> None:
    from tests.test_vote_route import D, E, vote

    cid = (await post(migrated_client, tagged(first), INSTANCE_B, IP_B)).json()["community_id"]
    for who in ((INSTANCE_A, IP_A), D, E):
        await vote(migrated_client, cid, "down", who)
    again = await post(migrated_client, tagged(later), INSTANCE_C, IP_C)
    assert again.status_code == 422 and again.json()["reasons"][0]["code"] == "previously_removed"
    assert TEXT in tagged(later)["text_template"]  # type: ignore[operator]
