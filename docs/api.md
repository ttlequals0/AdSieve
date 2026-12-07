# API

The public routes a MinusPod instance calls, and the limits that apply to them. The routes, their fields and every error answer are in the generated contract, [contract/openapi.json](../contract/openapi.json), with request and response fixtures for each route; [contract/README.md](../contract/README.md) explains how it is kept and how clients check its version.
[api-reference.md](api-reference.md) renders it as a readable page, one section per route and one per schema. It is generated, so it matches the contract.
The `/admin` routes are in [admin-api.md](admin-api.md). They are in a separate document, [contract/admin-openapi.json](../contract/admin-openapi.json), with their own version, so no client reads them.

## Routes

| Route | What it does |
|---|---|
| `GET /health`, `GET /health/ready` | Server `version` and `contract_version`; readiness checks that the database answers |
| `GET /v1/changes` | Changes after a cursor, at most 100 per page, which is also the default. Public and cacheable, no instance ID |
| `GET /v1/shows/{prefix}` | Every show in a 4 character hash prefix with its patterns (200 per show, 2,000 per answer) |
| `GET /v1/ad-scopes` | The published networks and ad platforms. Fetch again when `ad_scopes_version` moves |
| `GET /v1/sponsors` | Sponsors with at least one pattern a client can sync, with aliases, a pattern count and whether the name is on the seed list. At most 2,000 sponsors, 20 aliases each. Public and cacheable (300 s), no instance ID |
| `GET /v1/stats` | Network totals: patterns by tier and category, sponsors, shows, contributors, active users, patterns added per day for 7 days, the change log head and the versions. Public and cacheable (300 s), no instance ID |
| `GET /v1/quota` | This caller's daily caps, use and room left for submissions, votes and attempts, and the UTC reset time. Reads only, counts nothing, never cached. Carries the instance ID like a write |
| `POST /v1/patterns` | Submit one pattern: 201 created or variant, 200 duplicate, 422 `rejected` with one reason per failed gate |
| `POST /v1/patterns/{community_id}/vote` | Cast, change or undo a vote. The answer is the same whether or not a downvote counted |

Writes carry the private instance ID in the `X-Instance-ID` header. The conventions, the error body and the status codes are in [contract/README.md > Conventions](../contract/README.md#conventions). The four [tiers](how-it-works.md#tiers) decide who a pattern reaches.

## Sponsors

`GET /v1/sponsors` lists the sponsors an instance can treat as known: those with at least one pattern the changes feed would serve (active, not show tier). Removed, hidden, taken-down and shadowbanned patterns do not count. Only the `sponsor` category and patterns without a category count, because a cross or self promo names a show or network. Language and tier do not filter the list. It takes no parameters, needs no instance ID and is public.

| Field | Meaning |
|---|---|
| `sponsors[].name` | Display spelling: the seed list's spelling when the name is on it, otherwise the spelling on the most patterns, then the earliest, then the text |
| `sponsors[].aliases` | The aliases of its visible patterns, deduplicated and sorted, at most 20 |
| `sponsors[].patterns` | Visible patterns for the sponsor, whatever their spelling |
| `sponsors[].seed` | The name is on the vendored seed list |

- Sponsors are grouped by the stored sponsor key, so spellings that canonicalize the same count as one sponsor. The key is not returned.
- The list is sorted by name, case-insensitively, and holds at most 2,000 sponsors. Past that the server keeps the first 2,000 sponsor keys in key order and leaves the rest out. The answer says nothing about the cut.
- When a sponsor has more than 20 aliases, the first 20 in sorted order are returned.
- Cached 300 s (`Cache-Control: public, max-age=300`), shared by every caller. A new or removed pattern shows within that time.
- The route has no error of its own.

## Stats

`GET /v1/stats` returns totals over the same patterns the changes feed serves (active, not show tier), for a quick health or stats display. It takes no parameters, needs no instance ID and is public.

| Field | Meaning |
|---|---|
| `patterns` | Patterns a client can sync |
| `by_tier` | Counts for `all`, `network` and `ad_platform`. The show tier is not in the feed and not in this object |
| `by_category` | Counts for all seven categories, zero included. A pattern without a category counts as `sponsor` |
| `sponsors` | Distinct sponsors, counted as `GET /v1/sponsors` groups them, but without its 2,000 cap, so above 2,000 sponsors this total is larger than the list |
| `shows` | One total: shows with at least one active show-tier pattern. No show name, hash or per-show count is published |
| `contributors` | One total: distinct submitters with at least one active pattern, show tier included. The reserved seed submitter is not counted, and a submitter whose patterns are all removed or hidden is not either. No ID or per-submitter count is published |
| `active_users` | One total: distinct submitters that have taken part, each counted once. A submitter counts once it has a pattern in any status but `hidden` (removed and archived ones count) or a vote not stored hidden, ever. The reserved seed submitter is not counted. A shadowbanned writer's later writes are stored hidden and add nobody, and a ban with purge can lower the total. No ID or per-submitter count is published |
| `added_per_day` | The last 7 UTC days, oldest first and today last, each with `date` and the visible patterns created that day |
| `latest_change` | `seq`, the head of the change log (the cursor a full sync ends on, 0 when empty), and `at`, when that change was logged (`null` when empty) |
| `version`, `contract_version` | Server version and client contract version, as `/health` reports them |

- Cached 300 s (`Cache-Control: public, max-age=300`). A write shows within that time.
- `added_per_day` counts patterns still visible, so a pattern removed later no longer appears in the day it was created.
- No submitter ID, instance, address, shadowban, strike, removed or hidden figure is returned; `contributors` and `active_users` are the only aggregates about submitters. See [privacy.md](privacy.md#what-the-public-read-routes-expose).

## Quota

`GET /v1/quota` tells a caller how much of its daily write allowance is left, so an instance can pace its queue instead of finding the cap by a 429. It needs the `X-Instance-ID` header and a client address, like a write.

| Field | Meaning |
|---|---|
| `limits[].kind` | `submissions`, `votes` or `attempts` |
| `limits[].scope` | `submitter` (the instance ID) or `ip_hash` (the network) |
| `limits[].limit` | The cap for the UTC day. 0 refuses every write of that kind |
| `limits[].used` | Counted so far today |
| `limits[].remaining` | `limit` minus `used`, never below 0 |
| `limits[].resets_at` | The next UTC midnight, when the counters restart. The same for every entry |

- Five entries, always in this order: submissions per submitter, submissions per IP hash, votes per submitter, votes per IP hash, attempts per IP hash. A write is refused when any entry that applies to it has no room, so read the smallest `remaining`. The attempts cap counts every write request from the network before the gates run, refused ones included.
- The numbers come from the same counters and `settings` values the write routes use, so they agree with enforcement. A cap changed in `settings` shows at once.
- The call counts nothing, is not itself limited and creates no counter or submitter row. It identifies the caller the way a write does, by the hashed instance ID and IP hash. A shadowbanned caller gets the same shape.
- `Cache-Control: no-store`. The answer is per caller and is never cached.

| Status | `code` | When |
|---|---|---|
| 400 | `invalid_instance_id` | `X-Instance-ID` is missing or not 64 lowercase hex characters |
| 400 | `invalid_request` | The request has no usable client address |
| 503 | `unavailable` | The server has no `IP_HASH_SECRET` |

## Cache and write limits

The public read routes use the Workers Cache API through a runtime seam: 300 s for a full sync, shows, ad scopes, sponsors and stats, 60 s for a delta. `GET /v1/quota` is never cached.
Cloudflare documents the Cache API as functional on custom domains only, so
expect every read to reach D1 on `workers.dev`. Each network may make 1000
write attempts a day, refused ones included, so one user behind a shared
address can use up the attempts of everyone on it.

[Back to the README](../README.md)
