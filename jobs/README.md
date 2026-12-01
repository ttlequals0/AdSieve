# Scheduled jobs

Work that cannot run inside the Worker, because it needs more CPU time or
memory than a request is allowed. Each runs as a scheduled GitHub Actions
workflow and talks to the server through its admin API.

| Job | Does |
|---|---|
| Backup | Exports the whole database daily to a private Backblaze B2 bucket. Copies are kept 30 days |
| Mirror export | Publishes active patterns to the `data` branch as a single commit with no history |
| Dedupe | Compares patterns with the same comparison MinusPod uses and marks late duplicates and variants |
| Ad scope refresh | Rebuilds the network and ad platform lists from the Podcast Index database |

None is implemented yet. See [docs/design.md](../docs/design.md). What each
still needs:

| Job | Needs |
|---|---|
| Backup | A B2 bucket with a 30 day lifecycle rule and an application key as a repository secret; a way to read every table (an admin export route, or the D1 export API with an API token); the scheduled workflow |
| Mirror export | A deploy key or token that can force-push `data`; the catalog file format MinusPod reads; a step that drops taken-down text; the scheduled workflow. The public sync pages or `GET /admin/patterns` can supply the rows |
| Dedupe | The similarity comparison vendored from MinusPod; an admin read of active patterns by sponsor (`GET /admin/patterns` has the filters); `POST /admin/patterns/{id}/link` marks the result; the admin token as a secret |
| Ad scope refresh | A download and parser for the Podcast Index database dump, which is too large for a Worker request; `POST /admin/ad-scopes` adds and approves entries; the admin token as a secret |

The two housekeeping passes are not here, because each is one small bounded
delete. The Worker runs them on cron triggers in
`backend/app/services/maintenance.py`:

| Cron (UTC) | Does, per run |
|---|---|
| `7 * * * *` | Deletes up to 100 hidden patterns older than `hidden_retention_days` (90) with their votes, change rows and links, and up to 500 hidden votes past the same age. Deleting a logged removal raises `changes_floor` to its sequence number |
| `37 * * * *` | Deletes up to 1000 `rate_counters` rows from days before today |

A backlog drains over later runs. The expressions in `wrangler.toml` must match
the ones in the module; a test checks it.
