"""
POST /v1/patterns/{id}/vote: votes, the strike rule, withdrawal, locks, shadowbans and races.
"""

from typing import Any

import pytest
from httpx import AsyncClient

from app.core.database import SqliteDatabase, get_db
from app.main import app
from app.services import notifications as events
from tests.test_submit_route import body, post
from tests.write_helpers import (
    INSTANCE_A,
    INSTANCE_B,
    INSTANCE_C,
    IP_A,
    IP_B,
    IP_C,
    Interleaver,
    RecordingNotifier,
    headers,
    iph,
    pub,
)

D = ("d" * 64, "192.0.2.44")
E = ("e" * 64, "192.0.2.45")
F = ("f" * 64, "192.0.2.46")


async def publish(client: AsyncClient) -> str:
    """A pattern submitted by INSTANCE_B."""
    response = await post(client, body(), INSTANCE_B, IP_B)
    assert response.status_code == 201
    return str(response.json()["community_id"])


async def vote(
    client: AsyncClient,
    cid: str,
    value: str,
    who: tuple[str, str] = (INSTANCE_A, IP_A),
    reason: str | None = None,
) -> Any:
    payload: dict[str, Any] = {"vote": value}
    if reason:
        payload["reason"] = reason
    return await client.post(f"/v1/patterns/{cid}/vote", json=payload, headers=headers(*who))


async def pattern(db: SqliteDatabase, cid: str) -> dict[str, Any]:
    row = await db.fetch_one("SELECT * FROM patterns WHERE community_id = ?", [cid])
    assert row
    return row


async def test_up_vote_counts_and_confirms(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    await migrated_db.execute("UPDATE patterns SET last_confirmed_at = '2026-01-01T00:00:00Z'")
    response = await vote(migrated_client, cid, "up")
    assert response.json() == {"community_id": cid, "vote": "up", "withdrawn": False}
    row = await pattern(migrated_db, cid)
    assert (row["upvotes"], row["downvotes"], row["counted_strikes"]) == (1, 0, 0)
    assert row["last_confirmed_at"] == "2026-11-30T17:40:00Z"
    again = await vote(migrated_client, cid, "up")
    assert again.status_code == 200 and (await pattern(migrated_db, cid))["upvotes"] == 1
    assert await migrated_db.fetch_all("SELECT 1 FROM changes WHERE op = 'remove'") == []


async def test_a_new_vote_replaces_the_old_one(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    await vote(migrated_client, cid, "up")
    await vote(migrated_client, cid, "down", reason="not_an_ad")
    row = await pattern(migrated_db, cid)
    assert (row["upvotes"], row["downvotes"], row["counted_strikes"]) == (0, 1, 1)
    stored = await migrated_db.fetch_all("SELECT value, reason, counted FROM votes")
    assert stored == [{"value": "down", "reason": "not_an_ad", "counted": 1}]
    await vote(migrated_client, cid, "up")
    row = await pattern(migrated_db, cid)
    assert (row["upvotes"], row["downvotes"], row["counted_strikes"]) == (1, 0, 0)


async def test_three_distinct_strikes_remove_and_log_once(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase, notifier: RecordingNotifier
) -> None:
    cid = await publish(migrated_client)
    notifier.events.clear()
    await vote(migrated_client, cid, "down")
    await vote(migrated_client, cid, "down", D)
    assert (await pattern(migrated_db, cid))["status"] == "active"
    await vote(migrated_client, cid, "down", E)
    row = await pattern(migrated_db, cid)
    assert (row["status"], row["removal_reason"], row["counted_strikes"]) == (
        "removed",
        "strikes",
        3,
    )
    log = await migrated_db.fetch_all("SELECT op FROM changes WHERE community_id = ?", [cid])
    assert log == [{"op": "remove"}]
    await notifier.drain()
    assert notifier.names().count(events.EVENT_REMOVED) == 1
    assert (
        next(fields for name, fields in notifier.events if name == events.EVENT_REMOVED)["reason"]
        == "strikes"
    )
    feed = (await migrated_client.get("/v1/changes", params={"since": 0})).json()
    assert feed["changes"] == []  # a full sync lists active patterns only
    delta = (await migrated_client.get("/v1/changes", params={"since": 1})).json()
    assert [(c["op"], c.get("reason")) for c in delta["changes"]] == [("remove", "strikes")]


async def test_strike_removal_notifications_share_the_hourly_cap(
    migrated_client: AsyncClient, notifier: RecordingNotifier
) -> None:
    for n in range(7):
        response = await post(
            migrated_client,
            body(text_template=body()["text_template"] + f" Offer {n}."),
            INSTANCE_B,
            IP_B,
        )
        cid = response.json()["community_id"]
        for who in ((INSTANCE_A, IP_A), D, E):
            assert (await vote(migrated_client, cid, "down", who)).status_code == 200
        await notifier.drain()
    assert notifier.names().count(events.EVENT_REMOVED) == 5
    suppressed = [
        fields
        for name, fields in notifier.events
        if name == events.EVENT_SUPPRESSED and fields["suppressed_event"] == events.EVENT_REMOVED
    ]
    assert len(suppressed) == 1


async def test_shared_ip_hash_counts_once(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    for instance in (INSTANCE_A, D[0], E[0], F[0]):
        await vote(migrated_client, cid, "down", (instance, IP_A))
    row = await pattern(migrated_db, cid)
    assert row["downvotes"] == 4 and row["counted_strikes"] == 1 and row["status"] == "active"
    counted = await migrated_db.fetch_all(
        "SELECT counted FROM votes ORDER BY created_at, submitter_id"
    )
    assert sorted(c["counted"] for c in counted) == [0, 0, 0, 1]


async def test_shared_instance_id_counts_once(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    for ip in (IP_A, IP_C, D[1], E[1]):
        await vote(migrated_client, cid, "down", (INSTANCE_A, ip))
    row = await pattern(migrated_db, cid)
    assert row["downvotes"] == 1 and row["counted_strikes"] == 1


async def test_ipv6_addresses_in_one_slash_64_share_a_hash(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    await vote(migrated_client, cid, "down", (INSTANCE_A, "2001:db8:1:2::1"))
    await vote(migrated_client, cid, "down", (D[0], "2001:db8:1:2:ffff::9"))
    assert (await pattern(migrated_db, cid))["counted_strikes"] == 1


async def test_undo_before_removal_takes_the_strike_back_after_does_not_restore(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    await vote(migrated_client, cid, "down")
    await vote(migrated_client, cid, "undo")
    assert (await pattern(migrated_db, cid))["counted_strikes"] == 0
    for who in ((INSTANCE_A, IP_A), D, E):
        await vote(migrated_client, cid, "down", who)
    assert (await pattern(migrated_db, cid))["status"] == "removed"
    await vote(migrated_client, cid, "undo")
    row = await pattern(migrated_db, cid)
    assert row["status"] == "removed" and row["counted_strikes"] == 2


async def test_strikes_never_expire(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    await vote(migrated_client, cid, "down")
    await migrated_db.execute("UPDATE votes SET created_at = '2020-01-01T00:00:00Z'")
    await vote(migrated_client, cid, "down", D)
    await vote(migrated_client, cid, "down", E)
    assert (await pattern(migrated_db, cid))["status"] == "removed"


async def test_own_downvote_withdraws_at_once(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase, notifier: RecordingNotifier
) -> None:
    cid = await publish(migrated_client)
    notifier.events.clear()
    response = await vote(migrated_client, cid, "down", (INSTANCE_B, IP_B))
    assert response.json() == {"community_id": cid, "vote": "down", "withdrawn": True}
    row = await pattern(migrated_db, cid)
    assert (row["status"], row["removal_reason"]) == ("removed", "withdrawn")
    assert await migrated_db.fetch_all("SELECT op FROM changes") == [{"op": "remove"}]
    assert notifier.events == []
    own_up = await vote(migrated_client, cid, "up", (INSTANCE_B, IP_B))
    assert own_up.json()["withdrawn"] is False


async def test_locked_pattern_records_downvotes_that_never_count(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    await migrated_db.execute("UPDATE patterns SET locked = 1")
    for who in ((INSTANCE_A, IP_A), D, E, F):
        assert (await vote(migrated_client, cid, "down", who)).status_code == 200
    row = await pattern(migrated_db, cid)
    assert (row["status"], row["downvotes"], row["counted_strikes"]) == ("active", 4, 0)
    # The submitter may still withdraw their own pattern.
    assert (await vote(migrated_client, cid, "down", (INSTANCE_B, IP_B))).json()["withdrawn"]
    assert (await pattern(migrated_db, cid))["removal_reason"] == "withdrawn"


async def test_response_does_not_reveal_whether_a_strike_counted(
    migrated_client: AsyncClient,
) -> None:
    cid = await publish(migrated_client)
    counted = await vote(migrated_client, cid, "down", (INSTANCE_A, IP_A))
    uncounted = await vote(migrated_client, cid, "down", (D[0], IP_A))
    assert counted.json() == uncounted.json() | {} and counted.headers.keys() >= {"cache-control"}
    assert set(counted.json()) == {"community_id", "vote", "withdrawn"}


async def test_votes_on_removed_hidden_and_taken_down_patterns(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    await migrated_db.execute("UPDATE patterns SET status='removed', removal_reason='other'")
    assert (await vote(migrated_client, cid, "down")).status_code == 200
    stored = await migrated_db.fetch_one("SELECT counted FROM votes")
    assert stored == {"counted": 0}
    await migrated_db.execute("UPDATE patterns SET removal_reason='takedown', text_template=''")
    assert (await vote(migrated_client, cid, "up")).status_code == 404
    await migrated_db.execute(
        "UPDATE patterns SET status='hidden', removal_reason=NULL, hidden_at='x'"
    )
    assert (await vote(migrated_client, cid, "up")).status_code == 404
    assert (await vote(migrated_client, cid, "up", (INSTANCE_B, IP_B))).status_code == 200


async def test_unknown_pattern_is_404_and_reason_needs_a_downvote(
    migrated_client: AsyncClient,
) -> None:
    missing = await vote(migrated_client, "d84e1a37-62f9-4b05-8d7c-1b3f5a9e0c62", "up")
    assert missing.status_code == 404 and missing.json()["code"] == "not_found"
    cid = await publish(migrated_client)
    bad = await vote(migrated_client, cid, "up", reason="other")
    assert bad.status_code == 422 and bad.json()["code"] == "invalid_request"


async def test_shadowbanned_voter_is_stored_hidden_and_never_counts(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    await migrated_db.execute(
        "INSERT INTO submitters (public_id, first_seen, shadowbanned) VALUES (?, 'x', 1)",
        [pub(INSTANCE_C)],
    )
    reference = await vote(migrated_client, cid, "down", (INSTANCE_A, IP_A))
    banned = await vote(migrated_client, cid, "down", (INSTANCE_C, IP_C))
    assert banned.status_code == 200 and banned.json() == reference.json()
    row = await migrated_db.fetch_one(
        "SELECT counted, hidden, hidden_at FROM votes WHERE submitter_id = ?", [pub(INSTANCE_C)]
    )
    assert row == {"counted": 0, "hidden": 1, "hidden_at": "2026-11-30T17:40:00Z"}
    up = await vote(migrated_client, cid, "up", (INSTANCE_C, IP_C))
    assert up.status_code == 200
    pat = await pattern(migrated_db, cid)
    assert (pat["upvotes"], pat["downvotes"], pat["counted_strikes"]) == (0, 1, 1)
    assert pat["last_confirmed_at"] != "2026-11-30T17:40:00Z" or pat["upvotes"] == 0


async def test_ip_ban_hides_votes_from_any_instance_id(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    await migrated_db.execute(
        "INSERT INTO ip_bans (ip_hash, banned_at) VALUES (?, 'x')", [iph(IP_C)]
    )
    for instance in ("1" * 64, "2" * 64, "3" * 64):
        await vote(migrated_client, cid, "down", (instance, IP_C))
    pat = await pattern(migrated_db, cid)
    assert (pat["downvotes"], pat["counted_strikes"], pat["status"]) == (0, 0, "active")


async def test_banned_submitter_voting_on_their_own_hidden_pattern(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    await migrated_db.execute(
        "INSERT INTO submitters (public_id, first_seen, shadowbanned) VALUES (?, 'x', 1)",
        [pub(INSTANCE_C)],
    )
    created = await post(migrated_client, body(), INSTANCE_C, IP_C)
    cid = created.json()["community_id"]
    response = await vote(migrated_client, cid, "down", (INSTANCE_C, IP_C))
    assert response.status_code == 200 and response.json()["withdrawn"] is True
    assert (await pattern(migrated_db, cid))["status"] == "hidden"


async def test_vote_cap_returns_429(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    await migrated_db.execute(
        "UPDATE settings SET value = '1' WHERE key = 'cap_votes_per_submitter'"
    )
    assert (await vote(migrated_client, cid, "up")).status_code == 200
    second = await vote(migrated_client, cid, "down")
    assert second.status_code == 429 and second.json()["kind"] == "votes"
    assert second.headers["retry-after"] == "22800"
    assert (await pattern(migrated_db, cid))["upvotes"] == 1


async def test_configurable_strike_threshold(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    await migrated_db.execute("UPDATE settings SET value = '2' WHERE key = 'strike_threshold'")
    await vote(migrated_client, cid, "down")
    await vote(migrated_client, cid, "down", D)
    assert (await pattern(migrated_db, cid))["status"] == "removed"


async def test_vote_statement_budget(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    from app.core.database import CountingDatabase

    cid = await publish(migrated_client)
    counting = CountingDatabase(migrated_db)

    async def override() -> CountingDatabase:
        return counting

    app.dependency_overrides[get_db] = override
    await vote(migrated_client, cid, "down")
    assert counting.queries <= 6 and counting.statements <= 11, (
        counting.queries,
        counting.statements,
    )


# Races: a competing request commits between this request's reads and its batch.


async def armed(db: SqliteDatabase) -> Interleaver:
    wrapper = Interleaver(db)

    async def override() -> Interleaver:
        return wrapper

    app.dependency_overrides[get_db] = override
    return wrapper


async def test_two_identical_submissions_at_once(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    wrapper = await armed(migrated_db)
    winner: dict[str, Any] = {}

    async def other() -> None:
        winner["response"] = await post(migrated_client, body(), INSTANCE_B, IP_B)

    wrapper.arm(other)
    loser = await post(migrated_client, body(), INSTANCE_A, IP_A)
    assert winner["response"].status_code == 201
    assert loser.status_code == 200 and loser.json()["result"] == "duplicate"
    assert loser.json()["community_id"] == winner["response"].json()["community_id"]
    assert (await migrated_db.fetch_one("SELECT COUNT(*) AS n FROM patterns"))["n"] == 1  # type: ignore[index]
    assert (await migrated_db.fetch_one("SELECT COUNT(*) AS n FROM changes"))["n"] == 1  # type: ignore[index]
    votes = await migrated_db.fetch_all("SELECT submitter_id, value FROM votes")
    assert votes == [{"submitter_id": pub(INSTANCE_A), "value": "up"}]


async def test_two_votes_from_one_instance_at_once(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    wrapper = await armed(migrated_db)

    async def other() -> None:
        await vote(migrated_client, cid, "down")

    wrapper.arm(other)
    assert (await vote(migrated_client, cid, "up")).status_code == 200
    rows = await migrated_db.fetch_all("SELECT value FROM votes")
    row = await pattern(migrated_db, cid)
    assert rows == [{"value": "up"}]
    assert (row["upvotes"], row["downvotes"], row["counted_strikes"]) == (1, 0, 0)


async def test_a_vote_racing_an_admin_removal(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase, notifier: RecordingNotifier
) -> None:
    cid = await publish(migrated_client)
    notifier.events.clear()
    await vote(migrated_client, cid, "down", D)
    await vote(migrated_client, cid, "down", E)
    wrapper = await armed(migrated_db)

    async def admin_removes() -> None:
        await migrated_db.batch(
            [
                (
                    "UPDATE patterns SET status='removed', removal_reason='other' WHERE community_id=?",
                    [cid],
                ),
                (
                    "INSERT OR REPLACE INTO changes (op, community_id, changed_at) VALUES ('remove', ?, 'x')",
                    [cid],
                ),
            ]
        )

    wrapper.arm(admin_removes)
    assert (await vote(migrated_client, cid, "down")).status_code == 200
    row = await pattern(migrated_db, cid)
    assert (row["status"], row["removal_reason"], row["counted_strikes"]) == ("removed", "other", 2)
    assert await migrated_db.fetch_all("SELECT op FROM changes") == [{"op": "remove"}]
    assert notifier.events == []


async def test_two_votes_racing_for_the_last_strike(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase, notifier: RecordingNotifier
) -> None:
    cid = await publish(migrated_client)
    notifier.events.clear()
    await vote(migrated_client, cid, "down", D)
    wrapper = await armed(migrated_db)

    async def rival() -> None:
        await vote(migrated_client, cid, "down", E)

    wrapper.arm(rival)
    await vote(migrated_client, cid, "down")
    row = await pattern(migrated_db, cid)
    assert (row["status"], row["counted_strikes"]) == ("removed", 3)
    assert await migrated_db.fetch_all("SELECT op FROM changes") == [{"op": "remove"}]
    await notifier.drain()
    assert notifier.names().count(events.EVENT_REMOVED) == 1


async def test_a_ban_landing_before_the_write_stops_the_strike_counting(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    wrapper = await armed(migrated_db)

    async def ban() -> None:
        await migrated_db.execute(
            "INSERT INTO submitters (public_id, first_seen, shadowbanned) VALUES (?, 'x', 1)",
            [pub(INSTANCE_A)],
        )

    wrapper.arm(ban)
    await vote(migrated_client, cid, "down")
    assert (await pattern(migrated_db, cid))["counted_strikes"] == 0
    assert await migrated_db.fetch_all("SELECT counted, hidden FROM votes") == [
        {"counted": 0, "hidden": 1}
    ]


@pytest.mark.parametrize("n", [1, 2, 3, 4, 5])
async def test_counters_always_equal_the_votes_table(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase, n: int
) -> None:
    cid = await publish(migrated_client)
    who = [(INSTANCE_A, IP_A), D, E, F, (INSTANCE_C, IP_C)]
    script = ["up", "down", "undo", "down", "up"]
    for i in range(n * 3):
        await vote(migrated_client, cid, script[i % 5], who[i % 5])
    row = await pattern(migrated_db, cid)
    live = await migrated_db.fetch_all("SELECT value, counted, ip_hash FROM votes WHERE hidden = 0")
    assert row["upvotes"] == len({v["ip_hash"] for v in live if v["value"] == "up"})
    assert row["downvotes"] == sum(v["value"] == "down" for v in live)
    assert row["counted_strikes"] == sum(v["counted"] for v in live)


async def test_random_vote_sequences_keep_the_invariants(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    """Seeded random votes from a pool of IDs and IPs; the rules hold after every step."""
    import random

    rng = random.Random(20261130)
    voters = [(f"{i:064x}", f"198.51.100.{i % 7 + 1}") for i in range(1, 13)]
    cid = await publish(migrated_client)
    for _ in range(80):
        who = rng.choice(voters)
        await vote(migrated_client, cid, rng.choice(["up", "down", "down", "undo"]), who)
        pat = await pattern(migrated_db, cid)
        votes = await migrated_db.fetch_all(
            "SELECT value, counted, ip_hash FROM votes WHERE hidden = 0"
        )
        assert pat["upvotes"] == len({v["ip_hash"] for v in votes if v["value"] == "up"})
        assert pat["downvotes"] == sum(v["value"] == "down" for v in votes)
        counted = [v for v in votes if v["counted"]]
        assert pat["counted_strikes"] == len(counted)
        assert len({v["ip_hash"] for v in counted}) == len(
            counted
        )  # one counted strike per IP hash
        assert all(v["value"] == "down" for v in counted)
        if pat["status"] == "active":
            assert pat["counted_strikes"] < 3
        else:
            assert pat["removal_reason"] == "strikes"
