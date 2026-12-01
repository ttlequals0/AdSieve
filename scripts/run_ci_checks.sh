#!/usr/bin/env bash
# Runs the same checks as .github/workflows/main.yml.
set -euo pipefail
cd "$(dirname "$0")/.."

uv sync --quiet
echo "== ruff"
uv run ruff check backend tests scripts
echo "== black"
uv run black --check backend tests scripts
echo "== mypy"
uv run mypy
echo "== pytest"
uv run pytest
