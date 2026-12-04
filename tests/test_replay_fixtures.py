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


def response(body: dict[str, str], status: int = 200) -> httpx.Response:
    return httpx.Response(status, json=body)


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
