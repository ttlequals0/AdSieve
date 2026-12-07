"""
GET /v1/quota: the fixtures, and agreement with the caps the write routes enforce.
"""

from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient

from app.api.deps import get_settings
from app.config import Settings
from app.core.database import SqliteDatabase
from app.main import app
from tests.seed_helpers import load
from tests.seeders import SeedCtx, seed_fixture
from tests.test_read_routes import INDEX
from tests.test_submit_route import TEXT, body, post
from tests.write_helpers import INSTANCE_A, INSTANCE_B, IP_A, IP_B, NOW, headers

QUOTA = [e for e in INDEX if e["operation_id"] == "get_quota"]
SHAPE = [
    ("submissions", "submitter"),
    ("submissions", "ip_hash"),
    ("votes", "submitter"),
    ("votes", "ip_hash"),
]


async def quota(client: AsyncClient, instance: str = INSTANCE_A, ip: str = IP_A) -> Any:
    return await client.get("/v1/quota", headers=headers(instance, ip))


def by_limit(response: Any) -> dict[tuple[str, str], dict[str, Any]]:
    return {(x["kind"], x["scope"]): x for x in response.json()["limits"]}


@pytest.mark.parametrize("entry", QUOTA, ids=[f"{e['status']}-{e['name']}" for e in QUOTA])
async def test_fixture_end_to_end(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase, entry: dict[str, Any]
) -> None:
    request, expected = load(entry["request"]), load(entry["response"])
    await seed_fixture(SeedCtx(migrated_db, entry, request, expected))
    if entry["name"] == "no_secret":
        app.dependency_overrides[get_settings] = lambda: Settings()
    response = await migrated_client.get("/v1/quota", headers=request["headers"])
    assert response.status_code == entry["status"], response.text
    assert response.json() == expected["body"]
    assert response.headers["cache-control"] == "no-store"
    for name, value in expected.get("headers", {}).items():
        assert response.headers[name] == value
    assert response.headers["x-content-type-options"] == "nosniff"


async def test_a_new_caller_sees_the_full_caps_and_leaves_no_trace(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    known = await migrated_db.fetch_all("SELECT public_id FROM submitters")
    response = await quota(migrated_client, INSTANCE_B, IP_B)
    limits = by_limit(response)
    assert [k for k in limits if k[0] != "attempts"] == SHAPE
    assert all(x["used"] == 0 and x["remaining"] == x["limit"] for x in limits.values())
    assert await migrated_db.fetch_all("SELECT public_id FROM submitters") == known
    assert await migrated_db.fetch_all("SELECT 1 FROM rate_counters") == []


async def test_checking_the_quota_costs_no_quota(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    for _ in range(3):
        await quota(migrated_client)
    assert await migrated_db.fetch_all("SELECT 1 FROM rate_counters") == []


async def test_a_filled_cap_reads_zero_remaining_with_the_reset_the_429_implies(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    await migrated_db.execute(
        "INSERT INTO settings (key, value) VALUES ('cap_submissions_per_submitter', '2') "
        "ON CONFLICT (key) DO UPDATE SET value = '2'"
    )
    for n in range(2):
        assert (
            await post(migrated_client, body(text_template=f"{TEXT} Part {n}."))
        ).status_code == 201
    refused = await post(migrated_client, body(text_template=f"{TEXT} Part 9."))
    assert refused.status_code == 429 and refused.json()["scope"] == "submitter"
    seen = by_limit(await quota(migrated_client))[("submissions", "submitter")]
    assert (seen["limit"], seen["used"], seen["remaining"]) == (2, 2, 0)
    implied = NOW + timedelta(seconds=int(refused.headers["retry-after"]))
    assert seen["resets_at"] == refused.json()["retry_at"] == implied.strftime("%Y-%m-%dT%H:%M:%SZ")
    # The network's own cap has room, and the votes caps are untouched.
    assert by_limit(await quota(migrated_client))[("votes", "submitter")]["remaining"] == 200


async def test_a_shadowbanned_caller_sees_the_same_shape(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    assert (await post(migrated_client, body())).status_code == 201
    before = await quota(migrated_client)
    await migrated_db.execute("UPDATE submitters SET shadowbanned = 1")
    after = await quota(migrated_client)
    assert after.status_code == 200 and after.json() == before.json()
    assert by_limit(after)[("submissions", "submitter")]["used"] == 1


async def test_a_zero_cap_has_no_room(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    await migrated_db.execute(
        "INSERT INTO settings (key, value) VALUES ('cap_votes_per_ip_hash', '0') "
        "ON CONFLICT (key) DO UPDATE SET value = '0'"
    )
    seen = by_limit(await quota(migrated_client))[("votes", "ip_hash")]
    assert (seen["limit"], seen["remaining"]) == (0, 0)


async def test_a_request_without_a_client_address_is_refused(migrated_client: AsyncClient) -> None:
    request = migrated_client.build_request(
        "GET", "/v1/quota", headers={"X-Instance-ID": INSTANCE_A}
    )
    del request.headers["CF-Connecting-IP"]
    response = await migrated_client.send(request)
    assert response.status_code == 400 and response.json()["code"] == "invalid_request"
    assert response.headers["cache-control"] == "no-store"
