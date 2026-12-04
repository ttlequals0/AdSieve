"""Record the live Worker version before a deploy and roll back to it when the health check fails."""

import argparse
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass

from check_deploy_health import fetch_health, wait_for_deploy

STATUS_CMD = ["uv", "run", "pywrangler", "deployments", "status", "--json"]
NO_WORKER_MARKERS = ("has no deployments", "does not exist", "[code: 10007]")
MIGRATION_NOTICE = (
    "Migrations stay applied: they are additive and ran before the code, "
    "so the previous Worker works against the migrated schema."
)

Run = Callable[[list[str]], subprocess.CompletedProcess[str]]
Fetch = Callable[[str], dict[str, object]]
RETRY_PAUSE_SECONDS = 5.0


@dataclass(frozen=True)
class Target:
    """What to roll back to: a Worker version id and the app version it reports."""

    version_id: str
    app_version: str


def run_command(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=300)


def parse_deployment(output: str) -> dict[str, object]:
    """Return the JSON object `deployments status --json` printed, skipping any log lines."""
    decoder = json.JSONDecoder()
    for index, char in enumerate(output):
        if char != "{" or (index and output[index - 1] != "\n"):
            continue
        try:
            value, _ = decoder.raw_decode(output, index)
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    raise ValueError("no JSON object in the deployments output")


def serving_version(deployment: dict[str, object]) -> str | None:
    """The version id that takes all traffic, or None when traffic is split or empty."""
    versions = deployment.get("versions")
    if not isinstance(versions, list):
        return None
    full = [v for v in versions if isinstance(v, dict) and v.get("percentage") == 100]
    version_id = full[0].get("version_id") if len(full) == 1 else None
    return version_id if isinstance(version_id, str) and version_id else None


def record_target(
    base_url: str,
    run: Run = run_command,
    fetch: Fetch = fetch_health,
    sleep: Callable[[float], None] = time.sleep,
) -> Target:
    """Find the live version id and app version, or raise LookupError with the reason."""
    done = run(STATUS_CMD)
    text = done.stdout + done.stderr
    if done.returncode and not any(marker in text for marker in NO_WORKER_MARKERS):
        sleep(RETRY_PAUSE_SECONDS)  # one retry for a transient API error
        done = run(STATUS_CMD)
        text = done.stdout + done.stderr
    if done.returncode:
        if any(marker in text for marker in NO_WORKER_MARKERS):
            raise LookupError("first deploy: the Worker has no earlier version")
        raise RuntimeError(f"could not read the current deployment:\n{text[-1500:]}")
    version_id = serving_version(parse_deployment(done.stdout))
    if version_id is None:
        raise LookupError("the live deployment does not send all traffic to one version")
    try:
        body = fetch(base_url.rstrip("/") + "/health")
    except (OSError, ValueError) as exc:
        raise LookupError(f"the live Worker does not answer /health ({exc})") from exc
    app_version = body.get("version")
    if body.get("status") != "healthy" or not isinstance(app_version, str):
        raise LookupError(f"the live Worker is not healthy: {body!r}")
    return Target(version_id, app_version)


def rollback(
    target: Target,
    base_url: str,
    sha: str,
    run: Run = run_command,
    wait: Callable[[str, str], str | None] = wait_for_deploy,
) -> int:
    """Roll the Worker back and confirm it reports the previous version; 0 only when healthy."""
    print(f"Rolling back to Worker version {target.version_id} (app {target.app_version}).")
    print(MIGRATION_NOTICE)
    message = f"Automatic rollback: health check failed after deploying {sha[:12]}"
    done = run(["uv", "run", "pywrangler", "rollback", target.version_id, "--yes", "-m", message])
    if done.returncode:
        print(f"::error::Rollback command failed, the broken Worker is still live:\n{done.stdout}")
        print(done.stderr, file=sys.stderr)
        return 1
    reason = wait(base_url, target.app_version)
    if reason is not None:
        print(f"::error::Rolled back but the Worker is still unhealthy: {reason}")
        return 1
    print(f"Rolled back: healthy at version {target.app_version}. The deploy of {sha[:12]} failed.")
    return 0


def write_outputs(path: str | None, values: dict[str, str]) -> None:
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            for key, value in values.items():
                handle.write(f"{key}={value}\n")


def cmd_record(
    base_url: str,
    output_path: str | None,
    run: Run = run_command,
    fetch: Fetch = fetch_health,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    try:
        target = record_target(base_url, run, fetch, sleep)
    except LookupError as exc:
        print(f"::warning::No rollback target, a failed deploy will not be rolled back: {exc}")
        write_outputs(output_path, {"version_id": "", "app_version": ""})
        return 0
    except RuntimeError as exc:
        print(f"::error::{exc}")
        return 1
    print(f"Rollback target: Worker version {target.version_id}, app {target.app_version}")
    write_outputs(output_path, {"version_id": target.version_id, "app_version": target.app_version})
    return 0


def cmd_rollback(
    base_url: str, version_id: str, app_version: str, sha: str, run: Run = run_command
) -> int:
    if not version_id or not app_version:
        print("::error::Not rolled back: there was no healthy earlier version to return to.")
        print(MIGRATION_NOTICE)
        return 0
    return rollback(Target(version_id, app_version), base_url, sha, run)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("record")
    back = sub.add_parser("rollback")
    back.add_argument("--version-id", default="")
    back.add_argument("--app-version", default="")
    args = parser.parse_args(argv[1:])
    base_url = os.environ.get("ADSIEVE_URL", "")
    if not base_url.startswith("https://"):
        print("ADSIEVE_URL must be an https:// address", file=sys.stderr)
        return 2
    if args.command == "record":
        return cmd_record(base_url, os.environ.get("GITHUB_OUTPUT"))
    return cmd_rollback(
        base_url, args.version_id, args.app_version, os.environ.get("GITHUB_SHA", "unknown")
    )


if __name__ == "__main__":
    sys.exit(main(sys.argv))
