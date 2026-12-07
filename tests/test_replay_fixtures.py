"""scripts/replay_fixtures.py: health fixtures keep their body check against the running version."""

from datetime import datetime, timedelta

import httpx
import pytest

from tests import seeders
from tests.script_loader import load_script

replay = load_script("replay_fixtures")

ENTRY = {
    "operation_id": "get_health",
    "status": 200,
    "name": "ok",
    "volatile": ["environment", "version"],
}
RECORDED = {"Cache-Control": "no-store"}
FIXTURE = {
    "status": "healthy",
    "environment": "production",
    "version": "0.2.0",
    "contract_version": "0.15.2",
}
LIVE = {
    "status": "healthy",
    "environment": "development",
    "version": "9.9.9",
    "contract_version": "0.15.2",
}


SAFE = {"cache-control": "no-store", "x-content-type-options": "nosniff"}


def response(
    body: dict[str, str], status: int = 200, headers: dict[str, str] | None = None
) -> httpx.Response:
    return httpx.Response(status, json=body, headers=SAFE if headers is None else headers)


def test_health_fixture_takes_the_running_version_and_environment() -> None:
    expected = replay.normalise(ENTRY, LIVE, FIXTURE, "2026-12-04")
    assert expected == LIVE
    assert (
        replay.check(ENTRY, response(LIVE), {"body": expected, "headers": RECORDED}, "2026-12-04")
        == []
    )


def test_a_health_body_that_differs_in_status_still_fails() -> None:
    sick = {**LIVE, "status": "degraded"}
    expected = replay.normalise(ENTRY, sick, FIXTURE, "2026-12-04")
    expected["status"] = "healthy"
    problems = replay.check(ENTRY, response(sick), {"body": expected}, "2026-12-04")
    assert problems and "status" in problems[0]


def test_a_health_response_with_the_wrong_status_code_fails() -> None:
    problems = replay.check(ENTRY, response(LIVE, 500), {"body": LIVE}, "2026-12-04")
    assert problems and problems[0].startswith("status 500")


def test_a_different_contract_version_fails() -> None:
    old = {**LIVE, "contract_version": "0.0.1"}
    expected = replay.normalise(ENTRY, old, FIXTURE, "2026-12-04")
    assert expected["contract_version"] == FIXTURE["contract_version"]
    problems = replay.check(ENTRY, response(old), {"body": expected}, "2026-12-04")
    assert problems and "contract_version" in problems[0]


def test_health_answers_must_carry_the_no_store_and_nosniff_headers() -> None:
    bare = response(LIVE, headers={})
    fixture = {"body": LIVE, "headers": RECORDED}
    problems = replay.check(ENTRY, bare, fixture, "2026-12-04")
    assert "missing x-content-type-options: nosniff" in problems
    assert "header Cache-Control: None != 'no-store'" in problems
    cached = response(LIVE, headers={**SAFE, "cache-control": "public, max-age=60"})
    assert replay.check(ENTRY, cached, fixture, "2026-12-04") == [
        "header Cache-Control: 'public, max-age=60' != 'no-store'"
    ]


def test_an_unrecorded_get_answer_must_be_cacheable() -> None:
    entry = {"operation_id": "get_sponsors", "status": 200, "name": "list"}
    problems = replay.check(
        entry, response({"sponsors": []}), {"body": {"sponsors": []}}, "2026-12-04"
    )
    assert problems == ["cache-control is not public, max-age="]
    cached = response({"sponsors": []}, headers={**SAFE, "cache-control": "public, max-age=300"})
    assert replay.check(entry, cached, {"body": {"sponsors": []}}, "2026-12-04") == []


def test_a_fixture_declares_which_fields_move() -> None:
    entry = {"operation_id": "get_stats", "status": 200, "volatile": ["version"]}
    expected = replay.normalise(
        entry, {"version": "2", "n": 1}, {"version": "1", "n": 1}, "2026-12-04"
    )
    assert expected == {"version": "2", "n": 1}


def test_only_the_readiness_route_skips_not_ready() -> None:
    ready = {"operation_id": "get_health_ready", "name": "not_ready"}
    other = {"operation_id": "get_changes", "name": "not_ready"}
    assert "unreachable" in replay.skip_reason(ready)
    assert replay.skip_reason(other) == ""
    assert "IP_HASH_SECRET" in replay.skip_reason({"operation_id": "x", "name": "no_secret"})


def test_settings_come_from_the_environment_without_a_file() -> None:
    env = {
        "ENVIRONMENT": "development",
        "ADMIN_TOKEN": "a" * 40,
        "IP_HASH_SECRET": "b" * 40,
        "EDGE_CACHE": "off",
        "PATH": "/usr/bin",
    }
    settings = replay.read_env_vars(env)
    assert settings.ENVIRONMENT == "development" and settings.EDGE_CACHE == "off"
    assert settings.ADMIN_TOKEN is not None
    assert settings.ADMIN_TOKEN.get_secret_value() == "a" * 40


def test_an_exact_window_day_maps_to_today() -> None:
    assert replay.shift_dates("SELECT '2026-11-30';", "2027-12-06") == "SELECT '2027-12-06';"


def test_the_recent_downvote_stays_inside_its_window_whenever_the_replay_runs() -> None:
    entry = next(
        e
        for e in replay.ENTRIES
        if e["operation_id"] == "admin_list_patterns" and e["name"] == "recent_downvotes"
    )
    window_days = replay.load(entry["request"])["query"]["downvoted_within_days"]
    vote = "2026-11-29T10:00:00Z"
    for today in ("2026-12-06", "2027-12-06", "2030-02-28"):
        shifted = datetime.fromisoformat(replay.shift_dates(vote, today))
        end_of_day = datetime.fromisoformat(today + "T23:59:59+00:00")
        assert timedelta(0) < end_of_day - shifted < timedelta(days=window_days)


def test_only_dates_present_in_the_seed_are_shifted_in_expected_bodies() -> None:
    body = '{"seeded": "2026-10-02T14:20:11Z", "epoch": "1970-01-01T00:00:00Z"}'
    out = replay.shift_dates(body, "2026-12-06", {"2026-10-02"})
    assert out == '{"seeded": "2026-10-08T14:20:11Z", "epoch": "1970-01-01T00:00:00Z"}'


async def test_every_fixture_operation_has_a_seeder_and_an_unknown_one_fails_loudly() -> None:
    assert {e["operation_id"] for e in replay.ENTRIES} == set(seeders.SEEDERS)
    ctx = seeders.SeedCtx(None, {"operation_id": "nope"}, {}, {})  # type: ignore[arg-type]
    with pytest.raises(LookupError, match="nope"):
        await seeders.seed_fixture(ctx)
