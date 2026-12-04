"""
The generated reference pages: current, ASCII, complete, and every in-page link resolves.
"""

import importlib.util
import json
import re
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
PAGES = (
    ("openapi.json", "api-reference.md"),
    ("admin-openapi.json", "admin-api-reference.md"),
)


def generator() -> Any:
    spec = importlib.util.spec_from_file_location(
        "generate_api_reference", ROOT / "scripts" / "generate_api_reference.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def page(name: str) -> str:
    return (ROOT / "docs" / name).read_text(encoding="ascii")


def test_reference_pages_are_current(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    module = generator()
    monkeypatch.setattr(sys, "argv", ["generate_api_reference.py", "--check"])
    assert module.main() == 0, capsys.readouterr().out


def test_check_flags_a_stale_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    module = generator()
    (tmp_path / "api-reference.md").write_text("old\n", encoding="ascii")
    monkeypatch.setattr(module, "DOCS", tmp_path)
    monkeypatch.setattr(sys, "argv", ["generate_api_reference.py", "--check"])
    assert module.main() == 1
    out = capsys.readouterr().out
    assert "docs/api-reference.md is out of date" in out
    assert "docs/admin-api-reference.md is out of date" in out


@pytest.mark.parametrize(("source", "target"), PAGES)
def test_page_lists_every_route_and_schema(source: str, target: str) -> None:
    document = json.loads((ROOT / "contract" / source).read_text(encoding="ascii"))
    text = page(target)
    assert f"`{document['info']['version']}`" in text.split("\n", 3)[2]
    for path, item in document["paths"].items():
        for method in item:
            assert f"### {method.upper()} {path}\n" in text
    for name in document["components"]["schemas"]:
        assert f"### {name}\n" in text


def github_anchors(markdown: str) -> list[str]:
    """Heading anchors by GitHub's rule, written from its documented behaviour."""
    seen: dict[str, int] = {}
    anchors: list[str] = []
    fenced = False
    for line in markdown.splitlines():
        if line.startswith("```"):
            fenced = not fenced
            continue
        heading = re.match(r"#{1,6} (.+)$", line)
        if fenced or not heading:
            continue
        base = "".join(
            "-" if c == " " else c
            for c in heading.group(1).strip().lower()
            if c.isalnum() or c in " -_"
        )
        count = seen.get(base, 0)
        seen[base] = count + 1
        anchors.append(base if count == 0 else f"{base}-{count}")
    return anchors


def test_anchor_rule_handles_punctuation_and_repeats() -> None:
    text = "# GET /admin/submitters/{public_id}\n## Notes\n## Notes\n```\n# skipped\n```\n"
    assert github_anchors(text) == ["get-adminsubmitterspublic_id", "notes", "notes-1"]


@pytest.mark.parametrize(("source", "target"), PAGES)
def test_in_page_links_resolve(source: str, target: str) -> None:
    text = page(target)
    anchors = github_anchors(text)
    assert len(anchors) == len(set(anchors))
    links = set(re.findall(r"\]\(#([^)]+)\)", text))
    assert links
    assert links <= set(anchors), links - set(anchors)
