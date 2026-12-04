#!/usr/bin/env bash
# The one list of CI checks: .github/workflows/main.yml runs this script.
set -euo pipefail
cd "$(dirname "$0")/.."

uv sync --quiet
echo "== ruff"
uv run ruff check backend tests scripts jobs
echo "== black"
uv run black --check backend tests scripts jobs
echo "== mypy"
uv run mypy
echo "== contract documents and reference pages"
uv run python scripts/generate_openapi.py --check
uv run python scripts/generate_api_reference.py --check
echo "== pytest"
uv run pytest
