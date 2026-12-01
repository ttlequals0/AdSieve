# Migrations

Plain SQL files for D1, applied in name order: `0001_identity_and_scopes.sql`,
`0002_patterns_and_changes.sql`, `0003_votes_and_rate_limits.sql`,
`0004_seed_ad_scopes.sql`, `0005_writer_hash_and_removal_note.sql`, then `0006` to `0010` for
vote voiding, withdrawn rows, the attempt cap, the stored canonical text, and the withdrawal cleanup with the other-mode hash.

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

The 197 bundled community patterns are not a migration. Import them once, after
the migrations, with the language stated on the command line:

```bash
uv run python scripts/import_seed_patterns.py /path/to/MinusPod --fill-language en --out seed.sql
uv run pywrangler d1 execute adsieve --file seed.sql
```

All 197 are English and carry no `source_language`. `--fill-language en` sets it.
Without the flag the script skips every pattern that has no language and says
so. The first command writes SQL and contacts nothing. The second runs against
the local database unless `--remote` is added.

## IPv6 hashes

Contract 0.10.0 hashes an IPv6 address by its /48 (the earlier code used the /64). A stored
`ip_hash` or `ip_bans` row made under the /64 rule no longer matches any request. No deployed
database has such rows (the deployed one has no votes and no bans), and raw addresses are never
stored, so no data migration can recompute them. A local database with /64 rows must have its
bans made again.

Migrations 0006 to 0009 were not edited. 0010 undoes what 0007 added for struck withdrawals (the
`withdrawn_struck` column goes, and the duplicate index is rebuilt without it, dropping the index
first because SQLite refuses to drop an indexed column), adds `other_hash`, and voids the open
downvotes of banned voters on locked or inactive patterns that 0006 left. A database already at
0009 ends in the same state as a fresh one, and pattern and change rows are kept.

## After 0010: fill the other-mode hash

`patterns.other_hash` (the text's hash under the other stopword mode) is NULL on every row written
before 0010, including the bundled seed patterns, and SQL cannot compute it. A restore never
publishes a row whose `other_hash` is NULL, so run the fill right after the migration:

```bash
curl -s -X POST -H "Authorization: Bearer $ADMIN_TOKEN" https://your-server/admin/maintenance/other-hashes
```

Each call fills up to 100 rows and answers `{"filled": n, "remaining": m}`. Repeat until
`remaining` is 0. It is safe to repeat. The hourly cleanup task also fills a batch each run, so a
forgotten fill finishes by itself.
