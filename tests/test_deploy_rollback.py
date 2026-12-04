"""scripts/deploy_rollback.py with fixture wrangler output and fake commands, so nothing is deployed."""

import io
import json
import subprocess
from pathlib import Path

import pytest

from tests.script_loader import load_script

rb = load_script("deploy_rollback")

DEPLOYMENT = {
    "id": "d-1",
    "source": "wrangler",
    "strategy": "percentage",
    "author_email": "ci@example.com",
    "annotations": {"workers/triggered_by": "deployment"},
    "created_on": "2026-12-04T10:00:00.000000Z",
    "versions": [{"version_id": "11111111-aaaa-bbbb-cccc-222222222222", "percentage": 100}],
}
LOG = "INFO     Passing command to npx wrangler: npx --yes wrangler deployments status --json\n"
STATUS_OUTPUT = LOG + json.dumps(DEPLOYMENT, indent=2) + "\n"
HEALTHY = {"status": "healthy", "version": "0.4.1"}


def done(out: str = "", err: str = "", code: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess([], code, out, err)


def test_parse_deployment_skips_log_lines_and_reads_the_object() -> None:
    assert rb.parse_deployment(STATUS_OUTPUT)["id"] == "d-1"


def test_parse_deployment_rejects_output_without_json() -> None:
    with pytest.raises(ValueError):
        rb.parse_deployment("INFO nothing here\n")


def test_parse_deployment_accepts_a_log_prefix_on_the_same_line() -> None:
    assert rb.parse_deployment("INFO x " + json.dumps(DEPLOYMENT))["id"] == "d-1"


def test_parse_deployment_accepts_indented_json_and_trailing_lines() -> None:
    body = "\n".join("    " + line for line in json.dumps(DEPLOYMENT, indent=2).splitlines())
    assert rb.parse_deployment(f"start\n{body}\nINFO done {{not json}}\n")["id"] == "d-1"


def test_parse_deployment_skips_other_objects_in_log_lines() -> None:
    noisy = 'INFO {"level": "debug"}\n' + json.dumps(DEPLOYMENT) + "\n"
    assert rb.parse_deployment(noisy)["id"] == "d-1"


@pytest.mark.parametrize("garbage", ["", "{", "{{{}", "[1, 2]", '{"a": 1}', "not json at all"])
def test_parse_deployment_rejects_garbage(garbage: str) -> None:
    with pytest.raises(ValueError):
        rb.parse_deployment(garbage)


def test_unexpected_output_is_a_clean_error_not_a_traceback(
    capsys: pytest.CaptureFixture[str],
) -> None:
    junk = done("Unexpected format 0123456789abcdef0123456789abcdef\n")
    with pytest.raises(RuntimeError, match="Nothing in production was changed"):
        rb.record_target("https://example.com", lambda cmd: junk, lambda url: HEALTHY)
    assert rb.cmd_record("https://example.com", None, lambda c: junk, lambda u: HEALTHY) == 1
    out = capsys.readouterr().out
    assert "::error::Could not read the live Worker deployment" in out
    assert "0123456789abcdef0123456789abcdef" not in out


def test_the_read_failure_names_what_was_read_that_nothing_changed_and_where_to_look(
    capsys: pytest.CaptureFixture[str],
) -> None:
    denied = done(err="Authentication error [code: 10000]", code=1)
    assert (
        rb.cmd_record("https://example.com", None, lambda c: denied, lambda u: HEALTHY, no_sleep)
        == 1
    )
    out = capsys.readouterr().out
    first = out.splitlines()[0]
    assert first.startswith("::error::") and "deployment" in first
    assert "no backup, migration or deploy ran" in first
    assert "Before the first deploy with this workflow" in first
    assert "Authentication error" in out


def test_wrangler_output_on_error_paths_is_redacted(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "acct-secret-id-1")
    leak = (
        "account acct-secret-id-1 id 0123456789abcdef0123456789abcdef "
        "db aaaaaaaa-1111-4222-8333-bbbbbbbbbbbb host adsieve.someone.workers.dev"
    )
    rb.cmd_record(
        "https://example.com", None, lambda c: done(err=leak, code=1), lambda u: HEALTHY, no_sleep
    )
    broken = done(out=leak + " v-1", err=leak, code=1)
    rb.rollback(TARGET, "https://example.com", "abc", lambda c: broken, lambda u, v: None)
    captured = capsys.readouterr()
    for text in (captured.out, captured.err):
        for secret in ("acct-secret-id-1", "0123456789abcdef", "aaaaaaaa-1111", "workers.dev"):
            assert secret not in text
    assert captured.out.count("<redacted>") >= 6


def test_the_rollback_target_version_id_stays_readable_for_a_manual_rollback(
    capsys: pytest.CaptureFixture[str],
) -> None:
    version = "11111111-aaaa-bbbb-cccc-222222222222"
    broken = done(out=f"failed to roll back {version}", code=1)
    rb.rollback(
        rb.Target(version, "0.4.1"),
        "https://example.com",
        "abc",
        lambda c: broken,
        lambda u, v: None,
    )
    assert f"roll back {version}" in capsys.readouterr().out


def test_serving_version_needs_exactly_one_version_at_100_percent() -> None:
    assert rb.serving_version(DEPLOYMENT) == "11111111-aaaa-bbbb-cccc-222222222222"
    split = {
        "versions": [{"version_id": "a", "percentage": 50}, {"version_id": "b", "percentage": 50}]
    }
    assert rb.serving_version(split) is None
    assert rb.serving_version({"versions": []}) is None
    assert rb.serving_version({}) is None


def test_record_target_returns_the_live_version_and_app_version() -> None:
    target = rb.record_target(
        "https://example.com/", lambda cmd: done(STATUS_OUTPUT), lambda url: HEALTHY
    )
    assert target == rb.Target("11111111-aaaa-bbbb-cccc-222222222222", "0.4.1")


def test_record_target_asks_for_json_deployment_status() -> None:
    seen: list[list[str]] = []
    rb.record_target(
        "https://example.com",
        lambda cmd: seen.append(cmd) or done(STATUS_OUTPUT),
        lambda url: HEALTHY,
    )
    assert seen == [["uv", "run", "pywrangler", "deployments", "status", "--json"]]


def test_a_first_deploy_has_no_target() -> None:
    first = done(err="The Worker adsieve has no deployments.", code=1)
    with pytest.raises(LookupError, match="first deploy"):
        rb.record_target("https://example.com", lambda cmd: first, lambda url: HEALTHY)


def no_sleep(seconds: float) -> None:
    pass


def test_an_unreadable_deployment_is_an_error_not_a_skip() -> None:
    broken = done(err="Authentication error [code: 10000]", code=1)
    with pytest.raises(RuntimeError):
        rb.record_target("https://example.com", lambda cmd: broken, lambda url: HEALTHY, no_sleep)


def test_a_failed_status_read_is_retried_once_after_a_pause() -> None:
    answers = [done(err="502 Bad Gateway", code=1), done(STATUS_OUTPUT)]
    pauses: list[float] = []
    target = rb.record_target(
        "https://example.com", lambda cmd: answers.pop(0), lambda url: HEALTHY, pauses.append
    )
    assert target.version_id == "11111111-aaaa-bbbb-cccc-222222222222"
    assert pauses == [rb.RETRY_PAUSE_SECONDS] and not answers


def test_a_status_read_that_fails_twice_is_an_error_after_one_retry() -> None:
    calls: list[list[str]] = []
    broken = done(err="Authentication error [code: 10000]", code=1)
    with pytest.raises(RuntimeError):
        rb.record_target(
            "https://example.com",
            lambda cmd: calls.append(cmd) or broken,
            lambda url: HEALTHY,
            no_sleep,
        )
    assert len(calls) == 2


def test_a_first_deploy_is_not_retried() -> None:
    calls: list[list[str]] = []
    first = done(err="The Worker adsieve has no deployments.", code=1)
    with pytest.raises(LookupError):
        rb.record_target(
            "https://example.com",
            lambda cmd: calls.append(cmd) or first,
            lambda url: HEALTHY,
            no_sleep,
        )
    assert len(calls) == 1


def test_an_unhealthy_or_silent_live_worker_has_no_target() -> None:
    def down(url: str) -> dict[str, object]:
        raise OSError("refused")

    with pytest.raises(LookupError):
        rb.record_target("https://example.com", lambda cmd: done(STATUS_OUTPUT), down)
    with pytest.raises(LookupError):
        rb.record_target(
            "https://example.com",
            lambda cmd: done(STATUS_OUTPUT),
            lambda url: {"status": "degraded", "version": "1"},
        )


def test_record_writes_github_outputs(tmp_path: Path) -> None:
    out = tmp_path / "out"
    assert (
        rb.cmd_record(
            "https://example.com", str(out), lambda c: done(STATUS_OUTPUT), lambda u: HEALTHY
        )
        == 0
    )
    assert out.read_text() == (
        "version_id=11111111-aaaa-bbbb-cccc-222222222222\napp_version=0.4.1\n"
    )


def test_record_with_no_target_writes_empty_outputs_and_succeeds(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out"
    first = done(err="has no deployments", code=1)
    assert rb.cmd_record("https://example.com", str(out), lambda c: first, lambda u: HEALTHY) == 0
    assert out.read_text() == "version_id=\napp_version=\n"
    assert "::warning::" in capsys.readouterr().out


def test_record_fails_when_the_deployment_cannot_be_read() -> None:
    boom = done(err="boom", code=1)
    assert (
        rb.cmd_record("https://example.com", None, lambda c: boom, lambda u: HEALTHY, no_sleep) == 1
    )


TARGET = rb.Target("v-1", "0.4.1")


def test_rollback_runs_wrangler_names_the_commit_and_expects_the_previous_version(
    capsys: pytest.CaptureFixture[str],
) -> None:
    seen: list[list[str]] = []
    waited: list[tuple[str, str]] = []

    def wait(url: str, version: str) -> None:
        waited.append((url, version))

    code = rb.rollback(
        TARGET, "https://example.com", "abcdef0123456789", lambda c: seen.append(c) or done(), wait
    )
    assert code == 0
    assert seen[0][:5] == ["uv", "run", "pywrangler", "rollback", "v-1"]
    assert "--yes" in seen[0] and "abcdef012345" in seen[0][-1]
    assert waited == [("https://example.com", "0.4.1")]
    assert "Migrations stay applied" in capsys.readouterr().out


def test_a_failed_rollback_command_is_loud_and_nonzero(capsys: pytest.CaptureFixture[str]) -> None:
    code = rb.rollback(
        TARGET,
        "https://example.com",
        "abc",
        lambda c: done(err="denied", code=1),
        lambda u, v: None,
    )
    assert code == 1
    assert "::error::Rollback command failed" in capsys.readouterr().out


def test_a_rollback_that_stays_unhealthy_is_nonzero(capsys: pytest.CaptureFixture[str]) -> None:
    code = rb.rollback(
        TARGET, "https://example.com", "abc", lambda c: done(), lambda u, v: "status is 'degraded'"
    )
    assert code == 1
    assert "still unhealthy" in capsys.readouterr().out


def test_rollback_without_a_target_says_so_and_does_not_run_wrangler(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert rb.cmd_rollback("https://example.com", "", "", "abc", lambda c: pytest.fail("ran")) == 0
    out = capsys.readouterr().out
    assert "Not rolled back" in out and "Migrations stay applied" in out


def test_main_requires_an_https_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ADSIEVE_URL", raising=False)
    assert rb.main(["x", "record"]) == 2


def live_commands(text: str) -> list[str]:
    """Lines starting with `::` that GitHub would act on, outside stop-commands regions."""
    live, token = [], None
    for line in text.splitlines():
        if token is None and line.startswith("::stop-commands::"):
            token = line.removeprefix("::stop-commands::")
        elif token is not None and line == f"::{token}::":
            token = None
        elif token is None and line.startswith("::"):
            live.append(line)
    assert token is None
    return live


def test_wrangler_lines_that_look_like_workflow_commands_are_fenced_off(
    capsys: pytest.CaptureFixture[str],
) -> None:
    hostile = "::add-mask::x\n::error::fake"
    broken = done(out=hostile, err=hostile, code=1)
    rb.rollback(TARGET, "https://example.com", "abc", lambda c: broken, lambda u, v: None)
    rb.cmd_record("https://example.com", None, lambda c: broken, lambda u: HEALTHY, no_sleep)
    captured = capsys.readouterr()
    assert "::add-mask::x" in captured.out and "::add-mask::x" in captured.err
    live = live_commands(captured.out)
    assert len(live) == 2
    assert live[0] == "::error::Rollback command failed, the broken Worker is still live"
    assert live[1].startswith("::error::Could not read")
    assert live_commands(captured.err) == []


def test_print_untrusted_closes_the_fence_when_printing_fails() -> None:
    class Boom(io.StringIO):
        def write(self, s: str) -> int:
            if s.startswith("bad"):
                raise OSError("boom")
            return super().write(s)

    out = Boom()
    with pytest.raises(OSError):
        rb.print_untrusted("bad text", out)
    lines = out.getvalue().splitlines()
    assert lines[0].startswith("::stop-commands::")
    assert lines[-1] == f"::{lines[0].removeprefix('::stop-commands::')}::"


def test_the_error_headline_is_redacted(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "acct-secret-id-1")
    denied = done(err="x", code=1)

    def read(cmd: list[str]) -> subprocess.CompletedProcess[str]:
        return denied

    monkeypatch.setattr(
        rb, "read_failure", lambda r, t: RuntimeError("headline acct-secret-id-1\ndetail")
    )
    rb.cmd_record("https://example.com", None, read, lambda u: HEALTHY, no_sleep)
    assert "acct-secret-id-1" not in capsys.readouterr().out
