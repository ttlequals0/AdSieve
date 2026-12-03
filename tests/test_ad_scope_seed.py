"""
The server's seeded network and ad platform lists equal MinusPod's built-in lists.
"""

import importlib.util
import json
import os
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest
from httpx import AsyncClient

from app.core.database import SqliteDatabase
from app.core.migrations import MIGRATIONS_DIR, apply_migrations

MINUSPOD = Path(os.environ.get("MINUSPOD_DIR", "/nonexistent-set-MINUSPOD_DIR"))
SEED_FILE = Path(os.environ.get("MINUSPOD_AD_SCOPE_SEED", MINUSPOD / "src" / "ad_scope_seed.py"))

# Pinned copy of MinusPod's src/ad_scope_seed.py: id -> signatures, in order.
PLATFORMS = {
    "megaphone": ["megaphone.fm", "megaphone.co", "traffic.megaphone.fm", "cdn.megaphone.fm"],
    "acast": ["acast.com", "shows.acast.com", "open.acast.com"],
    "art19": ["art19.com", "rss.art19.com", "content.art19.com"],
    "omny": ["omny.fm", "omnycontent.com", "omnyfm.com"],
    "simplecast": ["simplecast.com", "cdn.simplecast.com"],
    "spreaker": ["spreaker.com", "www.spreaker.com"],
    "podbean": ["podbean.com", "www.podbean.com"],
    "anchor": ["anchor.fm", "d3t3ozftmdmh3i.cloudfront.net"],
    "spotify": ["spotify.com", "spotifyanchor-web.app.link"],
    "triton": ["tritondigital.com", "tdsdk.com"],
}
NETWORKS = {
    "twit": ["twit.tv", "twit.am", "twit network"],
    "relay_fm": ["relay.fm", "relay fm"],
    "gimlet": ["gimlet", "gimletmedia"],
    "the_ringer": ["theringer.com", "ringer podcast network"],
    "wondery": ["wondery.com", "wondery"],
    "npr": ["npr.org", "national public radio"],
    "nyt": ["nytimes.com", "new york times"],
    "parcast": ["parcast.com", "parcast network"],
    "pushkin": ["pushkin.fm", "pushkin industries"],
    "crooked_media": ["crooked.com", "crooked media"],
    "earwolf": ["earwolf.com", "earwolf"],
    "maximum_fun": ["maximumfun.org", "maximum fun"],
    "radiotopia": ["radiotopia.fm", "radiotopia"],
    "vox": ["vox.com", "vox media podcast network"],
    "slate": ["slate.com", "slate podcasts"],
    "iheart": ["iheart.com", "iheartradio", "iheartpodcast"],
}


async def seeded(db: SqliteDatabase, table: str) -> dict[str, list[str]]:
    rows = await db.fetch_all(
        f"SELECT id, signatures FROM {table} WHERE status = 'published' ORDER BY position"  # noqa: S608 - interpolates fixed constants only, never input
    )
    return {r["id"]: json.loads(r["signatures"]) for r in rows}


async def test_seeded_lists_equal_the_pinned_copy(migrated_db: SqliteDatabase) -> None:
    got_platforms = await seeded(migrated_db, "ad_scope_platforms")
    got_networks = await seeded(migrated_db, "ad_scope_networks")
    assert (len(got_networks), len(got_platforms)) == (16, 10)
    assert list(got_platforms.items()) == list(PLATFORMS.items())
    assert list(got_networks.items()) == list(NETWORKS.items())


@pytest.mark.skipif(
    not SEED_FILE.exists(),
    reason="MinusPod ad_scope_seed.py is unavailable; the seeded lists were checked against the pinned copy only",
)
async def test_seeded_lists_equal_minuspod(migrated_db: SqliteDatabase) -> None:
    spec = importlib.util.spec_from_file_location("ad_scope_seed", SEED_FILE)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert list((await seeded(migrated_db, "ad_scope_platforms")).items()) == list(
        module.SEED_PLATFORMS.items()
    )
    assert list((await seeded(migrated_db, "ad_scope_networks")).items()) == list(
        module.SEED_NETWORKS.items()
    )


async def test_served_lists_start_seeded(migrated_client: AsyncClient) -> None:
    body = (await migrated_client.get("/v1/ad-scopes")).json()
    assert [p["id"] for p in body["ad_platforms"]] == list(PLATFORMS)
    assert [n["id"] for n in body["networks"]] == list(NETWORKS)
    assert {e["added_in"] for e in body["networks"] + body["ad_platforms"]} == {1}
    assert not any(e["retired"] for e in body["networks"] + body["ad_platforms"])
    assert body["ad_scopes_version"] == 1


PUBLISHED_AT = "SELECT value, updated_at FROM settings WHERE key = 'ad_scopes_published_at'"


async def test_a_fresh_database_reports_a_real_published_at(migrated_client: AsyncClient) -> None:
    published = (await migrated_client.get("/v1/ad-scopes")).json()["published_at"]
    stamped = datetime.fromisoformat(published)
    assert stamped.year > 2000 and abs((datetime.now(UTC) - stamped).total_seconds()) < 3600


async def test_0007_stamps_the_epoch_only_and_changes_no_other_row(tmp_path: Path) -> None:
    before = tmp_path / "before"
    before.mkdir()
    for path in MIGRATIONS_DIR.glob("*.sql"):
        if path.name[:4] <= "0006":
            shutil.copy(path, before / path.name)
    db = SqliteDatabase()
    await apply_migrations(db, before)
    assert (await db.fetch_one(PUBLISHED_AT)) == {
        "value": "1970-01-01T00:00:00Z",
        "updated_at": "1970-01-01T00:00:00Z",
    }
    others = await db.fetch_all("SELECT * FROM settings WHERE key <> 'ad_scopes_published_at'")
    scopes = await db.fetch_all("SELECT * FROM ad_scope_networks ORDER BY id")
    platforms = await db.fetch_all("SELECT * FROM ad_scope_platforms ORDER BY id")
    assert await apply_migrations(db) == ["0007_seed_scopes_published_at.sql"]
    row = await db.fetch_one(PUBLISHED_AT)
    assert row and row["value"] != "1970-01-01T00:00:00Z" and row["value"] == row["updated_at"]
    assert (
        await db.fetch_all("SELECT * FROM settings WHERE key <> 'ad_scopes_published_at'") == others
    )
    assert await db.fetch_all("SELECT * FROM ad_scope_networks ORDER BY id") == scopes
    assert await db.fetch_all("SELECT * FROM ad_scope_platforms ORDER BY id") == platforms
    db.close()


async def test_0007_leaves_a_time_an_admin_action_already_set(tmp_path: Path) -> None:
    before = tmp_path / "before"
    before.mkdir()
    for path in MIGRATIONS_DIR.glob("*.sql"):
        if path.name[:4] <= "0006":
            shutil.copy(path, before / path.name)
    db = SqliteDatabase()
    await apply_migrations(db, before)
    await db.execute(
        "UPDATE settings SET value = '2026-11-30T17:40:00Z' WHERE key = 'ad_scopes_published_at'"
    )
    await apply_migrations(db)
    row = await db.fetch_one(PUBLISHED_AT)
    assert row and row["value"] == "2026-11-30T17:40:00Z"
    db.close()
