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

**Status: early, deployed.** The server runs on Cloudflare's free tier and MinusPod has shipped the client since 2.104.1. [docs/status.md](docs/status.md) lists what is built.

- API: the public routes are in the [API](docs/api.md) doc.
- Self-hosting: see [Development](docs/development.md) and [Operations](docs/operations.md).
- Moderation: votes and operator actions are in [Moderation](docs/moderation.md).
- Takedown: to ask for a pattern to be removed, use the [takedown request form](https://github.com/ttlequals0/AdSieve/issues/new?template=takedown-request.yml), described in [Privacy and retention](docs/privacy.md).

## Documentation

| Doc | What it covers |
|---|---|
| [How it works](docs/how-it-works.md) | Submit, publish, sync and vote flow; the four tiers |
| [API](docs/api.md) | Public routes, cache lifetimes, write limits |
| [API reference](docs/api-reference.md) | Every public route and schema, generated |
| [Admin API](docs/admin-api.md) | The `/admin` routes with curl examples |
| [Admin API reference](docs/admin-api-reference.md) | Every `/admin` route and schema, generated |
| [Moderation](docs/moderation.md) | What votes do and what an operator can do |
| [Privacy and retention](docs/privacy.md) | What the server stores, for how long; takedowns |
| [Development](docs/development.md) | Layout, local settings, versioning |
| [Operations](docs/operations.md) | Deploy, cron triggers, jobs, secret names |
| [Implementation status](docs/status.md) | What is built, since which version |
| [Design](docs/design.md) | Every decision and its reason, the data model, the build order |
| [Glossary](docs/glossary.md) | Terms used in the docs, API and admin tooling |
| [Contract](contract/README.md) | Client and admin OpenAPI documents, shared fixtures, version check |
| [Scheduled jobs](jobs/README.md) | Backup, mirror, dedupe, scope refresh, Worker cron tasks |
| [Migrations](migrations/README.md) | D1 schema files, seed data, deploy order |
| [MinusPod app work, steps 1 and 2](docs/minuspod-app-steps-1-2.md) | App-side work that comes before the server |
| [Changelog](CHANGELOG.md) | Each release |

## Development

Requirements: Python 3.14 or newer, [uv](https://docs.astral.sh/uv/) 0.13.4 or newer, and Node.js for Wrangler. Layout and versioning are in [docs/development.md](docs/development.md).

```bash
uv sync                      # install dependencies
./scripts/run_ci_checks.sh   # ruff, black, mypy, pytest
cp .dev.vars.example .dev.vars
uv run pywrangler d1 migrations apply adsieve --local
uv run pywrangler dev        # run locally on http://localhost:8787
```

## License

[MIT](LICENSE).
