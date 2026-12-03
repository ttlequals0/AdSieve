#!/usr/bin/env bash
# Tag a shipped server version and publish it as a GitHub release.
# Run on up-to-date main after the release PR is merged and deployed.
# Usage: scripts/publish_release.sh <version> [--dry-run]
set -euo pipefail
cd "$(dirname "$0")/.."

REPO="ttlequals0/AdSieve"
VERSION="${1:?usage: publish_release.sh <version> [--dry-run]}"
DRY_RUN="${2:-}"

if [ -n "$DRY_RUN" ] && [ "$DRY_RUN" != "--dry-run" ]; then
  echo "unknown argument: $DRY_RUN (expected --dry-run)" >&2; exit 1
fi
[ "$#" -le 2 ] || { echo "too many arguments" >&2; exit 1; }

run() {
  if [ "$DRY_RUN" = "--dry-run" ]; then echo "DRY-RUN: $*"; else "$@"; fi
}

BRANCH=$(git branch --show-current)
[ "$BRANCH" = "main" ] || { echo "must run on main (current: $BRANCH)" >&2; exit 1; }
[ -z "$(git status --porcelain)" ] || { echo "working tree not clean" >&2; exit 1; }

git fetch origin main --quiet
[ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ] \
  || { echo "HEAD is not origin/main; pull first" >&2; exit 1; }

FILE_VERSION=$(python3 -c "import re; print(re.search(r'__version__\\s*=\\s*\"([^\"]+)\"', open('backend/app/version.py').read()).group(1))")
[ "$FILE_VERSION" = "$VERSION" ] \
  || { echo "backend/app/version.py has $FILE_VERSION, expected $VERSION" >&2; exit 1; }

git rev-parse "v$VERSION" >/dev/null 2>&1 \
  && { echo "tag v$VERSION already exists" >&2; exit 1; }

# The changelog section for this version, without its header line.
NOTES=$(awk -v v="$VERSION" '
  $0 ~ "^## \\[" v "\\]" { on = 1; next }
  on && /^## \[/ { exit }
  on { print }
' CHANGELOG.md)
[ -n "$NOTES" ] || { echo "CHANGELOG.md has no section for $VERSION" >&2; exit 1; }

run git tag -a "v$VERSION" -m "Release $VERSION"
run git push origin "v$VERSION"
if [ "$DRY_RUN" = "--dry-run" ]; then
  echo "DRY-RUN: gh release create v$VERSION --repo $REPO --title $VERSION --notes <changelog section>"
else
  gh release create "v$VERSION" --repo "$REPO" --title "$VERSION" --notes "$NOTES"
fi
echo "Published release v$VERSION."
