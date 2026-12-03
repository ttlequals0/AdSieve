# Changelog

All notable changes to the server are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/). The API contract
has its own version, in `contract/README.md`.

## [0.2.0] - 2026-12-03

### Added

- `/health` and `/health/ready` report `version` and `contract_version`, so a
  client can tell whether its pinned contract matches the server. The API
  contract is 0.15.0.
- The server version has one source, `backend/app/version.py`, and
  `scripts/publish_release.sh` tags and publishes a release from it.

### Changed

- The public catalog mirror runs daily instead of hourly. Run it by hand after
  a takedown.
- Manual dedupe and scope refresh runs only report unless `apply` is set. A
  scope refresh also needs the `REFRESH_APPLY` variable.

### Fixed

- The seed ad scope lists now carry their real publish time. They showed
  `1970-01-01T00:00:00Z` until the first admin scope action.

## [0.1.0] - 2026-12-02

First deployed version.

- Read API: changes feed, shows by hash prefix and ad scopes, with edge caching.
- Submission with the content gates, duplicate and variant handling, and
  per-submitter and per-IP limits.
- Votes, strikes and removal after three counted downvotes, with withdrawal by
  the submitter.
- Admin API for patterns, submitters, IP bans and ad scopes, plus shadowbans
  that look like normal answers.
- Maintainer notifications by webhook.
- Scheduled jobs: database backup, public catalog mirror, dedupe and Podcast
  Index refresh.
- Cron cleanup of hidden patterns and old rate counters.
