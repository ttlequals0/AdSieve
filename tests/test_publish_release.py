"""scripts/publish_release.sh in a throwaway git repo with a local bare origin."""

import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "publish_release.sh"
CHANGELOG = "# Changelog\n\n## [0.2.0] - 2026-12-03\n\n### Added\n\n- A thing.\n\n## [0.1.0] - 2026-12-02\n\n- First.\n"
VERSION_PY = '"""The server version: semver for the Worker. Keep pyproject.toml equal."""\n\n__version__ = "0.2.0"\n'


def git(cwd: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)
    return done.stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    origin = tmp_path / "origin.git"
    work = tmp_path / "work"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    work.mkdir()
    git(work, "init", "-q", "-b", "main")
    git(work, "config", "user.email", "t@example.com")
    git(work, "config", "user.name", "t")
    (work / "backend/app").mkdir(parents=True)
    (work / "scripts").mkdir()
    (work / "backend/app/version.py").write_text(VERSION_PY)
    (work / "CHANGELOG.md").write_text(CHANGELOG)
    shutil.copy(SCRIPT, work / "scripts/publish_release.sh")
    git(work, "add", ".")
    git(work, "commit", "-q", "-m", "init")
    git(work, "remote", "add", "origin", str(origin))
    git(work, "push", "-q", "origin", "main")
    return work


def run(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", "scripts/publish_release.sh", *args], cwd=repo, capture_output=True, text=True
    )


def test_dry_run_passes_the_version_guard_and_prints_the_commands(repo: Path) -> None:
    done = run(repo, "0.2.0", "--dry-run")
    assert done.returncode == 0, done.stderr
    assert "DRY-RUN: git tag -a v0.2.0" in done.stdout
    assert "DRY-RUN: git push origin v0.2.0" in done.stdout
    assert "DRY-RUN: gh release create v0.2.0" in done.stdout
    assert git(repo, "tag") == ""


def test_a_version_that_differs_from_the_file_is_refused(repo: Path) -> None:
    done = run(repo, "0.3.0", "--dry-run")
    assert done.returncode != 0
    assert "has 0.2.0, expected 0.3.0" in done.stderr


def test_a_section_header_the_awk_cannot_find_is_refused(repo: Path) -> None:
    (repo / "CHANGELOG.md").write_text(CHANGELOG.replace("[0.2.0]", "[0.2.1]"))
    git(repo, "commit", "-q", "-am", "x")
    git(repo, "push", "-q", "origin", "main")
    done = run(repo, "0.2.0", "--dry-run")
    assert done.returncode != 0 and "no section for 0.2.0" in done.stderr


def test_wrong_branch_is_refused(repo: Path) -> None:
    git(repo, "checkout", "-q", "-b", "topic")
    done = run(repo, "0.2.0", "--dry-run")
    assert done.returncode != 0 and "must run on main" in done.stderr


def test_dirty_tree_is_refused(repo: Path) -> None:
    (repo / "CHANGELOG.md").write_text(CHANGELOG + "\nextra\n")
    done = run(repo, "0.2.0", "--dry-run")
    assert done.returncode != 0 and "working tree not clean" in done.stderr


def test_head_behind_origin_is_refused(repo: Path) -> None:
    git(repo, "commit", "-q", "--allow-empty", "-m", "local only")
    done = run(repo, "0.2.0", "--dry-run")
    assert done.returncode != 0 and "HEAD is not origin/main" in done.stderr


def test_an_existing_tag_is_refused(repo: Path) -> None:
    git(repo, "tag", "v0.2.0")
    done = run(repo, "0.2.0", "--dry-run")
    assert done.returncode != 0 and "tag v0.2.0 already exists" in done.stderr
