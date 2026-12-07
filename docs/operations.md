# Operations

How the server is deployed and kept running: the deploy workflow, the migrations that go with it, the cron triggers, and the jobs that run outside the Worker.
The detail lives in [jobs/README.md](../jobs/README.md) and [migrations/README.md](../migrations/README.md).

## Contents

- [Deploy](#deploy)
- [Checking the server](#checking-the-server)
- [Cron triggers](#cron-triggers)
- [Jobs outside the Worker](#jobs-outside-the-worker)
- [Secrets and variables](#secrets-and-variables)

## Deploy

To set up, create the database with `uv run pywrangler d1 create adsieve` and
put its ID in `wrangler.toml`.

A push to main deploys by itself after CI passes. The `deploy` job in
`.github/workflows/main.yml` backs up the database, applies pending
migrations, deploys the Worker and checks that `/health` reports the new
version. It runs only when the repository variable `ADSIEVE_DEPLOY_ENABLED` is
`true`, and only after the `checks`, `smoke` and `lock` jobs pass. Migrations run before the new code, so each one must stay compatible
with the Worker already running. [migrations/README.md](../migrations/README.md)
has the steps and that rule.

### Worker smoke test

The `smoke` job runs on every pull request and every push to main. It runs
`scripts/smoke_worker.py`, which starts the Worker under `pywrangler dev` with
a fresh local D1 database, applies the migrations and checks the routes through
the Workers runtime. The unit tests run on CPython with the locked versions, so
they cannot see a package that works there and fails in the Worker.
The script checks that:
- `GET /health` answers 200 with the version in `backend/app/version.py` and the client `CONTRACT_VERSION`.
- `GET /health/ready` answers 200 with a connected database.
- `GET /v1/changes?since=0&limit=1`, which reads the database, answers 200.
- `GET /admin/submitters` without a token answers 401.
- `scripts/replay_fixtures.py` gets the status and body each contract fixture records.

It uses no secrets and no Cloudflare credentials, and it removes any
`CLOUDFLARE_*` variable from the environment it passes on. On a failure it
prints the last lines of the dev server log, and it always stops the dev server.
Run it by hand with `uv run python scripts/smoke_worker.py`; see
[development.md](development.md#worker-smoke-test).

The `smoke` job runs `pywrangler sync --force` before it starts the dev server,
so the smoke test runs the bundle built from the `pylock.toml` that sync wrote,
and it uploads that file as the `worker-lock` artifact on every run. The upload
fails when `pylock.toml` is absent.

The `lock` job ("Worker lock check") needs `smoke` and runs on every pull request
and every push to main, with no secrets. On a fresh runner it downloads the
artifact and runs the same `pywrangler sync --force` with that lock in place.
An existing `pylock.toml` is passed to `uv pip compile` as the pinned versions,
so this is not a fresh unconstrained resolve. The job then compares the result
with the artifact byte for byte, which proves that a second sync on a fresh
runner reproduces the tested lock. The file holds no timestamps or paths. A difference fails the job, and the error lists
each package that was added, removed or changed. When only the file content
differs, it shows the first differing lines. Because it runs on pull
requests, a change that breaks the reproduction fails before merge.

The `deploy` job needs `lock`, downloads the same artifact and, before it
changes anything in production, fails if `pylock.toml` is missing or empty. A
missing artifact also fails the job. It then copies the file, runs
`pywrangler sync --force` and compares the result with the copy, so a lock the
sync would change fails the job before the record step. `pywrangler deploy`
does not sync again when the sync files are newer than the lock, so it bundles
the Worker from the lock that was checked. The artifact is kept for 7 days, and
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
takes all traffic now and the app version `/health` reports for it
(`scripts/deploy_rollback.py record`). It reads the deployment status twice, with a
5 s pause between, before it gives up. If the status cannot be read or its output
has an unexpected format, the step fails with an error annotation. The
annotation says what was being read, that nothing in production was changed (no
backup, migration or deploy ran) and where the token requirements are listed. A
deploy that cannot roll back does not start.

Wrangler output in that annotation, and in the rollback step, is redacted
first. That covers 32-character hex identifiers, UUIDs other than the Worker
version being rolled back to, `workers.dev` hosts, the values of the
`CLOUDFLARE_*` variables and the database ID.

If `/health` does not report the new version after the deploy, the job runs
`pywrangler rollback` to the recorded Worker version and polls `/health` until it
reports the recorded app version. The job still ends as failed, so the
failure shows in Actions.

The job does not roll back when:
- The Worker was not deployed in this run, because an earlier step failed.
- This is the first deploy, so there is no earlier version.
- The live Worker did not answer a healthy `/health` before the deploy.

Each case prints a warning or error annotation. If the rollback command itself
fails, or the rolled-back Worker is still unhealthy, the step fails with an error
annotation that says the broken Worker is still live.

Migrations are not rolled back. They are additive and run before the new code,
so the earlier Worker works against the migrated schema. A migration stays
applied after a rollback. Restore from the backup only for a data problem.

A rollback does not work after a secret changed since that version. In that
case, redeploy a fixed commit instead.

To roll back by hand, with the Cloudflare credentials from your local environment file:

```bash
uv run pywrangler deployments list     # versions, oldest first
uv run pywrangler rollback <version-id> --message "reason"
curl https://<your-worker-host>/health   # check the version it reports
```

### Before the first deploy with this workflow

The record step reads deployments with `CLOUDFLARE_DEPLOY_TOKEN`, and the
rollback step needs the same token to roll back. Neither has run in CI with this
token. Wrangler's own login requests the scope `workers_scripts:write` for
`deployments` and `rollback` (wrangler 4.171.0, `wrangler-dist/cli.js`). Check the Cloudflare token documentation for
the API-token permission that covers reading deployments and rolling back.

Checklist:
- Confirm the token can list deployments. With the Cloudflare credentials from
  your local environment file but the deploy token as `CLOUDFLARE_API_TOKEN`, run
  `uv run pywrangler deployments status --json`. It must print a JSON object with a
  `versions` list.
- If you accept a no-op rollback entry in the deployment history, confirm the
  token can roll back. With the same token, run
  `uv run pywrangler rollback <version-id> --yes` for a version that is already
  live, which changes nothing.
- Check `/health` on the Worker still reports the expected version.

If the token cannot read deployments, the first run fails at the "Record the live
Worker version" step. The annotation reads "Could not read the live Worker
deployment ... Nothing in production was changed" and points here. The redacted wrangler output follows it, and no backup, migration or deploy has run. Fix the
token and run the workflow again.

One-time setup for the deploy job:
- Create the secret `CLOUDFLARE_DEPLOY_TOKEN`: an API token with Workers Scripts edit and D1 edit.
- Set the variable `ADSIEVE_URL` to the Worker's `https://` address, with no path.
- Set the variable `ADSIEVE_DEPLOY_ENABLED` to `true`.
- The backup step reuses the variables and secrets that `backup.yml` uses.

To deploy by hand, run `uv run pywrangler d1 migrations apply adsieve --remote --force`,
then `uv run pywrangler deploy`.

## Checking the server

`GET /health` and `GET /health/ready` answer whether the Worker and the database are up. `GET /v1/stats` is the quick look at what the server holds, with no token:

```bash
curl -sS "$ADSIEVE_URL/v1/stats" | jq '{patterns, sponsors, shows, contributors, active_users, latest_change, version}'
```

- `version` and `contract_version` confirm which build is live after a deploy.
- `patterns`, `by_tier` and `by_category` are the totals clients can sync. A sudden drop can come from removals, a takedown or a ban with `purge`.
- `contributors` is the number of distinct submitters with an active pattern, the seed import excluded. It falls when a ban with `purge` or a removal takes a submitter's last active pattern.
- `active_users` is the number of distinct submitters that ever had a submission on record or cast a vote, the seed import excluded. Removals do not lower it. A hidden pattern or a vote stored hidden does not count. A ban with `purge` hides the submitter's active patterns, so `active_users` falls with `contributors`. It stays level when the submitter has a removed or archived pattern or an earlier vote. A fall is therefore a trace that a purge ran. Hidden rows are deleted after the retention period, and withdrawing a vote deletes it, so "ever" has those two limits.
- `added_per_day` shows the last 7 UTC days, oldest first. A run of zeros on a busy network can mean submissions are failing or refused.
- `latest_change.seq` and `at` are the head of the change log, the cursor a full sync ends on.
- The answer is cached for 300 s, so a change shows within five minutes.

Measured CPU, once, on CPython with SQLite over a synthetic catalog of 2,000 patterns and 500 sponsors (median of 200 runs, native Python, not the Worker): `GET /v1/sponsors` 5.91 ms, `GET /v1/stats` 2.58 ms, `GET /v1/quota` 0.01 ms. The free tier allows 10 ms of CPU per request and Workers Python is slower than this run, so the numbers are a floor. The sponsor list is the heaviest, and its 300 s cache keeps most requests off the database. A caller can read its own daily allowance with `GET /v1/quota`; see [API > Quota](api.md#quota).

## Cron triggers

`wrangler.toml` registers three cron triggers for the cleanup and repair tasks
in `backend/app/services/maintenance.py`.

The tasks and their schedules are listed in [Jobs > Worker cron tasks](../jobs/README.md#worker-cron-tasks).

## Jobs outside the Worker

Backup, the public mirror, dedupe and the Podcast Index scope refresh run as GitHub Actions workflows. Each is described in [jobs/README.md](../jobs/README.md): [backup and restore](../jobs/README.md#backup-and-restore), [public mirror](../jobs/README.md#public-mirror) and [dedupe and refresh](../jobs/README.md#dedupe-and-refresh). Schema changes and seed data are in [migrations/README.md](../migrations/README.md).

## Secrets and variables

| Name | Where | Used by |
|---|---|---|
| `ADMIN_TOKEN` | Worker secret | The `/admin` routes ([admin API](admin-api.md)) |
| `IP_HASH_SECRET` | Worker secret | Hashing client addresses |
| `WEBHOOK_URL`, `WEBHOOK_SECRET` | Worker secrets, optional | Maintainer notifications |
| `CLOUDFLARE_DEPLOY_TOKEN` | Repository secret | The `deploy` job, including the rollback |
| `ADSIEVE_URL`, `ADSIEVE_DEPLOY_ENABLED` | Repository variables | The `deploy` job and the scheduled jobs |
| `ADSIEVE_ADMIN_TOKEN` | Repository secret | The mirror, dedupe and refresh jobs |

The backup, mirror, dedupe and refresh settings are in the table at the top of [jobs/README.md](../jobs/README.md).

[Back to the README](../README.md)
