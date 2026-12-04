"""
Where submitted text lives, and that a takedown or the retention purge leaves none of it.

Columns that hold or derive from submitted text: patterns.text_template, intro_variants,
outro_variants and canonical_text (the sponsor name and aliases are labels, not the text).
The scan below does not rely on that list: it reads every text column of every table.
"""

import json
from datetime import timedelta
from typing import Any

from httpx import AsyncClient

from app.core.database import SqliteDatabase
from app.services import maintenance
from tests.test_admin_routes import admin, ban
from tests.test_submit_route import body, post
from tests.write_helpers import INSTANCE_A, INSTANCE_B, IP_A, IP_B, NOW

MARKER = "zqxmarkerword"
TEXT = (
    f"This episode is brought to you by Acme. Acme {MARKER} makes office supplies simple: order "
    "online, get free delivery in two days, and save twenty percent on your first order. Go to "
    "acme.example slash show and use code SHOW at checkout."
)


async def holders(db: SqliteDatabase) -> list[str]:
    """Every table.column whose stored text contains the marker, in any case."""
    found: list[str] = []
    tables = await db.fetch_all(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    )
    for table in tables:
        name = table["name"]
        for column in await db.fetch_all(f"PRAGMA table_info({name})"):
            ident = '"{}"'.format(column["name"].replace('"', '""'))
            table_ident = '"{}"'.format(name.replace('"', '""'))
            sql = f"SELECT 1 AS hit FROM {table_ident} WHERE lower(CAST({ident} AS TEXT)) LIKE ?"  # noqa: S608 - identifiers come from this database's own schema and are quoted; the value is bound
            if await db.fetch_one(sql, [f"%{MARKER}%"]):
                found.append(f"{name}.{column['name']}")
    return found


def marked(text: str = TEXT) -> dict[str, Any]:
    return body(text_template=text, intro_variants=[text[:60]], outro_variants=[text[-60:]])


async def test_a_takedown_leaves_the_hash_and_no_text_anywhere(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = (await post(migrated_client, marked(), INSTANCE_B, IP_B)).json()["community_id"]
    await post(migrated_client, marked(), INSTANCE_A, IP_A)  # a vote row beside it
    assert "patterns.text_template" in await holders(migrated_db)
    assert {"patterns.canonical_text", "patterns.intro_variants"} <= set(await holders(migrated_db))
    done = await admin(
        migrated_client, "POST", f"/admin/patterns/{cid}/remove", {"reason": "takedown"}
    )
    assert done.status_code == 200
    assert await holders(migrated_db) == []
    digest = (await migrated_db.fetch_one("SELECT canonical_hash FROM patterns"))["canonical_hash"]  # type: ignore[index]
    assert await migrated_db.fetch_one(
        "SELECT 1 AS k FROM takedown_hashes WHERE canonical_hash = ?", [digest]
    )


async def test_a_takedown_of_a_hidden_copy_leaves_no_text(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    await post(migrated_client, marked(TEXT + " x"), INSTANCE_A, IP_A)
    await ban(migrated_client, INSTANCE_A, purge=True)
    hidden = (await migrated_db.fetch_one("SELECT community_id FROM patterns"))["community_id"]  # type: ignore[index]
    await admin(migrated_client, "POST", f"/admin/patterns/{hidden}/remove", {"reason": "takedown"})
    assert await holders(migrated_db) == []


async def test_the_purge_and_the_retention_delete_leave_no_text(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    await post(migrated_client, marked(), INSTANCE_A, IP_A)
    await ban(migrated_client, INSTANCE_A, purge=True)
    assert await holders(migrated_db)  # hidden, kept for the retention period
    await maintenance.purge_hidden(migrated_db, NOW + timedelta(days=91))
    assert await holders(migrated_db) == []


async def test_a_takedown_erases_the_variants_the_cap_repair_set_aside(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = (await post(migrated_client, marked(), INSTANCE_B, IP_B)).json()["community_id"]
    many = [f"{MARKER} variant {w} of the sponsor read" for w in "abcdefg"]
    await migrated_db.execute(
        "UPDATE patterns SET intro_variants = ? WHERE community_id = ?", [json.dumps(many), cid]
    )
    await maintenance.repair_variant_cap(migrated_db, NOW)
    assert "pattern_variant_overflow.original" in await holders(migrated_db)
    done = await admin(
        migrated_client, "POST", f"/admin/patterns/{cid}/remove", {"reason": "takedown"}
    )
    assert done.status_code == 200
    assert await holders(migrated_db) == []
