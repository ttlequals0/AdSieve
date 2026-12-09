# Admin API reference

Admin contract version: `0.5.0`. Operator routes for moderating the catalog. No MinusPod client calls them.

Generated from [contract/admin-openapi.json](../contract/admin-openapi.json) by `scripts/generate_api_reference.py`. Do not edit by hand.

## Routes

| Route | Summary |
|---|---|
| [GET /admin/ad-scopes](#get-adminad-scopes) | Get Ad Scopes |
| [POST /admin/ad-scopes](#post-adminad-scopes) | Ad Scope Action |
| [POST /admin/ip-hashes/{hash}/shadowban](#post-adminip-hasheshashshadowban) | Shadowban Ip Hash |
| [GET /admin/patterns](#get-adminpatterns) | List Patterns |
| [POST /admin/patterns/{community_id}/correct](#post-adminpatternscommunity_idcorrect) | Correct Pattern |
| [POST /admin/patterns/{community_id}/link](#post-adminpatternscommunity_idlink) | Link Pattern |
| [POST /admin/patterns/{community_id}/lock](#post-adminpatternscommunity_idlock) | Lock Pattern |
| [DELETE /admin/patterns/{community_id}/lock](#delete-adminpatternscommunity_idlock) | Unlock Pattern |
| [POST /admin/patterns/{community_id}/remove](#post-adminpatternscommunity_idremove) | Remove Pattern |
| [POST /admin/patterns/{community_id}/restore](#post-adminpatternscommunity_idrestore) | Restore Pattern |
| [POST /admin/shows/{show_hash}/archive](#post-adminshowsshow_hasharchive) | Archive Show |
| [GET /admin/submitters](#get-adminsubmitters) | List Submitters |
| [GET /admin/submitters/{public_id}](#get-adminsubmitterspublic_id) | Get Submitter |
| [POST /admin/submitters/{public_id}/shadowban](#post-adminsubmitterspublic_idshadowban) | Shadowban Submitter |

## Operations

### GET /admin/ad-scopes

Get Ad Scopes (operation `admin_get_ad_scopes`).

Published lists plus candidates with show counts.

**Responses**

| Status | Description | Body |
|---|---|---|
| 200 | Successful Response | `application/json`, [AdminAdScopes](#adminadscopes) |
| 401 | Missing or wrong admin token. | `application/json`, [ErrorResponse](#errorresponse) |
| 405 | Wrong HTTP method for the route. Carries Allow. Header: `Allow`. | `application/json`, [ErrorResponse](#errorresponse) |

### POST /admin/ad-scopes

Ad Scope Action (operation `admin_ad_scope_action`).

Add, approve or retire a network or ad platform.

**Request body** (required): `application/json`, [AdScopeActionRequest](#adscopeactionrequest)

**Responses**

| Status | Description | Body |
|---|---|---|
| 200 | Successful Response | `application/json`, [AdScopeActionResponse](#adscopeactionresponse) |
| 401 | Missing or wrong admin token. | `application/json`, [ErrorResponse](#errorresponse) |
| 404 | No such pattern, submitter or entry. | `application/json`, [ErrorResponse](#errorresponse) |
| 405 | Wrong HTTP method for the route. Carries Allow. Header: `Allow`. | `application/json`, [ErrorResponse](#errorresponse) |
| 409 | The target is not in a state that allows this action. | `application/json`, [ErrorResponse](#errorresponse) |
| 422 | Refused. `code` says why; `reasons` lists gate failures. | `application/json`, [ErrorResponse](#errorresponse) |

### POST /admin/ip-hashes/{hash}/shadowban

Shadowban Ip Hash (operation `admin_shadowban_ip_hash`).

Ban or unban every write from an IP hash (of the reduced network, an IPv6 /48).

**Parameters**

| Name | In | Type | Required | Description |
|---|---|---|---|---|
| `hash` | path | string | yes | pattern `^[0-9a-f]{64}$` |

**Request body** (required): `application/json`, [ShadowbanRequest](#shadowbanrequest)

**Responses**

| Status | Description | Body |
|---|---|---|
| 200 | Successful Response | `application/json`, [ShadowbanResponse](#shadowbanresponse) |
| 401 | Missing or wrong admin token. | `application/json`, [ErrorResponse](#errorresponse) |
| 405 | Wrong HTTP method for the route. Carries Allow. Header: `Allow`. | `application/json`, [ErrorResponse](#errorresponse) |
| 422 | Refused. `code` says why; `reasons` lists gate failures. | `application/json`, [ErrorResponse](#errorresponse) |

### GET /admin/patterns

List Patterns (operation `admin_list_patterns`).

List by status, submitter, sponsor match, or recent downvotes.

**Parameters**

| Name | In | Type | Required | Description |
|---|---|---|---|---|
| `after` | query | string or null | no | A `community_id`: return patterns after it. Use the previous `next_after`. pattern `^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$` |
| `downvoted_within_days` | query | integer or null | no | Only patterns with a visible downvote in this many days. minimum `1`. maximum `90` |
| `limit` | query | integer | no | Page size. minimum `1`. maximum `200`. default `50` |
| `sponsor_match` | query | [SponsorMatch](#sponsormatch) or null | no | Only this sponsor match |
| `status` | query | [PatternStatus](#patternstatus) or null | no | Only this status |
| `submitter` | query | string or null | no | Only this submitter's patterns. pattern `^[0-9a-f]{64}$` |

**Responses**

| Status | Description | Body |
|---|---|---|
| 200 | Successful Response | `application/json`, [AdminPatternList](#adminpatternlist) |
| 401 | Missing or wrong admin token. | `application/json`, [ErrorResponse](#errorresponse) |
| 405 | Wrong HTTP method for the route. Carries Allow. Header: `Allow`. | `application/json`, [ErrorResponse](#errorresponse) |
| 422 | Refused. `code` says why; `reasons` lists gate failures. | `application/json`, [ErrorResponse](#errorresponse) |

### POST /admin/patterns/{community_id}/correct

Correct Pattern (operation `admin_correct_pattern`).

Correct the sponsor or category of a published pattern; clients get it as an upsert.

**Parameters**

| Name | In | Type | Required | Description |
|---|---|---|---|---|
| `community_id` | path | string | yes | Server-assigned pattern ID (UUID, lowercase). pattern `^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$` |

**Request body** (required): `application/json`, [CorrectRequest](#correctrequest)

**Responses**

| Status | Description | Body |
|---|---|---|
| 200 | Successful Response | `application/json`, [PatternActionResponse](#patternactionresponse) |
| 401 | Missing or wrong admin token. | `application/json`, [ErrorResponse](#errorresponse) |
| 404 | No such pattern, submitter or entry. | `application/json`, [ErrorResponse](#errorresponse) |
| 405 | Wrong HTTP method for the route. Carries Allow. Header: `Allow`. | `application/json`, [ErrorResponse](#errorresponse) |
| 409 | The target is not in a state that allows this action. | `application/json`, [ErrorResponse](#errorresponse) |
| 422 | Refused. `code` says why; `reasons` lists gate failures. | `application/json`, [ErrorResponse](#errorresponse) |

### POST /admin/patterns/{community_id}/link

Link Pattern (operation `admin_link_pattern`).

Mark a pattern as a duplicate or variant of another. Used by the scheduled dedupe job.

**Parameters**

| Name | In | Type | Required | Description |
|---|---|---|---|---|
| `community_id` | path | string | yes | Server-assigned pattern ID (UUID, lowercase). pattern `^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$` |

**Request body** (required): `application/json`, [LinkRequest](#linkrequest)

**Responses**

| Status | Description | Body |
|---|---|---|
| 200 | Successful Response | `application/json`, [PatternActionResponse](#patternactionresponse) |
| 401 | Missing or wrong admin token. | `application/json`, [ErrorResponse](#errorresponse) |
| 404 | No such pattern, submitter or entry. | `application/json`, [ErrorResponse](#errorresponse) |
| 405 | Wrong HTTP method for the route. Carries Allow. Header: `Allow`. | `application/json`, [ErrorResponse](#errorresponse) |
| 409 | The target is not in a state that allows this action. | `application/json`, [ErrorResponse](#errorresponse) |
| 422 | Refused. `code` says why; `reasons` lists gate failures. | `application/json`, [ErrorResponse](#errorresponse) |

### POST /admin/patterns/{community_id}/lock

Lock Pattern (operation `admin_lock_pattern`).

Make the pattern immune to strikes.

**Parameters**

| Name | In | Type | Required | Description |
|---|---|---|---|---|
| `community_id` | path | string | yes | Server-assigned pattern ID (UUID, lowercase). pattern `^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$` |

**Responses**

| Status | Description | Body |
|---|---|---|
| 200 | Successful Response | `application/json`, [PatternActionResponse](#patternactionresponse) |
| 401 | Missing or wrong admin token. | `application/json`, [ErrorResponse](#errorresponse) |
| 404 | No such pattern, submitter or entry. | `application/json`, [ErrorResponse](#errorresponse) |
| 405 | Wrong HTTP method for the route. Carries Allow. Header: `Allow`. | `application/json`, [ErrorResponse](#errorresponse) |
| 422 | Refused. `code` says why; `reasons` lists gate failures. | `application/json`, [ErrorResponse](#errorresponse) |

### DELETE /admin/patterns/{community_id}/lock

Unlock Pattern (operation `admin_unlock_pattern`).

Remove the lock.

**Parameters**

| Name | In | Type | Required | Description |
|---|---|---|---|---|
| `community_id` | path | string | yes | Server-assigned pattern ID (UUID, lowercase). pattern `^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$` |

**Responses**

| Status | Description | Body |
|---|---|---|
| 200 | Successful Response | `application/json`, [PatternActionResponse](#patternactionresponse) |
| 401 | Missing or wrong admin token. | `application/json`, [ErrorResponse](#errorresponse) |
| 404 | No such pattern, submitter or entry. | `application/json`, [ErrorResponse](#errorresponse) |
| 405 | Wrong HTTP method for the route. Carries Allow. Header: `Allow`. | `application/json`, [ErrorResponse](#errorresponse) |
| 422 | Refused. `code` says why; `reasons` lists gate failures. | `application/json`, [ErrorResponse](#errorresponse) |

### POST /admin/patterns/{community_id}/remove

Remove Pattern (operation `admin_remove_pattern`).

Remove with a reason, including `takedown`, which deletes the text and keeps its hash.

**Parameters**

| Name | In | Type | Required | Description |
|---|---|---|---|---|
| `community_id` | path | string | yes | Server-assigned pattern ID (UUID, lowercase). pattern `^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$` |

**Request body** (required): `application/json`, [RemoveRequest](#removerequest)

**Responses**

| Status | Description | Body |
|---|---|---|
| 200 | Successful Response | `application/json`, [PatternActionResponse](#patternactionresponse) |
| 401 | Missing or wrong admin token. | `application/json`, [ErrorResponse](#errorresponse) |
| 404 | No such pattern, submitter or entry. | `application/json`, [ErrorResponse](#errorresponse) |
| 405 | Wrong HTTP method for the route. Carries Allow. Header: `Allow`. | `application/json`, [ErrorResponse](#errorresponse) |
| 409 | The target is not in a state that allows this action. | `application/json`, [ErrorResponse](#errorresponse) |
| 422 | Refused. `code` says why; `reasons` lists gate failures. | `application/json`, [ErrorResponse](#errorresponse) |

### POST /admin/patterns/{community_id}/restore

Restore Pattern (operation `admin_restore_pattern`).

Republish a removed pattern, clear its counted strikes and lock it.

**Parameters**

| Name | In | Type | Required | Description |
|---|---|---|---|---|
| `community_id` | path | string | yes | Server-assigned pattern ID (UUID, lowercase). pattern `^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$` |

**Responses**

| Status | Description | Body |
|---|---|---|
| 200 | Successful Response | `application/json`, [PatternActionResponse](#patternactionresponse) |
| 401 | Missing or wrong admin token. | `application/json`, [ErrorResponse](#errorresponse) |
| 404 | No such pattern, submitter or entry. | `application/json`, [ErrorResponse](#errorresponse) |
| 405 | Wrong HTTP method for the route. Carries Allow. Header: `Allow`. | `application/json`, [ErrorResponse](#errorresponse) |
| 409 | The target is not in a state that allows this action. | `application/json`, [ErrorResponse](#errorresponse) |
| 422 | Refused. `code` says why; `reasons` lists gate failures. | `application/json`, [ErrorResponse](#errorresponse) |

### POST /admin/shows/{show_hash}/archive

Archive Show (operation `admin_archive_show`).

Archive a known show, or resume its eligible patterns when it returns.

**Parameters**

| Name | In | Type | Required | Description |
|---|---|---|---|---|
| `show_hash` | path | string | yes | pattern `^[0-9a-f]{64}$` |

**Request body** (required): `application/json`, [ShowArchiveRequest](#showarchiverequest)

**Responses**

| Status | Description | Body |
|---|---|---|
| 200 | Successful Response | `application/json`, [ShowArchiveResponse](#showarchiveresponse) |
| 401 | Missing or wrong admin token. | `application/json`, [ErrorResponse](#errorresponse) |
| 404 | No such pattern, submitter or entry. | `application/json`, [ErrorResponse](#errorresponse) |
| 405 | Wrong HTTP method for the route. Carries Allow. Header: `Allow`. | `application/json`, [ErrorResponse](#errorresponse) |
| 422 | Refused. `code` says why; `reasons` lists gate failures. | `application/json`, [ErrorResponse](#errorresponse) |

### GET /admin/submitters

List Submitters (operation `admin_list_submitters`).

List every submitter in `public_id` order, with counts of their patterns and votes.

**Parameters**

| Name | In | Type | Required | Description |
|---|---|---|---|---|
| `after` | query | string or null | no | A `public_id`: return submitters after it. Use the previous `next_after`. pattern `^[0-9a-f]{64}$` |
| `limit` | query | integer | no | Page size. minimum `1`. maximum `200`. default `50` |
| `shadowbanned` | query | boolean or null | no | Only banned submitters (true) or only the others (false) |

**Responses**

| Status | Description | Body |
|---|---|---|
| 200 | Successful Response | `application/json`, [SubmitterList](#submitterlist) |
| 401 | Missing or wrong admin token. | `application/json`, [ErrorResponse](#errorresponse) |
| 405 | Wrong HTTP method for the route. Carries Allow. Header: `Allow`. | `application/json`, [ErrorResponse](#errorresponse) |
| 422 | Refused. `code` says why; `reasons` lists gate failures. | `application/json`, [ErrorResponse](#errorresponse) |

### GET /admin/submitters/{public_id}

Get Submitter (operation `admin_get_submitter`).

Submissions and votes for one submitter.

**Parameters**

| Name | In | Type | Required | Description |
|---|---|---|---|---|
| `public_id` | path | string | yes | SHA-256 of the private instance ID. pattern `^[0-9a-f]{64}$` |

**Responses**

| Status | Description | Body |
|---|---|---|
| 200 | Successful Response | `application/json`, [SubmitterDetail](#submitterdetail) |
| 401 | Missing or wrong admin token. | `application/json`, [ErrorResponse](#errorresponse) |
| 404 | No such pattern, submitter or entry. | `application/json`, [ErrorResponse](#errorresponse) |
| 405 | Wrong HTTP method for the route. Carries Allow. Header: `Allow`. | `application/json`, [ErrorResponse](#errorresponse) |
| 422 | Refused. `code` says why; `reasons` lists gate failures. | `application/json`, [ErrorResponse](#errorresponse) |

### POST /admin/submitters/{public_id}/shadowban

Shadowban Submitter (operation `admin_shadowban_submitter`).

Ban or unban a submitter.

**Parameters**

| Name | In | Type | Required | Description |
|---|---|---|---|---|
| `public_id` | path | string | yes | SHA-256 of the private instance ID. pattern `^[0-9a-f]{64}$` |

**Request body** (required): `application/json`, [ShadowbanRequest](#shadowbanrequest)

**Responses**

| Status | Description | Body |
|---|---|---|
| 200 | Successful Response | `application/json`, [ShadowbanResponse](#shadowbanresponse) |
| 401 | Missing or wrong admin token. | `application/json`, [ErrorResponse](#errorresponse) |
| 404 | No such pattern, submitter or entry. | `application/json`, [ErrorResponse](#errorresponse) |
| 405 | Wrong HTTP method for the route. Carries Allow. Header: `Allow`. | `application/json`, [ErrorResponse](#errorresponse) |
| 422 | Refused. `code` says why; `reasons` lists gate failures. | `application/json`, [ErrorResponse](#errorresponse) |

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

### AdScopeActionRequest

| Field | Type | Required | Description |
|---|---|---|---|
| `action` | [ScopeAction](#scopeaction) | yes |  |
| `active_show_count` | integer or null | no | minimum `0` |
| `id` | string | yes | Permanent ad scope ID: lowercase letters, digits, underscores. pattern `^[a-z0-9_]{1,40}$` |
| `kind` | [ScopeKind](#scopekind) | yes |  |
| `name` | string or null | no | minimum length `1`. maximum length `80` |
| `retired` | boolean or null | no |  |
| `signatures` | array of string or null | no | maximum items `20` |

Unknown fields are refused.

### AdScopeActionResponse

| Field | Type | Required | Description |
|---|---|---|---|
| `ad_scopes_version` | integer | yes | minimum `1` |
| `id` | string | yes | Permanent ad scope ID: lowercase letters, digits, underscores. pattern `^[a-z0-9_]{1,40}$` |
| `kind` | [ScopeKind](#scopekind) | yes |  |
| `state` | [ScopeState](#scopestate) | yes |  |

Unknown fields are refused.

### AdminAdScopes

| Field | Type | Required | Description |
|---|---|---|---|
| `ad_platforms` | array of [AdScope](#adscope) | yes |  |
| `ad_scopes_version` | integer | yes | minimum `1` |
| `candidates` | array of [ScopeCandidate](#scopecandidate) | yes | Proposed, not yet published |
| `networks` | array of [AdScope](#adscope) | yes |  |

Unknown fields are refused.

### AdminPattern

| Field | Type | Required | Description |
|---|---|---|---|
| `ad_platform_id` | string or null | no | pattern `^[a-z0-9_]{1,40}$` |
| `avg_duration` | number or null | yes |  |
| `canonical_hash` | string | yes | pattern `^[0-9a-f]{64}$` |
| `category` | [Category](#category) or null | yes |  |
| `community_id` | string | yes | Server-assigned pattern ID (UUID, lowercase). pattern `^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$` |
| `counted_strikes` | integer | yes | minimum `0` |
| `created_at` | string | yes | format `date-time` |
| `downvotes` | integer | yes | minimum `0` |
| `intro_variants` | array of string | yes | maximum items `5` |
| `last_confirmed_at` | string | yes | format `date-time` |
| `locked` | boolean | yes |  |
| `network_id` | string or null | no | pattern `^[a-z0-9_]{1,40}$` |
| `outro_variants` | array of string | yes | maximum items `5` |
| `removal_reason` | [RemovalReason](#removalreason) or null | no |  |
| `show_hash` | string or null | no | pattern `^[0-9a-f]{64}$` |
| `source_language` | string | yes | Lowercased primary language subtag, as stored and compared. pattern `^[a-z]{2,3}$` |
| `sponsor` | string or null | yes |  |
| `sponsor_aliases` | array of string | yes |  |
| `sponsor_match` | [SponsorMatch](#sponsormatch) | yes |  |
| `status` | [PatternStatus](#patternstatus) | yes |  |
| `submitter` | string | yes | SHA-256 of the private instance ID. pattern `^[0-9a-f]{64}$` |
| `text_template` | string | yes |  |
| `tier` | [Tier](#tier) | yes |  |
| `upvotes` | integer | yes | minimum `0` |
| `variant_of` | string or null | no | pattern `^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$` |

Unknown fields are refused.

### AdminPatternList

| Field | Type | Required | Description |
|---|---|---|---|
| `next_after` | string or null | no | Pass as `after` for the next page. pattern `^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$` |
| `patterns` | array of [AdminPattern](#adminpattern) | yes |  |

Unknown fields are refused.

### Category

MinusPod's SEGMENT_CATEGORIES.

Type: one of `sponsor`, `cross_promo`, `self_promo`, `interaction`, `intro`, `outro`, `recap`.

### CorrectRequest

The fields to change; one that is absent stays as it is. `sponsor: null` clears the sponsor.

| Field | Type | Required | Description |
|---|---|---|---|
| `category` | [Category](#category) or null | no | The corrected category |
| `sponsor` | string or null | no | The corrected sponsor name, under the submission rules. maximum length `60` |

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

### LinkKind

Type: one of `duplicate`, `variant`.

### LinkRequest

| Field | Type | Required | Description |
|---|---|---|---|
| `kind` | [LinkKind](#linkkind) | yes |  |
| `remove_duplicate` | boolean | no | Atomically remove an unlocked duplicate after linking it to an active target. default `false` |
| `target` | string | yes | The pattern this one duplicates or varies. pattern `^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$` |

Unknown fields are refused.

### PatternActionResponse

The pattern after a remove, restore, lock, unlock or link.

| Field | Type | Required | Description |
|---|---|---|---|
| `pattern` | [AdminPattern](#adminpattern) | yes |  |

Unknown fields are refused.

### PatternStatus

Type: one of `active`, `hidden`, `removed`, `archived`.

### RateKind

Type: one of `submissions`, `votes`, `attempts`.

### RateScope

Type: one of `submitter`, `ip_hash`.

### RemovalReason

Type: one of `strikes`, `withdrawn`, `takedown`, `duplicate`, `abuse`, `other`.

### RemoveRequest

| Field | Type | Required | Description |
|---|---|---|---|
| `note` | string or null | no | maximum length `500` |
| `reason` | [RemovalReason](#removalreason) | yes |  |

Unknown fields are refused.

### ScopeAction

Type: one of `add`, `approve`, `retire`, `refresh`.

### ScopeCandidate

| Field | Type | Required | Description |
|---|---|---|---|
| `active_show_count` | integer | yes | minimum `0` |
| `id` | string | yes | Permanent ad scope ID: lowercase letters, digits, underscores. pattern `^[a-z0-9_]{1,40}$` |
| `kind` | [ScopeKind](#scopekind) | yes |  |
| `name` | string | yes |  |
| `signatures` | array of string | yes | maximum items `20` |

Unknown fields are refused.

### ScopeKind

Type: one of `network`, `ad_platform`.

### ScopeState

Type: one of `candidate`, `published`, `retired`.

### ShadowbanRequest

| Field | Type | Required | Description |
|---|---|---|---|
| `banned` | boolean | yes |  |
| `purge` | boolean | no | With a ban: also remove what was published. default `false` |
| `restore` | boolean | no | With an unban: publish what was held back. default `false` |

Unknown fields are refused.

### ShadowbanResponse

| Field | Type | Required | Description |
|---|---|---|---|
| `purged` | integer | yes | minimum `0` |
| `restored` | integer | yes | minimum `0` |
| `shadowbanned` | boolean | yes |  |

Unknown fields are refused.

### ShowArchiveRequest

| Field | Type | Required | Description |
|---|---|---|---|
| `archived` | boolean | yes |  |

Unknown fields are refused.

### ShowArchiveResponse

| Field | Type | Required | Description |
|---|---|---|---|
| `archived` | boolean | yes |  |
| `changed` | integer | yes | minimum `0` |
| `show_hash` | string | yes | pattern `^[0-9a-f]{64}$` |

Unknown fields are refused.

### SponsorMatch

MinusPod's _classify_sponsor values.

Type: one of `exact`, `alias`, `fuzzy`, `unknown`.

### SubmissionCounts

| Field | Type | Required | Description |
|---|---|---|---|
| `active` | integer | yes | minimum `0` |
| `archived` | integer | yes | minimum `0` |
| `hidden` | integer | yes | minimum `0` |
| `removed` | integer | yes | minimum `0` |

Unknown fields are refused.

### SubmitterDetail

| Field | Type | Required | Description |
|---|---|---|---|
| `first_seen` | string | yes | format `date-time` |
| `public_id` | string | yes | SHA-256 of the private instance ID. pattern `^[0-9a-f]{64}$` |
| `role` | string or null | yes | Unused for now |
| `shadowbanned` | boolean | yes |  |
| `submissions` | array of [SubmitterSubmission](#submittersubmission) | yes |  |
| `votes` | array of [SubmitterVote](#submittervote) | yes |  |

Unknown fields are refused.

### SubmitterList

| Field | Type | Required | Description |
|---|---|---|---|
| `next_after` | string or null | no | Pass as `after` for the next page. pattern `^[0-9a-f]{64}$` |
| `submitters` | array of [SubmitterSummary](#submittersummary) | yes |  |

Unknown fields are refused.

### SubmitterSubmission

| Field | Type | Required | Description |
|---|---|---|---|
| `community_id` | string | yes | Server-assigned pattern ID (UUID, lowercase). pattern `^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$` |
| `created_at` | string | yes | format `date-time` |
| `status` | [PatternStatus](#patternstatus) | yes |  |

Unknown fields are refused.

### SubmitterSummary

| Field | Type | Required | Description |
|---|---|---|---|
| `first_seen` | string | yes | format `date-time` |
| `public_id` | string | yes | SHA-256 of the private instance ID. pattern `^[0-9a-f]{64}$` |
| `role` | string or null | yes | `seed` for the reserved submitter of the imported seed |
| `shadowbanned` | boolean | yes |  |
| `shadowbanned_at` | string or null | no | When the ban was set. Null while not banned. format `date-time` |
| `submissions` | [SubmissionCounts](#submissioncounts) | yes | Their patterns, by status |
| `votes_cast` | integer | yes | Votes they hold now. An undone vote is not kept. minimum `0` |

Unknown fields are refused.

### SubmitterVote

| Field | Type | Required | Description |
|---|---|---|---|
| `community_id` | string | yes | Server-assigned pattern ID (UUID, lowercase). pattern `^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$` |
| `counted` | boolean | yes |  |
| `created_at` | string | yes | format `date-time` |
| `hidden` | boolean | yes |  |
| `ip_hash` | string | yes | The hash of the reduced network: an IPv6 /48 since contract 0.9.0. A hash from an earlier /64 matches nothing now. pattern `^[0-9a-f]{64}$` |
| `reason` | [VoteReason](#votereason) or null | no |  |
| `value` | [VoteValue](#votevalue) | yes |  |

Unknown fields are refused.

### Tier

Type: one of `all`, `network`, `ad_platform`, `show`.

### VoteReason

Type: one of `false_positive`, `wrong_sponsor`, `not_an_ad`, `contaminated_text`, `other`.

### VoteValue

Type: one of `up`, `down`, `undo`.

[Back to the README](../README.md)
