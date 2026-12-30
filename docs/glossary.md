# Glossary

Terms in the server docs, API, and admin tooling, each linked to the docs that cover it. Fields and routes are in `code`. If a term is missing, open an issue.

## Contents

- [A](#a)
- [B](#b)
- [C](#c)
- [D](#d)
- [E](#e)
- [F](#f)
- [G](#g)
- [H](#h)
- [I](#i)
- [L](#l)
- [M](#m)
- [N](#n)
- [O](#o)
- [P](#p)
- [Q](#q)
- [R](#r)
- [S](#s)
- [T](#t)
- [U](#u)
- [V](#v)
- [W](#w)

## A

**Active user** - A submitter with an accepted submission on record or a vote cast, ever. That means any pattern of theirs in a status other than `hidden`, or any vote not stored hidden. The seed importer is excluded. It is the `active_users` total in `GET /v1/stats`, and one submitter counts once however much it did. A removed or archived pattern still counts; a write stored hidden under a shadowban does not. A shadowban alone leaves the total unchanged, but a ban with purge can lower it, so a fall is a public trace that a purge happened. Hidden rows are deleted after the retention period, and withdrawing a vote deletes it, so "ever" has those two limits. See [Submitter](#s) and [Contributor](#c). [API > Stats](api.md#stats) [Design > Network stats](design.md#decision-network-stats)

**Ad platform** - An ad-insertion service such as Acast or Megaphone. A pattern at the `ad_platform` tier names one in `ad_platform_id` and applies only to feeds on that platform. The published list is `ad_platforms` in `GET /v1/ad-scopes`, seeded with 10 entries. [Design > Ad scopes](design.md#decision-ad-scopes)

**Ad scope** - A published network or ad platform entry with `id`, `name`, `signatures`, `added_in`, and `retired`. The `id` is permanent: lowercase letters, digits, and underscores, never renamed or reused. Served by `GET /v1/ad-scopes`. [Design > Ad scopes](design.md#decision-ad-scopes)

**Ad scope action** - An admin request to `POST /admin/ad-scopes` with `action` (`add`, `approve`, `retire`, or `refresh`), `kind` (`network` or `ad_platform`), and `id`. The response includes the new `ad_scopes_version` and the entry's `state` (`candidate`, `published`, or `retired`). Adding an ad platform publishes it immediately; adding a network creates a candidate that waits for `approve`. [Design > Moderation](design.md#decision-moderation), [Admin API](admin-api.md)

**Ad scopes version** - `ad_scopes_version`, an integer that rises by one when a published list changes. `GET /v1/changes` returns it, so a client fetches `GET /v1/ad-scopes` only when it moves. `published_at` in that response is the time of the last change. [Design > Ad scopes](design.md#decision-ad-scopes)

**Admin API** - The routes under `/admin`, all behind the admin token. They list, remove, restore, lock, and link patterns, archive shows, shadowban submitters and IP hashes, and manage ad scopes. There is no web UI. [Design > Moderation](design.md#decision-moderation)

**Admin lock** - The `locked` flag on a pattern. `POST /admin/patterns/{community_id}/lock` sets it, `DELETE` on the same path clears it, and a restore sets it. Strikes cannot remove a locked pattern: downvotes on it are stored but void. The dedupe job never links a locked pattern. See also [Locked pattern](#l). [Design > Moderation](design.md#decision-moderation)

**Admin token** - The bearer token for `/admin` routes, held as the Worker secret `ADMIN_TOKEN` (at least 32 characters) and sent as `Authorization: Bearer <token>`. It is compared in constant time. A missing or incorrect token is 401 `unauthorized`. Scheduled jobs read it as `ADSIEVE_ADMIN_TOKEN`. [Jobs](../jobs/README.md), [Admin API > Authentication](admin-api.md#authentication)

**Archive (show archive)** - `POST /admin/shows/{show_hash}/archive` with `archived: true` sets a show's active patterns to status `archived`, so they leave the show lookup. `archived: false` resumes only patterns that still pass the stored hash and ban checks. The response includes `show_hash`, `archived`, and `changed`. The scope refresh archives shows with no episode in 12 months. Not the MinusPod app's per-feed Archive mode. [Design > Ad scopes](design.md#decision-ad-scopes)

**Attempts cap** - See [Network daily cap](#n).

## B

**Backup** - A daily export of the D1 database at 03:19 UTC to a private B2 bucket, expired after 30 days. It contains everything, including votes, bans, hidden submissions, and hashed IDs. Runs outside the Worker. [Jobs > Backup and restore](../jobs/README.md#backup-and-restore)

## C

**Canonical hash** - `canonical_hash`, the SHA-256 hex of a pattern's canonical text. With the language and the sponsor key, it determines an exact duplicate. A client may send one, but the server recomputes it, and the response's value is the authoritative one. [Design > Submission](design.md#decision-submission)

**Canonicalization** - `canonicalize_for_dedupe`, the shared rule that turns text into a comparable form: Unicode NFKC, case folded, dates, years, and punctuation dropped, letters and digits of every script kept. For English or an unstated language, it also drops stopwords, weekday and month names, and words like today. See [Stopword mode](#s). [Design > Languages](design.md#decision-languages)

**Catalog** - Every active pattern the server holds. `GET /v1/changes` pages through the all, network, and ad platform tiers; `GET /v1/shows/{prefix}` serves the show tier. The public mirror publishes it as `catalog.json`. [Design > Sync](design.md#decision-sync)

**Category** - `category`, one of seven segment types: `sponsor`, `cross_promo`, `self_promo`, `interaction`, `intro`, `outro`, or `recap`. Absent counts as `sponsor`. `intro`, `outro`, `recap`, and `interaction` have no sponsor and are show tier only; the others require a sponsor named in the text. Gate code `category_rule`. [Design > Submission](design.md#decision-submission)

**Change sequence** - `seq`, the number each change row receives. A client stores `next` from a response as its cursor and passes it as `since`. `since=0` returns every active pattern as upserts. `has_more` is true when another page follows. A page contains at most 100 changes (`limit`, default 100). [Design > Sync](design.md#decision-sync)

**Changes feed** - `GET /v1/changes?since=<seq>&limit=<n>`. It returns `changes` in `seq` order, each an `upsert` (with the entire `pattern`) or a `remove` (with a `reason`), plus `next`, `has_more`, and `ad_scopes_version`. A pattern has one row, replaced by its latest change. The show tier is not in it, and reads include no instance ID. [Design > Sync](design.md#decision-sync)

**Community ID** - `community_id`, the UUID that the server gives each pattern. Clients never send one. Patterns imported from MinusPod's bundled set retain their original IDs. It names the pattern in the vote and admin routes. [Design > Submission](design.md#decision-submission)

**Compaction floor** - `changes_floor`, a `settings` value. A `since` below the floor, or past the end of the log, returns 410 `cursor_expired` with the floor as `oldest_seq`, and the client pages again from `since=0`. The floor rises when the retention purge deletes a removal row. [Design > Sync](design.md#decision-sync)

**Confirm** - An upvote. A duplicate submission counts as one on the existing pattern. An upvote refreshes `last_confirmed_at` at most once every 24 hours per pattern, and upvotes count once per network. See [Vote](#v). [Design > Votes and strikes](design.md#decision-votes-and-strikes)

**Contract** - Two generated documents plus request and response fixtures for every route: the client contract `contract/openapi.json` (the routes a MinusPod instance calls) and the admin contract `contract/admin-openapi.json` (the routes the admin router guards). MinusPod tests against the client contract; the admin contract is tested here. Both are regenerated, never edited by hand. The server refuses unknown request fields; clients ignore unknown response fields. [Contract](../contract/README.md)

**Contract version** - `CONTRACT_VERSION` in `backend/app/models/common.py`, also `info.version` in `openapi.json`, returned as `contract_version` by `GET /health` and `GET /health/ready`. A client continues reading but pauses submissions and votes when it sees a different major than it pinned, or a lower minor. The same major with an equal or newer minor is compatible. Older MinusPod releases compare the minor exactly. The admin contract has its own number, `ADMIN_CONTRACT_VERSION`, which no health route returns and no client checks. [Contract > Checking the contract version](../contract/README.md#checking-the-contract-version)

**Contributor** - A submitter with at least one active pattern now, in any tier, with the seed importer excluded. It is the `contributors` total in `GET /v1/stats`. A submitter whose patterns were all removed, archived, or hidden is not a contributor, though they may be an [active user](#a). See [Submitter](#s). [API > Stats](api.md#stats) [Design > Network stats](design.md#decision-network-stats)

**Correction** - `POST /admin/patterns/{community_id}/correct`, which changes the `sponsor` or `category` of an active or archived pattern after it was published. The new values pass the submission gates, and the sponsor key and `sponsor_match` are recomputed. An active pattern outside the show tier receives an `upsert` change, so syncing instances receive it. A lock does not block it, and the spelling is not rewritten to the seed list. It returns 409 for a hidden or removed pattern, for a sponsor key change on a linked pattern, and when another active or archived pattern already contains the text for that sponsor. [Admin API](admin-api.md#post-adminpatternscommunity_idcorrect) [Moderation](moderation.md)

**Counted strike** - A downvote that counts toward removal: `counted_strikes` on an admin pattern, `counted` on a vote. It counts when its submitter is not shadowbanned, its IP hash is not banned, it is not the owner's own vote, it is not void, and it has the lowest submitter ID among the eligible downvotes from one network. One network therefore gives one strike. Counts are recomputed on every vote, ban, unban, and restore, and strikes never expire. [Design > Votes and strikes](design.md#decision-votes-and-strikes)

**Created** - Submission `result` `created`, HTTP 201. The pattern was published as new, and the response includes its `community_id`. A shadowbanned submitter receives the same response with an ID that is never published. [Design > Submission](design.md#decision-submission)

**Cron cleanup** - Three Worker cron tasks, in UTC: `7 * * * *` the retention purge, `37 * * * *` the rate counter purge, and `47 */6 * * *` the variant cap repair. Each is one bounded batch, so a backlog drains over subsequent runs. The expressions in `wrangler.toml` must match `backend/app/services/maintenance.py`. [Status > Server](status.md#server)

**Cursor** - See [Change sequence](#c).

**cursor_expired** - See [Compaction floor](#c).

## D

**D1** - Cloudflare's SQLite database. The tests run the same SQL on SQLite. A Worker has no interactive transactions, so an atomic write is one batch of statements, and a query binds at most 100 parameters. [Migrations](../migrations/README.md)

**Daily caps** - Per UTC day, a submitter may make 50 submissions and 200 votes, and an IP hash 100 submissions and 400 votes. The settings keys are `cap_submissions_per_submitter`, `cap_votes_per_submitter`, `cap_submissions_per_ip_hash`, and `cap_votes_per_ip_hash`, so a cap changes without a deploy. A write counts against both scopes or neither, and a cap of 0 refuses every write. See [Rate limit](#r). [Design > Abuse limits](design.md#decision-abuse-limits)

**Dedupe job** - A daily job at 04:43 UTC, outside the Worker, that compares active patterns of one sponsor, language, and scope with MinusPod's comparison. At 0.95 similarity, it links a `duplicate`, at 0.75 a `variant`, through `POST /admin/patterns/{community_id}/link`. It retains the older pattern and skips locked rows. [Jobs > Dedupe and refresh](../jobs/README.md#dedupe-and-refresh)

**Downvote** - See [Vote](#v).

**Downvote reason** - `reason` on a downvote, one of `false_positive`, `wrong_sponsor`, `not_an_ad`, `contaminated_text`, or `other`. It is refused with `up` or `undo`. [Design > Votes and strikes](design.md#decision-votes-and-strikes)

**Dropped variants** - `dropped_variants` in every `created`, `variant`, and `duplicate` response: the variants not kept, each with `side` (`intro` or `outro`), `index` in the submitted list, and `reason` (`duplicate`, `too_short`, `no_words`, `too_few_words`, or `no_overlap`). It is empty when nothing was dropped. A dropped variant never refuses the pattern. [Design > Submission](design.md#decision-submission)

**Duplicate** - Submission `result` `duplicate`, HTTP 200. The text has the same canonical hash, language, and sponsor key as an active or archived pattern. Nothing is stored; the submission counts as an upvote on the existing pattern, whose `community_id` is returned. [Design > Submission](design.md#decision-submission)

**duplicate_of** - A stored column that is set when an admin or the dedupe job links a late duplicate (`kind: duplicate` on the link route). It is not returned in any API shape. With `remove_duplicate: true` the duplicate is removed with reason `duplicate` in the same batch, if it is active and unlocked. Both patterns require the same sponsor and language. [Design > Dedupe](design.md#decision-dedupe)

## E

**Edge cache** - The Workers Cache API in front of the public reads: 300 s for the `since=0` page of the changes feed, shows, ad scopes, sponsors, and stats; 60 s for subsequent pages, deltas, and a stale-cursor 410. A cursor ahead of the log, the quota, writes, and admin responses are never cached. It works only on custom domains. `EDGE_CACHE=off` skips it. [API > Cache and write limits](api.md#cache-and-write-limits)

**Error body** - The one error shape: `code` and `message`, plus `reasons` on `rejected`, `kind`, `scope`, `limit`, `retry_at`, and `retry_after` on `rate_limited`, and `oldest_seq` on `cursor_expired`. Non-gate codes: `invalid_request` (400, or 422 outside submission), `invalid_instance_id` (400), `unauthorized` (401), `not_found` (404), `invalid_state` (409), `cursor_expired` (410), `length_required` (411), `payload_too_large` (413), `rejected` (422), `rate_limited` (429), `internal_error` (500), and `unavailable` (503). [Contract > Conventions](../contract/README.md#conventions)

## F

**Full sync** - A changes read from `since=0`: every active pattern as an upsert, paged, with no removals. A client runs one after 410 `cursor_expired` and then reconciles deletes itself. Edge cached for 300 s on the first page. [Design > Sync](design.md#decision-sync)

## G

**Gates** - The ordered content checks a submission passes before it is stored. The server validates and rejects; it never cleans. A failure is 422 `rejected` with one entry in `reasons` per failed gate, each with `code`, `field`, and `message`. Codes: `shape_invalid`, `characters`, `text_length`, `variants`, `duration`, `language`, `category`, `sponsor_name`, `category_rule`, `pii`, `taken_down`, `previously_removed`, `variant_link`, and `tier`. [Design > Submission](design.md#decision-submission)

## H

**Hash prefix** - See [Show hash](#s).

**Health routes** - `GET /health` (no database read; `status`, `environment`, `version`, `contract_version`) and `GET /health/ready` (200 `ready`, or 503 `not_ready` with `database: disconnected`). The deploy checks `/health` for the new version. [Contract > Checking the contract version](../contract/README.md#checking-the-contract-version)

**Hidden pattern** - A pattern with status `hidden`: a write by a shadowbanned submitter or a banned IP hash, stored but not published, not in the changes feed, and not counted. Its own submitter can still vote on it; everyone else receives 404. It is deleted after `hidden_retention_days`. [Design > Moderation](design.md#decision-moderation)

**hidden_retention_days** - A `settings` value, default 90. Hidden patterns and hidden votes older than this are deleted by the retention purge, and saved overflow copies expire after the same time. [Design > Retention and transparency](design.md#decision-retention-and-transparency)

## I

**Instance ID** - A private 64-character lowercase hex ID (32 random bytes) that a MinusPod instance creates and sends on writes in the `X-Instance-ID` header. The server stores only its SHA-256, as the public submitter ID, and never logs the raw value. Reads include none. A missing or malformed one is 400 `invalid_instance_id`. See [Submitter](#s). [Design > Identity](design.md#decision-identity)

**Instance ID hash** - See [Submitter](#s).

**IP ban** - See [Shadowban](#s).

**IP hash** - An HMAC-SHA256 of the client address under the server secret `IP_HASH_SECRET`, taken from the `CF-Connecting-IP` header. IPv4 is used as is, an IPv4-mapped IPv6 address as IPv4, and any other IPv6 address is truncated to its /48 first. It is stored on each write and drives daily caps, one-strike-per-network counting, and IP bans. The raw address is never stored or logged. A write without a valid address is 400 `invalid_request`; a server without the secret returns 503 `unavailable`. [Design > Identity](design.md#decision-identity)

## L

**Language** - `source_language`, required on a submission. The server accepts a tag such as `en`, `yue`, or `pt-BR`, retains the lowercased primary subtag, and checks no code list. Dedupe compares within a single language, and languages written without spaces use character chunks for similarity. Gate code `language`. [Design > Languages](design.md#decision-languages)

**Locked pattern** - See [Admin lock](#a).

## M

**Migration** - A plain SQL file in `migrations/`, applied in name order (0001 to 0011). Migrations are additive and run before the new Worker code on deploy; a destructive change takes two releases, and nothing is rolled back. [Migrations > Deploy order](../migrations/README.md#deploy-order)

**Mirror** - A public copy of the catalog on the `data` branch of the server repository, as `catalog.json` (`format_version`, `generated_at`, `patterns`). It runs daily at 06:23 UTC and replaces the branch with a single root commit. It contains only active patterns, with no writer IDs, IP hashes, or moderation details. After a takedown, run it by hand. [Jobs > Public mirror](../jobs/README.md#public-mirror)

## N

**Network** - A publisher group such as one company's shows. A pattern at the `network` tier names one in `network_id` and applies only to feeds from it. The published list is `networks` in `GET /v1/ad-scopes`, seeded with 16 entries. New networks arrive as candidates from the scope refresh and publish only on an admin `approve`. [Design > Ad scopes](design.md#decision-ad-scopes)

**Network (connection)** - In strikes and caps, a network is a single IP hash: an IPv4 address or an IPv6 /48. One network counts once toward strikes and shares the per-IP-hash caps. Not the publisher sense of [Network](#n). [Design > Identity](design.md#decision-identity)

**Network daily cap** - The per-IP-hash caps of 100 submissions and 400 votes per day, and the attempts cap `cap_attempts_per_ip_hash` of 1000 per day. The attempts cap counts every write request from a network before the gates run, so refused requests count as well, and everyone behind a shared address shares it. Over it: 429 `rate_limited` with `kind: attempts`. See [Daily caps](#d). [Design > Abuse limits](design.md#decision-abuse-limits)

## O

**Overflow table** - `pattern_variant_overflow`, where the variant cap repair saves a pattern's original variant list (`community_id`, `side`, `original`, `repaired_at`) before capping it. The saved copy is deleted after `hidden_retention_days`, by a takedown and by the retention purge. It is not in the API. [Design > Pattern data, mirror and backup](design.md#decision-pattern-data-mirror-and-backup)

## P

**Pattern** - The unit that is shared: `text_template` (50 to 3,500 characters), `intro_variants`, `outro_variants`, `avg_duration` (above 0, at most 300 s), `category`, `sponsor`, `sponsor_aliases`, `source_language`, and a `tier` with its scope. The server adds `community_id`, `created_at`, `last_confirmed_at`, and `upvotes`. [Design > Submission](design.md#decision-submission)

**Pattern status** - `status` on a pattern: `active` (published), `hidden`, `removed`, or `archived`. `GET /admin/patterns` filters by it. [Design > Data model](design.md#decision-data-model)

**PII scan** - The gate with code `pii`. It refuses text, variants, sponsor name, or alias that contain a consumer-domain email address (such as gmail.com) or a phone number that is not toll free (US and Canada 800-series, UK 0800 and 0808, Australia 1800, +800). The client strips these; the server only rejects. [Design > Submission](design.md#decision-submission)

**Previously removed** - Gate code `previously_removed`: the text of a removed pattern is refused on its hash alone, under both stopword modes, whatever the sponsor or language. A withdrawn pattern's text is not refused. See [Takedown](#t). [Design > Retention and transparency](design.md#decision-retention-and-transparency)

**Public submitter ID** - See [Submitter](#s).

**Published** - A pattern is published when its status is `active`: it is in the changes feed (all, network, and ad platform tiers) or the show lookup, and in the mirror. Passing the gates publishes immediately; there is no approval queue. Hidden, removed, and archived patterns are not published. An ad scope is published when its status is `published` rather than `candidate`. [Moderation](moderation.md)

## Q

**Quota** - `GET /v1/quota`, a read for the caller's own daily write allowance. It requires the `X-Instance-ID` header and returns `limits`, five entries of `kind`, `scope`, `limit`, `used`, `remaining`, and `resets_at` (the next UTC midnight): submissions and votes per submitter and per IP hash, and attempts per IP hash. It counts nothing, stores nothing, and is never cached. See [Daily caps](#d). [API > Quota](api.md#quota)

## R

**Rate counter** - A row in `rate_counters` (`key`, `window`, `count`) that counts daily writes per submitter and IP hash, daily attempts, and hourly webhook sends. Rows from earlier days are deleted hourly, up to 1000 per run. [Status > Server](status.md#server)

**Rate limit** - A refusal for going over a cap: HTTP 429, `code` `rate_limited`, with `kind` (`submissions`, `votes`, or `attempts`), `scope` (`submitter` or `ip_hash`), `limit`, `retry_at`, and `retry_after`. The `Retry-After` header and `retry_after` give the same seconds until UTC midnight, never less than 1. [Design > Abuse limits](design.md#decision-abuse-limits)

**rate_limited** - See [Rate limit](#r).

**Rejected** - Not a `result` value: the 422 refusal with `code` `rejected` and the failed gates in `reasons`. See [Gates](#g). [Design > Submission](design.md#decision-submission)

**Removal** - A pattern with status `removed` and a `removal_reason`: `strikes` (set by the strike threshold), `withdrawn` (the owner), `takedown`, `duplicate`, `abuse`, or `other`. An admin `POST /admin/patterns/{community_id}/remove` takes a `reason` (not `strikes` or `withdrawn`) and an optional `note` of up to 500 characters; removing a removed pattern is 409, except as a takedown. Each removal writes a `remove` change with the reason. The text is kept, so it is refused on resubmission, except a withdrawn one. [Design > Moderation](design.md#decision-moderation)

**Removal reasons** - See [Removal](#r).

**Restore** - `POST /admin/patterns/{community_id}/restore` republishes a removed pattern, voids its earlier downvotes, clears `counted_strikes`, and locks it. It is 409 for taken-down text, text removed under another pattern, text that another pattern already contains, or a row with no `other_hash` yet. A restored variant whose parent is not published loses its link. [Design > Moderation](design.md#decision-moderation)

**Retention purge** - The hourly cron task at `7 * * * *`. It deletes up to 100 hidden patterns past `hidden_retention_days`, with their votes, change rows, and links, up to 500 hidden votes, and shows left with no patterns. Deleting a logged removal raises the compaction floor. [Status > Server](status.md#server)

**Retired** - `retired` on an ad scope: the entry fell below the minimum. Existing patterns under it remain valid, but a new submission naming it is refused with gate code `tier`. Entries are retired, never deleted. [Design > Ad scopes](design.md#decision-ad-scopes)

**Retry-After** - See [Rate limit](#r).

## S

**Scope refresh** - A weekly job (Sundays 05:13 UTC) that downloads the Podcast Index database and counts active shows, those with an episode in the previous 12 calendar months. Without `SCOPE_MINIMUM` and `REFRESH_APPLY=true`, it writes only a report. When applying, it publishes ad platforms from `jobs/platform-candidates.json` that pass the minimum, proposes networks for admin approval, and archives dead shows. The admin action `refresh` records the counts. [Jobs > Dedupe and refresh](../jobs/README.md#dedupe-and-refresh)

**Seed import** - `scripts/import_seed_patterns.py`, which writes SQL for the 197 bundled MinusPod patterns under the reserved `seed` submitter. `--fill-language en` states their language. It contacts nothing, is safe to repeat (it fills `canonical_text` and `other_hash` where empty), and retains at most 5 distinct variants per side, reporting each loss. [Migrations > Seed data](../migrations/README.md#seed-data)

**Seed list** - The sponsor list vendored from MinusPod's `src/seed_data/` into `backend/app/seed_data.py` by `scripts/vendor_seed_data.py`. A sponsor on it skips the common-word check; one that is not is accepted, marked `sponsor_match` `unknown`, and reported by webhook. [Design > Submission](design.md#decision-submission)

**Shadowban** - A ban of a submitter (`POST /admin/submitters/{public_id}/shadowban`) or an IP hash (`POST /admin/ip-hashes/{hash}/shadowban`), with `banned`, `purge`, and `restore`. The banned party's writes succeed with normal-looking responses but are stored hidden and count for nothing. The response includes `shadowbanned`, `purged`, and `restored`. A ban with `purge` also hides what was published; an unban with `restore` republishes held text that a fresh submission would be accepted for. Earlier downvotes stop counting on a ban and count again on an unban. [Design > Moderation](design.md#decision-moderation)

**Shared rules module** - `backend/app/utils/shared_rules.py`: dedupe canonicalization and hash, the character rules, and the sponsor name rule. Its source of truth is this repository, and MinusPod vendors it byte-identical. `SHARED_RULES_VERSION` (1.1.0) rises on any change, with regenerated test vectors and the MinusPod copy updated in step. [Design > Sanitization](design.md#decision-sanitization)

**Show** - A podcast, identified by the `podcast:guid` of its upstream source feed. A show-tier submission sends it as `show_guid`, a UUID that is lowercased; the server stores only its hash. [Design > Show tier](design.md#decision-show-tier)

**Show hash** - `show_hash`, the SHA-256 hex of a show GUID. Its first four hex characters are the hash prefix that `GET /v1/shows/{prefix}` takes. The admin archive route takes the full hash. [Design > Show tier](design.md#decision-show-tier)

**Show lookup** - `GET /v1/shows/{prefix}`, where `prefix` is four hex characters. It returns `prefix` and `shows`, each with `show_hash` and `patterns`, for every show in that bucket; the client retains its own and drops the rest. At most 200 patterns per show and 2,000 per response, ranked by fewest counted strikes, then oldest. It includes no instance ID and is edge cached for 300 s. [Design > Show tier](design.md#decision-show-tier)

**Show tier** - The tier for intros, outros, recaps, interactions, self promo, and host reads of a single show. It is not in the changes feed; a client fetches it by hash prefix. A show-tier submission requires `show_guid` and tells the server that instance processes that show. [Design > Show tier](design.md#decision-show-tier)

**Similarity signal** - A cheap near-duplicate check on a new, published, non-variant submission: Jaccard overlap of canonical words (character chunks for unspaced scripts) against up to 25 recent patterns of the same sponsor and language. At 0.75 or more, it sends the `Possible Duplicate` notification. It never rejects. [Design > Dedupe](design.md#decision-dedupe)

**Sponsor aliases** - `sponsor_aliases`, up to 10 other names for the sponsor. Each follows the sponsor name rule, has at least 3 characters, and is not only common words. The sponsor or one alias must appear in the text for the `sponsor`, `cross_promo`, and `self_promo` categories. [Design > Sanitization](design.md#decision-sanitization)

**Sponsor key** - `sponsor_key`, the sponsor name canonicalized in the pattern's language (empty without a sponsor). With `canonical_hash` and `source_language`, it identifies an exact duplicate, and variant and duplicate links require the same key and language. It is stored but not returned. [Design > Data model](design.md#decision-data-model)

**Sponsor list** - `GET /v1/sponsors`: the sponsors with at least one pattern a client can sync, each with `name`, up to 20 `aliases`, a `patterns` count, and a `seed` flag. At most 2,000 sponsors, cached 300 s. An instance uses it to treat a sponsor another contributor got accepted as known. [API > Sponsors](api.md#sponsors) [Design > Sponsor list](design.md#decision-sponsor-list)

**Sponsor match** - `sponsor_match` on an admin pattern: `exact`, `alias`, `fuzzy`, or `unknown`, from comparing the sponsor with the seed list. `GET /admin/patterns` filters by it. `unknown` triggers the `Unknown Sponsor` notification. [Design > Submission](design.md#decision-submission)

**Sponsor name rule** - Letters, marks, and digits of any script, spaces, and the punctuation `& . ' - + ! / , ( )`; at most 60 characters and 6 words; no more than 4 combining marks in a row; not made only of common words (stopwords, generic podcast words, also after a domain suffix such as ".com"). Gate code `sponsor_name`. [Design > Sanitization](design.md#decision-sanitization)

**Stats** - `GET /v1/stats`: totals over the patterns the changes feed serves: `patterns`, `by_tier`, `by_category`, `sponsors`, `shows`, `contributors`, `active_users`, `added_per_day` (7 UTC days), `latest_change`, `version`, and `contract_version`. `shows` is a single total of shows with an active show-tier pattern; nothing per show is published. Public and cached 300 s, with no submitter ID, address, or instance figure. [API > Stats](api.md#stats) [Design > Network stats](design.md#decision-network-stats)

**Stopword mode** - Whether the English stopword, weekday, month, and relative-time filter is applied during canonicalization. A pattern is hashed in its own language's mode, and the hash under the other mode is stored as `other_hash` (not returned). Refusals and restores check both, so a changed language tag cannot dodge a removal or takedown. [Design > Data model](design.md#decision-data-model)

**Strike** - See [Counted strike](#c).

**Strike threshold** - `strike_threshold` in `settings`, default 3. A pattern whose counted strikes reach it, if active and unlocked, becomes `removed` with reason `strikes` and sends the `Pattern Removed` notification. It also sets the withdrawal guard. [Design > Votes and strikes](design.md#decision-votes-and-strikes)

**Submission** - `POST /v1/patterns`: a single pattern per request, with the instance ID in `X-Instance-ID` and a valid `Content-Length` below 16 KB (411 `length_required`, 413 `payload_too_large`). Unknown fields are refused. It runs every gate, then publishes immediately. The response includes `result`, `community_id`, `canonical_hash`, `variant_of`, and `dropped_variants`. [Design > Submission](design.md#decision-submission)

**Submitted app version** - `submitted_app_version`, an optional string of up to 32 characters on a submission. It is stored and not returned. [Design > Data model](design.md#decision-data-model)

**Submitter** - Whoever holds an instance ID. The server knows them only by `public_id` (shown as `submitter` on an admin pattern), the SHA-256 of the instance ID. `GET /admin/submitters/{public_id}` returns `role` (unused), `shadowbanned`, `first_seen`, `submissions`, and `votes`. The reserved all-zero ID belongs to the `seed` submitter. A submitter becomes a [contributor](#c) while it has an active pattern and an [active user](#a) once it has taken part, and the seed submitter is neither. [Design > Identity](design.md#decision-identity)

## T

**Takedown** - An admin removal with reason `takedown`. It empties the text and variants of every row with the same hash under either stopword mode, whatever the sponsor, language, or status, and retains only the hash in `takedown_hashes`. A hidden row remains hidden. The text is then refused under gate code `taken_down`, and a restore is refused. Cached pages can serve it until they expire, and the mirror requires a manual run. [Design > Retention and transparency](design.md#decision-retention-and-transparency) Requests: [takedown request form](https://github.com/ttlequals0/AdSieve/issues/new?template=takedown-request.yml)

**Takedown hash** - See [Takedown](#t).

**Tier** - `tier`: `all`, `network`, `ad_platform`, or `show`. Each non-`all` tier requires its own scope field: `network_id`, `ad_platform_id`, or `show_guid`, and no other. The first three are served by the changes feed; `show` by the show lookup. [Design > Tiers](design.md#decision-tiers)

## U

**Unban** - See [Shadowban](#s).

**Upsert** - See [Changes feed](#c).

**Upvote** - See [Vote](#v).

## V

**Variant (pattern)** - A pattern submitted as a reworded form of another: `variant_of` names an active pattern with the same sponsor key and language, or the gate `variant_link` fails. The result is `variant`, HTTP 201. The dedupe job and the admin link route can set it as well. It is never merged into the parent. [Design > Dedupe](design.md#decision-dedupe)

**Variant (text)** - An alternate wording in `intro_variants` or `outro_variants`, for the start or end of an ad within one pattern. A variant requires at least 20 characters, 3 distinct words (6 distinct character chunks for unspaced scripts), and 30 percent of its distinct words in the text; otherwise, it is dropped. See [Dropped variants](#d). [Design > Submission](design.md#decision-submission)

**Variant cap** - At most 5 distinct variants per side, after exact copies collapse. More refuses a submission under gate code `variants`, and a raw list over 500 entries is `shape_invalid`. The seed import and the repair retain the first 5 distinct. [Status > Server](status.md#server)

**Variant cap repair** - The Worker cron task at `47 */6 * * *`. It takes up to 5 stored patterns over the cap, saves the original lists in the overflow table, and stores the capped lists, logging an upsert for patterns in the changes feed. It acts on every pattern that still contains text, never a taken-down one, and does nothing once the catalog is clean. [Status > Server](status.md#server)

**variant_of** - See [Variant (pattern)](#v).

**Void vote** - A downvote marked `void`: cast on a locked or non-active pattern, or cleared by a restore. It never counts as a strike. It is stored, not returned. [Design > Votes and strikes](design.md#decision-votes-and-strikes)

**Vote** - `POST /v1/patterns/{community_id}/vote` with `vote` of `up`, `down`, or `undo`, and `reason` only on `down`. There is one vote per submitter per pattern, and a new one replaces the old. The response includes `community_id`, `vote`, and `withdrawn`, in the same shape whether or not a downvote counted. A pattern that does not exist, was taken down, or is another submitter's hidden one returns 404. [Design > Votes and strikes](design.md#decision-votes-and-strikes)

## W

**Webhook notification** - A JSON post to the maintainer's `WEBHOOK_URL`, signed with `WEBHOOK_SECRET` in `X-MinusPod-Signature`. Events: `Pattern Published First Time`, `Pattern Removed`, `Unknown Sponsor`, `Possible Duplicate`, `Network Proposed`, and `Notifications Suppressed`. Each event name sends at most 5 per UTC hour; the sixth sends one `Notifications Suppressed` and the rest are dropped. [Design > Moderation](design.md#decision-moderation)

**Withdraw hidden** - A shadowbanned submitter's downvote on their own hidden pattern. It sets reason `withdrawn` (the pattern remains hidden) and returns `withdrawn: true`, as an unbanned owner's would, so a ban is not revealed. [Design > Votes and strikes](design.md#decision-votes-and-strikes)

**Withdrawal** - The owner's downvote removes their own pattern immediately with reason `withdrawn`, and the text can be submitted again. The exception: when counted strikes from other networks number at least 1 and at least the strike threshold minus one, the vote is an ordinary vote that never counts and the response indicates `withdrawn: false`. [Design > Votes and strikes](design.md#decision-votes-and-strikes)

**Worker** - The Cloudflare Worker that runs the FastAPI app, from `backend/entry.py`, the only file that imports the Workers runtime. It serves the API and runs the cron tasks. Backups, the mirror, dedupe, and the scope refresh run outside it. [Development](development.md)

## Terms the app uses for the same things

MinusPod's own docs ([AdSieve (Beta)](https://github.com/ttlequals0/MinusPod/blob/main/docs/adsieve.md) and its glossary) use different words for some server terms.

| Server term | Words in the MinusPod app |
|---|---|
| Pattern, `community_id` | AdSieve pattern. The bundled community set was removed in MinusPod 2.104.1 |
| Tier | Sharing tier, with the choices Show, Network, Ad platform, and All |
| Instance ID, submitter | The random private ID that your instance creates when you choose Receive and contribute |
| Reads with no ID, writes with an ID | The consent choice: `Receive patterns`, `Receive and contribute` or `Neither` |
| No queue; each request is handled as it arrives | Send queue, the app's persistent queue of votes and submissions |
| Gates, `rejected` | Server validation. The app's Check readiness is a separate local check that sends nothing |
| Changes feed, `since`, cursor | AdSieve sync, which fetches changes since the last sync |
| `duplicate` result | Counted as an upvote on the existing pattern |
| Vote, downvote | Upvote or downvote an AdSieve pattern |
| `remove` change | A pattern that the server removes is deleted locally unless you protected it |
| Admin lock (`locked`) | No app word. Not the app's Protect from sync, which is a local per-pattern setting that retains a pattern's text and variants through a sync |
| Archive (show archive) | No app word. Not the app's Archive mode, a per-feed retention setting |
| Ad scopes lists | The app's built-in scope lists, refreshed from the server at each sync |
| Mirror | Public mirror |

[Project README](../README.md)
