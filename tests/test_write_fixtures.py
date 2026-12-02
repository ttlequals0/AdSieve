"""
Every submit and vote fixture end to end against a migrated database.
"""

import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient

from app.api.deps import get_settings
from app.config import Settings
from app.core.database import SqliteDatabase
from app.main import app
from tests import seed_helpers as seed
from tests.write_helpers import (
    INSTANCE_A,
    INSTANCE_B,
    IP_A,
    IP_B,
    WINDOW,
    IdSource,
    headers,
    iph,
    pub,
)


async def chunks() -> AsyncIterator[bytes]:
    yield b"{}"


FIXTURES = Path(__file__).resolve().parent.parent / "contract" / "fixtures"
INDEX = json.loads((FIXTURES / "index.json").read_text(encoding="ascii"))["fixtures"]
WRITE = [e for e in INDEX if e["operation_id"] in ("submit_pattern", "vote_pattern")]
EXISTING = "0b6e5c1a-7d34-4f1e-9a52-3c8d1e6f7a40"


def load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / name).read_text(encoding="ascii"))
    return data


async def seed_state(
    client: AsyncClient,
    db: SqliteDatabase,
    ids: IdSource,
    entry: dict[str, Any],
    request: dict[str, Any],
) -> None:
    """Put the database in the state the fixture assumes."""
    name = entry["name"]
    await seed.put_scope(
        db,
        "network",
        {
            "id": "example_network",
            "name": "Example Network",
            "signatures": [],
            "added_in": 1,
            "retired": False,
        },
        99,
    )
    if entry["operation_id"] == "submit_pattern" and name in ("duplicate", "variant"):
        base = load("submit_pattern/200_duplicate.request.json")["body"]
        ids.queue.append(EXISTING)
        made = await client.post("/v1/patterns", json=base, headers=headers(INSTANCE_B, IP_B))
        assert made.status_code == 201, made.text
    if entry["operation_id"] == "vote_pattern" and name in ("up", "down_with_reason", "undo"):
        base = load("submit_pattern/200_duplicate.request.json")["body"]
        ids.queue.append(EXISTING)
        made = await client.post("/v1/patterns", json=base, headers=headers(INSTANCE_B, IP_B))
        assert made.status_code == 201, made.text
    if entry["operation_id"] == "vote_pattern" and name == "withdrawal":
        base = load("submit_pattern/200_duplicate.request.json")["body"]
        ids.queue.append(EXISTING)
        made = await client.post("/v1/patterns", json=base, headers=headers(INSTANCE_A, IP_A))
        assert made.status_code == 201, made.text
    if name == "submissions_cap":
        await db.execute(
            "INSERT INTO submitters (public_id, first_seen) VALUES (?, ?)",
            [pub(INSTANCE_A), WINDOW],
        )
        await db.execute(
            "INSERT INTO rate_counters (key, window, count) VALUES (?, ?, 50)",
            [f"submissions:submitter:{pub(INSTANCE_A)}", WINDOW],
        )
    if name == "votes_cap":
        base = load("submit_pattern/200_duplicate.request.json")["body"]
        ids.queue.append(EXISTING)
        made = await client.post("/v1/patterns", json=base, headers=headers(INSTANCE_B, IP_B))
        assert made.status_code == 201, made.text
        await db.execute(
            "INSERT INTO rate_counters (key, window, count) VALUES (?, ?, 400)",
            [f"votes:ip_hash:{iph(IP_A)}", WINDOW],
        )


@pytest.mark.parametrize(
    "entry", WRITE, ids=[f"{e['operation_id']}-{e['status']}-{e['name']}" for e in WRITE]
)
async def test_fixture_end_to_end(
    migrated_client: AsyncClient,
    migrated_db: SqliteDatabase,
    ids: IdSource,
    entry: dict[str, Any],
) -> None:
    request, expected = load(entry["request"]), load(entry["response"])
    await seed_state(migrated_client, migrated_db, ids, entry, request)
    if entry["status"] == 201:
        ids.queue.append(expected["body"]["community_id"])
    path = entry["route"].format(**request["path_params"])
    if entry["name"] == "no_secret":
        app.dependency_overrides[get_settings] = lambda: Settings()
    if entry["request_kind"] == "unsized":
        response = await migrated_client.post(path, content=chunks(), headers=request["headers"])
    elif entry["request_kind"] == "oversize":
        response = await migrated_client.post(
            path, content=b"x" * request["body_size_bytes"], headers=request["headers"]
        )
    else:
        response = await migrated_client.post(
            path, json=request["body"], headers=request["headers"]
        )
    assert response.status_code == entry["status"], response.text
    assert response.json() == expected["body"]
    assert response.headers["x-content-type-options"] == "nosniff"
    for name, value in expected.get("headers", {}).items():
        assert response.headers[name] == value
