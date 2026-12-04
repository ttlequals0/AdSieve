"""The deploy job in main.yml: gate, order and the settings that keep it safe."""

import tomllib
from pathlib import Path

import yaml

from tests.script_loader import load_script as load_module

WORKFLOW = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "main.yml"


def load() -> dict[str, object]:
    return yaml.safe_load(WORKFLOW.read_text())


def deploy_job() -> dict[str, object]:
    jobs = load()["jobs"]
    assert isinstance(jobs, dict)
    return jobs["deploy"]  # type: ignore[no-any-return]


def run_steps() -> list[str]:
    steps = deploy_job()["steps"]
    assert isinstance(steps, list)
    return [step["run"] for step in steps if "run" in step]


def test_deploy_waits_for_checks_smoke_and_the_lock_check_on_enabled_pushes_to_main() -> None:
    job = deploy_job()
    assert job["needs"] == ["checks", "smoke", "lock"]
    condition = job["if"]
    assert "github.event_name == 'push'" in condition
    assert "github.ref == 'refs/heads/main'" in condition
    assert "vars.ADSIEVE_DEPLOY_ENABLED == 'true'" in condition


def test_the_smoke_job_runs_the_worker_on_every_event_without_secrets() -> None:
    jobs = load()["jobs"]
    smoke = jobs["smoke"]
    assert "if" not in smoke
    assert "scripts/smoke_worker.py" in [s["run"] for s in smoke["steps"] if "run" in s][-1]
    assert "secrets." not in yaml.safe_dump(smoke)
    assert "vars." not in yaml.safe_dump(smoke)
    assert jobs["checks"]["name"] == "Lint, types and tests"
    assert {"pull_request", "push"} <= set(load()[True])


def test_the_smoke_job_syncs_the_lock_before_it_runs_the_worker_and_always_uploads_it() -> None:
    steps = load()["jobs"]["smoke"]["steps"]
    sync = next(i for i, s in enumerate(steps) if "pywrangler sync --force" in s.get("run", ""))
    smoke = next(i for i, s in enumerate(steps) if "smoke_worker.py" in s.get("run", ""))
    upload = next(i for i, s in enumerate(steps) if "upload-artifact" in s.get("uses", ""))
    assert sync < smoke < upload
    assert "if" not in steps[upload]
    assert steps[upload]["with"]["path"] == "pylock.toml"
    assert steps[upload]["with"]["if-no-files-found"] == "error"
    assert steps[upload]["with"]["overwrite"] is True


def test_the_lock_job_runs_on_pull_requests_and_main_without_secrets_after_smoke() -> None:
    lock = load()["jobs"]["lock"]
    assert lock["name"] == "Worker lock check"
    assert lock["needs"] == "smoke"
    assert "if" not in lock
    assert "secrets." not in yaml.safe_dump(lock)
    assert "vars." not in yaml.safe_dump(lock)
    steps = lock["steps"]
    download = next(i for i, s in enumerate(steps) if "download-artifact" in s.get("uses", ""))
    check = next(i for i, s in enumerate(steps) if "compare_lock.py" in s.get("run", ""))
    command = steps[check]["run"]
    assert download < check
    assert command.index("pywrangler sync --force") < command.index("compare_lock.py")
    assert steps[download]["with"]["name"] == "worker-lock"


def test_the_deploy_restores_the_lock_the_smoke_test_ran() -> None:
    jobs = load()["jobs"]
    upload = next(s for s in jobs["smoke"]["steps"] if "upload-artifact" in s.get("uses", ""))
    download = next(s for s in deploy_job()["steps"] if "download-artifact" in s.get("uses", ""))
    assert upload["with"]["name"] == download["with"]["name"]
    assert "path" not in download["with"]
    assert any("test -s pylock.toml" in c for c in run_steps())


def test_the_lock_check_and_the_rollback_target_run_before_any_production_step() -> None:
    commands = run_steps()
    first_change = min(
        i for i, c in enumerate(commands) if "jobs.backup" in c or "migrations apply" in c
    )
    assert (
        next(i for i, c in enumerate(commands) if "deploy_rollback.py record" in c) < first_change
    )
    steps = deploy_job()["steps"]
    download = next(i for i, s in enumerate(steps) if "download-artifact" in s.get("uses", ""))
    restored = next(i for i, s in enumerate(steps) if "test -s pylock.toml" in s.get("run", ""))
    assert download < restored
    checked = next(i for i, s in enumerate(steps) if "compare_lock.py" in s.get("run", ""))
    command = steps[checked]["run"]
    assert restored < checked
    assert command.index("cp pylock.toml") < command.index("pywrangler sync --force")
    assert command.index("pywrangler sync --force") < command.index("compare_lock.py")
    recorded = next(
        i for i, s in enumerate(steps) if "deploy_rollback.py record" in s.get("run", "")
    )
    assert checked < recorded


def test_steps_run_backup_then_migrations_then_deploy_then_health_check() -> None:
    markers = [
        "test -s pylock.toml",
        "compare_lock.py",
        "deploy_rollback.py record",
        "python -m jobs.backup",
        'D1_DATABASE_ID/" wrangler.toml',
        "d1 migrations apply adsieve --remote",
        "pywrangler deploy",
        "scripts/check_deploy_health.py",
        "deploy_rollback.py rollback",
    ]
    commands = run_steps()
    positions = [
        next(i for i, command in enumerate(commands) if marker in command) for marker in markers
    ]
    assert positions == sorted(positions)
    assert len(set(positions)) == 9


def test_rollback_runs_only_after_a_deployed_worker_failed_its_health_check() -> None:
    steps = deploy_job()["steps"]
    step = next(s for s in steps if "deploy_rollback.py rollback" in s.get("run", ""))
    condition = step["if"]
    assert "failure()" in condition
    assert "steps.deploy.outcome == 'success'" in condition
    assert "steps.health.outcome == 'failure'" in condition
    ids = {s["id"]: s for s in steps if "id" in s}
    assert "pywrangler deploy" in ids["deploy"]["run"]
    assert "check_deploy_health" in ids["health"]["run"]
    assert "steps.previous.outputs.version_id" in step["env"]["PREVIOUS_VERSION_ID"]
    assert step["env"]["CLOUDFLARE_API_TOKEN"] == "${{ secrets.CLOUDFLARE_DEPLOY_TOKEN }}"


def test_the_placeholder_database_id_in_wrangler_toml_is_what_the_job_replaces() -> None:
    placeholder = "00000000-0000-0000-0000-000000000000"
    assert f'database_id = "{placeholder}"' in (WORKFLOW.parents[2] / "wrangler.toml").read_text()
    swap = next(c for c in run_steps() if "wrangler.toml" in c)
    assert swap.count(placeholder) == 2
    assert 'test -n "$D1_DATABASE_ID"' in swap


def test_migrations_apply_without_a_prompt() -> None:
    migrate = next(c for c in run_steps() if "d1 migrations apply" in c)
    assert "--force" in migrate


def test_deploy_is_serialized_and_never_cancelled_midway() -> None:
    job = deploy_job()
    assert job["concurrency"] == {"group": "deploy", "cancel-in-progress": False}
    assert job["permissions"] == {"contents": "read"}
    assert isinstance(job["timeout-minutes"], int)
    # A new push must not cancel a run that is deploying.
    assert "pull_request" in str(load()["concurrency"])


def test_wrangler_steps_use_the_deploy_token_and_the_backup_uses_its_own() -> None:
    steps = deploy_job()["steps"]
    assert isinstance(steps, list)
    for step in steps:
        run = step.get("run", "")
        token = step.get("env", {}).get("CLOUDFLARE_API_TOKEN")
        if "test -s pylock.toml" in run or "compare_lock.py" in run:
            assert token is None  # the lock restore and check are local and hold no credentials
        elif "pywrangler" in run or "deploy_rollback" in run:
            assert token == "${{ secrets.CLOUDFLARE_DEPLOY_TOKEN }}"
        if "jobs.backup" in run:
            assert token == "${{ secrets.CLOUDFLARE_API_TOKEN }}"


def test_wrangler_toml_stores_no_request_metadata() -> None:
    config = tomllib.loads((WORKFLOW.parents[2] / "wrangler.toml").read_text())
    assert config["workers_dev"] is False
    assert config["preview_urls"] is False
    obs = config["observability"]
    assert obs["enabled"] is True
    assert obs["logs"]["invocation_logs"] is False
    assert not obs.get("traces", {}).get("enabled", False)
    assert config["d1_databases"][0]["database_id"] == "00000000-0000-0000-0000-000000000000"


def test_the_smoke_job_timeout_exceeds_the_scripts_own_budget_with_headroom() -> None:
    smoke = load_module("smoke_worker")
    budget = smoke.MIGRATE_SECONDS + smoke.READY_SECONDS + smoke.REPLAY_SECONDS
    timeout = load()["jobs"]["smoke"]["timeout-minutes"] * 60
    assert timeout >= budget + 600  # setup, sync and artifact upload
