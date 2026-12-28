# Changelog

All notable changes to the server are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/). The API contract
has its own version, in `contract/README.md`.

## [0.7.2] - 2026-12-28

### Changed

- The sponsor list is now read in one pass through a dedicated index and grouped in the Worker. This reduces the database rows read per uncached request to roughly the number of listed sponsor patterns.

## [0.7.1] - 2026-12-09

### Changed

- A sponsor name made only of common words is now refused behind any two-letter country suffix and a longer list of generic ones. Only eight suffixes were checked before.
- CI now compares the shared rules module, its test vectors, and the seed list with a current MinusPod checkout, and fails when the checkout is missing.
- Error responses from the framework's defaults, such as 405, are JSON with `X-Content-Type-Options: nosniff`.
- Documentation corrections: the edge cache lifetimes, the vote and sync rules, the release list, and the status page.
- The 16 KB request cap remains. On 2026-12-09, 322 submission bodies from one live instance were 0.57 to 3.29 KB (median 1.27 KB, 95th percentile 2.12 KB, 99th percentile 2.82 KB), and the largest local pattern was 3.86 KB.
- CPU time is now measured on the deployed Worker and recorded in the status page: 10 to 159 ms per request against the 10 ms free-tier figure.
- The 405 response is now in both OpenAPI documents, declared once on the app, as `ErrorResponse` with an `Allow` header. The client contract is 0.19.0 and the admin contract is 0.5.0, both minor bumps for the added response. An instance on an older MinusPod release that compares the minor exactly pauses votes and submissions until it upgrades.

## [0.7.0] - 2026-12-07

### Added

- `GET /v1/stats` returns `active_users`, the number of submitters that have taken part. A submitter counts once if it has a pattern in any status but `hidden`, removed and archived ones included, or a vote that was not stored hidden. The seed import is not counted. A write stored under a shadowban never counts, and a ban with purge can lower the total by hiding a submitter's active patterns. `contributors` is unchanged: submitters with an active pattern now.
- The glossary defines Contributor and Active user alongside Submitter.
- Migration 0010 adds a partial index on `votes (submitter_id) WHERE hidden = 0` for the `active_users` count. It changes no data.

### Changed

- The client contract is 0.18.0, a minor bump for the added field. Clients that accept newer minors continue to write.

## [0.6.0] - 2026-12-07

### Added

- `GET /v1/sponsors` lists the sponsors that have a pattern a client can sync, so an instance can treat a sponsor that another contributor already had accepted as known. Each entry contains the display name (the seed list's spelling when the name is on it), up to 20 aliases, a pattern count, and a `seed` flag. It returns at most 2,000 sponsors and is cached for 300 s.
- `GET /v1/stats` returns network totals: patterns by tier and category, sponsors, shows with an active show-tier pattern, contributors, patterns added per day over the last 7 days, the change log head, and the versions. Contributors are the distinct submitters with at least one active pattern, show tier included, and the seed import excluded. It is cached for 300 s and includes no submitter ID, address, or instance figure.
- `GET /v1/quota` tells a caller how many submissions, votes, and attempts it has left today, per submitter and per IP hash, and when the counters reset at UTC midnight. It counts nothing, stores nothing, and is never cached.
- `POST /admin/patterns/{community_id}/correct` fixes the sponsor or category of a published pattern under the submission rules. Syncing instances receive the change. It refuses a hidden or removed pattern, a sponsor change on a linked pattern, and a sponsor that makes the text a duplicate of another pattern. It does not rewrite the spelling to the seed list, and a lock does not block it.

### Changed

- The client contract is 0.17.0 and the admin contract is 0.4.0. An instance on an older MinusPod release that compares the minor exactly continues to receive patterns but pauses votes and submissions until it upgrades.
- Contract versioning rule: a minor bump is always additive at every major, including below 1.0, and any breaking change bumps the major, so the first breaking change to the client contract makes it 1.0.0. A MinusPod client pauses writes only when the server's major differs or its minor is lower than the pinned one.

## [0.5.1] - 2026-12-06

### Fixed

- The weekly Podcast Index refresh failed with 403 Forbidden because the dump download sent the default `python-httpx` User-Agent, which Podcast Index rejects. The jobs now identify themselves as `AdSieve/<version> (+https://github.com/ttlequals0/AdSieve)`, built from the server version. The admin API client sends the same header.
- A failed dump download now reports the HTTP status and the response body, where the server explains the cause, rather than a bare status line.

## [0.5.0] - 2026-12-05

### Removed

- Sponsor tags are gone. Tier scoping (show, network, ad platform, or all) already determines where a pattern applies, and a text or audio match is already specific to the ad. A submission to the all tier no longer requires a tag.
- `sponsor_tags` is no longer accepted on a submission or returned on a pattern, and `vocabulary_version` is no longer returned by the changes feed. The `tags` gate code is gone. A request that still includes `sponsor_tags` is refused as an unknown field with 422 `shape_invalid`.

### Changed

- The client contract is 0.16.0 and the admin contract is 0.3.0, because both lose `sponsor_tags`. An instance on an older client contract continues to receive patterns but pauses votes and submissions until it upgrades.
- The `patterns.sponsor_tags` column and the `vocabulary_version` setting remain in the database, unused. No migration runs and no data is lost.
- The vendored seed list contains only sponsor names and aliases. `scripts/vendor_seed_data.py` no longer reads the tag columns or the vocabulary file.

## [0.4.2] - 2026-12-04

### Added

- A `smoke` CI job runs the Worker locally under `pywrangler dev` on every pull request and push to main, with a local D1 database. It checks `/health`, `/health/ready`, a database read, a 401 on an admin route, and the contract fixtures, and the deploy job waits for it. The 0.4.0 failure, a package pair that works on CPython and fails in the Worker, would have stopped here.
- A `Worker lock check` CI job also runs on every pull request and push to main. It syncs the Worker packages again on a fresh runner and compares the result with the `pylock.toml` the smoke test ran. A difference fails the job and names the packages. The deploy job waits for it and bundles the Worker from that lock.
- The deploy job records the live Worker version before it backs up or migrates. If it cannot read the deployment, it fails with a message that indicates nothing in production changed and where the deploy token requirements are listed. Wrangler output in that message is redacted.
- A failed post-deploy health check rolls the Worker back to the version that was live before the deploy and checks that it returns the earlier version. The job still ends as failed. Migrations are not rolled back.

### Fixed

- `/health` and `/health/ready` now send `Cache-Control: no-store` and `X-Content-Type-Options: nosniff`, like every other route, on both the 200 and the 503 response. The response bodies are unchanged.
- `scripts/replay_fixtures.py` stopped on the health fixtures because it tried to seed ad scope data for them. It now replays them against the running version and environment, skips the one that requires an unreachable database, and takes `--persist-to` to use a chosen local D1 directory.

## [0.4.1] - 2026-12-04

### Fixed

- The Worker responds again. The 0.4.0 deploy bundled a newer FastAPI and OpenTelemetry API than the lock file names. The two did not work together, so every request failed with a 500. `pyproject.toml` now pins both to the locked versions, and a test fails when a pin and the lock disagree.

## [0.4.0] - 2026-12-04

### Added

- `GET /admin/submitters` lists every submitter in `public_id` order, 50 per page and at most 200. Each row includes the count of their patterns in each status, their vote count, and whether and since when they are shadowbanned. Add `shadowbanned=true` to see only banned submitters. The reserved seed submitter is listed with its role. The list contains no network hash and no instance ID. Migration 0009 adds an index on `submitters (shadowbanned, public_id)` so the `shadowbanned` filter reads only the matching rows.
- Two readable reference pages, [docs/api-reference.md](docs/api-reference.md) and [docs/admin-api-reference.md](docs/admin-api-reference.md), generated from the contract documents. A check fails when either is out of date.

### Changed

- The contract is split in two. `contract/openapi.json` contains the routes a MinusPod instance calls, and the new `contract/admin-openapi.json` contains the `/admin` routes. The client contract is now 0.15.2, a patch: no route, field, or meaning a client sees changed. The admin contract starts at 0.1.0 and is 0.2.0 with the new route. An admin change no longer moves the version a client pins, so it cannot pause a client.
- The fixture index is split the same way: `contract/fixtures/index.json` lists the client fixtures and `contract/fixtures/admin-index.json` the admin fixtures. The fixture files remain where they were.

## [0.3.0] - 2026-12-03

### Fixed

- The seed import retains at most 5 distinct variants per side, the same limit a submission receives. For each pattern and side it reports how many exact copies it collapsed and how many variants the limit cut. Four seeded patterns contained 6 to 8 variants on a single side, and MinusPod 2.104.1 skips a pattern with more than 5, so those four did not import there.
- A repair task caps those patterns in the catalog. It runs every six hours and touches every pattern that still holds text, whatever its state. Patterns removed by strikes or an admin, and shadowbanned ones, are repaired as well. A taken-down pattern is never touched. It retains the first 5 distinct variants of a side, saves the original list in the new table `pattern_variant_overflow` first, and writes only when the pattern still holds the text it read. A pattern in the changes feed is logged again, so a client that already skipped it receives it. A show-tier pattern is not in that feed, so clients receive the repaired version at their next show lookup. The saved list is deleted after the same number of days as hidden patterns (90 by default), and a takedown or the retention purge deletes it with the pattern. The repair does nothing once no row is over the limit.

### Changed

- `intro_variants` and `outro_variants` on a published pattern are limited to 5 items in the contract, now 0.15.1. A pattern that already met the limit looks the same, and clients on contract 0.15.0 continue to work.

## [0.2.2] - 2026-12-03

### Changed

- `GET /v1/shows/{prefix}` returns at most 200 patterns per show and 2,000 in all. Within a show, patterns with fewer counted strikes come first, then the oldest. When a bucket is over the total, every show gives up its lowest-ranked patterns first and the latest shows give up theirs before older shows, so one show cannot push another out. The contract is unchanged.
- The Worker no longer stores per-request invocation logs, so request headers and client addresses are not retained in Workers Logs. The `workers.dev` address and preview URLs are disabled. The app's own log lines are still retained.

## [0.2.1] - 2026-12-03

### Fixed

- A phone number in a sponsor name or alias is now refused by the same check that covers the pattern text. It used to pass and appear in the catalog.
- A shadowbanned submitter who downvotes their own withdrawn pattern twice now receives the same response as everyone else. The second response used to differ.
- `GET /v1/shows/{prefix}` returns at most 2,000 patterns, ordered by show hash, then creation time. A larger bucket is truncated at the end rather than growing without limit. The contract is unchanged.

## [0.2.0] - 2026-12-03

### Added

- `/health` and `/health/ready` return `version` and `contract_version`, so a
  client can tell whether its pinned contract matches the server. The API
  contract is 0.15.0.
- The server version has one source, `backend/app/version.py`, and
  `scripts/publish_release.sh` tags and publishes a release from it.

- A push to main now backs up the database, applies pending migrations,
  deploys the Worker, and checks that `/health` returns the new version. It runs after CI passes, only when the repository variable
  `ADSIEVE_DEPLOY_ENABLED` is `true`, and requires the secret
  `CLOUDFLARE_DEPLOY_TOKEN` and the variable `ADSIEVE_URL`. A migration runs
  before the new Worker code, so it must remain compatible with the Worker
  already running.

### Changed

- A new push to main no longer cancels a CI run that is already running on main.
  Only pull request runs are cancelled by a newer push.
- The public catalog mirror runs daily rather than hourly. Run it by hand after
  a takedown.
- Manual dedupe and scope refresh runs only report unless `apply` is set. A
  scope refresh also requires the `REFRESH_APPLY` variable.

### Fixed

- The seed ad scope lists now include their real publish time. They showed
  `1970-01-01T00:00:00Z` until the first admin scope action.

## [0.1.0] - 2026-12-02

First deployed version.

- Read API: changes feed, shows by hash prefix, and ad scopes, with edge caching.
- Submission with the content gates, duplicate and variant handling, and
  per-submitter and per-IP limits.
- Votes, strikes, and removal after three counted downvotes, with withdrawal by
  the submitter.
- Admin API for patterns, submitters, IP bans, and ad scopes, plus shadowbans
  that look like normal responses.
- Maintainer notifications by webhook.
- Scheduled jobs: database backup, public catalog mirror, dedupe, and Podcast
  Index refresh.
- Cron cleanup of hidden patterns and old rate counters.
