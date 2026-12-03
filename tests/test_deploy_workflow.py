"""The deploy job in main.yml: gate, order and the settings that keep it safe."""

import tomllib
from pathlib import Path

import yaml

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


def test_deploy_waits_for_checks_and_runs_only_on_enabled_pushes_to_main() -> None:
    job = deploy_job()
    assert job["needs"] == "checks"
    condition = job["if"]
    assert "github.event_name == 'push'" in condition
    assert "github.ref == 'refs/heads/main'" in condition
    assert "vars.ADSIEVE_DEPLOY_ENABLED == 'true'" in condition


def test_steps_run_backup_then_migrations_then_deploy_then_health_check() -> None:
    markers = [
        "python -m jobs.backup",
        'D1_DATABASE_ID/" wrangler.toml',
        "d1 migrations apply adsieve --remote",
        "pywrangler deploy",
        "scripts/check_deploy_health.py",
    ]
    commands = run_steps()
    positions = [
        next(i for i, command in enumerate(commands) if marker in command) for marker in markers
    ]
    assert positions == sorted(positions)
    assert len(set(positions)) == 5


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
        if "pywrangler" in run:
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
