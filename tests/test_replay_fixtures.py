"""scripts/replay_fixtures.py: health fixtures keep their body check against the running version."""

import httpx

from tests.script_loader import load_script

replay = load_script("replay_fixtures")

ENTRY = {"operation_id": "get_health", "status": 200, "name": "ok"}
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
    assert replay.check(ENTRY, response(LIVE), {"body": expected}, "2026-12-04") == []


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
    problems = replay.check(ENTRY, bare, {"body": LIVE}, "2026-12-04")
    assert "missing x-content-type-options: nosniff" in problems
    assert "cache-control is not no-store" in problems
    cached = response(LIVE, headers={**SAFE, "cache-control": "public, max-age=60"})
    assert replay.check(ENTRY, cached, {"body": LIVE}, "2026-12-04") == [
        "cache-control is not no-store"
    ]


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
