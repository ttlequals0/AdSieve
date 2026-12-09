# API reference

Contract version: `0.19.0`. Community pattern server for MinusPod.

Generated from [contract/openapi.json](../contract/openapi.json) by `scripts/generate_api_reference.py`. Do not edit by hand.

## Routes

| Route | Summary |
|---|---|
| [GET /health](#get-health) | Health Check |
| [GET /health/ready](#get-healthready) | Readiness Check |
| [GET /v1/ad-scopes](#get-v1ad-scopes) | Get Ad Scopes |
| [GET /v1/changes](#get-v1changes) | Get Changes |
| [POST /v1/patterns](#post-v1patterns) | Submit |
| [POST /v1/patterns/{community_id}/vote](#post-v1patternscommunity_idvote) | Vote Pattern |
| [GET /v1/quota](#get-v1quota) | Get Quota |
| [GET /v1/shows/{prefix}](#get-v1showsprefix) | Get Shows |
| [GET /v1/sponsors](#get-v1sponsors) | Get Sponsors |
| [GET /v1/stats](#get-v1stats) | Get Stats |

## Operations

### GET /health

Health Check (operation `get_health`).

Basic health check. Does not touch the database.

**Responses**

| Status | Description | Body |
|---|---|---|
| 200 | Successful Response | `application/json`, [HealthResponse](#healthresponse) |
| 405 | Wrong HTTP method for the route. Carries Allow. Header: `Allow`. | `application/json`, [ErrorResponse](#errorresponse) |

### GET /health/ready

Readiness Check (operation `get_health_ready`).

Readiness check. Verifies the database answers a query; 503 when it does not.

**Responses**

| Status | Description | Body |
|---|---|---|
| 200 | Successful Response | `application/json`, [ReadyResponse](#readyresponse) |
| 405 | Wrong HTTP method for the route. Carries Allow. Header: `Allow`. | `application/json`, [ErrorResponse](#errorresponse) |
| 503 | The database does not answer. | `application/json`, [ReadyResponse](#readyresponse) |

### GET /v1/ad-scopes

Get Ad Scopes (operation `get_ad_scopes`).

The published lists. Public and cacheable. Fetch when `ad_scopes_version` moves.

**Responses**

| Status | Description | Body |
|---|---|---|
| 200 | Successful Response | `application/json`, [AdScopesResponse](#adscopesresponse) |
| 405 | Wrong HTTP method for the route. Carries Allow. Header: `Allow`. | `application/json`, [ErrorResponse](#errorresponse) |

### GET /v1/changes

Get Changes (operation `get_changes`).

Changes after `since`, in sequence order. Public and cacheable; no instance ID.

**Parameters**

| Name | In | Type | Required | Description |
|---|---|---|---|---|
| `limit` | query | integer | no | Page size. minimum `1`. maximum `100`. default `100` |
| `since` | query | integer | yes | Cursor. 0 returns every active pattern, paged. minimum `0`. maximum `9223372036854775807` |

**Responses**

| Status | Description | Body |
|---|---|---|
| 200 | Successful Response | `application/json`, [ChangesResponse](#changesresponse) |
| 405 | Wrong HTTP method for the route. Carries Allow. Header: `Allow`. | `application/json`, [ErrorResponse](#errorresponse) |
| 410 | The cursor is older than the compaction floor or ahead of the log; run a full resync. | `application/json`, [ErrorResponse](#errorresponse) |
| 422 | Refused. `code` says why; `reasons` lists gate failures. | `application/json`, [ErrorResponse](#errorresponse) |

### POST /v1/patterns

Submit (operation `submit_pattern`).

Submit one pattern. 201 created or variant, 200 duplicate.

**Parameters**

| Name | In | Type | Required | Description |
|---|---|---|---|---|
| `X-Instance-ID` | header | string | yes | Private instance ID: 32 random bytes, hex encoded. Never logged. pattern `^[0-9a-f]{64}$` |

**Request body** (required): `application/json`, [PatternSubmission](#patternsubmission)

**Responses**

| Status | Description | Body |
|---|---|---|
| 200 | Exact duplicate. Not stored; counted as a confirm. | `application/json`, [SubmitResponse](#submitresponse) |
| 201 | Successful Response | `application/json`, [SubmitResponse](#submitresponse) |
| 400 | Missing or malformed instance ID. | `application/json`, [ErrorResponse](#errorresponse) |
| 405 | Wrong HTTP method for the route. Carries Allow. Header: `Allow`. | `application/json`, [ErrorResponse](#errorresponse) |
| 411 | A body without a valid Content-Length. Rejected before parsing. | `application/json`, [ErrorResponse](#errorresponse) |
| 413 | Body over 16 KB. Rejected before parsing. | `application/json`, [ErrorResponse](#errorresponse) |
| 422 | Refused. `code` says why; `reasons` lists gate failures. | `application/json`, [ErrorResponse](#errorresponse) |
| 429 | Over a daily cap. Carries Retry-After. Header: `Retry-After`. | `application/json`, [ErrorResponse](#errorresponse) |
| 503 | Writes are unavailable: the server is missing its secret. | `application/json`, [ErrorResponse](#errorresponse) |

### POST /v1/patterns/{community_id}/vote

Vote Pattern (operation `vote_pattern`).

Cast, change or undo a vote. The response is the same whether or not a downvote counted.

**Parameters**

| Name | In | Type | Required | Description |
|---|---|---|---|---|
| `X-Instance-ID` | header | string | yes | Private instance ID: 32 random bytes, hex encoded. Never logged. pattern `^[0-9a-f]{64}$` |
| `community_id` | path | string | yes | Server-assigned pattern ID (UUID, lowercase). pattern `^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$` |

**Request body** (required): `application/json`, [VoteRequest](#voterequest)

**Responses**

| Status | Description | Body |
|---|---|---|
| 200 | Successful Response | `application/json`, [VoteResponse](#voteresponse) |
| 400 | Missing or malformed instance ID. | `application/json`, [ErrorResponse](#errorresponse) |
| 404 | No such pattern, submitter or entry. | `application/json`, [ErrorResponse](#errorresponse) |
| 405 | Wrong HTTP method for the route. Carries Allow. Header: `Allow`. | `application/json`, [ErrorResponse](#errorresponse) |
| 411 | A body without a valid Content-Length. Rejected before parsing. | `application/json`, [ErrorResponse](#errorresponse) |
| 413 | Body over 16 KB. Rejected before parsing. | `application/json`, [ErrorResponse](#errorresponse) |
| 422 | Refused. `code` says why; `reasons` lists gate failures. | `application/json`, [ErrorResponse](#errorresponse) |
| 429 | Over a daily cap. Carries Retry-After. Header: `Retry-After`. | `application/json`, [ErrorResponse](#errorresponse) |
| 503 | Writes are unavailable: the server is missing its secret. | `application/json`, [ErrorResponse](#errorresponse) |

### GET /v1/quota

Get Quota (operation `get_quota`).

Caps, use and room left for this caller. Counts nothing and is never cached.

**Parameters**

| Name | In | Type | Required | Description |
|---|---|---|---|---|
| `X-Instance-ID` | header | string | yes | Private instance ID: 32 random bytes, hex encoded. Never logged. pattern `^[0-9a-f]{64}$` |

**Responses**

| Status | Description | Body |
|---|---|---|
| 200 | Successful Response | `application/json`, [QuotaResponse](#quotaresponse) |
| 400 | Missing or malformed instance ID, or no usable client address. | `application/json`, [ErrorResponse](#errorresponse) |
| 405 | Wrong HTTP method for the route. Carries Allow. Header: `Allow`. | `application/json`, [ErrorResponse](#errorresponse) |
| 503 | Writes are unavailable: the server is missing its secret. | `application/json`, [ErrorResponse](#errorresponse) |

### GET /v1/shows/{prefix}

Get Shows (operation `get_shows`).

Every show in the bucket with its patterns. Public and cacheable; no instance ID.

**Parameters**

| Name | In | Type | Required | Description |
|---|---|---|---|---|
| `prefix` | path | string | yes | First 4 hex characters of SHA-256 of the show guid. pattern `^[0-9a-f]{4}$` |

**Responses**

| Status | Description | Body |
|---|---|---|
| 200 | Successful Response | `application/json`, [ShowsResponse](#showsresponse) |
| 405 | Wrong HTTP method for the route. Carries Allow. Header: `Allow`. | `application/json`, [ErrorResponse](#errorresponse) |
| 422 | Refused. `code` says why; `reasons` lists gate failures. | `application/json`, [ErrorResponse](#errorresponse) |

### GET /v1/sponsors

Get Sponsors (operation `get_sponsors`).

Sponsors with an accepted pattern. Public and cacheable; no instance ID.

**Responses**

| Status | Description | Body |
|---|---|---|
| 200 | Successful Response | `application/json`, [SponsorsResponse](#sponsorsresponse) |
| 405 | Wrong HTTP method for the route. Carries Allow. Header: `Allow`. | `application/json`, [ErrorResponse](#errorresponse) |

### GET /v1/stats

Get Stats (operation `get_stats`).

Totals for a health check and a stats page. Public and cacheable; no instance ID.

**Responses**

| Status | Description | Body |
|---|---|---|
| 200 | Successful Response | `application/json`, [StatsResponse](#statsresponse) |
| 405 | Wrong HTTP method for the route. Carries Allow. Header: `Allow`. | `application/json`, [ErrorResponse](#errorresponse) |

## Schemas

### AdScope

| Field | Type | Required | Description |
|---|---|---|---|
| `added_in` | integer | yes | The ad_scopes_version that added the entry. minimum `1` |
| `id` | string | yes | Permanent ad scope ID: lowercase letters, digits, underscores. pattern `^[a-z0-9_]{1,40}$` |
| `name` | string | yes | minimum length `1`. maximum length `80` |
| `retired` | boolean | yes |  |
| `signatures` | array of string | yes | maximum items `20` |

Unknown fields are refused.

### AdScopesResponse

| Field | Type | Required | Description |
|---|---|---|---|
| `ad_platforms` | array of [AdScope](#adscope) | yes |  |
| `ad_scopes_version` | integer | yes | minimum `1` |
| `networks` | array of [AdScope](#adscope) | yes |  |
| `published_at` | string | yes | format `date-time` |

Unknown fields are refused.

### Category

MinusPod's SEGMENT_CATEGORIES.

Type: one of `sponsor`, `cross_promo`, `self_promo`, `interaction`, `intro`, `outro`, `recap`.

### ChangesResponse

| Field | Type | Required | Description |
|---|---|---|---|
| `ad_scopes_version` | integer | yes | Fetch /v1/ad-scopes when it moves. minimum `1` |
| `changes` | array of [UpsertChange](#upsertchange) or [RemoveChange](#removechange) | yes |  |
| `has_more` | boolean | yes |  |
| `next` | integer | yes | Store as the cursor; pass as `since` next time. minimum `0` |

Unknown fields are refused.

### DayCount

| Field | Type | Required | Description |
|---|---|---|---|
| `date` | string | yes | UTC date. format `date` |
| `patterns` | integer | yes | Visible patterns created on that date. minimum `0` |

Unknown fields are refused.

### DroppedVariant

A submitted variant the server did not keep. `index` is its place in the submitted list.

| Field | Type | Required | Description |
|---|---|---|---|
| `index` | integer | yes | minimum `0` |
| `reason` | [VariantDropReason](#variantdropreason) | yes |  |
| `side` | [VariantSide](#variantside) | yes |  |

Unknown fields are refused.

### ErrorCode

Every machine-readable error code the API returns.

Type: one of `invalid_request`, `invalid_instance_id`, `payload_too_large`, `length_required`, `unauthorized`, `not_found`, `invalid_state`, `cursor_expired`, `rate_limited`, `unavailable`, `internal_error`, `rejected`, `shape_invalid`, `characters`, `text_length`, `variants`, `duration`, `language`, `category`, `sponsor_name`, `category_rule`, `pii`, `variant_link`, `tier`, `taken_down`, `previously_removed`.

### ErrorResponse

The one error body. `code` is stable; `message` is for people.

| Field | Type | Required | Description |
|---|---|---|---|
| `code` | [ErrorCode](#errorcode) | yes |  |
| `kind` | [RateKind](#ratekind) or null | no |  |
| `limit` | integer or null | no |  |
| `message` | string | yes |  |
| `oldest_seq` | integer or null | no | Compaction floor. open: the design names only the 410 |
| `reasons` | array of [GateReason](#gatereason) or null | no | Present on `rejected` |
| `retry_after` | integer or null | no | Seconds |
| `retry_at` | string or null | no | format `date-time` |
| `scope` | [RateScope](#ratescope) or null | no |  |

Unknown fields are refused.

### GateReason

| Field | Type | Required | Description |
|---|---|---|---|
| `code` | [ErrorCode](#errorcode) | yes |  |
| `field` | string or null | no | Request field the reason is about |
| `message` | string | yes |  |

Unknown fields are refused.

### HealthResponse

| Field | Type | Required | Description |
|---|---|---|---|
| `contract_version` | string | yes | API contract version this server implements |
| `environment` | string | yes |  |
| `status` | `"healthy"` | yes |  |
| `version` | string | yes | Server version (semver), from backend/app/version.py |

Unknown fields are refused.

### LatestChange

| Field | Type | Required | Description |
|---|---|---|---|
| `at` | string or null | yes | When that change was logged, or null when the log is empty. format `date-time` |
| `seq` | integer | yes | The head of the change log: the cursor a full sync ends on. 0 when empty. minimum `0` |

Unknown fields are refused.

### PatternSubmission

One pattern. The server assigns `community_id`; the client never sends one.

| Field | Type | Required | Description |
|---|---|---|---|
| `ad_platform_id` | string or null | no | pattern `^[a-z0-9_]{1,40}$` |
| `avg_duration` | number or null | no | maximum `300`. exclusive minimum `0` |
| `canonical_hash` | string or null | no | Advisory only. The server recomputes it on its own Unicode data. pattern `^[0-9a-f]{64}$` |
| `category` | [Category](#category) or null | no |  |
| `intro_variants` | array of string | no | At most 5 distinct after duplicates collapse. A variant that fails a quality check is dropped and listed in `dropped_variants`. maximum items `500` |
| `network_id` | string or null | no | pattern `^[a-z0-9_]{1,40}$` |
| `outro_variants` | array of string | no | Same rules as `intro_variants`, matched at the end of the ad. maximum items `500` |
| `show_guid` | string or null | no | Upstream podcast:guid, a UUID; upper case is folded to lower. Show tier only |
| `source_language` | string | yes | Language tag such as en, yue or pt-BR. The server keeps the lowercased primary subtag. pattern `^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8}){0,2}$` |
| `sponsor` | string or null | no | At most 60 characters. Punctuation allowed: ! & ' ( ) + , - . /. Required for sponsor, cross_promo and self_promo; absent for the other categories. maximum length `60` |
| `sponsor_aliases` | array of string | no | maximum items `10` |
| `submitted_app_version` | string or null | no | maximum length `32` |
| `text_template` | string | yes | Cleaned ad text. Character rules: see app.utils.shared_rules. minimum length `50`. maximum length `3500` |
| `tier` | [Tier](#tier) | yes |  |
| `variant_of` | string or null | no | pattern `^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$` |

Unknown fields are refused.

### PublicPattern

A published pattern as sync and show lookup return it.

| Field | Type | Required | Description |
|---|---|---|---|
| `ad_platform_id` | string or null | no | pattern `^[a-z0-9_]{1,40}$` |
| `avg_duration` | number or null | yes |  |
| `category` | [Category](#category) or null | yes |  |
| `community_id` | string | yes | Server-assigned pattern ID (UUID, lowercase). pattern `^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$` |
| `created_at` | string | yes | format `date-time` |
| `intro_variants` | array of string | yes | maximum items `5` |
| `last_confirmed_at` | string | yes | format `date-time` |
| `network_id` | string or null | no | pattern `^[a-z0-9_]{1,40}$` |
| `outro_variants` | array of string | yes | maximum items `5` |
| `source_language` | string | yes | Lowercased primary language subtag, as stored and compared. pattern `^[a-z]{2,3}$` |
| `sponsor` | string or null | yes |  |
| `sponsor_aliases` | array of string | yes |  |
| `text_template` | string | yes |  |
| `tier` | [Tier](#tier) | yes |  |
| `upvotes` | integer | yes | minimum `0` |
| `variant_of` | string or null | no | pattern `^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$` |

Unknown fields are refused.

### QuotaLimit

| Field | Type | Required | Description |
|---|---|---|---|
| `kind` | [RateKind](#ratekind) | yes |  |
| `limit` | integer | yes | The daily cap. 0 refuses every write of this kind. minimum `0` |
| `remaining` | integer | yes | Writes left under this cap today. minimum `0` |
| `resets_at` | string | yes | The next UTC midnight, when the counters restart. format `date-time` |
| `scope` | [RateScope](#ratescope) | yes |  |
| `used` | integer | yes | Counted today, UTC. minimum `0` |

Unknown fields are refused.

### QuotaResponse

| Field | Type | Required | Description |
|---|---|---|---|
| `limits` | array of [QuotaLimit](#quotalimit) | yes | Every cap that can refuse the caller: submissions and votes per submitter and per IP hash, then the network's attempts. A write is refused when any has no room |

Unknown fields are refused.

### RateKind

Type: one of `submissions`, `votes`, `attempts`.

### RateScope

Type: one of `submitter`, `ip_hash`.

### ReadyResponse

| Field | Type | Required | Description |
|---|---|---|---|
| `contract_version` | string | yes |  |
| `database` | one of `connected`, `disconnected` | yes |  |
| `environment` | string | yes |  |
| `status` | one of `ready`, `not_ready` | yes |  |
| `version` | string | yes |  |

Unknown fields are refused.

### RemovalReason

Type: one of `strikes`, `withdrawn`, `takedown`, `duplicate`, `abuse`, `other`.

### RemoveChange

| Field | Type | Required | Description |
|---|---|---|---|
| `community_id` | string | yes | Server-assigned pattern ID (UUID, lowercase). pattern `^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$` |
| `op` | `"remove"` | yes |  |
| `reason` | [RemovalReason](#removalreason) | yes | Clients show it on a protected row |
| `seq` | integer | yes | minimum `1` |

Unknown fields are refused.

### ShowEntry

| Field | Type | Required | Description |
|---|---|---|---|
| `patterns` | array of [PublicPattern](#publicpattern) | yes |  |
| `show_hash` | string | yes | Full SHA-256 of the show guid. pattern `^[0-9a-f]{64}$` |

Unknown fields are refused.

### ShowsResponse

| Field | Type | Required | Description |
|---|---|---|---|
| `prefix` | string | yes | First 4 hex characters of SHA-256 of the show guid. pattern `^[0-9a-f]{4}$` |
| `shows` | array of [ShowEntry](#showentry) | yes | Every show in the bucket. Keep your own, drop the rest |

Unknown fields are refused.

### SponsorEntry

| Field | Type | Required | Description |
|---|---|---|---|
| `aliases` | array of string | yes | Aliases of its visible patterns, deduplicated, sorted, at most 20. maximum items `20` |
| `name` | string | yes | Display spelling: the seed list's when the sponsor is on it, else the most used. minimum length `1`. maximum length `60` |
| `patterns` | integer | yes | Visible patterns for this sponsor. minimum `1` |
| `seed` | boolean | yes | The name is on the vendored seed list |

Unknown fields are refused.

### SponsorsResponse

| Field | Type | Required | Description |
|---|---|---|---|
| `sponsors` | array of [SponsorEntry](#sponsorentry) | yes | Sorted by name, case-insensitively. At most 2000. maximum items `2000` |

Unknown fields are refused.

### StatsResponse

| Field | Type | Required | Description |
|---|---|---|---|
| `active_users` | integer | yes | Submitters that have taken part, each counted once: one with a pattern in any status but hidden or a vote not stored hidden, ever. The seed import is not counted. minimum `0` |
| `added_per_day` | array of [DayCount](#daycount) | yes | The last 7 UTC days, oldest first, today last |
| `by_category` | map of string to integer | yes | A missing category counts as sponsor |
| `by_tier` | map of string to integer | yes | The sync feed's tiers; the show tier is not in the feed |
| `contract_version` | string | yes | Client contract version |
| `contributors` | integer | yes | Distinct submitters with at least one active pattern, show tier included; the seed import is not counted. One total, no per-submitter data. minimum `0` |
| `latest_change` | [LatestChange](#latestchange) | yes |  |
| `patterns` | integer | yes | Patterns a client can sync (active, not show tier). minimum `0` |
| `shows` | integer | yes | Shows with at least one active show-tier pattern. minimum `0` |
| `sponsors` | integer | yes | Distinct sponsors, as `GET /v1/sponsors` lists them, but not capped at its 2,000. minimum `0` |
| `version` | string | yes | Server version |

Unknown fields are refused.

### SubmitResponse

| Field | Type | Required | Description |
|---|---|---|---|
| `canonical_hash` | string | yes | The server's hash; authoritative. pattern `^[0-9a-f]{64}$` |
| `community_id` | string | yes | The new pattern, or the existing one for `duplicate`. A shadowbanned submitter gets a `created` result with an ID that is never published. pattern `^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$` |
| `dropped_variants` | array of [DroppedVariant](#droppedvariant) | no | Variants that were not kept: a duplicate, or one that failed a quality check. The pattern is accepted either way. Empty when nothing was dropped |
| `result` | [SubmitResult](#submitresult) | yes |  |
| `variant_of` | string or null | no | pattern `^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$` |

Unknown fields are refused.

### SubmitResult

Type: one of `created`, `variant`, `duplicate`.

### Tier

Type: one of `all`, `network`, `ad_platform`, `show`.

### UpsertChange

| Field | Type | Required | Description |
|---|---|---|---|
| `community_id` | string | yes | Server-assigned pattern ID (UUID, lowercase). pattern `^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$` |
| `op` | `"upsert"` | yes |  |
| `pattern` | [PublicPattern](#publicpattern) | yes |  |
| `seq` | integer | yes | minimum `1` |

Unknown fields are refused.

### VariantDropReason

Type: one of `duplicate`, `too_short`, `no_words`, `too_few_words`, `no_overlap`.

### VariantSide

Type: one of `intro`, `outro`.

### VoteReason

Type: one of `false_positive`, `wrong_sponsor`, `not_an_ad`, `contaminated_text`, `other`.

### VoteRequest

| Field | Type | Required | Description |
|---|---|---|---|
| `reason` | [VoteReason](#votereason) or null | no | Only with a downvote |
| `vote` | [VoteValue](#votevalue) | yes |  |

Unknown fields are refused.

### VoteResponse

The same shape whether or not the downvote counted as a strike.

| Field | Type | Required | Description |
|---|---|---|---|
| `community_id` | string | yes | Server-assigned pattern ID (UUID, lowercase). pattern `^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$` |
| `vote` | [VoteValue](#votevalue) | yes |  |
| `withdrawn` | boolean | yes | True when the voter is the submitter and the pattern is now removed |

Unknown fields are refused.

### VoteValue

Type: one of `up`, `down`, `undo`.

[Back to the README](../README.md)
