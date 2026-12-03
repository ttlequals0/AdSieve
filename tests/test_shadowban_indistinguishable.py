"""
A shadowbanned writer gets exactly the answer an unbanned writer would for the same request
and state: status, body and headers. Each scenario runs once per kind of writer, on its own
database, and the two transcripts must be equal.
"""

from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.deps import get_id_factory, get_notifier, get_now, get_settings
from app.core.database import Database, SqliteDatabase, get_db
from app.core.migrations import apply_migrations
from app.main import app
from tests.test_admin_routes import admin
from tests.test_submit_route import TEXT, body, post
from tests.test_vote_route import vote
from tests.write_helpers import (
    INSTANCE_B,
    INSTANCE_C,
    IP_B,
    IP_C,
    NOW,
    SETTINGS,
    IdSource,
    RecordingNotifier,
    iph,
    pub,
)

ACTOR = (INSTANCE_C, IP_C)
OTHER = (INSTANCE_B, IP_B)
Scenario = Callable[[AsyncClient, SqliteDatabase, list[Any]], Awaitable[None]]
HEADERS = ("cache-control", "x-content-type-options", "content-type", "retry-after")


def text(n: int) -> str:
    return TEXT + f" Offer {n}."


def note(log: list[Any], label: str, response: Any) -> None:
    kept = {h: response.headers[h] for h in HEADERS if h in response.headers}
    log.append((label, response.status_code, response.json(), kept))


@asynccontextmanager
async def environment(banned: str | None) -> AsyncGenerator[tuple[AsyncClient, SqliteDatabase]]:
    db = SqliteDatabase()
    await apply_migrations(db)
    ids, notifier = IdSource(), RecordingNotifier()

    async def get_database() -> Database:
        return db

    app.dependency_overrides[get_db] = get_database
    app.dependency_overrides[get_settings] = lambda: SETTINGS
    app.dependency_overrides[get_now] = lambda: NOW
    app.dependency_overrides[get_id_factory] = lambda: ids
    app.dependency_overrides[get_notifier] = lambda: notifier
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", headers={"CF-Connecting-IP": IP_C}
    ) as client:
        # The actor publishes once before any ban, so the submitter exists.
        first = await post(client, body(text_template=text(0)), *ACTOR)
        assert first.status_code == 201
        if banned == "submitter":
            await admin(
                client, "POST", f"/admin/submitters/{pub(INSTANCE_C)}/shadowban", {"banned": True}
            )
        elif banned == "ip":
            await admin(client, "POST", f"/admin/ip-hashes/{iph(IP_C)}/shadowban", {"banned": True})
        yield client, db
    app.dependency_overrides.clear()


async def published(client: AsyncClient, n: int = 1) -> str:
    made = await post(client, body(text_template=text(n)), *OTHER)
    assert made.status_code == 201
    return str(made.json()["community_id"])


async def s_created(c: AsyncClient, db: SqliteDatabase, log: list[Any]) -> None:
    note(log, "created", await post(c, body(text_template=text(5)), *ACTOR))


async def s_duplicate_of_published(c: AsyncClient, db: SqliteDatabase, log: list[Any]) -> None:
    await published(c)
    note(log, "dup", await post(c, body(text_template=text(1)), *ACTOR))
    note(log, "dup again", await post(c, body(text_template=text(1)), *ACTOR))


async def s_duplicate_of_own(c: AsyncClient, db: SqliteDatabase, log: list[Any]) -> None:
    note(log, "first", await post(c, body(text_template=text(6)), *ACTOR))
    note(log, "second", await post(c, body(text_template=text(6)), *ACTOR))
    note(log, "first row of earlier text", await post(c, body(text_template=text(0)), *ACTOR))


async def s_variant(c: AsyncClient, db: SqliteDatabase, log: list[Any]) -> None:
    parent = await published(c)
    note(log, "variant", await post(c, body(text_template=text(7), variant_of=parent), *ACTOR))
    note(
        log,
        "bad link",
        await post(c, body(text_template=text(8), variant_of=parent[:-1] + "0"), *ACTOR),
    )


async def s_variant_of_own(c: AsyncClient, db: SqliteDatabase, log: list[Any]) -> None:
    mine = await post(c, body(text_template=text(3)), *ACTOR)
    note(log, "mine", mine)
    cid = mine.json()["community_id"]
    note(log, "variant", await post(c, body(text_template=text(4), variant_of=cid), *ACTOR))
    note(log, "variant again", await post(c, body(text_template=text(4), variant_of=cid), *ACTOR))
    note(log, "vote on variant", await vote(c, cid, "up", ACTOR))


async def s_variant_of_own_withdrawn(c: AsyncClient, db: SqliteDatabase, log: list[Any]) -> None:
    mine = await post(c, body(text_template=text(3)), *ACTOR)
    cid = mine.json()["community_id"]
    note(log, "withdraw", await vote(c, cid, "down", ACTOR))
    note(log, "link", await post(c, body(text_template=text(4), variant_of=cid), *ACTOR))


async def s_variant_of_own_removed(c: AsyncClient, db: SqliteDatabase, log: list[Any]) -> None:
    mine = await post(c, body(text_template=text(3)), *ACTOR)
    cid = mine.json()["community_id"]
    await admin(c, "POST", f"/admin/patterns/{cid}/remove", {"reason": "other"})
    note(log, "link", await post(c, body(text_template=text(4), variant_of=cid), *ACTOR))


async def s_votes_on_own(c: AsyncClient, db: SqliteDatabase, log: list[Any]) -> None:
    cid = (await post(c, body(text_template=text(3)), *ACTOR)).json()["community_id"]
    for value in ("up", "undo", "up"):
        note(log, value, await vote(c, cid, value, ACTOR))
    note(log, "withdraw", await vote(c, cid, "down", ACTOR, reason="not_an_ad"))
    note(log, "vote after", await vote(c, cid, "up", ACTOR))


async def s_dropped_variants(c: AsyncClient, db: SqliteDatabase, log: list[Any]) -> None:
    weak = ["thanks so much for listening to the show", "x", text(13)[:60]]
    mine = await post(c, body(text_template=text(13), intro_variants=weak), *ACTOR)
    note(log, "created with dropped", mine)
    note(log, "again", await post(c, body(text_template=text(13), intro_variants=weak), *ACTOR))
    await published(c, 14)
    flood = [text(14)[:60]] * 40 + ["weak one"]
    note(
        log,
        "duplicate of published",
        await post(c, body(text_template=text(14), intro_variants=flood), *ACTOR),
    )
    many = [f"{text(15)[:40]} variation number {n}" for n in range(8)]
    note(
        log,
        "over the cap",
        await post(c, body(text_template=text(15), intro_variants=many), *ACTOR),
    )


async def s_removed_text(c: AsyncClient, db: SqliteDatabase, log: list[Any]) -> None:
    cid = await published(c)
    await admin(c, "POST", f"/admin/patterns/{cid}/remove", {"reason": "other"})
    note(log, "removed", await post(c, body(text_template=text(1)), *ACTOR))


async def s_taken_down_text(c: AsyncClient, db: SqliteDatabase, log: list[Any]) -> None:
    cid = await published(c)
    await admin(c, "POST", f"/admin/patterns/{cid}/remove", {"reason": "takedown"})
    note(log, "taken down", await post(c, body(text_template=text(1)), *ACTOR))


async def s_static_gates(c: AsyncClient, db: SqliteDatabase, log: list[Any]) -> None:
    note(log, "short", await post(c, body(text_template="x" * 49), *ACTOR))
    note(log, "tags", await post(c, body(text_template=text(9), sponsor_tags=["nonsense"]), *ACTOR))
    note(
        log,
        "tier",
        await post(c, body(text_template=text(9), tier="network", network_id="nope"), *ACTOR),
    )


async def s_withdraw_then_resubmit(c: AsyncClient, db: SqliteDatabase, log: list[Any]) -> None:
    made = await post(c, body(text_template=text(10)), *ACTOR)
    note(log, "made", made)
    cid = made.json()["community_id"]
    note(log, "up", await vote(c, cid, "up", ACTOR))
    note(log, "withdraw", await vote(c, cid, "down", ACTOR))
    note(log, "resubmit", await post(c, body(text_template=text(10)), *ACTOR))
    note(log, "undo", await vote(c, cid, "undo", ACTOR))


async def s_withdraw_twice(c: AsyncClient, db: SqliteDatabase, log: list[Any]) -> None:
    cid = (await post(c, body(text_template=text(10)), *ACTOR)).json()["community_id"]
    for label in ("first withdraw", "second withdraw"):
        note(log, label, await vote(c, cid, "down", ACTOR))
    note(log, "up after", await vote(c, cid, "up", ACTOR))


async def purge_or_remove(c: AsyncClient, db: SqliteDatabase, cid: str) -> None:
    """The admin's equivalent act: a purge ban for a banned actor, a removal for an unbanned one."""
    if await db.fetch_one(
        "SELECT 1 FROM submitters WHERE public_id = ? AND shadowbanned = 1", [pub(INSTANCE_C)]
    ):
        url = f"/admin/submitters/{pub(INSTANCE_C)}/shadowban"
    elif await db.fetch_one("SELECT 1 FROM ip_bans WHERE ip_hash = ?", [iph(IP_C)]):
        url = f"/admin/ip-hashes/{iph(IP_C)}/shadowban"
    else:
        done = await admin(c, "POST", f"/admin/patterns/{cid}/remove", {"reason": "abuse"})
        assert done.status_code == 200
        return
    done = await admin(c, "POST", url, {"banned": True, "purge": True})
    assert done.status_code == 200


async def s_withdraw_after_purge(c: AsyncClient, db: SqliteDatabase, log: list[Any]) -> None:
    row = await db.fetch_one(
        "SELECT community_id FROM patterns WHERE submitter_id = ?", [pub(INSTANCE_C)]
    )
    assert row
    cid = row["community_id"]
    await purge_or_remove(c, db, cid)
    for label in ("first withdraw", "second withdraw"):
        note(log, label, await vote(c, cid, "down", ACTOR))
    note(log, "up after", await vote(c, cid, "up", ACTOR))
    note(log, "resubmit", await post(c, body(text_template=text(0)), *ACTOR))


async def s_withdraw_after_takedown(c: AsyncClient, db: SqliteDatabase, log: list[Any]) -> None:
    cid = (await post(c, body(text_template=text(10)), *ACTOR)).json()["community_id"]
    done = await admin(c, "POST", f"/admin/patterns/{cid}/remove", {"reason": "takedown"})
    assert done.status_code == 200
    for label in ("first withdraw", "second withdraw"):
        note(log, label, await vote(c, cid, "down", ACTOR))
    note(log, "up after", await vote(c, cid, "up", ACTOR))


async def s_withdraw_earlier_pattern(c: AsyncClient, db: SqliteDatabase, log: list[Any]) -> None:
    row = await db.fetch_one(
        "SELECT community_id FROM patterns WHERE submitter_id = ?", [pub(INSTANCE_C)]
    )
    assert row
    note(log, "withdraw", await vote(c, row["community_id"], "down", ACTOR))
    note(log, "resubmit", await post(c, body(text_template=text(0)), *ACTOR))


async def at(moment: Any) -> None:
    app.dependency_overrides[get_now] = lambda: moment


async def s_own_text_before_anothers(c: AsyncClient, db: SqliteDatabase, log: list[Any]) -> None:
    await at(NOW + timedelta(minutes=1))
    note(log, "mine first", await post(c, body(text_template=text(30)), *ACTOR))
    await at(NOW + timedelta(minutes=2))
    await post(c, body(text_template=text(30)), *OTHER)  # their answer is theirs, not the actor's
    await at(NOW + timedelta(minutes=3))
    note(log, "mine again", await post(c, body(text_template=text(30)), *ACTOR))


async def s_anothers_text_before_mine(c: AsyncClient, db: SqliteDatabase, log: list[Any]) -> None:
    await at(NOW + timedelta(minutes=1))
    note(log, "theirs first", await post(c, body(text_template=text(31)), *OTHER))
    await at(NOW + timedelta(minutes=2))
    note(log, "mine", await post(c, body(text_template=text(31)), *ACTOR))
    await at(NOW + timedelta(minutes=3))
    note(log, "mine again", await post(c, body(text_template=text(31)), *ACTOR))


async def s_admin_removed_own_text(c: AsyncClient, db: SqliteDatabase, log: list[Any]) -> None:
    made = await post(c, body(text_template=text(40)), *ACTOR)
    note(log, "made", made)
    done = await admin(
        c, "POST", f"/admin/patterns/{made.json()['community_id']}/remove", {"reason": "abuse"}
    )
    assert done.status_code == 200
    note(log, "resubmit", await post(c, body(text_template=text(40)), *ACTOR))


async def s_votes_on_published(c: AsyncClient, db: SqliteDatabase, log: list[Any]) -> None:
    cid = await published(c)
    for value in ("up", "down", "up", "undo", "down"):
        note(
            log,
            value,
            await vote(c, cid, value, ACTOR, reason="not_an_ad" if value == "down" else None),
        )
    note(log, "unknown", await vote(c, "d84e1a37-62f9-4b05-8d7c-1b3f5a9e0c62", "up", ACTOR))
    note(log, "bad reason", await vote(c, cid, "up", ACTOR, reason="other"))
    await admin(c, "POST", f"/admin/patterns/{cid}/remove", {"reason": "takedown"})
    note(log, "taken down", await vote(c, cid, "up", ACTOR))


async def s_votes_on_removed(c: AsyncClient, db: SqliteDatabase, log: list[Any]) -> None:
    cid = await published(c)
    await admin(c, "POST", f"/admin/patterns/{cid}/remove", {"reason": "abuse"})
    note(log, "removed", await vote(c, cid, "up", ACTOR))


async def s_vote_on_someone_elses_hidden(
    c: AsyncClient, db: SqliteDatabase, log: list[Any]
) -> None:
    other = "d" * 64
    await post(c, body(text_template=text(11)), other, "192.0.2.77")
    await admin(c, "POST", f"/admin/submitters/{pub(other)}/shadowban", {"banned": True})
    hidden = await post(c, body(text_template=text(12)), other, "192.0.2.77")
    note(log, "hidden", await vote(c, hidden.json()["community_id"], "up", ACTOR))


async def s_submission_cap(c: AsyncClient, db: SqliteDatabase, log: list[Any]) -> None:
    await db.execute("UPDATE settings SET value = '3' WHERE key = 'cap_submissions_per_submitter'")
    for n in range(20, 24):
        note(log, f"submit {n}", await post(c, body(text_template=text(n)), *ACTOR))


async def s_vote_cap(c: AsyncClient, db: SqliteDatabase, log: list[Any]) -> None:
    cid = await published(c)
    await db.execute("UPDATE settings SET value = '2' WHERE key = 'cap_votes_per_ip_hash'")
    for value in ("up", "down", "undo"):
        note(log, value, await vote(c, cid, value, ACTOR))


SCENARIOS: dict[str, Scenario] = {
    "created": s_created,
    "duplicate_of_published": s_duplicate_of_published,
    "duplicate_of_own": s_duplicate_of_own,
    "variant": s_variant,
    "variant_of_own": s_variant_of_own,
    "variant_of_own_withdrawn": s_variant_of_own_withdrawn,
    "variant_of_own_removed": s_variant_of_own_removed,
    "votes_on_own": s_votes_on_own,
    "dropped_variants": s_dropped_variants,
    "removed_text": s_removed_text,
    "taken_down_text": s_taken_down_text,
    "static_gates": s_static_gates,
    "withdraw_then_resubmit": s_withdraw_then_resubmit,
    "withdraw_twice": s_withdraw_twice,
    "withdraw_after_purge": s_withdraw_after_purge,
    "withdraw_after_takedown": s_withdraw_after_takedown,
    "withdraw_earlier_pattern": s_withdraw_earlier_pattern,
    "admin_removed_own_text": s_admin_removed_own_text,
    "own_text_before_anothers": s_own_text_before_anothers,
    "anothers_text_before_mine": s_anothers_text_before_mine,
    "votes_on_published": s_votes_on_published,
    "votes_on_removed": s_votes_on_removed,
    "vote_on_someone_elses_hidden": s_vote_on_someone_elses_hidden,
    "submission_cap": s_submission_cap,
    "vote_cap": s_vote_cap,
}


@pytest.mark.parametrize("ban", ["submitter", "ip"])
@pytest.mark.parametrize("name", list(SCENARIOS))
async def test_banned_writer_gets_the_unbanned_answer(name: str, ban: str) -> None:
    transcripts: dict[str, list[Any]] = {}
    for kind in (None, ban):
        log: list[Any] = []
        async with environment(kind) as (client, db):
            await SCENARIOS[name](client, db, log)
        transcripts[str(kind)] = log
    assert transcripts["None"], "the scenario recorded nothing"
    assert transcripts["None"] == transcripts[ban]


async def test_a_banned_duplicate_is_stored_hidden_and_counts_for_nothing() -> None:
    async with environment("submitter") as (client, db):
        cid = await published(client)
        before = await db.fetch_one(
            "SELECT upvotes, last_confirmed_at FROM patterns WHERE community_id = ?", [cid]
        )
        answer = await post(client, body(text_template=text(1)), *ACTOR)
        assert answer.json()["result"] == "duplicate" and answer.json()["community_id"] == cid
        assert (
            await db.fetch_one(
                "SELECT upvotes, last_confirmed_at FROM patterns WHERE community_id = ?", [cid]
            )
            == before
        )
        stored = await db.fetch_one(
            "SELECT value, hidden, counted FROM votes WHERE submitter_id = ?", [pub(INSTANCE_C)]
        )
        assert stored == {"value": "up", "hidden": 1, "counted": 0}
        assert (
            await db.fetch_all(
                "SELECT 1 FROM patterns WHERE submitter_id = ? AND status = 'hidden'",
                [pub(INSTANCE_C)],
            )
            == []
        )


async def test_a_banned_resubmission_answers_with_the_earlier_hidden_id() -> None:
    async with environment("submitter") as (client, db):
        first = await post(client, body(text_template=text(6)), *ACTOR)
        second = await post(client, body(text_template=text(6)), *ACTOR)
        assert second.status_code == 200 and second.json()["result"] == "duplicate"
        assert second.json()["community_id"] == first.json()["community_id"]
        count = await db.fetch_one("SELECT COUNT(*) AS n FROM patterns WHERE status = 'hidden'")
        assert count == {"n": 1}
