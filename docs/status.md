# Implementation status

What is built, where it lives and what is still open, as of server version 0.7.1, client contract 0.19.0 and admin contract 0.5.0.
Decisions and their reasons are in [design.md](design.md); terms are in the [glossary](glossary.md).

The server is deployed at `adsieve.minuspod.app` on the Cloudflare free tier (Worker, D1 database, custom domain; `workers.dev` and preview URLs are off). Releases are tagged from main: 0.1.0 (first deployed version), 0.2.0, 0.2.2, 0.3.0, 0.4.1, 0.4.2 and 0.6.0. Version 0.7.0 is deployed and gets no tag; 0.7.1 is in an open pull request and is tagged after it merges. See [CHANGELOG.md](../CHANGELOG.md).

## Server

| Area | Implemented | Where | Since | Not yet built |
|---|---|---|---|---|
| Health and version | `/health` and `/health/ready` report the server `version` and `contract_version` | `backend/app/api/health.py` | 0.2.0 | |
| Read API | Changes feed by cursor (100 per page, 410 `cursor_expired` below the compaction floor), show lookup by hash prefix (200 patterns per show, 2,000 per answer), ad scopes, sponsor list (at most 2,000 sponsors, 20 aliases each) and network stats (one total each of shows, contributors and active users, nothing per show or per submitter). Edge cache: 300 s for the first page of a full sync, shows, ad scopes, sponsors and stats, 60 s for a delta | `GET /v1/changes`, `GET /v1/shows/{prefix}`, `GET /v1/ad-scopes`, `GET /v1/sponsors`, `GET /v1/stats`; `backend/app/api/v1/`, `backend/app/services/catalog.py` | 0.1.0, show caps 0.2.1 and 0.2.2, sponsors and stats 0.6.0, active users 0.7.0 | Cloudflare documents the Cache API as working on custom domains only, so reads on `workers.dev` always reach D1 |
| Submission | One pattern per request with the content gates, duplicate and variant-link handling, `dropped_variants` in the answer, a 16 KB body cap and unknown fields refused | `POST /v1/patterns`; `backend/app/services/gates.py`, `submit.py`, `variants.py` | 0.1.0, PII scan of sponsor names 0.2.1 | The 16 KB cap is provisional until real payload sizes are measured |
| Variant cap | A published pattern holds at most 5 distinct variants per side. The submission gate uses `collapse_duplicates`, and the seed import and the scheduled repair use `capped`. The repair touches every pattern that still holds text (strike-removed, admin-removed and shadowbanned ones too, never a taken-down one), saves each original list in `pattern_variant_overflow` for `hidden_retention_days` (90 by default), and does nothing once the catalog is clean | `backend/app/utils/variant_rules.py`, `backend/app/services/maintenance.py`; `maxItems: 5` in the contract | 0.3.0 | |
| Votes and strikes | Up and down votes, counted strikes (one per network, three remove a pattern), withdrawal by the submitter, locked restored patterns | `POST /v1/patterns/{community_id}/vote`; `backend/app/services/voting.py`, `strikes.py` | 0.1.0, withdrawal oracle closed 0.2.1 | |
| Abuse limits | Daily caps per submitter and per network (`settings` table, changeable without a deploy), 1000 attempts per network per day, 429 with `Retry-After`, shadowban answers that look normal. `GET /v1/quota` shows a caller its caps, use and room left, read only and never cached | `backend/app/services/rate_limits.py`, `shadowban.py`, `limits.py`; `GET /v1/quota` in `backend/app/api/v1/quota.py` | 0.1.0, quota 0.6.0 | |
| Moderation | Admin list, remove, restore, lock, unlock, link, correct (sponsor or category of a published pattern), takedown (text erased, hash kept), submitter list and detail, shadowban of an instance or an IP hash, show archive, ad scope actions. Maintainer webhook notifications. Takedown requests come in through a public issue form | `/admin/*`; `backend/app/api/admin/`, `backend/app/services/moderation.py`, `notifications.py` | 0.1.0, correct 0.6.0 | |
| Ad scopes | 16 networks and 10 ad platforms seeded from MinusPod's lists, admin actions to publish and change them | `migrations/0004_seed_ad_scopes.sql`, `GET /v1/ad-scopes`, `/admin/ad-scopes` | 0.1.0, publish time fixed 0.2.0 | |
| Seed import | The 197 bundled patterns import as SQL with the language stated; safe to repeat; variants capped at 5 per side with each loss reported | `scripts/import_seed_patterns.py` | 0.1.0, cap 0.3.0 | The script reads `patterns/community/`, which MinusPod removed, so a rerun needs a checkout at the older pinned commit |
| Cron cleanup | Hourly purge of hidden patterns and hidden votes past 90 days (a deleted removal raises the changes floor), hourly purge of old rate counters, variant cap repair every six hours | `backend/app/services/maintenance.py`, `wrangler.toml` | 0.1.0, repair 0.3.0 | |
| Jobs outside the Worker | Daily database backup to a private B2 bucket, daily catalog mirror to the `data` branch, daily dedupe, weekly Podcast Index scope refresh. The workflows are enabled and the backup, mirror and dedupe have run | `jobs/`, `.github/workflows/` | 0.1.0 | The scope refresh failed on 2026-12-06 (fixed in 0.5.1) and completed its first report-only run on 2026-12-09. `SCOPE_MINIMUM`, `NETWORK_GROUPING` and `REFRESH_APPLY` are unset, so it changes nothing. The Podcast Index file had no publisher tag or owner email, so those groupings have no data |
| Deploy | A push to main, after CI, a local Worker smoke test and a lock check, records the live Worker version, backs up the database, applies pending migrations, deploys the Worker and checks `/health` reports the new version. A failed check rolls the Worker back to the version recorded before the deploy. Enabled | `.github/workflows/main.yml`, `scripts/check_deploy_health.py`, `scripts/smoke_worker.py`, `scripts/compare_lock.py`, `scripts/deploy_rollback.py` | 0.2.0 | The rollback has not run against Cloudflare |
| Observability | App log lines kept, per-request invocation logs off (no stored headers or client addresses), traces off | `wrangler.toml` | 0.2.2 | |
| Contract | Two generated documents with request and response fixtures for every route: `contract/openapi.json` for the routes a client calls (tested in both repositories, version 0.19.0) and `contract/admin-openapi.json` for the `/admin` routes (version 0.5.0, tested here). Readable pages are generated from both | `contract/`, `docs/api-reference.md`, `docs/admin-api-reference.md`, `tests/test_contract.py` | 0.1.0 | |
| Repository rules | The default branch is protected by a ruleset: no deletion, no force push, a pull request is required and the check `Lint, types and tests` must pass | GitHub repository ruleset `default` | | |
| Migrations | 0001 to 0010, additive, applied before the new Worker code | `migrations/` | 0.1.0 | |

Not built on the server: platform candidates for the scope refresh. `jobs/platform-candidates.json` is empty.

## CPU time

Measured on CPython 3.14 with SQLite on a developer machine, not on the Worker:

| Query | Median of 200 runs |
|---|---|
| `GET /admin/submitters`, unfiltered | about 1.2 ms |
| `GET /admin/submitters` with `shadowbanned=true` | about 1.5 ms |

That is a page of 200 over 2,000 submitters, 20,000 patterns and 50,000 votes: the query and JSON encoding in `scripts/bench_submitters.py`. The public reads were measured once over a synthetic catalog of 2,000 patterns and 500 sponsors, native CPython again: `GET /v1/sponsors` 5.91 ms (58,574 bytes), `GET /v1/stats` 2.58 ms, `GET /v1/quota` 0.01 ms. Workers Python is slower, so these are a floor. The sponsor list is cached for 300 s.

The figures above are local benchmarks. On the deployed Worker, CPU time was measured on 2026-12-09 with `pywrangler tail`: three requests to each read route at version 0.7.0. It was 10 to 159 ms a request, and `/health` took 56, 76 and 102 ms. On every route at least two of the three ran over the 10 ms free-tier figure, and every request answered 200. Cloudflare documents some tolerance for a Worker that runs over and gives no amount. Its pages do not say whether the tail figure includes loading the Python snapshot. Decided 2026-12-09: the overrun is an accepted risk while AdSieve is in beta. Workers Paid or a CPU reduction is revisited before general release.

## MinusPod app

The app work is in the MinusPod repository. [minuspod-app-steps-1-2.md](minuspod-app-steps-1-2.md) lists the items of steps 1 and 2.

| Build step | Status | MinusPod version |
|---|---|---|
| 1. App fixes that help today (readiness view in place of the pull request path, languages, safety of shared data, readiness checks, matching performance) | Shipped | 2.103.x, through 2.103.5 |
| 2. App groundwork for sharing (tier carried through, ad platform scope, platform lists in tables, upstream show guid, sponsor-name review in Pattern Cleanup) | Shipped | 2.104.0, with sharing tiers, sync guards, the sync history and the switch to stop matching AdSieve patterns. Syncing from the bundled community set ended there |
| 4. Sync against the server (consent prompt and settings, cursor sync with category and language filters, show lookups, contract version check, System health row) | Shipped | 2.104.1 |
| 5. Submit (queue with variants) | Shipped | 2.104.1 |
| 6. Votes (queue) | Shipped | 2.104.1 |
| 7. Cutover (the AdSieve documentation page, and removal of the bundled `patterns/community/` files, their index and the tool that built it) | Shipped | 2.104.1 |
