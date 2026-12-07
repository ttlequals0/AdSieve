"""Run the Worker bundle locally under `pywrangler dev` and check its routes before a deploy."""

import argparse
import json
import os
import re
import secrets
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from pathlib import Path

from check_deploy_health import source_version
from redaction import scrub

ROOT = Path(__file__).resolve().parent.parent
COMMON_FILE = ROOT / "backend" / "app" / "models" / "common.py"
D1_NAME = "adsieve"
MIGRATE_SECONDS = 300.0
READY_SECONDS = 240.0
REPLAY_SECONDS = 900.0
LOG_TAIL_LINES = 60
CLIENT_IP = "203.0.113.5"
INSTANCE_ID = "a" * 64
VAR_ARGS = re.compile(r"--var(?: +\w+:\S*)+")
VAR_SETTING = re.compile(r"(\w+):\S*")

Get = Callable[[str, dict[str, str]], tuple[int, object]]


def contract_version(path: Path = COMMON_FILE) -> str:
    match = re.search(r'^CONTRACT_VERSION\s*=\s*"([^"]+)"', path.read_text(), re.MULTILINE)
    if match is None:
        raise ValueError(f"no CONTRACT_VERSION in {path}")
    return match.group(1)


def check_routes(get: Get, version: str, contract: str) -> list[str]:
    """Return one line per failed check against a running Worker."""
    failures: list[str] = []
    headers = {"CF-Connecting-IP": CLIENT_IP}

    def expect(path: str, status: int, request_headers: dict[str, str]) -> object:
        try:
            code, body = get(path, request_headers)
        except (OSError, ValueError) as exc:
            failures.append(f"GET {path}: {type(exc).__name__}: {exc}")
            return None
        if code != status:
            failures.append(f"GET {path}: status {code}, expected {status}")
            return None
        return body

    health = expect("/health", 200, headers)
    if health is not None and (
        not isinstance(health, dict)
        or health.get("status") != "healthy"
        or health.get("version") != version
        or health.get("contract_version") != contract
    ):
        failures.append(f"GET /health: {health!r}, expected healthy at {version} and {contract}")
    ready = expect("/health/ready", 200, headers)
    if ready is not None and (not isinstance(ready, dict) or ready.get("database") != "connected"):
        failures.append(f"GET /health/ready: {ready!r}, expected a connected database")
    expect("/v1/changes?since=0&limit=1", 200, headers)
    sponsors = expect("/v1/sponsors", 200, headers)
    if sponsors is not None and not (isinstance(sponsors, dict) and "sponsors" in sponsors):
        failures.append(f"GET /v1/sponsors: {sponsors!r}, expected a sponsors list")
    stats = expect("/v1/stats", 200, headers)
    if stats is not None and (
        not isinstance(stats, dict)
        or stats.get("version") != version
        or stats.get("contract_version") != contract
    ):
        failures.append(f"GET /v1/stats: {stats!r}, expected totals at {version} and {contract}")
    quota = expect("/v1/quota", 200, {**headers, "X-Instance-ID": INSTANCE_ID})
    if quota is not None and not (isinstance(quota, dict) and len(quota.get("limits", ())) == 5):
        failures.append(f"GET /v1/quota: {quota!r}, expected five limits")
    refused = expect("/v1/quota", 400, headers)
    if refused is not None and not (
        isinstance(refused, dict) and refused.get("code") == "invalid_instance_id"
    ):
        failures.append(f"GET /v1/quota: {refused!r}, expected invalid_instance_id")
    expect("/admin/submitters", 401, {})
    return failures


def fetch(base_url: str) -> Get:
    def get(path: str, headers: dict[str, str]) -> tuple[int, object]:
        request = urllib.request.Request(base_url + path, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as exc:
            try:
                return exc.code, json.load(exc)
            except ValueError:
                return exc.code, None

    return get


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


def child_env() -> dict[str, str]:
    """The environment for local runs: no Cloudflare credentials, no wrangler telemetry."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLOUDFLARE_")}
    env["WRANGLER_SEND_METRICS"] = "false"
    return env


def wait_until_ready(
    proc: subprocess.Popen[bytes], base_url: str, timeout: float, pause: float = 2.0
) -> str | None:
    """Return None once /health answers, else why the server did not come up."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return f"the dev server exited with code {proc.returncode}"
        try:
            with urllib.request.urlopen(base_url + "/health", timeout=30):
                return None
        except urllib.error.HTTPError:
            return None
        except OSError:
            time.sleep(pause)
    return f"no answer from /health within {timeout:.0f} s"


def stop(proc: subprocess.Popen[bytes]) -> None:
    """Stop the dev server and every process it started, which share its session."""
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(proc.pid, signal.SIGKILL)  # a child can outlive the parent that exited
    except ProcessLookupError:
        pass
    proc.wait(timeout=15)


def redact(
    text: str, secrets_in_use: tuple[str, ...] = (), env: Mapping[str, str] | None = None
) -> str:
    """Hide the values after `--var` and any literal secret before a log is printed."""
    text = VAR_ARGS.sub(lambda m: VAR_SETTING.sub(r"\1:<redacted>", m.group(0)), text)
    return scrub(text, env=env, literals=secrets_in_use)


def log_tail(
    path: Path, secrets_in_use: tuple[str, ...] = (), env: Mapping[str, str] | None = None
) -> str:
    lines = path.read_text(errors="replace").splitlines()
    return redact("\n".join(lines[-LOG_TAIL_LINES:]), secrets_in_use, env)


def run_cli(
    args: list[str], timeout: float, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args, cwd=ROOT, env=env or child_env(), capture_output=True, text=True, timeout=timeout
    )


def smoke(replay: bool) -> int:
    port = free_port()
    base_url = f"http://127.0.0.1:{port}"
    admin_token = "smoke-throwaway-" + secrets.token_hex(24)
    ip_secret = "smoke-throwaway-" + secrets.token_hex(24)
    with tempfile.TemporaryDirectory(prefix="adsieve-smoke-") as workdir:
        state = Path(workdir) / "state"
        log_path = Path(workdir) / "dev.log"
        migrate = run_cli(
            ["uv", "run", "pywrangler", "d1", "migrations", "apply", D1_NAME]
            + ["--local", "--persist-to", str(state)],
            timeout=MIGRATE_SECONDS,
        )
        if migrate.returncode:
            print(f"local migrations failed:\n{(migrate.stdout + migrate.stderr)[-2000:]}")
            return 1
        server_cmd = ["uv", "run", "pywrangler", "dev", "--ip", "127.0.0.1", "--port", str(port)]
        server_cmd += ["--persist-to", str(state), "--show-interactive-dev-session=false"]
        server_cmd += ["--var", f"ADMIN_TOKEN:{admin_token}", f"IP_HASH_SECRET:{ip_secret}"]
        server_cmd += ["EDGE_CACHE:off"]
        proc: subprocess.Popen[bytes] | None = None
        with log_path.open("wb") as log:
            try:
                proc = subprocess.Popen(
                    server_cmd,
                    cwd=ROOT,
                    env=child_env(),
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
                reason = wait_until_ready(proc, base_url, READY_SECONDS)
                failures = [reason] if reason else []
                if not failures:
                    failures = check_routes(fetch(base_url), source_version(), contract_version())
                if not failures and replay:
                    failures = replay_fixtures(base_url, state, admin_token, ip_secret)
            finally:
                if proc is not None:
                    stop(proc)
        if failures:
            print("Worker smoke test failed:")
            for failure in failures:
                print(f"  - {failure}")
            print(f"--- last {LOG_TAIL_LINES} lines of the dev server log ---")
            print(log_tail(log_path, (admin_token, ip_secret)))
            return 1
    print(f"Worker smoke test passed at version {source_version()}")
    return 0


def replay_env(admin_token: str, ip_secret: str) -> dict[str, str]:
    """The replay child's environment: the Worker settings travel here, never through a file."""
    return child_env() | {
        "ENVIRONMENT": "development",
        "ADMIN_TOKEN": admin_token,
        "IP_HASH_SECRET": ip_secret,
        "EDGE_CACHE": "off",
    }


def replay_fixtures(base_url: str, state: Path, admin_token: str, ip_secret: str) -> list[str]:
    args = ["uv", "run", "python", "scripts/replay_fixtures.py", base_url]
    args += ["--vars-from-env", "--persist-to", str(state)]
    try:
        done = run_cli(args, REPLAY_SECONDS, replay_env(admin_token, ip_secret))
    except subprocess.TimeoutExpired:
        return [f"fixture replay did not finish within {REPLAY_SECONDS:.0f} s"]
    if done.returncode:
        tail = redact((done.stdout + done.stderr)[-3000:], (admin_token, ip_secret))
        return [f"fixture replay failed:\n{tail}"]
    return []


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-replay", action="store_true", help="skip the contract fixture replay")
    args = parser.parse_args(argv[1:])
    return smoke(replay=not args.no_replay)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
