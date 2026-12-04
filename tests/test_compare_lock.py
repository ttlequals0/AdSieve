"""scripts/compare_lock.py: byte comparison with a package-level explanation on a mismatch."""

from pathlib import Path

import pytest

from tests.script_loader import load_script

cl = load_script("compare_lock")


def lock(**versions: str) -> str:
    header = 'lock-version = "1.0"\ncreated-by = "uv"\n'
    return header + "".join(
        f'\n[[packages]]\nname = "{n}"\nversion = "{v}"\n' for n, v in versions.items()
    )


def write(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.write_text(text)
    return path


def test_identical_locks_match(tmp_path: Path) -> None:
    text = lock(fastapi="0.165.0")
    assert cl.compare(write(tmp_path, "a", text), write(tmp_path, "b", text)) == []


def test_a_changed_added_and_removed_package_are_each_named(tmp_path: Path) -> None:
    a = write(tmp_path, "a", lock(fastapi="0.165.0", anyio="4.16.0"))
    b = write(tmp_path, "b", lock(fastapi="0.166.0", idna="3.21"))
    assert cl.compare(a, b) == [
        "missing from the new lock: anyio==4.16.0",
        "added by the new lock: idna==3.21",
        "changed: fastapi 0.165.0 -> 0.166.0",
    ]


def test_same_packages_with_different_bytes_show_the_differing_lines(tmp_path: Path) -> None:
    a = write(tmp_path, "a", lock(fastapi="0.165.0"))
    b = write(tmp_path, "b", lock(fastapi="0.165.0") + "# extra\n")
    problems = cl.compare(a, b)
    assert problems[0].startswith("same packages and versions")
    assert any("+# extra" in line for line in problems)


def test_a_missing_or_empty_lock_is_reported(tmp_path: Path) -> None:
    good = write(tmp_path, "good", lock(fastapi="1"))
    assert "missing or empty" in cl.compare(tmp_path / "none", good)[0]
    assert "missing or empty" in cl.compare(write(tmp_path, "empty", ""), good)[0]
    assert "missing or empty" in cl.compare(good, tmp_path / "none")[0]


def test_main_exit_codes_and_error_annotation(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    a = write(tmp_path, "a", lock(fastapi="1"))
    b = write(tmp_path, "b", lock(fastapi="2"))
    assert cl.main(["x", str(a), str(a)]) == 0
    assert cl.main(["x", str(a), str(b)]) == 1
    out = capsys.readouterr().out
    assert "::error::" in out and "changed: fastapi 1 -> 2" in out
    assert cl.main(["x"]) == 2


def test_an_unparsable_lock_gives_a_clear_error_not_a_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    a = write(tmp_path, "a", lock(fastapi="1"))
    broken = write(tmp_path, "broken", "[[packages]\nname = ")
    assert cl.main(["x", str(a), str(broken)]) == 1
    out = capsys.readouterr().out
    assert out.startswith("::error::A Worker lock file could not be read")
    assert "Traceback" not in out
