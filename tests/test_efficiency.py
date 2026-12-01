"""
Round trips on the submit path: cap refusals before the gates, and a ban that lands mid-submit.
"""

from collections.abc import Sequence
from typing import Any

import pytest
from httpx import AsyncClient

from app.core.database import CountingDatabase, Result, SqliteDatabase, Statement, get_db
from app.main import app
from app.services import submit
from tests import seed_helpers as seed
from tests.test_submit_route import body, post
from tests.write_helpers import INSTANCE_A, INSTANCE_B, IP_A, IP_B, Interleaver, iph, pub


class BanDuringSubmit:
    """A database that bans the writer right after the gate reads, before the insert."""

    def __init__(self, inner: SqliteDatabase, public_id: str) -> None:
        self._inner = inner
        self._public_id = public_id

    async def batch(self, statements: Sequence[Statement]) -> list[Result]:
        results = await self._inner.batch(statements)
        if statements[0][0] == submit.HASH_SQL:
            await self._inner.execute(
                "INSERT OR IGNORE INTO submitters (public_id, first_seen) VALUES (?, 'x')",
                [self._public_id],
            )
            await self._inner.execute(
                "UPDATE submitters SET shadowbanned = 1 WHERE public_id = ?", [self._public_id]
            )
        return results

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


async def test_a_ban_between_the_gate_read_and_the_insert_stores_the_row_hidden(
    migrated_db: SqliteDatabase, migrated_client: AsyncClient
) -> None:
    wrapped = BanDuringSubmit(migrated_db, pub(INSTANCE_A))

    async def override() -> BanDuringSubmit:
        return wrapped

    app.dependency_overrides[get_db] = override
    response = await post(migrated_client, body())
    assert response.status_code == 201
    row = await migrated_db.fetch_one("SELECT status, hidden_at FROM patterns")
    assert row is not None and row["status"] == "hidden" and row["hidden_at"] is not None
    assert await migrated_db.fetch_all("SELECT 1 FROM changes") == []


async def test_a_writer_over_a_cap_is_refused_before_any_gate_runs(
    migrated_db: SqliteDatabase, migrated_client: AsyncClient, monkeypatch: Any
) -> None:
    await seed.set_setting(migrated_db, "cap_submissions_per_submitter", "1")
    assert (await post(migrated_client, body())).status_code == 201

    def refuse(*_: Any) -> Any:
        raise AssertionError("the static gates ran for a writer over the cap")

    monkeypatch.setattr(submit, "static_gates", refuse)
    again = await post(migrated_client, body(sponsor_tags=["zz"]))
    assert again.status_code == 429 and again.json()["scope"] == "submitter"
    # Banned and unbanned writers get the same refusal.
    await migrated_db.execute(
        "UPDATE submitters SET shadowbanned = 1 WHERE public_id = ?", [pub(INSTANCE_A)]
    )
    banned = await post(migrated_client, body(sponsor_tags=["zz"]))
    assert banned.status_code == 429 and banned.json() == again.json()
    monkeypatch.undo()
    other = await post(migrated_client, body(), INSTANCE_B, IP_B)
    assert other.status_code != 429 or other.json()["scope"] != "submitter"


async def test_a_submission_with_a_variant_link_and_a_scope_reads_once(
    migrated_db: SqliteDatabase, migrated_client: AsyncClient
) -> None:
    parent = (await post(migrated_client, body())).json()["community_id"]
    counting = CountingDatabase(migrated_db)

    async def override() -> CountingDatabase:
        return counting

    app.dependency_overrides[get_db] = override
    data = body(
        text_template=body()["text_template"] + " Another line.",
        variant_of=parent,
        tier="ad_platform",
        ad_platform_id="megaphone",
    )
    response = await post(migrated_client, data, INSTANCE_A, IP_A)
    assert response.status_code == 201, response.text
    assert counting.queries == 5


@pytest.mark.parametrize("changed", ["parent", "scope"])
async def test_submit_rechecks_mutable_gates_inside_its_write(
    migrated_db: SqliteDatabase, migrated_client: AsyncClient, changed: str
) -> None:
    parent = (await post(migrated_client, body())).json()["community_id"]
    wrapped = Interleaver(migrated_db)

    async def mutate() -> None:
        if changed == "parent":
            await migrated_db.execute(
                "UPDATE patterns SET status = 'removed', removal_reason = 'other' WHERE community_id = ?",
                [parent],
            )
        else:
            await migrated_db.execute(
                "UPDATE ad_scope_platforms SET retired = 1 WHERE id = 'megaphone'"
            )

    async def arm_write() -> None:
        wrapped.arm(mutate)

    wrapped.arm(arm_write)
    app.dependency_overrides[get_db] = lambda: wrapped
    result = await post(
        migrated_client,
        body(
            text_template=body()["text_template"] + " Another line.",
            variant_of=parent,
            tier="ad_platform",
            ad_platform_id="megaphone",
        ),
    )
    assert result.status_code == 422
    assert result.json()["reasons"][0]["code"] == (
        "variant_link" if changed == "parent" else "tier"
    )
    assert (await migrated_db.fetch_one("SELECT COUNT(*) AS n FROM patterns"))["n"] == 1


async def test_concurrent_hidden_submissions_return_the_same_id(
    migrated_db: SqliteDatabase, migrated_client: AsyncClient
) -> None:
    await migrated_db.execute(
        "INSERT INTO ip_bans (ip_hash, banned_at) VALUES (?, 'x')", [iph(IP_A)]
    )
    wrapped = Interleaver(migrated_db)
    inner = []

    async def twin() -> None:
        inner.append(await post(migrated_client, body()))

    async def arm_write() -> None:
        wrapped.arm(twin)

    wrapped.arm(arm_write)
    app.dependency_overrides[get_db] = lambda: wrapped
    result = await post(migrated_client, body())
    assert inner[0].status_code == 201 and result.status_code == 200
    assert result.json()["community_id"] == inner[0].json()["community_id"]
    assert (await migrated_db.fetch_one("SELECT COUNT(*) AS n FROM patterns"))["n"] == 1
    assert await migrated_db.fetch_all("SELECT * FROM changes") == []
