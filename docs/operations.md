# Operations

How the server is deployed and kept running: the deploy workflow, the migrations that go with it, the cron triggers, and the jobs that run outside the Worker.
Secrets are named here and never shown. The detail lives in [jobs/README.md](../jobs/README.md) and [migrations/README.md](../migrations/README.md); this page does not repeat it.

## Contents

- [Deploy](#deploy)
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
`true`. Migrations run before the new code, so each one must stay compatible
with the Worker already running. [migrations/README.md](../migrations/README.md)
has the steps and that rule.

One-time setup for the deploy job:
- Create the secret `CLOUDFLARE_DEPLOY_TOKEN`: an API token with Workers Scripts edit and D1 edit.
- Set the variable `ADSIEVE_URL` to the Worker's `https://` address, with no path.
- Set the variable `ADSIEVE_DEPLOY_ENABLED` to `true`.
- The backup step reuses the variables and secrets that `backup.yml` uses.

To deploy by hand, run `uv run pywrangler d1 migrations apply adsieve --remote --force`,
then `uv run pywrangler deploy`.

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
| `CLOUDFLARE_DEPLOY_TOKEN` | Repository secret | The `deploy` job |
| `ADSIEVE_URL`, `ADSIEVE_DEPLOY_ENABLED` | Repository variables | The `deploy` job and the scheduled jobs |
| `ADSIEVE_ADMIN_TOKEN` | Repository secret | The mirror, dedupe and refresh jobs |

The backup, mirror, dedupe and refresh settings are in the table at the top of [jobs/README.md](../jobs/README.md).

[Back to the README](../README.md)
