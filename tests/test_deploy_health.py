"""scripts/check_deploy_health.py with a fake fetch, so no network is used."""

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "check_deploy_health.py"
spec = importlib.util.spec_from_file_location("check_deploy_health", SCRIPT)
assert spec is not None and spec.loader is not None
health = importlib.util.module_from_spec(spec)
spec.loader.exec_module(health)


class Answers:
    """A fetch that returns or raises each queued answer in turn, then repeats the last."""

    def __init__(self, *answers: dict[str, object] | Exception) -> None:
        self.answers = list(answers)
        self.urls: list[str] = []

    def __call__(self, url: str) -> dict[str, object]:
        self.urls.append(url)
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer


def wait(fetch: Answers, attempts: int = 5) -> tuple[str | None, list[float]]:
    sleeps: list[float] = []
    result = health.wait_for_deploy(
        "https://example.com/", "0.2.0", fetch, sleeps.append, attempts, 7.0
    )
    return result, sleeps


def test_healthy_at_the_expected_version_passes_at_once() -> None:
    fetch = Answers({"status": "healthy", "version": "0.2.0"})
    result, sleeps = wait(fetch)
    assert result is None
    assert fetch.urls == ["https://example.com/health"]
    assert sleeps == []


def test_an_old_version_is_retried_until_the_new_one_answers() -> None:
    fetch = Answers(
        {"status": "healthy", "version": "0.1.0"},
        OSError("connection reset"),
        {"status": "healthy", "version": "0.2.0"},
    )
    result, sleeps = wait(fetch)
    assert result is None
    assert sleeps == [7.0, 7.0]


def test_a_version_that_never_matches_fails_with_the_reason() -> None:
    result, sleeps = wait(Answers({"status": "healthy", "version": "0.1.0"}), attempts=3)
    assert result == "version is '0.1.0', expected '0.2.0'"
    assert len(sleeps) == 2


def test_an_unhealthy_status_fails_even_at_the_right_version() -> None:
    result, _ = wait(Answers({"status": "degraded", "version": "0.2.0"}), attempts=2)
    assert result == "status is 'degraded'"


def test_an_unreachable_host_fails_with_the_error() -> None:
    result, _ = wait(Answers(OSError("refused")), attempts=2)
    assert result == "OSError: refused"


def test_the_budget_is_about_two_minutes() -> None:
    assert (health.ATTEMPTS - 1) * health.DELAY_SECONDS == 110.0


def test_source_version_reads_the_version_file(tmp_path: Path) -> None:
    path = tmp_path / "version.py"
    path.write_text('"""Doc."""\n\n__version__ = "1.2.3"\n')
    assert health.source_version(path) == "1.2.3"
    path.write_text("nothing here\n")
    with pytest.raises(ValueError):
        health.source_version(path)


def test_the_repo_version_file_has_a_version() -> None:
    assert health.source_version()


def test_main_refuses_a_missing_or_non_https_url(capsys: pytest.CaptureFixture[str]) -> None:
    assert health.main(["x"]) == 2
    assert health.main(["x", "http://example.com"]) == 2
    assert "usage" in capsys.readouterr().err


def test_fetch_sends_its_own_user_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, str | None] = {}

    class Response:
        def __enter__(self) -> Response:
            return self

        def __exit__(self, *exc: object) -> None:
            return None

        def read(self) -> bytes:
            return b'{"status": "healthy"}'

    def fake_urlopen(request: object, timeout: float) -> Response:
        seen["agent"] = request.get_header("User-agent")  # type: ignore[attr-defined]
        return Response()

    monkeypatch.setattr(health.urllib.request, "urlopen", fake_urlopen)
    assert health.fetch_health("https://example.com/health") == {"status": "healthy"}
    assert seen["agent"] == health.USER_AGENT
    assert "urllib" not in health.USER_AGENT.lower()
