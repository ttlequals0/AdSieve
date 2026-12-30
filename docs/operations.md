# Operations

How the server is deployed and kept running. Job detail is covered in [jobs/README.md](../jobs/README.md) and migration detail in [migrations/README.md](../migrations/README.md).

## Contents

- [Deploy](#deploy)
- [Checking the server](#checking-the-server)
- [Cron triggers](#cron-triggers)
- [Jobs outside the Worker](#jobs-outside-the-worker)
- [Secrets and variables](#secrets-and-variables)

## Deploy

To set up, create the database with `uv run pywrangler d1 create adsieve` and
put its ID in `wrangler.toml`.

A push to main deploys automatically after CI passes. The `deploy` job in
`.github/workflows/main.yml` records the live Worker version, backs up the
database, applies pending migrations, deploys the Worker, and checks that
`/health` returns the new version. It runs only when the repository variable
`ADSIEVE_DEPLOY_ENABLED` is `true`, and only after the `checks`, `smoke`, and
`lock` jobs pass. Migrations run before the new code, so each one must remain
compatible with the Worker already running; see
[migrations/README.md](../migrations/README.md#deploy-order).

### Worker smoke test

The `smoke` job runs on every pull request and every push to main. It runs
`scripts/smoke_worker.py`, which starts the Worker under `pywrangler dev` with
a fresh local D1 database, applies the migrations, and checks the routes via
the Workers runtime. The unit tests run on CPython, so they cannot see a
package that works there and fails in the Worker. The script checks that:
- `GET /health` returns 200 with the version in `backend/app/version.py` and the client `CONTRACT_VERSION`.
- `GET /health/ready` returns 200 with a connected database.
- `GET /v1/changes?since=0&limit=1`, which reads the database, returns 200.
- `GET /v1/sponsors`, `GET /v1/stats`, and `GET /v1/quota` return the expected shape, and `GET /v1/quota` refuses a bad instance ID.
- `GET /admin/submitters` without a token returns 401.
- `scripts/replay_fixtures.py` receives the status and body each contract fixture records.

It uses no real secrets and no Cloudflare credentials, and it removes any
`CLOUDFLARE_*` variable from the environment it passes on. On a failure, it
prints the end of the dev server log, and it always stops the dev server.
Run it by hand using `uv run python scripts/smoke_worker.py`; see
[development.md](development.md#worker-smoke-test).

The `smoke` job runs `pywrangler sync --force` before it starts the dev server,
so the smoke test runs the bundle built from the `pylock.toml` that sync wrote.
It uploads that file as the `worker-lock` artifact on every run and fails when
the file is absent.

The `lock` job ("Worker lock check") requires `smoke` and runs on every pull request
and every push to main, with no secrets. On a fresh runner it downloads the
artifact, runs the same `pywrangler sync --force` with that lock in place (an
existing `pylock.toml` is passed to `uv pip compile` as the pinned versions) and
compares the result with the artifact byte for byte. That proves a second sync
reproduces the tested lock. A difference fails the job and lists each package
added, removed, or changed, or the first differing lines when only the content
differs. Because it runs on pull requests, a change that breaks the
reproduction fails before merge.

The `deploy` job requires `lock` and downloads the same artifact. Before it changes
anything in production, it fails if `pylock.toml` is missing or empty, then runs
`pywrangler sync --force` and compares the result with the copy. `pywrangler deploy`
does not sync again when the sync files are newer than the lock, so it bundles
the Worker from the lock that was checked. The artifact is retained for 7 days, and
a deploy re-run after that fails at the download.

What the smoke test does not cover:
- Production D1 data and migration history: it migrates an empty local database.
- Real secrets and bindings: it uses throwaway secrets and a local D1.
- The edge cache: it runs with `EDGE_CACHE=off`, so caching is not exercised.
- Cloudflare upload limits such as bundle size and startup time.
- Routes and custom domains: it calls the Worker on `127.0.0.1`.
- Scheduled (cron) handlers: it sends no scheduled event.
- Authenticated admin paths beyond the 401: the route check sends no token.

### Rolling back a failed deploy

Before it backs up or migrates anything, the job records the Worker version that
takes all traffic now and the app version `/health` returns for it
(`scripts/deploy_rollback.py record`). It reads the deployment status twice, with a
5 s pause between. If the status cannot be read or its output has an unexpected
format, the step fails with an error annotation that explains what was being read,
that nothing in production was changed (no backup, migration, or deploy ran), and
where the token requirements are listed. A deploy that cannot roll back does not
start.

Wrangler output in that annotation, and in the rollback step, is redacted:
32-character hex identifiers, UUIDs other than the Worker version being rolled
back to, `workers.dev` hosts, the values of the `CLOUDFLARE_*` variables, and the
database ID.

If `/health` does not return the new version after the deploy, the job runs
`pywrangler rollback` to the recorded Worker version and polls `/health` until it
returns the recorded app version. The job still ends as failed.

The job does not roll back when:
- The Worker was not deployed in this run, because an earlier step failed.
- This is the first deploy, so there is no earlier version.
- The live Worker did not return a healthy `/health` response before the deploy.

Each case prints a warning or error annotation. If the rollback command fails, or the rolled-back Worker is still unhealthy, the step fails with an error annotation that indicates the broken Worker is still live.

Migrations are not rolled back. They are additive, so the earlier Worker works
against the migrated schema. Restore from the backup only for a data issue.

If a secret changed since the recorded version, the rollback does not work.
Redeploy a fixed commit instead.

To roll back by hand, with the Cloudflare credentials from your local environment file:

```bash
uv run pywrangler deployments list     # versions, oldest first
uv run pywrangler rollback <version-id> --message "reason"
curl https://<your-worker-host>/health   # check the version it reports
```

### Token permissions for the rollback

The record step reads deployments using `CLOUDFLARE_DEPLOY_TOKEN` and has
succeeded on every deploy since it was added. The rollback step requires the same
token, and the rollback has not run against Cloudflare. Wrangler's own login
requests the scope `workers_scripts:write` for `deployments` and `rollback`
(wrangler 4.171.0, `wrangler-dist/cli.js`). Check the Cloudflare token
documentation for the API-token permission that covers rolling back.

Checklist, with the Cloudflare credentials from your local environment file but
the deploy token as `CLOUDFLARE_API_TOKEN`:
- Confirm the token can list deployments: `uv run pywrangler deployments status --json` must print a JSON object with a `versions` list.
- If you accept a no-op rollback entry in the deployment history, confirm the token can roll back: `uv run pywrangler rollback <version-id> --yes` for a version that is already live changes nothing.
- Check that `/health` on the Worker still returns the expected version.

If the token cannot read deployments, the "Record the live Worker version" step
fails with "Could not read the live Worker deployment ... Nothing in production
was changed" and the redacted wrangler output. No backup, migration, or deploy
has run. Fix the token and rerun the workflow.

One-time setup for the deploy job:
- Create the secret `CLOUDFLARE_DEPLOY_TOKEN`: an API token with Workers Scripts edit and D1 edit.
- Set the variables `ADSIEVE_URL` (the Worker's `https://` address, no path), `CLOUDFLARE_ACCOUNT_ID` and `D1_DATABASE_ID`, and `ADSIEVE_DEPLOY_ENABLED` to `true`.
- The backup step reuses the variables and secrets that `backup.yml` uses.

To deploy by hand, run `uv run pywrangler d1 migrations apply adsieve --remote --force`,
then `uv run pywrangler deploy`.

## Checking the server

`GET /health` and `GET /health/ready` indicate whether the Worker and the database are up. `GET /v1/stats` is the quick look at what the server contains, with no token:

```bash
curl -sS "$ADSIEVE_URL/v1/stats" | jq '{patterns, sponsors, shows, contributors, active_users, latest_change, version}'
```

- `version` and `contract_version` confirm which build is live after a deploy.
- `patterns`, `by_tier`, and `by_category` are the totals clients can sync. A sudden drop can be due to removals, a takedown, or a ban with `purge`.
- `contributors` is the number of distinct submitters with an active pattern, the seed import excluded. It falls when a ban with `purge` or a removal takes a submitter's last active pattern.
- `active_users` is the number of distinct submitters that ever had a submission on record or cast a vote, the seed import excluded. Removals do not lower it. A hidden pattern or a vote stored hidden does not count. A ban with `purge` hides the submitter's active patterns, so `active_users` falls with `contributors`, unless the submitter has a removed or archived pattern or an earlier vote. Hidden rows are deleted after the retention period, and withdrawing a vote deletes it, so "ever" has those two limits.
- `added_per_day` displays the last 7 UTC days, oldest first. A run of zeros on a busy network can mean submissions are failing or refused.
- `latest_change.seq` and `at` are the head of the change log, the cursor a full sync ends on.
- The response is cached for 300 s, so a change appears within five minutes.

Measured CPU, once, on CPython with SQLite over a synthetic catalog of 2,000 patterns and 500 sponsors (median of 200 runs, native Python, not the Worker): `GET /v1/sponsors` 4.74 ms, `GET /v1/stats` 2.58 ms, `GET /v1/quota` 0.01 ms. The free tier allows 10 ms of CPU per request, and Workers Python is slower, so these are a floor. On the deployed Worker at 0.7.0, `pywrangler tail` showed 10 to 159 ms per request on 2026-12-09, and every request returned 200; see [Status > CPU time](status.md#cpu-time). The sponsor list is the heaviest, and its 300 s cache keeps most requests off the database. A caller can read its own daily allowance with `GET /v1/quota`; see [API > Quota](api.md#quota).

## Cron triggers

`wrangler.toml` registers three cron triggers for the cleanup and repair tasks
in `backend/app/services/maintenance.py`. The tasks and schedules are listed in [Jobs > Worker cron tasks](../jobs/README.md#worker-cron-tasks).

## Jobs outside the Worker

Backup, the public mirror, dedupe, and the Podcast Index scope refresh run as GitHub Actions workflows: [backup and restore](../jobs/README.md#backup-and-restore), [public mirror](../jobs/README.md#public-mirror), and [dedupe and refresh](../jobs/README.md#dedupe-and-refresh). Schema changes and seed data are covered in [migrations/README.md](../migrations/README.md).

## Secrets and variables

| Name | Where | Used by |
|---|---|---|
| `ADMIN_TOKEN` | Worker secret | The `/admin` routes ([admin API](admin-api.md)) |
| `IP_HASH_SECRET` | Worker secret | Hashing client addresses |
| `WEBHOOK_URL`, `WEBHOOK_SECRET` | Worker secrets, optional | Maintainer notifications |
| `CLOUDFLARE_DEPLOY_TOKEN` | Repository secret | The `deploy` job, including the rollback |
| `ADSIEVE_URL`, `ADSIEVE_DEPLOY_ENABLED` | Repository variables | The `deploy` job and the scheduled jobs |
| `CLOUDFLARE_ACCOUNT_ID`, `D1_DATABASE_ID` | Repository variables | The `deploy` job (record, backup, migrate, deploy) and the backup |
| `ADSIEVE_JOBS_ENABLED` | Repository variable | The scheduled jobs |
| `ADSIEVE_ADMIN_TOKEN` | Repository secret | The mirror, dedupe, and refresh jobs |

The backup, mirror, dedupe, and refresh settings are described in [jobs/README.md](../jobs/README.md).

[Back to the README](../README.md)
