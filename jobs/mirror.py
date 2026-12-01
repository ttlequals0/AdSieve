import argparse
import json
import os
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.models.patterns import PublicPattern
from jobs.client import api_client, patterns


def public_pattern(row: dict[str, Any]) -> dict[str, Any]:
    fields = {name: row[name] for name in PublicPattern.model_fields}
    public = PublicPattern.model_validate(fields).model_dump(mode="json")
    if row["tier"] == "show":
        public["show_hash"] = row["show_hash"]
    return public


def write_catalog(rows: list[dict[str, Any]], destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    catalog = {
        "format_version": 1,
        "generated_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "patterns": [public_pattern(r) for r in rows if r["status"] == "active"],
    }
    (destination / "catalog.json").write_text(json.dumps(catalog, ensure_ascii=True) + "\n")


def publish(repository: Path, catalog: Path) -> None:
    with tempfile.TemporaryDirectory() as scratch:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(scratch) / "index")}

        def git(*args: str, input: str | None = None) -> str:
            return subprocess.check_output(
                ["git", "-C", str(repository), *args], env=env, text=True, input=input
            ).strip()

        previous = git("ls-remote", "origin", "refs/heads/data")
        old = previous.split()[0] if previous else ""
        git("read-tree", "--empty")
        git(f"--work-tree={catalog}", "add", "--all")
        tree = git("write-tree")
        commit = git("commit-tree", tree, input="Refresh the active pattern catalog\n")
        git(
            "push",
            f"--force-with-lease=refs/heads/data:{old}",
            "origin",
            f"{commit}:refs/heads/data",
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    with api_client() as client:
        rows = list(patterns(client, "active"))
    write_catalog(rows, args.out)
    if args.publish:
        publish(Path.cwd(), args.out.resolve())


if __name__ == "__main__":
    main()
