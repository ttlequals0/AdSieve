"""
POST /v1/patterns: every gate, sanitization rejects, duplicates, variants, tiers, shadowban,
rate limits and the statement budget.
"""

import json
from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import AsyncClient

from app.core.database import CountingDatabase, SqliteDatabase
from app.services import notifications as events
from app.services.gates import classify_sponsor, names_in_text
from tests.write_helpers import (
    INSTANCE_A,
    INSTANCE_B,
    INSTANCE_C,
    IP_A,
    IP_B,
    IP_C,
    RecordingNotifier,
    headers,
    iph,
    pub,
)

TEXT = (
    "This episode is brought to you by Acme. Acme makes office supplies simple: order online, "
    "get free delivery in two days, and save twenty percent on your first order. Go to "
    "acme.example slash show and use code SHOW at checkout."
)


def body(**changes: Any) -> dict[str, Any]:
    text = changes.get("text_template", TEXT)
    base: dict[str, Any] = {
        "text_template": TEXT,
        "intro_variants": [text[:60]],
        "outro_variants": [text[-50:]],
        "avg_duration": 38.5,
        "category": "sponsor",
        "sponsor": "Acme",
        "sponsor_aliases": ["acme.example"],
        "sponsor_tags": ["business"],
        "source_language": "en",
        "tier": "all",
    }
    return {**base, **changes}


async def post(
    client: AsyncClient, data: dict[str, Any], instance: str = INSTANCE_A, ip: str = IP_A
) -> Any:
    return await client.post("/v1/patterns", json=data, headers=headers(instance, ip))


def codes(response: Any) -> list[str]:
    return [r["code"] for r in response.json()["reasons"]]


async def test_created_row_and_one_change(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    response = await post(migrated_client, body(source_language="EN-us"))
    assert response.status_code == 201 and response.json()["result"] == "created"
    row = await migrated_db.fetch_one("SELECT * FROM patterns")
    assert row and row["source_language"] == "en" and row["status"] == "active"
    assert row["submitter_id"] == pub(INSTANCE_A) and row["sponsor_key"] == "acme"
    assert row["canonical_hash"] == response.json()["canonical_hash"]
    changes = await migrated_db.fetch_all("SELECT op, community_id FROM changes")
    assert changes == [{"op": "upsert", "community_id": row["community_id"]}]
    feed = (await migrated_client.get("/v1/changes", params={"since": 0})).json()
    assert [c["community_id"] for c in feed["changes"]] == [row["community_id"]]


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"text_template": "x" * 49}, ["text_length"]),
        ({"avg_duration": 301}, ["duration"]),
        ({"source_language": "english"}, ["language"]),
        ({"category": "ad"}, ["category"]),
        ({"sponsor_tags": ["nonsense"]}, ["tags"]),
        ({"sponsor_tags": []}, ["tags"]),
        ({"sponsor": "Acme <b>"}, ["sponsor_name"]),
        ({"sponsor_aliases": ["a"] * 11}, ["sponsor_name"]),
        ({"sponsor": None}, ["category_rule"]),
        ({"sponsor": "Zed", "sponsor_aliases": []}, ["category_rule"]),
        ({"category": "intro"}, ["category_rule", "category_rule"]),
        ({"text_template": TEXT + " Mail me at someone@gmail.com today."}, ["pii"]),
        ({"text_template": TEXT + " Call 212-555-0187 today."}, ["pii"]),
        ({"network_id": "example_network"}, ["tier"]),
        ({"tier": "network", "network_id": "no_such_network"}, ["tier"]),
        ({"tier": "ad_platform", "ad_platform_id": "no_such_platform"}, ["tier"]),
        ({"variant_of": "0b6e5c1a-7d34-4f1e-9a52-3c8d1e6f7a40"}, ["variant_link"]),
        ({"extra": 1}, ["shape_invalid"]),
        ({"avg_duration": "long"}, ["shape_invalid"]),
    ],
)
async def test_each_gate_refuses_with_its_code(
    migrated_client: AsyncClient,
    migrated_db: SqliteDatabase,
    changes: dict[str, Any],
    expected: list[str],
) -> None:
    response = await post(migrated_client, body(**changes))
    assert response.status_code == 422 and response.json()["code"] == "rejected"
    assert codes(response) == expected
    assert await migrated_db.fetch_all("SELECT 1 FROM patterns") == []


async def test_allowed_pii_passes(migrated_client: AsyncClient) -> None:
    text = TEXT + " Call 1-800-555-0187 or write sales@acme.example."
    assert (await post(migrated_client, body(text_template=text))).status_code == 201


@pytest.mark.parametrize(
    "text",
    [
        TEXT + " <script>alert(1)</script>",
        TEXT + " zero​width",
        TEXT + " bidi‮override",
        TEXT + " null\x00byte",
        TEXT + " bell\x07",
    ],
)
async def test_hostile_characters_are_refused_not_cleaned(
    migrated_client: AsyncClient, text: str
) -> None:
    data = body(text_template=text, intro_variants=[TEXT[:60]], outro_variants=[TEXT[:60]])
    response = await post(migrated_client, data)
    assert response.status_code == 422 and codes(response) == ["characters"]


async def test_variants_are_checked_for_characters(migrated_client: AsyncClient) -> None:
    response = await post(migrated_client, body(intro_variants=["<b>Acme</b> hello"]))
    assert codes(response) == ["characters"]
    assert response.json()["reasons"][0]["field"] == "intro_variants"


async def test_text_with_no_letters_or_digits_is_refused(migrated_client: AsyncClient) -> None:
    response = await post(
        migrated_client,
        body(
            text_template="!?. " * 20,
            category="intro",
            sponsor=None,
            sponsor_aliases=[],
            tier="show",
            show_guid="00000000-0000-4000-8000-0000000000a1",
        ),
    )
    assert "text_length" in codes(response)


async def test_all_failures_come_back_in_gate_order(migrated_client: AsyncClient) -> None:
    response = await post(
        migrated_client,
        body(
            sponsor="Acme <b>",
            sponsor_tags=[],
            text_template=TEXT + " <i>x</i> a@gmail.com",
            outro_variants=[TEXT[:50]],
        ),
    )
    assert codes(response) == ["characters", "tags", "sponsor_name", "pii"]


async def test_non_latin_exact_duplicate_hash(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    text = "本期节目由 Acme 赞助。使用 Acme 订购办公用品很简单：在线下单，免运费，首单立减百分之二十，结账时使用优惠码。"
    first = await post(migrated_client, body(text_template=text, source_language="zh-CN"))
    assert first.status_code == 201
    # Full-width and half-width forms normalize to the same canonical text.
    again = await post(
        migrated_client,
        body(text_template=text.replace("：", ":").replace("。", "."), source_language="zh"),
        INSTANCE_B,
        IP_B,
    )
    assert again.status_code == 200 and again.json()["result"] == "duplicate"
    assert again.json()["community_id"] == first.json()["community_id"]
    assert again.json()["canonical_hash"] == first.json()["canonical_hash"]
    assert (await migrated_db.fetch_one("SELECT COUNT(*) AS n FROM patterns"))["n"] == 1  # type: ignore[index]


async def test_duplicate_is_scoped_to_sponsor_and_language(migrated_client: AsyncClient) -> None:
    assert (await post(migrated_client, body())).status_code == 201
    other_language = await post(migrated_client, body(source_language="es"), INSTANCE_B, IP_B)
    other_sponsor = await post(
        migrated_client,
        body(sponsor="Acme Corp", text_template=TEXT.replace("Acme", "Acme Corp")),
        INSTANCE_B,
        IP_B,
    )
    assert other_language.status_code == 201 and other_sponsor.status_code == 201


async def test_duplicate_counts_as_an_upvote(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    first = await post(migrated_client, body())
    again = await post(migrated_client, body(), INSTANCE_B, IP_B)
    assert again.status_code == 200
    row = await migrated_db.fetch_one("SELECT upvotes, last_confirmed_at FROM patterns")
    assert row and row["upvotes"] == 1 and row["last_confirmed_at"] == "2026-11-30T17:40:00Z"
    vote = await migrated_db.fetch_one("SELECT * FROM votes")
    assert vote and vote["value"] == "up" and vote["community_id"] == first.json()["community_id"]


async def test_removed_text_cannot_come_back(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    await post(migrated_client, body())
    await migrated_db.execute("UPDATE patterns SET status = 'removed', removal_reason = 'strikes'")
    response = await post(migrated_client, body(), INSTANCE_B, IP_B)
    assert response.status_code == 422 and codes(response) == ["previously_removed"]


async def test_taken_down_hash_is_refused_for_any_sponsor(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    first = await post(migrated_client, body())
    digest = first.json()["canonical_hash"]
    await migrated_db.execute("DELETE FROM changes")
    await migrated_db.execute("DELETE FROM patterns")
    await migrated_db.execute(
        "INSERT INTO takedown_hashes (canonical_hash, taken_down_at) VALUES (?, 'x')", [digest]
    )
    response = await post(migrated_client, body(sponsor="Other Co"), INSTANCE_B, IP_B)
    assert response.status_code == 422 and codes(response) == ["taken_down"]


async def test_variant_link_checks_sponsor_language_and_state(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    first = (await post(migrated_client, body())).json()["community_id"]
    new_text = TEXT.replace("twenty percent", "thirty percent")
    ok = await post(
        migrated_client, body(text_template=new_text, variant_of=first), INSTANCE_B, IP_B
    )
    assert ok.status_code == 201 and ok.json()["result"] == "variant"
    assert ok.json()["variant_of"] == first
    wrong_sponsor = await post(
        migrated_client,
        body(
            sponsor="Other Co", text_template=new_text.replace("Acme", "Other Co"), variant_of=first
        ),
        INSTANCE_B,
        IP_B,
    )
    assert codes(wrong_sponsor) == ["variant_link"]
    wrong_language = await post(
        migrated_client,
        body(text_template=new_text + " v2", source_language="es", variant_of=first),
        INSTANCE_B,
        IP_B,
    )
    assert codes(wrong_language) == ["variant_link"]
    await migrated_db.execute(
        "UPDATE patterns SET status = 'removed', removal_reason = 'other' WHERE community_id = ?",
        [first],
    )
    gone = await post(
        migrated_client, body(text_template=new_text + " v3", variant_of=first), INSTANCE_B, IP_B
    )
    assert codes(gone) == ["variant_link"]


async def test_tiers_and_category_rules(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    network = await post(
        migrated_client, body(tier="network", network_id="wondery", sponsor_tags=[])
    )
    assert network.status_code == 201
    await migrated_db.execute("UPDATE ad_scope_platforms SET retired = 1 WHERE id = 'acast'")
    retired = await post(
        migrated_client,
        body(tier="ad_platform", ad_platform_id="acast", text_template=TEXT + " Platform."),
    )
    assert codes(retired) == ["tier"]
    show = await post(
        migrated_client,
        body(
            category="intro",
            sponsor=None,
            sponsor_aliases=[],
            tier="show",
            show_guid="00000000-0000-4000-8000-0000000000a2",
            text_template="Welcome to The Daily Tech Show, your daily look at technology news and gadgets.",
        ),
    )
    assert show.status_code == 201
    stored = await migrated_db.fetch_one(
        "SELECT show_hash, sponsor_key FROM patterns WHERE tier = 'show'"
    )
    assert stored and len(stored["show_hash"]) == 64 and stored["sponsor_key"] == ""
    assert (
        await migrated_db.fetch_all(
            "SELECT 1 FROM changes WHERE community_id = ?", [show.json()["community_id"]]
        )
        == []
    )
    promo = await post(
        migrated_client,
        body(
            category="self_promo",
            sponsor="The Daily Tech Show",
            sponsor_aliases=[],
            sponsor_tags=[],
            tier="show",
            show_guid="00000000-0000-4000-8000-0000000000a2",
            text_template="Support The Daily Tech Show on Patreon, where members get ad-free episodes and bonus content.",
        ),
    )
    assert promo.status_code == 201


async def test_unspaced_scripts_match_names_by_substring() -> None:
    assert names_in_text(["Acme"], "本期节目由Acme赞助")
    assert not names_in_text(["Acme"], "Acmeville is a town")
    assert names_in_text(["Acme"], "Thanks, Acme! See you.")
    assert not names_in_text([], "x")


def test_classify_sponsor() -> None:
    assert classify_sponsor("1Password").value == "exact"
    assert classify_sponsor("One Password").value == "alias"
    assert classify_sponsor("Nonexistent Widgets Inc").value == "unknown"
    assert classify_sponsor(None).value == "unknown"


async def test_rate_limit_refuses_with_retry_after(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    await migrated_db.execute(
        "UPDATE settings SET value = '2' WHERE key = 'cap_submissions_per_submitter'"
    )
    for n in range(2):
        assert (
            await post(migrated_client, body(text_template=TEXT + f" {'x' * n}word{n}"))
        ).status_code == 201
    third = await post(migrated_client, body(text_template=TEXT + " another one"))
    assert third.status_code == 429
    assert third.headers["retry-after"] == "22800" == str(third.json()["retry_after"])
    assert third.json() | {"message": ""} == {
        "code": "rate_limited",
        "message": "",
        "kind": "submissions",
        "scope": "submitter",
        "limit": 2,
        "retry_at": "2026-12-01T00:00:00Z",
        "retry_after": 22800,
    }


async def test_ip_cap_applies_across_instance_ids(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    await migrated_db.execute(
        "UPDATE settings SET value = '1' WHERE key = 'cap_submissions_per_ip_hash'"
    )
    assert (await post(migrated_client, body(), INSTANCE_A, IP_A)).status_code == 201
    second = await post(migrated_client, body(text_template=TEXT + " two"), INSTANCE_B, IP_A)
    assert second.status_code == 429 and second.json()["scope"] == "ip_hash"
    assert (
        await post(migrated_client, body(text_template=TEXT + " two"), INSTANCE_B, IP_B)
    ).status_code == 201


async def test_caps_default_to_the_design_values(migrated_db: SqliteDatabase) -> None:
    from app.services.limits import Limits, load_limits

    assert await load_limits(migrated_db) == Limits()
    assert Limits() == Limits(50, 200, 100, 400, 3, 90)


async def test_gate_failures_do_not_use_the_cap(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    await post(migrated_client, body(sponsor_tags=[]))
    kept = await migrated_db.fetch_all(
        "SELECT key FROM rate_counters WHERE key NOT LIKE 'attempts:%'"
    )
    assert kept == []  # only the attempt counter charges a refused request


async def test_submit_statement_budget(
    migrated_db: SqliteDatabase, migrated_client: AsyncClient
) -> None:
    from app.core.database import get_db
    from app.main import app

    counting = CountingDatabase(migrated_db)

    async def override() -> CountingDatabase:
        return counting

    app.dependency_overrides[get_db] = override
    response = await post(migrated_client, body(variant_of=None))
    assert response.status_code == 201
    assert counting.queries <= 9 and counting.statements <= 12, (
        counting.queries,
        counting.statements,
    )


async def test_no_raw_identifiers_are_stored_or_logged(
    migrated_client: AsyncClient,
    migrated_db: SqliteDatabase,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("DEBUG")
    await post(migrated_client, body())
    await post(migrated_client, body(sponsor_tags=[]))
    tables = ["patterns", "submitters", "votes", "rate_counters", "changes", "ip_bans"]
    dump = ""
    for table in tables:
        dump += json.dumps(
            await migrated_db.fetch_all(
                f"SELECT * FROM {table}"  # noqa: S608 - interpolates fixed constants only, never input
            ),  # noqa: S608 - interpolates fixed constants only, never input
            default=str,  # noqa: S608 - interpolates fixed constants only, never input
        )  # noqa: S608 - interpolates fixed constants only, never input
    for secret in (INSTANCE_A, IP_A):
        assert secret not in dump and secret not in caplog.text


async def test_banned_submitter_sees_created_and_nobody_else_sees_anything(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase, notifier: RecordingNotifier
) -> None:
    await post(migrated_client, body(), INSTANCE_B, IP_B)
    await notifier.drain()
    await migrated_db.execute(
        "INSERT OR IGNORE INTO submitters (public_id, first_seen) VALUES (?, 'x')",
        [pub(INSTANCE_C)],
    )
    await migrated_db.execute(
        "UPDATE submitters SET shadowbanned = 1 WHERE public_id = ?", [pub(INSTANCE_C)]
    )
    notifier.events.clear()
    # The same text as a published pattern answers as it would for anyone: a duplicate.
    dup = await post(migrated_client, body(), INSTANCE_C, IP_C)
    assert dup.status_code == 200 and dup.json()["result"] == "duplicate"
    fresh = await post(
        migrated_client, body(text_template=TEXT + " fresh words here"), INSTANCE_C, IP_C
    )
    third = await post(migrated_client, body(text_template=TEXT + " third text"), INSTANCE_C, IP_C)
    for r in (fresh, third):
        assert r.status_code == 201 and r.json()["result"] == "created"
    rows = await migrated_db.fetch_all(
        "SELECT status, hidden_at FROM patterns WHERE submitter_id = ?", [pub(INSTANCE_C)]
    )
    assert len(rows) == 2 and all(r["status"] == "hidden" and r["hidden_at"] for r in rows)
    feed = (await migrated_client.get("/v1/changes", params={"since": 0})).json()
    assert len(feed["changes"]) == 1
    await notifier.drain()
    assert notifier.events == []


async def test_ip_ban_hides_a_fresh_instance_id(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    await migrated_db.execute(
        "INSERT INTO ip_bans (ip_hash, banned_at) VALUES (?, 'x')", [iph(IP_C)]
    )
    response = await post(migrated_client, body(), "d" * 64, IP_C)
    assert response.status_code == 201
    row = await migrated_db.fetch_one("SELECT status FROM patterns")
    assert row == {"status": "hidden"}
    assert (await migrated_client.get("/v1/changes", params={"since": 0})).json()["changes"] == []


async def test_events_first_publish_unknown_sponsor_and_possible_duplicate(
    migrated_client: AsyncClient, notifier: RecordingNotifier
) -> None:
    first = await post(migrated_client, body())
    await notifier.drain()
    assert notifier.names() == [events.EVENT_FIRST_PUBLISH, events.EVENT_UNKNOWN_SPONSOR]
    fields = notifier.events[0][1]
    assert fields == {
        "pattern_id": first.json()["community_id"],
        "sponsor": "Acme",
        "language": "en",
        "submitter": pub(INSTANCE_A),
    }
    notifier.events.clear()
    near = TEXT.replace("twenty percent", "twenty five percent")
    await post(migrated_client, body(text_template=near))
    await notifier.drain()
    # Second submission by the same submitter: not a first publish; looks like a near-duplicate.
    assert notifier.names() == [events.EVENT_UNKNOWN_SPONSOR, events.EVENT_POSSIBLE_DUPLICATE]
    assert notifier.events[1][1]["similar_to"] == first.json()["community_id"]
    notifier.events.clear()
    await post(
        migrated_client,
        body(
            text_template="Totally different words about a service called Acme, sign up at acme.example for a discount on supplies and shipping.",
            sponsor_aliases=[],
        ),
    )
    await notifier.drain()
    assert events.EVENT_POSSIBLE_DUPLICATE not in notifier.names()


async def test_request_without_client_address_is_refused(migrated_client: AsyncClient) -> None:
    response = await migrated_client.post(
        "/v1/patterns",
        json=body(),
        headers={"X-Instance-ID": INSTANCE_A, "CF-Connecting-IP": "not-an-ip"},
    )
    assert response.status_code == 400 and response.json()["code"] == "invalid_request"
    assert "not-an-ip" not in response.text


async def test_oversize_body_is_refused_before_parsing(migrated_client: AsyncClient) -> None:
    response = await migrated_client.post(
        "/v1/patterns", content=b"{" + b" " * 20000 + b"}", headers=headers()
    )
    assert response.status_code == 413 and response.json()["code"] == "payload_too_large"

    async def pieces() -> AsyncIterator[bytes]:
        for _ in range(3):
            yield b"x" * 8000

    chunked = await migrated_client.post("/v1/patterns", content=pieces(), headers=headers())
    assert chunked.status_code == 411  # an unsized body is refused; the length check comes first
