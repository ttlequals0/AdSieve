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
contract/         OpenAPI document and fixtures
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

The app serves `/health`, `/health/ready`, the `/v1` routes and the `/admin`
routes. Secrets for local runs go in `.dev.vars`: `IP_HASH_SECRET` and
`ADMIN_TOKEN` (32 characters or more), and optionally `WEBHOOK_URL` and
`WEBHOOK_SECRET`. A write needs the `CF-Connecting-IP` header, which Cloudflare
sets; add it by hand when you call a local server with curl.

On a Worker, variables and secrets arrive on the `env` object, not in
`os.environ`, so the app reads its settings from there. When `ENVIRONMENT` is
`production`, or a Worker has none set, `/docs`, `/redoc` and `/openapi.json`
answer 404.

## Versioning

The server version is semver for the deployed Worker and jobs. A patch is a
fix, a minor is new behavior or a contract change, and a major is a breaking
contract change after 1.0. It lives in `backend/app/version.py`, inside the
Worker bundle, and `pyproject.toml` must match; a test checks it. `/health`
reports it. `CONTRACT_VERSION` is semver for the API contract alone and moves
on any change to `openapi.json` or the fixtures. Below 1.0 a client-breaking
change bumps the contract minor, and every contract bump implies at least a
server minor bump. `CHANGELOG.md` lists each release, and
`scripts/publish_release.sh <version>` tags it from main.

[Back to the README](../README.md)
