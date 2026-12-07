"""
Every admin fixture end to end against a migrated, seeded database.
"""

import json
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient

from app.core.database import SqliteDatabase
from tests import seed_helpers as seed
from tests.write_helpers import ADMIN_TOKEN, NOW

FIXTURES = Path(__file__).resolve().parent.parent / "contract" / "fixtures"
INDEX = json.loads((FIXTURES / "admin-index.json").read_text(encoding="ascii"))["fixtures"]
ADMIN = [e for e in INDEX if e["request_kind"] == "valid"]
SUBMITTER = "84417ae018498988190aa90073a1ca79a39da12f6b9833f45c2c51995e570d30"
IP_HASH = "3b65ad1d5d04f78cddc590a2507c544f45bf4fcef1727e97679b984f1fdf6d1e"
TARGET = "0b6e5c1a-7d34-4f1e-9a52-3c8d1e6f7a40"
OTHER = "4a91d2f6-0c58-4b7e-8e13-6f2a9c5d1b07"


def load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / name).read_text(encoding="ascii"))
    return data


def base() -> dict[str, Any]:
    pattern: dict[str, Any] = load("admin_lock_pattern/200_locked.response.json")["body"]["pattern"]
    return {**pattern, "locked": False}


def unique(body: dict[str, Any], n: int, **extra: Any) -> dict[str, Any]:
    cid = f"00000000-0000-4000-8000-{n:012d}"
    text = body["text_template"] + f" Variation {n}."
    return {
        **body,
        "community_id": cid,
        "text_template": text,
        "canonical_hash": f"{n:064x}",
        **extra,
    }


async def seed_state(db: SqliteDatabase, entry: dict[str, Any]) -> None:
    op, name, status = entry["operation_id"], entry["name"], entry["status"]
    pattern = base()
    if status == 401 or op == "admin_shadowban_ip_hash":
        return
    if op == "admin_archive_show":
        if status == 200:
            await seed.put_show(db, load(entry["request"])["path_params"]["show_hash"])
        return
    if op == "admin_get_ad_scopes" or op == "admin_ad_scope_action":
        await seed_scopes(db, name)
        return
    if op == "admin_list_submitters":
        if status == 200:
            await seed_submitter_list(db, pattern)
        return
    if op == "admin_get_submitter" and status == 200:
        await seed.put_admin_pattern(db, pattern, upvotes=4)
        await seed.put_admin_pattern(
            db,
            pattern,
            community_id=OTHER,
            canonical_hash="9" * 64,
            submitter="9" * 64,
            sponsor="Zed",
        )
        await db.execute(
            "UPDATE submitters SET first_seen = '2026-10-01T12:00:00Z' WHERE public_id = ?",
            [SUBMITTER],
        )
        await db.execute(
            "UPDATE patterns SET created_at = '2026-10-02T14:20:11Z' WHERE community_id = ?",
            [TARGET],
        )
        await db.execute(
            "INSERT INTO votes (community_id, submitter_id, ip_hash, value, reason, counted, hidden, created_at) "
            "VALUES (?, ?, ?, 'down', 'not_an_ad', 1, 0, '2026-11-02T10:00:00Z')",
            [OTHER, SUBMITTER, IP_HASH],
        )
        return
    if op == "admin_shadowban_submitter" and status == 200:
        hidden = name == "unban_restore"
        for n in range(3):
            await seed.put_admin_pattern(
                db, unique(pattern, n + 1), status="hidden" if hidden else "active"
            )
        await db.execute(
            "UPDATE submitters SET shadowbanned = ? WHERE public_id = ?", [int(hidden), SUBMITTER]
        )
        return
    if op == "admin_shadowban_submitter":
        return
    if status == 404 and op != "admin_link_pattern":
        return
    if op == "admin_list_patterns":
        await seed.put_admin_pattern(db, pattern, downvotes=2, counted_strikes=2)
        await db.execute(
            "INSERT INTO votes (community_id, submitter_id, ip_hash, value, counted, hidden, created_at) "
            "VALUES (?, ?, ?, 'down', 1, 0, '2026-11-29T10:00:00Z')",
            [TARGET, SUBMITTER, IP_HASH],
        )
        return
    state: dict[str, Any] = {}
    if op == "admin_unlock_pattern":
        state = {"locked": True}
    if op in ("admin_restore_pattern",) and name == "restored":
        state = {"status": "removed", "removal_reason": "strikes", "counted_strikes": 3}
    if op == "admin_restore_pattern" and name == "not_removed":
        state = {}
    if op == "admin_restore_pattern" and name == "text_in_use":
        state = {"status": "removed", "removal_reason": "withdrawn"}
    if op == "admin_remove_pattern" and name == "already_removed":
        state = {"status": "removed", "removal_reason": "other"}
    await seed.put_admin_pattern(db, pattern, **state)
    if op == "admin_restore_pattern" and name == "text_in_use":
        await seed.put_admin_pattern(db, pattern, community_id=OTHER)
    if op == "admin_correct_pattern" and name == "holds_text":
        await seed.put_admin_pattern(
            db, pattern, community_id=OTHER, sponsor="Acme Corp", locked=False
        )
    if op == "admin_link_pattern":
        if name in ("variant", "duplicate_remove"):
            await seed.put_admin_pattern(
                db,
                pattern,
                community_id="2f6d0b81-c4a3-4e97-95b8-7a1e3d60c2f4",
                canonical_hash=load("admin_link_pattern/200_variant.response.json")["body"][
                    "pattern"
                ]["canonical_hash"],
            )
        elif name == "different_sponsor":
            await seed.put_admin_pattern(
                db, pattern, community_id=OTHER, canonical_hash="7" * 64, sponsor="Zed"
            )


async def seed_submitter_list(db: SqliteDatabase, pattern: dict[str, Any]) -> None:
    await seed.put_admin_pattern(db, pattern)
    await seed.put_admin_pattern(
        db,
        pattern,
        community_id=OTHER,
        canonical_hash="9" * 64,
        submitter="9" * 64,
        sponsor="Zed",
        status="hidden",
    )
    await db.execute(
        "UPDATE submitters SET shadowbanned = 1, shadowbanned_at = '2026-11-20T09:30:00Z' "
        "WHERE public_id = ?",
        ["9" * 64],
    )
    await db.execute(
        "INSERT INTO votes (community_id, submitter_id, ip_hash, value, reason, counted, hidden, created_at) "
        "VALUES (?, ?, ?, 'down', 'not_an_ad', 1, 0, '2026-11-02T10:00:00Z')",
        [OTHER, SUBMITTER, IP_HASH],
    )


async def seed_scopes(db: SqliteDatabase, name: str) -> None:
    await db.execute("DELETE FROM ad_scope_platforms")
    await db.execute("DELETE FROM ad_scope_networks")
    await seed.set_setting(db, "ad_scopes_version", "7")
    network = {
        "id": "example_network",
        "name": "Example Network",
        "signatures": ["example-network.example", "example network"],
        "added_in": 1,
        "retired": False,
    }
    await seed.put_scope(db, "network", network, 0)
    await seed.put_scope(
        db,
        "ad_platform",
        {
            "id": "megaphone_example",
            "name": "Megaphone Example",
            "signatures": ["megaphone.example"],
            "added_in": 1,
            "retired": False,
        },
        0,
    )
    await seed.put_scope(
        db,
        "network",
        {
            "id": "example_media",
            "name": "Example Media",
            "signatures": ["example-media.example"],
            "added_in": 8,
            "retired": False,
        },
        1,
    )
    await db.execute(
        "UPDATE ad_scope_networks SET status = 'candidate', active_show_count = 41 WHERE id = 'example_media'"
    )


def diff(actual: Any, expected: Any, path: str = "") -> list[str]:
    """Field-level differences, so a failure names the field."""
    if isinstance(actual, dict) and isinstance(expected, dict):
        return [
            d
            for k in actual.keys() | expected.keys()
            for d in diff(actual.get(k), expected.get(k), f"{path}.{k}")
        ]
    if isinstance(actual, list) and isinstance(expected, list) and len(actual) == len(expected):
        return [
            d
            for i, (a, e) in enumerate(zip(actual, expected, strict=True))
            for d in diff(a, e, f"{path}[{i}]")
        ]
    return [] if actual == expected else [f"{path}: {actual!r} != {expected!r}"]


@pytest.mark.parametrize(
    "entry", ADMIN, ids=[f"{e['operation_id']}-{e['status']}-{e['name']}" for e in ADMIN]
)
async def test_fixture_end_to_end(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase, entry: dict[str, Any]
) -> None:
    request, expected = load(entry["request"]), load(entry["response"])
    await seed_state(migrated_db, entry)
    path = entry["route"].format(**request["path_params"])
    headers = dict(request.get("headers") or {})
    if headers.get("Authorization", "").endswith(ADMIN_TOKEN):
        pass
    response = await migrated_client.request(
        entry["method"], path, headers=headers, params=request["query"], json=request["body"]
    )
    assert response.status_code == entry["status"], response.text
    assert not diff(response.json(), expected["body"])
    assert response.headers["x-content-type-options"] == "nosniff"
    assert NOW  # clock is fixed by the fixture
