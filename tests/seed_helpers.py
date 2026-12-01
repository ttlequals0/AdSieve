"""
Insert rows straight into a migrated database, for read-side tests and benchmarks.
"""

import hashlib
import json
from typing import Any

from app.core.database import SqliteDatabase

SEED_SUBMITTER = "0" * 64
NOW = "2026-11-30T00:00:00Z"


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


async def put_scope(db: SqliteDatabase, kind: str, entry: dict[str, Any], position: int) -> None:
    insert = (
        "INSERT OR REPLACE INTO ad_scope_networks (id, name, signatures, position, added_in, retired) "
        "VALUES (?, ?, ?, ?, ?, ?)"
        if kind == "network"
        else "INSERT OR REPLACE INTO ad_scope_platforms (id, name, signatures, position, added_in, retired) "
        "VALUES (?, ?, ?, ?, ?, ?)"
    )
    await db.execute(
        insert,
        [
            entry["id"],
            entry["name"],
            json.dumps(entry["signatures"]),
            position,
            entry["added_in"],
            int(entry["retired"]),
        ],
    )


async def put_show(db: SqliteDatabase, show_hash: str) -> None:
    await db.execute(
        "INSERT OR IGNORE INTO shows (show_hash, first_seen) VALUES (?, ?)", [show_hash, NOW]
    )


async def put_pattern(
    db: SqliteDatabase,
    pattern: dict[str, Any],
    *,
    status: str = "active",
    removal_reason: str | None = None,
    show_hash: str | None = None,
) -> None:
    """Insert one contract-shaped pattern (any scope row it needs must exist)."""
    sponsor = pattern["sponsor"]
    await db.execute(
        "INSERT INTO patterns (community_id, text_template, intro_variants, outro_variants, "
        "avg_duration, category, sponsor, sponsor_key, sponsor_aliases, sponsor_tags, source_language, "
        "tier, network_id, ad_platform_id, show_hash, canonical_hash, variant_of, submitter_id, "
        "status, removal_reason, created_at, last_confirmed_at, upvotes) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            pattern["community_id"],
            pattern["text_template"],
            json.dumps(pattern["intro_variants"]),
            json.dumps(pattern["outro_variants"]),
            pattern["avg_duration"],
            pattern["category"],
            sponsor,
            (sponsor or "").lower(),
            json.dumps(pattern["sponsor_aliases"]),
            json.dumps(pattern["sponsor_tags"]),
            pattern["source_language"],
            pattern["tier"],
            pattern["network_id"],
            pattern["ad_platform_id"],
            show_hash,
            sha(pattern["community_id"]),
            pattern["variant_of"],
            SEED_SUBMITTER,
            status,
            removal_reason,
            pattern["created_at"],
            pattern["last_confirmed_at"],
            pattern["upvotes"],
        ],
    )


async def put_change(db: SqliteDatabase, seq: int, op: str, community_id: str) -> None:
    await db.execute(
        "INSERT INTO changes (seq, op, community_id, changed_at) VALUES (?, ?, ?, ?)",
        [seq, op, community_id, NOW],
    )


async def set_setting(db: SqliteDatabase, key: str, value: str) -> None:
    await db.execute("UPDATE settings SET value = ? WHERE key = ?", [value, key])
