# Migrations

Plain SQL files for D1, applied in name order: `0001_identity_and_scopes.sql`,
`0002_patterns_and_changes.sql`, `0003_votes_and_rate_limits.sql`.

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
