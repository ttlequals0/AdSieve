"""
A variant that fails a quality check is dropped and the pattern is accepted; the answer lists what
was dropped. Checks that protect the server or the reader (characters, personal data, the cap)
still refuse the submission.
"""

import json
from typing import Any

import pytest
from httpx import AsyncClient

from app.core.database import SqliteDatabase
from tests.test_submit_route import TEXT, body, codes, post
from tests.write_helpers import INSTANCE_A, INSTANCE_C, IP_A, IP_C

GOOD = TEXT[:60]
UNRELATED = "thanks so much for listening to the show"


async def stored(db: SqliteDatabase) -> dict[str, Any]:
    row = await db.fetch_one("SELECT intro_variants, outro_variants FROM patterns")
    assert row
    return {k: json.loads(v) for k, v in row.items()}


async def test_a_failing_variant_is_dropped_and_the_pattern_accepted(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    sent = body(intro_variants=[UNRELATED, GOOD, "short"], outro_variants=[TEXT[-60:], ""])
    response = await post(migrated_client, sent, INSTANCE_C, IP_C)
    assert response.status_code == 201, response.text
    assert response.json()["dropped_variants"] == [
        {"side": "intro", "index": 0, "reason": "no_overlap"},
        {"side": "intro", "index": 2, "reason": "too_short"},
        {"side": "outro", "index": 1, "reason": "too_short"},
    ]
    assert await stored(migrated_db) == {"intro_variants": [GOOD], "outro_variants": [TEXT[-60:]]}
    page = (await migrated_client.get("/v1/changes", params={"since": 0})).json()["changes"]
    assert page[0]["pattern"]["intro_variants"] == [GOOD]


@pytest.mark.parametrize(
    ("variant", "reason"),
    [
        ("", "too_short"),
        ("!!!!!!!!!!!!!!!!!!!!!!", "no_words"),
        ("and the of to it is in this Acme and Acme", "too_few_words"),
        (UNRELATED, "no_overlap"),
    ],
)
async def test_each_reason(migrated_client: AsyncClient, variant: str, reason: str) -> None:
    response = await post(migrated_client, body(intro_variants=[variant]), INSTANCE_C, IP_C)
    assert response.status_code == 201
    assert response.json()["dropped_variants"] == [{"side": "intro", "index": 0, "reason": reason}]


async def test_a_submission_whose_variants_all_fail_is_accepted_with_none(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    sent = body(intro_variants=[UNRELATED], outro_variants=[UNRELATED])
    response = await post(migrated_client, sent, INSTANCE_C, IP_C)
    assert response.status_code == 201 and len(response.json()["dropped_variants"]) == 2
    assert await stored(migrated_db) == {"intro_variants": [], "outro_variants": []}


async def test_nothing_dropped_is_an_empty_list(migrated_client: AsyncClient) -> None:
    response = await post(migrated_client, body(intro_variants=[GOOD]), INSTANCE_C, IP_C)
    assert response.json()["dropped_variants"] == []


async def test_variants_are_not_part_of_any_hash_so_the_text_is_still_a_duplicate(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    first = await post(migrated_client, body(), INSTANCE_C, IP_C)
    again = await post(migrated_client, body(intro_variants=[UNRELATED]), INSTANCE_A, IP_A)
    assert again.status_code == 200 and again.json()["result"] == "duplicate"
    assert again.json()["community_id"] == first.json()["community_id"]
    assert again.json()["canonical_hash"] == first.json()["canonical_hash"]
    assert again.json()["dropped_variants"] == [
        {"side": "intro", "index": 0, "reason": "no_overlap"}
    ]
    count = await migrated_db.fetch_one("SELECT COUNT(*) AS n FROM patterns")
    assert count == {"n": 1}


async def test_duplicate_variants_collapse_before_the_cap(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    flood = [GOOD, GOOD, GOOD.upper(), f" {GOOD} "] * 50  # 200 entries, one distinct variant
    response = await post(migrated_client, body(intro_variants=flood), INSTANCE_C, IP_C)
    assert response.status_code == 201, response.text
    dropped = response.json()["dropped_variants"]
    assert len(dropped) == 199 and {d["reason"] for d in dropped} == {"duplicate"}
    assert (await stored(migrated_db))["intro_variants"] == [GOOD]


async def test_more_than_the_cap_of_distinct_variants_is_refused(
    migrated_client: AsyncClient,
) -> None:
    many = [GOOD + f" number {n} and more" for n in range(42)]
    response = await post(migrated_client, body(intro_variants=many), INSTANCE_C, IP_C)
    assert response.status_code == 422 and codes(response) == ["variants"]
    assert response.json()["reasons"][0]["field"] == "intro_variants"
    five = [GOOD + f" number {n} and more" for n in range(5)]
    assert (
        await post(migrated_client, body(intro_variants=five), INSTANCE_C, IP_C)
    ).status_code == 201


@pytest.mark.parametrize(
    ("variant", "code"),
    [
        ("<b>Acme</b> hello and welcome back", "characters"),
        ("Write to someone@gmail.com for the Acme offer", "pii"),
        ("Visit аcme.example to save on office supplies", "characters"),
    ],
)
async def test_what_protects_the_server_still_refuses(
    migrated_client: AsyncClient, variant: str, code: str
) -> None:
    response = await post(migrated_client, body(outro_variants=[variant]), INSTANCE_C, IP_C)
    assert response.status_code == 422 and code in codes(response)
