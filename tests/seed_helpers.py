"""
Insert rows straight into a migrated database, for read-side tests and benchmarks.
"""

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

from app.core.database import SqliteDatabase
from app.core.migrations import MIGRATIONS_DIR, apply_migrations

SEED_SUBMITTER = "0" * 64
NOW = "2026-11-30T00:00:00Z"
FIXTURES = Path(__file__).resolve().parent.parent / "contract" / "fixtures"


def load(name: str) -> dict[str, Any]:
    """A contract fixture file by its path under contract/fixtures."""
    data: dict[str, Any] = json.loads((FIXTURES / name).read_text(encoding="ascii"))
    return data


def build_pattern(n: int, **overrides: Any) -> dict[str, Any]:
    """A feed pattern numbered `n` (all tier, sponsor category) from the full-page fixture, with overrides."""
    template = load("get_changes/200_full_page.response.json")["body"]["changes"][0]["pattern"]
    return {
        **template,
        "community_id": f"{n:08x}-0000-4000-8000-{n:012x}",
        "category": "sponsor",
        "tier": "all",
        "network_id": None,
        "ad_platform_id": None,
        **overrides,
    }


async def db_at(tmp_path: Path, last: str) -> SqliteDatabase:
    """A database with the migrations numbered up to `last` applied, like a deployed one."""
    folder = tmp_path / f"migrations_to_{last}"
    folder.mkdir()
    for path in MIGRATIONS_DIR.glob("*.sql"):
        if path.name[:4] <= last:
            shutil.copy(path, folder / path.name)
    db = SqliteDatabase()
    await apply_migrations(db, folder)
    return db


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


async def _ensure_submitter(db: SqliteDatabase, public_id: str) -> None:
    await db.execute(
        "INSERT OR IGNORE INTO submitters (public_id, first_seen) VALUES (?, ?)", [public_id, NOW]
    )


async def put_pattern(
    db: SqliteDatabase,
    pattern: dict[str, Any],
    *,
    status: str = "active",
    removal_reason: str | None = None,
    show_hash: str | None = None,
    submitter: str = SEED_SUBMITTER,
) -> None:
    """Insert one contract-shaped pattern (any scope row it needs must exist)."""
    await _ensure_submitter(db, submitter)
    sponsor = pattern["sponsor"]
    await db.execute(
        "INSERT INTO patterns (community_id, text_template, intro_variants, outro_variants, "
        "avg_duration, category, sponsor, sponsor_key, sponsor_aliases, source_language, "
        "tier, network_id, ad_platform_id, show_hash, canonical_hash, variant_of, submitter_id, "
        "status, removal_reason, created_at, last_confirmed_at, upvotes, other_hash) "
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
            pattern["source_language"],
            pattern["tier"],
            pattern["network_id"],
            pattern["ad_platform_id"],
            show_hash,
            sha(pattern["community_id"]),
            pattern["variant_of"],
            submitter,
            status,
            removal_reason,
            pattern["created_at"],
            pattern["last_confirmed_at"],
            pattern["upvotes"],
            sha("other:" + pattern["community_id"]),
        ],
    )


async def put_vote(
    db: SqliteDatabase,
    community_id: str,
    submitter: str,
    *,
    value: str = "up",
    hidden: int = 0,
    void: int = 0,
) -> None:
    """Insert one vote, and its submitter row when it is new."""
    await _ensure_submitter(db, submitter)
    await db.execute(
        "INSERT INTO votes (community_id, submitter_id, ip_hash, value, hidden, void, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        [community_id, submitter, sha("ip:" + submitter), value, hidden, void, NOW],
    )


async def put_change(db: SqliteDatabase, seq: int, op: str, community_id: str) -> None:
    await db.execute(
        "INSERT INTO changes (seq, op, community_id, changed_at) VALUES (?, ?, ?, ?)",
        [seq, op, community_id, NOW],
    )


async def set_setting(db: SqliteDatabase, key: str, value: str) -> None:
    await db.execute("UPDATE settings SET value = ? WHERE key = ?", [value, key])


async def put_admin_pattern(db: SqliteDatabase, body: dict[str, Any], **overrides: Any) -> None:
    """Insert a pattern from an AdminPattern-shaped dict, with its submitter, and any overrides."""
    row = {**body, **overrides}
    await db.execute(
        "INSERT OR IGNORE INTO submitters (public_id, first_seen) VALUES (?, ?)",
        [row["submitter"], "2026-10-01T12:00:00Z"],
    )
    await db.execute(
        "INSERT INTO patterns (community_id, text_template, intro_variants, outro_variants, "
        "avg_duration, category, sponsor, sponsor_key, sponsor_aliases, "
        "source_language, tier, canonical_hash, variant_of, submitter_id, sponsor_match, status, "
        "removal_reason, locked, created_at, last_confirmed_at, upvotes, downvotes, counted_strikes, "
        "other_hash) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            row["community_id"],
            row["text_template"],
            json.dumps(row["intro_variants"]),
            json.dumps(row["outro_variants"]),
            row["avg_duration"],
            row["category"],
            row["sponsor"],
            (row["sponsor"] or "").lower(),
            json.dumps(row["sponsor_aliases"]),
            row["source_language"],
            row["tier"],
            row["canonical_hash"],
            row["variant_of"],
            row["submitter"],
            row["sponsor_match"],
            row["status"],
            row["removal_reason"],
            int(row["locked"]),
            row["created_at"],
            row["last_confirmed_at"],
            row["upvotes"],
            row["downvotes"],
            row["counted_strikes"],
            sha("other:" + row["canonical_hash"]),
        ],
    )
