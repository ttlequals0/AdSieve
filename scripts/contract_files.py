"""Write generated files, or with --check report the stale ones. Shared by the generators."""

import sys
from pathlib import Path


def sync(outputs: list[tuple[Path, str]], folder: str, script: str) -> int:
    """Write each (path, text), or with --check return 1 if any file differs from its text."""
    if "--check" in sys.argv:
        stale = [
            p for p, text in outputs if not p.exists() or p.read_text(encoding="ascii") != text
        ]
        for path in stale:
            print(f"{folder}/{path.name} is out of date; run scripts/{script}")
        return 1 if stale else 0
    for path, text in outputs:
        path.write_text(text, encoding="ascii")
    return 0
