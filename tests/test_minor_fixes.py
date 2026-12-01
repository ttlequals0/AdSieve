"""
Small contract details: show GUID shape, webhook coalescing and a missing server secret.
"""

import hashlib
from typing import Any

from httpx import AsyncClient

from app.api.deps import get_settings
from app.config import Settings
from app.services import notifications as events
from tests.test_submit_route import TEXT, body, post
from tests.write_helpers import INSTANCE_A, INSTANCE_C, IP_A, RecordingNotifier, headers

GUID = "917393e3-1b1e-5cef-ace4-edaa54e1f810"
INTRO = "Welcome back to the show, this is the weekly intro where we talk about things."


def show(**changes: Any) -> dict[str, Any]:
    base = {
        "tier": "show",
        "show_guid": GUID,
        "category": "intro",
        "sponsor": None,
        "sponsor_aliases": [],
        "sponsor_tags": [],
        "text_template": INTRO,
    }
    return body(**{**base, **changes})


async def test_an_upper_case_show_guid_is_folded_and_hashed_as_lower_case(
    migrated_client: AsyncClient,
) -> None:
    response = await post(migrated_client, show(show_guid=GUID.upper()))
    assert response.status_code == 201, response.text
    digest = hashlib.sha256(GUID.encode()).hexdigest()
    shows = (await migrated_client.get(f"/v1/shows/{digest[:4]}")).json()["shows"]
    assert [s["show_hash"] for s in shows] == [digest]


async def test_a_show_guid_that_is_not_a_hyphenated_uuid_is_refused(
    migrated_client: AsyncClient,
) -> None:
    for bad in ("g", GUID.replace("-", ""), "{" + GUID + "}", GUID + "0", ""):
        response = await post(migrated_client, show(show_guid=bad))
        assert response.status_code == 422, bad
        assert [r["code"] for r in response.json()["reasons"]] == ["tier"]


async def test_a_flood_of_first_time_publishers_sends_five_webhooks_and_one_notice(
    migrated_client: AsyncClient, notifier: RecordingNotifier
) -> None:
    for n in range(9):
        data = body(text_template=TEXT + f" Offer {n}.", sponsor="Unlisted Co", sponsor_aliases=[])
        data["text_template"] = data["text_template"].replace("Acme", "Unlisted Co")
        data["intro_variants"] = [data["text_template"][:60]]
        data["outro_variants"] = [data["text_template"][-50:]]
        assert (
            await post(migrated_client, data, f"{n + 1:064x}", f"192.0.2.{n + 1}")
        ).status_code == 201
    await notifier.drain()
    names = notifier.names()
    for event in (events.EVENT_FIRST_PUBLISH, events.EVENT_UNKNOWN_SPONSOR):
        assert names.count(event) == events.MAX_PER_EVENT_PER_HOUR
    assert names.count(events.EVENT_SUPPRESSED) == 3  # one notice per floodable event name


async def test_a_missing_ip_secret_on_a_write_answers_503_with_the_contract_body(
    migrated_client: AsyncClient,
) -> None:
    from app.main import app

    app.dependency_overrides[get_settings] = lambda: Settings()
    response = await migrated_client.post(
        "/v1/patterns", json=body(), headers=headers(INSTANCE_C, IP_A)
    )
    assert response.status_code == 503
    assert response.json()["code"] == "unavailable"
    assert response.headers["cache-control"] == "no-store"
    vote = await migrated_client.post(
        "/v1/patterns/0b6e5c1a-7d34-4f1e-9a52-3c8d1e6f7a40/vote",
        json={"vote": "up"},
        headers=headers(INSTANCE_A, IP_A),
    )
    assert vote.status_code == 503


async def test_the_canonical_text_is_stored_and_the_similarity_pass_does_not_redo_it(
    migrated_client: AsyncClient,
    migrated_db: Any,
    notifier: RecordingNotifier,
    monkeypatch: Any,
) -> None:
    from app.utils import shared_rules

    for n in range(3):
        await post(
            migrated_client, body(text_template=TEXT + f" Offer {n}."), f"{n + 1:064x}", "192.0.2.9"
        )
    stored = await migrated_db.fetch_all("SELECT text_template, canonical_text FROM patterns")
    assert all(
        r["canonical_text"] == shared_rules.canonicalize_for_dedupe(r["text_template"], "en")
        for r in stored
    )
    await notifier.drain()
    calls: list[str] = []
    real = shared_rules.canonicalize_for_dedupe
    monkeypatch.setattr(
        shared_rules,
        "canonicalize_for_dedupe",
        lambda t, lang=None: calls.append(t) or real(t, lang),
    )
    await post(migrated_client, body(text_template=TEXT + " Offer 9."), "9" * 64, "192.0.2.10")
    await notifier.drain()
    stored_texts = (" Offer 0.", " Offer 1.", " Offer 2.")
    assert not [c for c in calls if c.endswith(stored_texts)]  # no stored row is redone
