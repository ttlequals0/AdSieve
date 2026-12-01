# Migrations

Plain SQL files for D1, applied in name order: `0001_initial.sql`,
`0002_...sql`.

D1 is SQLite, so the same files run against the in-memory database the tests
use. Apply them to D1 with:

```bash
uv run pywrangler d1 migrations apply adsieve
```

There are no migrations yet. The schema is described in
[docs/design.md](../../docs/design.md), "Decision: data model".
