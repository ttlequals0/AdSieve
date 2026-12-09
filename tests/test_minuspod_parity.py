"""The vendored shared rules, vectors and seed list stay identical to MinusPod's current copies."""

import subprocess
import sys
from pathlib import Path

from tests.minuspod_current import current_minuspod

ROOT = Path(__file__).resolve().parent.parent
RULES = "backend/app/utils/shared_rules.py"


def test_shared_rules_module_is_byte_identical() -> None:
    upstream = current_minuspod() / "src" / "utils" / "shared_rules.py"
    assert (ROOT / RULES).read_bytes() == upstream.read_bytes()


def test_vectors_are_identical() -> None:
    upstream = current_minuspod() / "tests" / "vectors" / "shared_rules"
    ours = ROOT / "tests" / "vectors"
    names = sorted(p.name for p in ours.iterdir())
    assert names == sorted(p.name for p in upstream.iterdir())
    for name in names:
        assert (ours / name).read_bytes() == (upstream / name).read_bytes(), name


def test_vendored_seed_data_matches_minuspod() -> None:
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "vendor_seed_data.py"),
            str(current_minuspod()),
            "--check",
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout
