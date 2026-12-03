# Migrations

Plain SQL files for D1, applied in name order: `0001_identity_and_scopes.sql`,
`0002_patterns_and_changes.sql`, `0003_votes_and_rate_limits.sql`,
`0004_seed_ad_scopes.sql`, `0005_writer_columns_and_indexes.sql`,
`0006_published_duplicate_index.sql` and `0007_seed_scopes_published_at.sql`.

The deployed database is at 0006 and applies 0007. Databases
using the discarded 0004 to 0010 development sequence must be recreated.
A database using the current 0004 and 0005 files applies 0006 in place.
Migration 0006 restricts duplicate uniqueness to active and archived rows, so
a takedown can erase text that was withdrawn and resubmitted.
Migration 0007 replaces the epoch placeholder in `ad_scopes_published_at`
with the seed publish date, 2026-12-02. It touches no other row, and leaves a time an admin
scope action has already set.
`tests/schema_snapshot.json` pins the schema they produce, for a fresh database and for one at 0003
holding the seed patterns.

D1 is SQLite, so the same files run against the in-memory database the tests
use (`app.core.migrations.apply_migrations`). Apply them to D1 with:

```bash
uv run pywrangler d1 migrations apply adsieve
```

Rules for D1:

- Foreign keys are enforced, so create parent tables first.
- A Worker has no interactive transactions. A write that must be atomic goes
  through one `db.batch` call.
- A query binds at most 100 parameters and a statement is at most 100 KB.
- A row is at most 2 MB, and the free tier database is 500 MB.
- Keep one statement per `;` at a line end and no `;` inside a string, so the
  test runner can split the files.

The schema follows [docs/design.md](../docs/design.md), "Decision: data
model". Choices the design leaves open are marked `open:` in the SQL.

## Seed data

`0004_seed_ad_scopes.sql` publishes MinusPod's built-in lists: 16 networks and
10 ad platforms, with the ids, signatures and order of MinusPod's
`src/ad_scope_seed.py`. The display names are AdSieve's own. A test compares
the seeded rows with that file when a MinusPod checkout is present, and with
a pinned copy otherwise.

The 197 bundled community patterns are not a migration. Import them after
the migrations, with the language stated on the command line:

```bash
uv run python scripts/import_seed_patterns.py /path/to/MinusPod --fill-language en --out seed.sql
uv run pywrangler d1 execute adsieve --file seed.sql
```

All 197 are English and carry no `source_language`. `--fill-language en` sets it.
Without the flag the script skips every pattern that has no language and says
so. The first command writes SQL and contacts nothing. The second runs against
the local database unless `--remote` is added.

## Deploy order

1. Apply all migrations through 0007: `uv run pywrangler d1 migrations apply adsieve --remote`.
2. Re-run the seed import, then execute its SQL with `uv run pywrangler d1 execute adsieve --remote --file seed.sql`. It is safe to repeat: it fills `canonical_text` and `other_hash` on rows that lack them and leaves every other column alone.
3. Deploy the Worker after migrations and seed import complete.

Until step 2 finishes, rows from before 0005 have no `other_hash`: the server never republishes such a row (restore answers 409 and a ban or unban skips it) and leaves it out of the similarity signal. Every new write stores both columns.
