"""
CI settings that guard the code: the SQL string rule is on, and no test names a home directory.
"""

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_the_string_built_sql_rule_is_enabled() -> None:
    config = tomllib.loads((ROOT / "pyproject.toml").read_text())
    assert "S608" in config["tool"]["ruff"]["lint"]["select"]


def test_no_checked_in_python_names_a_home_directory() -> None:
    needle = "/" + "home/"
    for folder in ("backend", "tests", "scripts"):
        for path in (ROOT / folder).rglob("*.py"):
            assert needle not in path.read_text(), path


def test_every_s608_allowance_says_why() -> None:
    for folder in ("backend", "tests", "scripts"):
        for path in (ROOT / folder).rglob("*.py"):
            for line in path.read_text().splitlines():
                if "noqa: " + "S608" in line:
                    assert "noqa: " + "S608 - " in line, (path, line)
