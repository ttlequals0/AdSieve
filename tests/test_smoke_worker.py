"""scripts/smoke_worker.py checks, with a fake client and no server."""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests.script_loader import load_script

smoke = load_script("smoke_worker")

GOOD = {
    ("/health", False): (
        200,
        {"status": "healthy", "version": "1.2.3", "contract_version": "0.9.0"},
    ),
    ("/health/ready", False): (200, {"status": "ready", "database": "connected"}),
    ("/v1/changes?since=0&limit=1", False): (200, {"changes": []}),
    ("/v1/sponsors", False): (200, {"sponsors": []}),
    ("/v1/stats", False): (200, {"version": "1.2.3", "contract_version": "0.9.0"}),
    ("/v1/quota", False): (400, {"code": "invalid_instance_id"}),
    ("/v1/quota", True): (200, {"limits": [{}] * 5}),
    ("/admin/submitters", False): (401, {"code": "unauthorized"}),
}


def client(changes: dict[tuple[str, bool], object] | None = None):  # type: ignore[no-untyped-def]
    answers = {**GOOD, **(changes or {})}

    def get(path: str, headers: dict[str, str]) -> tuple[int, object]:
        answer = answers[(path, "X-Instance-ID" in headers)]
        if isinstance(answer, Exception):
            raise answer
        return answer  # type: ignore[return-value]

    return get


def test_a_healthy_worker_passes() -> None:
    assert smoke.check_routes(client(), "1.2.3", "0.9.0") == []


def test_the_incident_500_fails_every_route_and_names_the_status() -> None:
    broken = dict.fromkeys(GOOD, (500, None))
    failures = smoke.check_routes(client(broken), "1.2.3", "0.9.0")
    assert "GET /health: status 500, expected 200" in failures
    assert len(failures) == len(GOOD)


def test_a_wrong_version_or_contract_version_fails() -> None:
    assert smoke.check_routes(client(), "1.2.4", "0.9.0")
    assert smoke.check_routes(client(), "1.2.3", "0.9.1")


def test_quota_without_the_instance_header_must_name_the_error() -> None:
    wrong = {("/v1/quota", False): (400, {"code": "unavailable"})}
    assert smoke.check_routes(client(wrong), "1.2.3", "0.9.0")


def test_stats_at_another_version_fails() -> None:
    stale = {("/v1/stats", False): (200, {"version": "1.2.2", "contract_version": "0.9.0"})}
    assert smoke.check_routes(client(stale), "1.2.3", "0.9.0")


def test_an_unready_database_fails() -> None:
    bad = {("/health/ready", False): (200, {"status": "ready", "database": "disconnected"})}
    assert smoke.check_routes(client(bad), "1.2.3", "0.9.0")


def test_an_admin_route_answering_200_without_a_token_fails() -> None:
    open_admin = {("/admin/submitters", False): (200, {"submitters": []})}
    failures = smoke.check_routes(client(open_admin), "1.2.3", "0.9.0")
    assert failures == ["GET /admin/submitters: status 200, expected 401"]


def test_a_connection_error_is_a_failure_not_a_crash() -> None:
    down = {("/health", False): ConnectionResetError("reset")}
    failures = smoke.check_routes(client(down), "1.2.3", "0.9.0")
    assert failures == ["GET /health: ConnectionResetError: reset"]


def test_contract_version_is_read_from_the_source() -> None:
    assert smoke.contract_version().count(".") == 2


def test_contract_version_without_a_constant_raises(tmp_path: Path) -> None:
    path = tmp_path / "common.py"
    path.write_text("OTHER = 1\n")
    with pytest.raises(ValueError):
        smoke.contract_version(path)


def test_child_env_drops_cloudflare_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "x")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "y")
    monkeypatch.setenv("KEEP_ME", "z")
    env = smoke.child_env()
    assert not [k for k in env if k.startswith("CLOUDFLARE_")]
    assert env["KEEP_ME"] == "z"


def test_free_port_is_usable() -> None:
    assert 1024 < smoke.free_port() < 65536


def test_wait_until_ready_reports_an_exited_server() -> None:
    proc = subprocess.Popen([sys.executable, "-c", "raise SystemExit(3)"])
    proc.wait()
    reason = smoke.wait_until_ready(proc, "http://127.0.0.1:1", timeout=5)
    assert reason == "the dev server exited with code 3"


def test_wait_until_ready_times_out_when_nothing_listens() -> None:
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        reason = smoke.wait_until_ready(proc, f"http://127.0.0.1:{smoke.free_port()}", 0.5, 0.1)
    finally:
        proc.kill()
        proc.wait()
    assert reason is not None and "no answer" in reason


def test_stop_kills_the_whole_process_group() -> None:
    code = "import subprocess,sys,time; subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)']); time.sleep(60)"
    proc = subprocess.Popen([sys.executable, "-c", code], start_new_session=True)
    smoke.stop(proc)
    assert proc.poll() is not None
    with pytest.raises(ProcessLookupError):
        os.killpg(proc.pid, signal.SIG_DFL)


def alive(pid: int) -> bool:
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except OSError:
        return False
    return state != "Z"


def test_stop_kills_a_child_that_ignores_sigterm_after_the_parent_exits() -> None:
    child = (
        "import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
        "print('ready', flush=True); time.sleep(60)"
    )
    parent = (
        "import subprocess,sys,time; "
        f"c = subprocess.Popen([sys.executable, '-c', {child!r}]); "
        "print(c.pid, flush=True); time.sleep(60)"
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", parent], start_new_session=True, stdout=subprocess.PIPE, text=True
    )
    assert proc.stdout is not None
    child_pid = int(proc.stdout.readline())
    time.sleep(1.0)  # let the child install its handler
    try:
        smoke.stop(proc)
        for _ in range(50):
            if not alive(child_pid):
                break
            time.sleep(0.1)
        assert not alive(child_pid)
    finally:
        if alive(child_pid):
            os.kill(child_pid, signal.SIGKILL)


def test_redact_hides_var_values_and_literal_secrets() -> None:
    line = "npx wrangler dev --port 1 --var ADMIN_TOKEN:smoke-a IP_HASH_SECRET:smoke-b EDGE_CACHE:off --x y"
    out = smoke.redact(line, ("smoke-b",), {})
    assert "smoke-a" not in out and "smoke-b" not in out
    assert "ADMIN_TOKEN:<redacted> IP_HASH_SECRET:<redacted> EDGE_CACHE:<redacted> --x y" in out
    assert smoke.redact("leaked smoke-c here", ("smoke-c",), {}) == "leaked <redacted> here"


def test_log_tail_redacts_secrets(tmp_path: Path) -> None:
    path = tmp_path / "log"
    path.write_text("run --var ADMIN_TOKEN:smoke-a\nlater smoke-b\n")
    assert (
        smoke.log_tail(path, ("smoke-b",), {})
        == "run --var ADMIN_TOKEN:<redacted>\nlater <redacted>"
    )


def test_log_tail_masks_an_exported_cloudflare_value(tmp_path: Path) -> None:
    account = "0123456789abcdef0123456789abcdef"
    path = tmp_path / "log"
    path.write_text(f"account {account} seen\n")
    env = {"CLOUDFLARE_ACCOUNT_ID": account}
    assert smoke.log_tail(path, env=env) == "account <redacted> seen"


def test_log_tail_keeps_the_last_lines(tmp_path: Path) -> None:
    path = tmp_path / "log"
    path.write_text("\n".join(str(i) for i in range(500)))
    tail = smoke.log_tail(path, env={}).splitlines()
    assert tail[-1] == "499" and len(tail) == smoke.LOG_TAIL_LINES


def test_replay_env_carries_the_settings_and_no_cloudflare_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "cf-token")
    env = smoke.replay_env("tok", "sec")
    assert env["ADMIN_TOKEN"] == "tok" and env["IP_HASH_SECRET"] == "sec"
    assert env["ENVIRONMENT"] == "development" and env["EDGE_CACHE"] == "off"
    assert not any(k.startswith("CLOUDFLARE_") for k in env)


def test_smoke_writes_no_file_holding_the_secrets(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: list[str] = []

    def fake_replay(base_url: str, state: Path, admin_token: str, ip_secret: str) -> list[str]:
        for path in tmp_path.rglob("*"):
            if path.is_file():
                seen.append(path.name)
                text = path.read_text(errors="replace")
                assert admin_token not in text and ip_secret not in text
        assert not list(tmp_path.rglob("*.vars"))
        return []

    class FakeProc:
        pid = 0

    monkeypatch.setattr(smoke.tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(
        smoke, "run_cli", lambda *a, **k: subprocess.CompletedProcess([], 0, "", "")
    )
    monkeypatch.setattr(smoke.subprocess, "Popen", lambda *a, **k: FakeProc())
    monkeypatch.setattr(smoke, "wait_until_ready", lambda *a, **k: None)
    monkeypatch.setattr(smoke, "check_routes", lambda *a, **k: [])
    monkeypatch.setattr(smoke, "stop", lambda proc: None)
    monkeypatch.setattr(smoke, "replay_fixtures", fake_replay)
    assert smoke.smoke(replay=True) == 0
    assert seen == ["dev.log"]
