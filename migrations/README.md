# Migrations

Plain SQL files for D1, applied in name order: `0001_identity_and_scopes.sql`,
`0002_patterns_and_changes.sql`, `0003_votes_and_rate_limits.sql`,
`0004_seed_ad_scopes.sql`, `0005_writer_columns_and_indexes.sql`,
`0006_published_duplicate_index.sql`, `0007_seed_scopes_published_at.sql`,
`0008_pattern_variant_overflow.sql`, `0009_submitters_shadowbanned_index.sql`,
`0010_votes_visible_submitter_index.sql`, and `0011_sponsor_list_index.sql`.

Migration 0009 shipped with 0.4.0 and 0010 with 0.7.0; a deploy applies any
migration not yet applied. Recreate databases built from the discarded
development migrations (an earlier form of the files from 0004 on). A database
using the current 0004 and 0005 files applies 0006 in place.
Migration 0006 restricts duplicate uniqueness to active and archived rows, so
a takedown can erase text that was withdrawn and resubmitted.
Migration 0007 replaces the epoch placeholder in `ad_scopes_published_at`
with the seed publish date, 2026-12-02. It touches no other row and leaves a time an admin
scope action has already set.
Migration 0008 adds `pattern_variant_overflow`, where the variant-cap repair
saves the original list before it caps a row. It touches no existing table.
Migration 0009 adds an index on `submitters (shadowbanned, public_id)`, so the
`shadowbanned` filter of `GET /admin/submitters` reads only the matching rows. It changes no data.
Migration 0010 adds a partial index on `votes (submitter_id) WHERE hidden = 0`, so the `active_users`
count of `GET /v1/stats` reads its vote probe from the index alone. It changes no data.
Migration 0011 adds a partial index on `patterns (sponsor_key)` for active, non-show rows with a sponsor key, so `GET /v1/sponsors` reads its rows in key order from the index. It changes no data.
`tests/schema_snapshot.json` pins the schema they produce, for a fresh database and for one at 0003 that contains the seed patterns.

D1 is SQLite, so the same files run against the in-memory database that the tests
use (`app.core.migrations.apply_migrations`). A push to main applies them to
the remote database (see [Deploy order](#deploy-order)). To apply them by hand:

```bash
uv run pywrangler d1 migrations apply adsieve --remote --force
```

Omit `--remote` to apply them to the local database. `--force` skips the
confirmation prompt.

Rules for D1:

- Foreign keys are enforced, so create parent tables first.
- A Worker has no interactive transactions. A write that must be atomic goes
  via a single `db.batch` call.
- A query binds at most 100 parameters and a statement is at most 100 KB.
- A row is at most 2 MB, and the free-tier database is 500 MB.
- Keep one statement per `;` at a line end and no `;` inside a string, so the
  test runner can split the files.

The schema follows [docs/design.md](../docs/design.md), "Decision: data
model". Choices that the design leaves open are marked `open:` in the SQL.

## Seed data

`0004_seed_ad_scopes.sql` publishes MinusPod's built-in lists: 16 networks and
10 ad platforms, with the IDs, signatures, and order of MinusPod's
`src/ad_scope_seed.py`. The display names are AdSieve's own. A test compares
the seeded rows with that file when a MinusPod checkout is present, and with
a pinned copy otherwise.

The 197 bundled community patterns are not a migration. MinusPod removed
`patterns/community/`, so the import requires a MinusPod checkout at the older
commit pinned in `.github/workflows/main.yml` (see
[Jobs > Seed checks](../jobs/README.md#seed-checks-and-the-minuspod-pins)).
Import after the migrations, with the language stated on the command line:

```bash
uv run python scripts/import_seed_patterns.py /path/to/older-MinusPod-checkout --fill-language en --out seed.sql
uv run pywrangler d1 execute adsieve --file seed.sql
```

All 197 are English and have no `source_language`. `--fill-language en` sets it.
Without the flag, the script skips every pattern that has no language and reports
the skips. The first command writes SQL and contacts nothing. The second runs against
the local database unless `--remote` is added.

## Deploy order

When the repository variable `ADSIEVE_DEPLOY_ENABLED` is `true`, a push to main
deploys once CI passes. The `deploy` job in `.github/workflows/main.yml` runs
the following steps in order. A failed step stops the job.

1. Record the live Worker version for the rollback (`scripts/deploy_rollback.py record`; see [Operations](../docs/operations.md#rolling-back-a-failed-deploy)).
2. Back up the database to B2 using `python -m jobs.backup`.
3. Apply pending migrations: `uv run pywrangler d1 migrations apply adsieve --remote --force`.
4. Deploy the Worker: `uv run pywrangler deploy`.
5. Check `/health` using `scripts/check_deploy_health.py`. It retries for about two minutes and fails unless the status is `healthy` and `version` equals `__version__` in `backend/app/version.py`.

Before step 3, the job writes the database ID from the repository variable `D1_DATABASE_ID` into `wrangler.toml`, which retains a placeholder in git.

Migrations run before the new Worker code, so the Worker version already
running must work against the migrated schema. Keep each migration additive:
new tables, new nullable columns, new indexes. A destructive change, such as
dropping or renaming a column or table, requires two releases. The first release
stops using the old schema and the second release drops it.

Migrations are not rolled back. If step 4 or 5 fails after step 3 succeeded,
the job rolls the Worker back when it can. The migration remains applied: fix
forward, or restore from the backup taken in step 2.

The seed import is not part of the deploy job. When a release requires it, rerun
the import after the deploy, then execute its SQL using `uv run pywrangler d1 execute adsieve --remote --file seed.sql`. It is safe to repeat: it fills `canonical_text` and `other_hash` on rows that lack them and leaves every other column unchanged.

Until the seed import finishes, rows from before 0005 have no `other_hash`: the server never republishes such a row (restore returns 409 and a ban or unban skips it) and omits it from the similarity signal. Every new write stores both columns.
