"""
A per-network attempt counter, charged before any gate runs, so a refused request costs
something: one counter row and one database query.
"""

from datetime import timedelta

from httpx import AsyncClient

from app.api.deps import get_now
from app.core.database import CountingDatabase, SqliteDatabase, get_db
from app.main import app
from app.services.limits import Limits
from tests.test_submit_route import body, post
from tests.test_vote_route import publish, vote
from tests.write_helpers import INSTANCE_A, INSTANCE_C, IP_A, IP_C, NOW, WINDOW, iph


async def attempts(db: SqliteDatabase, ip: str = IP_A) -> int:
    row = await db.fetch_one(
        "SELECT count FROM rate_counters WHERE key = ? AND window = ?",
        [f"attempts:ip_hash:{iph(ip)}", WINDOW],
    )
    return int(row["count"]) if row else 0


def test_the_cap_sits_in_the_one_limits_place_and_outranks_the_write_caps() -> None:
    limits = Limits()
    assert (
        limits.cap_attempts_per_ip_hash
        > limits.cap_submissions_per_ip_hash + limits.cap_votes_per_ip_hash
    )


async def test_refused_requests_are_counted(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    for data in (
        body(text_template="x" * 49),
        body(extra=1),
        body(tags="no"),
        body(sponsor_tags=["zz"]),
    ):
        assert (await post(migrated_client, data)).status_code == 422
    assert await attempts(migrated_db) == 4
    assert await attempts(migrated_db, IP_C) == 0


async def test_a_gate_refusal_costs_one_database_query(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    counting = CountingDatabase(migrated_db)

    async def override() -> CountingDatabase:
        return counting

    app.dependency_overrides[get_db] = override
    response = await post(migrated_client, body(sponsor_tags=["zz"]))
    assert response.status_code == 422
    assert (counting.queries, counting.statements) == (2, 2)  # the attempt, then the writer state


async def test_over_the_attempt_cap_every_write_answers_429(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    await migrated_db.execute(
        "UPDATE settings SET value = '3' WHERE key = 'cap_attempts_per_ip_hash'"
    )
    await post(migrated_client, body(text_template="x" * 49))
    await post(migrated_client, body(text_template="y" * 49))
    await vote(migrated_client, cid, "up")
    for refused in (
        await post(migrated_client, body(), INSTANCE_A, IP_A),
        await vote(migrated_client, cid, "up", (INSTANCE_A, IP_A)),
    ):
        assert refused.status_code == 429
        assert refused.json()["kind"] == "attempts" and refused.json()["scope"] == "ip_hash"
        assert refused.json()["limit"] == 3 and "retry-after" in refused.headers
    assert (await post(migrated_client, body(), INSTANCE_C, IP_C)).status_code in (200, 201)


async def test_the_counter_resets_with_the_window(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    await migrated_db.execute(
        "UPDATE settings SET value = '1' WHERE key = 'cap_attempts_per_ip_hash'"
    )
    await post(migrated_client, body(text_template="x" * 49))
    assert (await post(migrated_client, body(text_template="x" * 49))).status_code == 429
    app.dependency_overrides[get_now] = lambda: NOW + timedelta(days=1)
    assert (await post(migrated_client, body(text_template="x" * 49))).status_code == 422


async def test_malformed_json_is_counted_before_the_body_is_parsed(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    from tests.write_helpers import headers

    sent = {**headers(), "content-type": "application/json"}
    cid = await publish(migrated_client)
    await migrated_db.execute("DELETE FROM rate_counters")
    for path in ("/v1/patterns", f"/v1/patterns/{cid}/vote"):
        response = await migrated_client.post(path, content=b"{not json", headers=sent)
        assert response.status_code == 422
    assert await attempts(migrated_db) == 2
    assert (await vote(migrated_client, cid, "up", (INSTANCE_A, IP_A))).status_code == 200
    assert await attempts(migrated_db) == 3
