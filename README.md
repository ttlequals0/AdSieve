<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo-dark.svg">
    <img src="assets/logo.svg" alt="AdSieve" width="440">
  </picture>
</p>

# AdSieve

AdSieve is the community pattern server for
[MinusPod](https://github.com/ttlequals0/MinusPod), a self-hosted tool that
removes ads from podcasts.

MinusPod learns text patterns for ads it has seen, so a repeat ad is caught
without asking an LLM again. AdSieve lets instances share those patterns. One
person confirms an ad read, and every instance that opts in recognizes it.

**Status: early, deployed.** The server runs on Cloudflare's free tier and
MinusPod has shipped the client since 2.104.1. [docs/status.md](docs/status.md) lists what
is built and what is not, with the version each piece arrived in.

The public read and write routes are in the [API](docs/api.md) doc. To run your own server, see [Development](docs/development.md) and [Operations](docs/operations.md). Votes and operator actions are in [Moderation](docs/moderation.md). To ask for a pattern to be removed, use the [takedown request form](https://github.com/ttlequals0/AdSieve/issues/new?template=takedown-request.yml) described in [Privacy and retention](docs/privacy.md).

## Documentation

| Doc | What it covers |
|---|---|
| [How it works](docs/how-it-works.md) | The submit, publish, sync and vote flow, and the four tiers |
| [API](docs/api.md) | The public routes, the edge cache and the write limits |
| [API reference](docs/api-reference.md) | Every public route, parameter, response and schema, generated from the contract |
| [Admin API](docs/admin-api.md) | The `/admin` routes with curl requests and responses |
| [Admin API reference](docs/admin-api-reference.md) | Every `/admin` route, parameter, response and schema, generated from the admin contract |
| [Moderation](docs/moderation.md) | What votes do on their own and what an operator can do |
| [Privacy and retention](docs/privacy.md) | What the server stores, for how long, and takedown requests |
| [Development](docs/development.md) | Layout, local settings, and the versioning rules |
| [Operations](docs/operations.md) | Deploy, cron triggers, jobs, and the names of the secrets |
| [Implementation status](docs/status.md) | What is built, where, since which version, and what is not |
| [Design](docs/design.md) | Every decision and the reason for it, the data model, the API, and the build order |
| [Glossary](docs/glossary.md) | The terms used in the server docs, the API and the admin tooling, in plain words |
| [Contract](contract/README.md) | The client and admin OpenAPI documents, the fixtures shared with MinusPod, and the contract version check |
| [Scheduled jobs](jobs/README.md) | Backup and restore, the public mirror, dedupe, the scope refresh and the Worker cron tasks |
| [Migrations](migrations/README.md) | The D1 schema files, seed data and deploy order |
| [MinusPod app work, steps 1 and 2](docs/minuspod-app-steps-1-2.md) | The app-side fixes and groundwork that come before the server |
| [Changelog](CHANGELOG.md) | Each release |

## Development

The code layout, local settings and versioning rules are in
[docs/development.md](docs/development.md); deploying is in
[docs/operations.md](docs/operations.md).

Requirements: Python 3.14 or newer, [uv](https://docs.astral.sh/uv/) 0.13.4 or newer, and Node.js
for Wrangler. `pywrangler deploy` needs that uv version, so `pyproject.toml`
sets `required-version` and an older uv stops with a clear error.

```bash
uv sync                      # install dependencies
./scripts/run_ci_checks.sh   # ruff, black, mypy, pytest
cp .dev.vars.example .dev.vars
uv run pywrangler d1 migrations apply adsieve --local
uv run pywrangler dev        # run locally on http://localhost:8787
```

## License

[MIT](LICENSE).
