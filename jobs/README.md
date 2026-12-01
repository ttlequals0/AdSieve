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

None is implemented yet. See [docs/design.md](../docs/design.md).

The server also needs two housekeeping passes that no route performs: delete
hidden patterns and votes older than `hidden_retention_days` (90), and delete
`rate_counters` rows from past days.
