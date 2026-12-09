"""The current MinusPod checkout the parity tests compare against."""

import os
from pathlib import Path

import pytest

ENV = "MINUSPOD_CURRENT_DIR"


def current_minuspod() -> Path:
    """The checkout in MINUSPOD_CURRENT_DIR; a skip locally, a failure in CI."""
    value = os.environ.get(ENV)
    if value and (Path(value) / "src" / "utils" / "shared_rules.py").is_file():
        return Path(value)
    reason = f"{ENV} is unset or not a MinusPod checkout: the parity check did not run"
    if os.environ.get("CI"):
        pytest.fail(reason)
    pytest.skip(reason)
