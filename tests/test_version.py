"""The server version has one source, and pyproject.toml, the changelog and /health agree."""

import re
import tomllib
from pathlib import Path

from httpx import AsyncClient

from app.config import Settings
from app.version import __version__

ROOT = Path(__file__).resolve().parent.parent


def test_pyproject_version_equals_the_version_module() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    assert project["version"] == __version__


def test_default_settings_use_the_version_module() -> None:
    assert Settings().APP_VERSION == __version__


def test_changelog_has_a_section_for_the_current_version() -> None:
    text = (ROOT / "CHANGELOG.md").read_text()
    assert re.search(rf"^## \[{re.escape(__version__)}\] - ", text, re.M)


async def test_health_returns_the_server_version(client: AsyncClient) -> None:
    assert (await client.get("/health")).json()["version"] == __version__
