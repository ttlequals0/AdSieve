# Development

How the code is laid out and how to run it locally. The commands to install, check and start the server are in the [README](../README.md#development).
Deploying is in [operations.md](operations.md), and the version rules are at the end of this page.

AdSieve is a Python [FastAPI](https://fastapi.tiangolo.com/) app that runs as
a Cloudflare Worker with a D1 database, within the free tier. The server
address is meant to be a setting in MinusPod, so anyone can run their own.

The layout follows
[python-webapp-template](https://github.com/ttlequals0/python-webapp-template):

```
backend/
  entry.py        Worker entry point
  app/            FastAPI app: api/, core/, models/, services/, utils/
migrations/       SQL files for D1
contract/         Client and admin OpenAPI documents and fixtures
tests/            pytest suite and shared-rules vectors
jobs/             scheduled jobs that run outside the Worker
docs/
```

If the dev server cannot bind `localhost`, add `--ip 127.0.0.1`. With the
server running, `uv run python scripts/replay_fixtures.py http://127.0.0.1:8787`
sends every contract fixture to it and compares the answers, and
`scripts/replay_races.py` fires concurrent writes and checks the database
afterwards. Both write to the local D1 only. Set `EDGE_CACHE=off` in `.dev.vars` for
the replay, or cached reads hide the state each fixture sets up.

## Worker smoke test

`uv run python scripts/smoke_worker.py` runs the Worker bundle under
`pywrangler dev` on a free local port, with a temporary local D1 database and
generated throwaway secrets (prefixed `smoke-` and masked in the log tail). It checks the health, read and admin routes, then replays
the contract fixtures. It took 3 minutes 37 seconds on a developer machine, most of it the replay;
`--no-replay` skips the replay and took 15 seconds with the packages already resolved. It does not touch your
`.dev.vars` or `.wrangler/state`, needs no Cloudflare credentials, and exits
non-zero with the dev server log tail when a check fails. `pywrangler` resolves
the Worker's packages from `pyproject.toml` for the Pyodide runtime, not from
`uv.lock`, so run it after any dependency change. CI runs `uv run pywrangler sync --force`
first and checks the resulting `pylock.toml` again in the `lock` job. To compare two locks by hand, run
`uv run python scripts/compare_lock.py <tested-lock> <synced-lock>`.

The app serves `/health`, `/health/ready`, the `/v1` routes and the `/admin`
routes. Secrets for local runs go in `.dev.vars`: `IP_HASH_SECRET` and
`ADMIN_TOKEN` (32 characters or more), and optionally `WEBHOOK_URL` and
`WEBHOOK_SECRET`. A write needs the `CF-Connecting-IP` header, which Cloudflare
sets; add it by hand when you call a local server with curl.

On a Worker, variables and secrets arrive on the `env` object, not in
`os.environ`, so the app reads its settings from there. When `ENVIRONMENT` is
`production`, or a Worker has none set, `/docs`, `/redoc` and `/openapi.json`
answer 404.

## Contract and reference pages

The contract documents and the readable reference pages are generated, never
edited by hand. After you change a route or a model, regenerate, then edit the
fixtures and bump the version of the document the route is in:

```bash
uv run python scripts/generate_openapi.py          # contract/openapi.json and contract/admin-openapi.json
uv run python scripts/generate_api_reference.py    # docs/api-reference.md and docs/admin-api-reference.md
```

Add `--check` to either script to fail when its output is out of date.
`scripts/run_ci_checks.sh` and the tests run both checks.

## Versioning

The server version is semver for the deployed Worker and jobs. A patch is a
fix, a minor is new behavior or a contract change, and a major is a breaking
contract change after 1.0. It lives in `backend/app/version.py`, inside the
Worker bundle, and `pyproject.toml` must match; a test checks it. `/health`
reports it. `CONTRACT_VERSION` is semver for the client contract alone and moves
on any change to `openapi.json` or the client fixtures. `ADMIN_CONTRACT_VERSION`
is semver for the admin contract and moves on any change to `admin-openapi.json`
or the admin fixtures; only the client version is reported and checked, so an
admin change never pauses a client. A contract minor bump is always
additive at every major and a breaking change bumps the major. Every contract
bump implies at least a server minor bump. `CHANGELOG.md` lists each release, and
`scripts/publish_release.sh <version>` tags it from main.

[Back to the README](../README.md)
