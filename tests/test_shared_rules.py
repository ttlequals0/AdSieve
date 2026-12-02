"""
Tests that shared_rules reproduces MinusPod's behaviour on the recorded vectors.
"""

import ast
import json
import sys
import unicodedata
from pathlib import Path
from typing import Any

import pytest

from app.utils import shared_rules as rules

VECTORS = Path(__file__).parent / "vectors"
MODULE = Path(rules.__file__)


def load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((VECTORS / name).read_text(encoding="ascii"))
    return data


def cases(name: str) -> list[Any]:
    return [pytest.param(c, id=str(i)) for i, c in enumerate(load(name)["cases"])]


def version_tuple(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def test_vectors_match_module_version() -> None:
    for name in (
        "canonicalize.json",
        "clean.json",
        "validate_text.json",
        "validate_name.json",
        "seed_patterns.json",
        "canonical_forms.json",
        "names_in_text.json",
    ):
        assert load(name)["meta"]["rules_version"] == rules.SHARED_RULES_VERSION, name


@pytest.mark.parametrize("case", cases("canonicalize.json"))
def test_canonicalize(case: dict[str, Any]) -> None:
    assert rules.canonicalize_for_dedupe(case["input"], case["language"]) == case["canonical"]
    assert rules.canonical_hash(case["input"], case["language"]) == case["hash"]


@pytest.mark.parametrize("case", cases("clean.json"))
def test_clean(case: dict[str, Any]) -> None:
    result = rules.clean(case["input"])
    assert result == case["expected"]
    assert rules.clean(result) == result


@pytest.mark.parametrize("case", cases("validate_text.json"))
def test_validate_text(case: dict[str, Any]) -> None:
    assert rules.validate_text(case["input"]) == case["expected"]


@pytest.mark.parametrize("case", cases("validate_name.json"))
def test_validate_name(case: dict[str, Any]) -> None:
    label = case.get("label", "sponsor")
    assert rules.validate_sponsor_name(case["input"], label) == case["sponsor_name"]
    assert rules.validate_name_chars(case["input"], label) == case["name_chars"]


def test_seed_patterns_hash() -> None:
    seeds = load("seed_patterns.json")["cases"]
    assert len(seeds) == 197
    assert len({s["id"] for s in seeds}) == 197
    assert all(len(s["hash"]) == 64 for s in seeds)


def test_clean_output_passes_validate_text() -> None:
    for case in load("clean.json")["cases"]:
        assert rules.validate_text(rules.clean(case["input"])) is None


def test_validate_text_fields() -> None:
    reasons = rules.validate_text_fields(
        {"text_template": "ok", "other": None, "bad": "a<b"},
        {"intro_variants": ["fine", "x\x00"], "outro_variants": "not a list"},
    )
    assert reasons == [
        "bad contains angle bracket",
        "intro_variants contains null byte",
        "outro_variants is not a list",
    ]


def test_name_constants() -> None:
    assert rules.NAME_PUNCTUATION == frozenset("&.'-+!/,()")
    assert (rules.MAX_SPONSOR_NAME_CHARS, rules.MAX_SPONSOR_NAME_WORDS) == (60, 6)
    assert rules.MAX_ALIASES == 10


def test_unicode_data_is_not_older_than_vectors() -> None:
    recorded = load("canonicalize.json")["meta"]["unidata_version"]
    assert version_tuple(unicodedata.unidata_version) >= version_tuple(recorded)


def test_module_imports_only_standard_library() -> None:
    tree = ast.parse(MODULE.read_text(encoding="ascii"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "relative import"
            assert node.module is not None
            imported.add(node.module.split(".")[0])
    assert imported
    assert imported <= set(sys.stdlib_module_names), imported - set(sys.stdlib_module_names)
