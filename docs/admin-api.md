# Admin API

The `/admin` routes an operator uses to moderate the catalog and manage the ad scope lists, with a request and a response for each.
The routes are generated into [contract/admin-openapi.json](../contract/admin-openapi.json), with their own version, and every route has request and response fixtures in `contract/fixtures/admin_*`. [admin-api-reference.md](admin-api-reference.md) renders that document as a readable page. [Moderation](moderation.md) explains when to use each action.

## Contents

- [Authentication](#authentication)
- [Errors every route can give](#errors-every-route-can-give)
- [GET /admin/ad-scopes](#get-adminad-scopes)
- [POST /admin/ad-scopes](#post-adminad-scopes)
- [POST /admin/ip-hashes/{hash}/shadowban](#post-adminip-hasheshashshadowban)
- [GET /admin/patterns](#get-adminpatterns)
- [POST /admin/patterns/{community_id}/correct](#post-adminpatternscommunity_idcorrect)
- [POST /admin/patterns/{community_id}/link](#post-adminpatternscommunity_idlink)
- [POST and DELETE /admin/patterns/{community_id}/lock](#post-and-delete-adminpatternscommunity_idlock)
- [POST /admin/patterns/{community_id}/remove](#post-adminpatternscommunity_idremove)
- [POST /admin/patterns/{community_id}/restore](#post-adminpatternscommunity_idrestore)
- [POST /admin/shows/{show_hash}/archive](#post-adminshowsshow_hasharchive)
- [GET /admin/submitters](#get-adminsubmitters)
- [GET /admin/submitters/{public_id}](#get-adminsubmitterspublic_id)
- [POST /admin/submitters/{public_id}/shadowban](#post-adminsubmitterspublic_idshadowban)
- [Common tasks](#common-tasks)

## Authentication

Every `/admin` route needs `Authorization: Bearer <token>`. The token is the Worker secret `ADMIN_TOKEN`, at least 32 characters. A missing or wrong token is 401 `unauthorized`, and so is a server whose secret is unset or too short. There is no web UI: the admin API is the only way to moderate. Every answer carries `Cache-Control: no-store`.

```bash
export ADSIEVE_URL=https://your-adsieve-server
export ADSIEVE_ADMIN_TOKEN=...   # from your secret store; never commit or paste it
```

Run these from a shell whose history and logs you control. Never put the token in a URL, in a script in the repository, in an issue or in a CI log.

Every curl below uses `"$ADSIEVE_URL/admin/..."` and the bearer header. The read examples are trimmed responses from the public server with identifiers and text replaced by placeholders. The write examples are the contract fixtures. The commands that page through results use [jq](https://jqlang.org/).

A request with no token:

```bash
curl -sS "$ADSIEVE_URL/admin/patterns"
```

Response, `401`:

```json
{
  "code": "unauthorized",
  "message": "Missing or wrong admin token."
}
```

## Errors every route can give

| Status | `code` | When |
|---|---|---|
| 401 | `unauthorized` | Missing or wrong token. Checked before anything else |
| 422 | `invalid_request` | A path value, query value or body that does not fit: a malformed ID, an unknown enum value, an unknown or missing body field, or a flag combination a route refuses. The message is always `Request refused.` |
| 411, 413 | `length_required`, `payload_too_large` | A body without a valid `Content-Length`, or over 16 KB |

The 404 and 409 answers are listed under each route. The error body is `code` and `message`, as in the [contract](../contract/README.md#conventions).

## GET /admin/ad-scopes

Lists the published ad platforms and networks and the candidates waiting for approval, with their show counts.

```bash
curl -sS "$ADSIEVE_URL/admin/ad-scopes" -H "Authorization: Bearer $ADSIEVE_ADMIN_TOKEN"
```

Response, `200`. Trimmed to 2 of the 10 ad platforms and 2 of the 16 networks:

```json
{
  "ad_scopes_version": 1,
  "ad_platforms": [
    {
      "id": "megaphone",
      "name": "Megaphone",
      "signatures": [
        "megaphone.fm",
        "megaphone.co",
        "traffic.megaphone.fm",
        "cdn.megaphone.fm"
      ],
      "added_in": 1,
      "retired": false
    },
    {
      "id": "acast",
      "name": "Acast",
      "signatures": [
        "acast.com",
        "shows.acast.com",
        "open.acast.com"
      ],
      "added_in": 1,
      "retired": false
    }
  ],
  "networks": [
    {
      "id": "twit",
      "name": "TWiT",
      "signatures": [
        "twit.tv",
        "twit.am",
        "twit network"
      ],
      "added_in": 1,
      "retired": false
    },
    {
      "id": "relay_fm",
      "name": "Relay FM",
      "signatures": [
        "relay.fm",
        "relay fm"
      ],
      "added_in": 1,
      "retired": false
    }
  ],
  "candidates": []
}
```

A candidate has the shape `{"kind", "id", "name", "signatures", "active_show_count"}`; the fixture `admin_get_ad_scopes/200_with_candidates` shows one.

Errors:

| Status | `code` | When |
|---|---|---|
| 401 | `unauthorized` | Missing or wrong token |

## POST /admin/ad-scopes

Adds, approves, retires or refreshes a network or an ad platform. IDs are permanent. The answer carries the new `ad_scopes_version`.

| Field | Type | Notes |
|---|---|---|
| `action` | string | Required. `add`, `approve`, `retire` or `refresh` |
| `kind` | string | Required. `network` or `ad_platform` |
| `id` | string | Required. Lowercase letters, digits and underscores, 1 to 40 characters |
| `name` | string | 1 to 80 characters. Required for `add`; optional for `refresh` |
| `signatures` | list of strings | Up to 20 entries of 1 to 100 characters. Required for `add`; optional for `refresh` |
| `active_show_count` | integer | 0 or more. Required for `refresh`; optional for `add` (default 0) |
| `retired` | boolean | `refresh` only: retire or reactivate a published entry |

What each action does:

- `add` publishes an ad platform at once. A network is added as a candidate, and the maintainer webhook is told when one is configured.
- `approve` publishes a candidate.
- `retire` retires a published entry. The response `state` is `retired`.
- `refresh` updates the show count, and optionally the name, signatures and `retired` flag. `ad_scopes_version` moves only when a published entry changes.

Add an ad platform:

```bash
curl -sS -X POST "$ADSIEVE_URL/admin/ad-scopes" \
  -H "Authorization: Bearer $ADSIEVE_ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"action": "add", "kind": "ad_platform", "id": "adserve_example", "name": "AdServe Example", "signatures": ["adserve.example"], "active_show_count": 1200}'
```

Response, `200`:

```json
{
  "ad_scopes_version": 8,
  "kind": "ad_platform",
  "id": "adserve_example",
  "state": "published"
}
```

Approve a candidate network:

```bash
curl -sS -X POST "$ADSIEVE_URL/admin/ad-scopes" \
  -H "Authorization: Bearer $ADSIEVE_ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"action": "approve", "kind": "network", "id": "example_media"}'
```

Response, `200`:

```json
{
  "ad_scopes_version": 8,
  "kind": "network",
  "id": "example_media",
  "state": "published"
}
```

Refresh an ad platform and retire it:

```bash
curl -sS -X POST "$ADSIEVE_URL/admin/ad-scopes" \
  -H "Authorization: Bearer $ADSIEVE_ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"action": "refresh", "kind": "ad_platform", "id": "megaphone_example", "active_show_count": 1200, "retired": true}'
```

Response, `200`:

```json
{
  "ad_scopes_version": 8,
  "kind": "ad_platform",
  "id": "megaphone_example",
  "state": "retired"
}
```

Errors:

| Status | `code` | When |
|---|---|---|
| 401 | `unauthorized` | Missing or wrong token |
| 404 | `not_found` | `approve`, `retire` or `refresh` for an ID that does not exist (`No such entry.`) |
| 409 | `invalid_state` | `add` for an ID that exists (`That ID already exists. IDs are permanent.`); `approve` on an entry that is not a candidate; `retire` on an entry that is not published or already retired; `refresh` with `retired` on a candidate |
| 422 | `invalid_request` | `add` without `name` or `signatures`; `refresh` without `active_show_count`; `retired` with another action; an unknown field |

## POST /admin/ip-hashes/{hash}/shadowban

Bans or unbans every write from one IP hash. The hash is an HMAC-SHA256 of the client address under the server secret `IP_HASH_SECRET`, with an IPv6 address cut to its /48 first. It is the value a vote shows as `ip_hash` in the submitter view. The route does not check that the hash is known.

| Field | Type | Notes |
|---|---|---|
| `banned` | boolean | Required. `true` bans, `false` unbans |
| `purge` | boolean | Default `false`. With a ban: also hide what was published |
| `restore` | boolean | Default `false`. With an unban: publish what was held back |

```bash
curl -sS -X POST "$ADSIEVE_URL/admin/ip-hashes/3b65ad1d5d04f78cddc590a2507c544f45bf4fcef1727e97679b984f1fdf6d1e/shadowban" \
  -H "Authorization: Bearer $ADSIEVE_ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"banned": true}'
```

Response, `200`:

```json
{
  "shadowbanned": true,
  "purged": 0,
  "restored": 0
}
```

`purged` and `restored` count the patterns changed.

Errors:

| Status | `code` | When |
|---|---|---|
| 401 | `unauthorized` | Missing or wrong token |
| 422 | `invalid_request` | `hash` is not 64 lowercase hex characters; `purge` with an unban; `restore` with a ban |

## GET /admin/patterns

Lists patterns in `community_id` order, 50 by default. Every filter is optional and the filters combine with AND.

| Query | Type | Notes |
|---|---|---|
| `status` | string | `active`, `hidden`, `removed` or `archived` |
| `submitter` | string | A public submitter ID: 64 lowercase hex characters |
| `sponsor_match` | string | `exact`, `alias`, `fuzzy` or `unknown` |
| `downvoted_within_days` | integer | 1 to 90. Only patterns with a downvote that is not hidden, made in that many days |
| `after` | string | A `community_id`: return patterns after it. Use the previous `next_after` |
| `limit` | integer | 1 to 200, default 50 |

Each pattern has the public fields plus `status`, `removal_reason`, `locked`, `submitter`, `sponsor_match`, `canonical_hash`, `show_hash`, `counted_strikes` and `downvotes`. A taken-down pattern keeps its row with empty text.

```bash
curl -sS -G "$ADSIEVE_URL/admin/patterns" -H "Authorization: Bearer $ADSIEVE_ADMIN_TOKEN" \
  --data-urlencode "status=active" --data-urlencode "limit=2"
```

Response, `200`. Trimmed to one pattern; the real answer held two:

```json
{
  "patterns": [
    {
      "community_id": "3f2b8c1e-5a47-4d09-9e6b-0c1d2e3f4a5b",
      "text_template": "This episode is brought to you by Acme. Visit example.com/show for twenty percent off your first order.",
      "intro_variants": [
        "This episode is sponsored by Acme."
      ],
      "outro_variants": [
        "That is example.com/show for twenty percent off."
      ],
      "avg_duration": null,
      "category": "sponsor",
      "sponsor": "Acme",
      "sponsor_aliases": [
        "Acme Inc"
      ],
      "source_language": "en",
      "tier": "all",
      "network_id": null,
      "ad_platform_id": null,
      "variant_of": null,
      "created_at": "2026-05-27T02:31:11Z",
      "last_confirmed_at": "2026-12-04T00:20:06Z",
      "upvotes": 1,
      "status": "active",
      "removal_reason": null,
      "locked": false,
      "submitter": "0000000000000000000000000000000000000000000000000000000000000000",
      "sponsor_match": "exact",
      "canonical_hash": "9c1f00000000000000000000000000000000000000000000000000000000a7e2",
      "show_hash": null,
      "counted_strikes": 0,
      "downvotes": 0
    }
  ],
  "next_after": "3f2b8c1e-5a47-4d09-9e6b-0c1d2e3f4a5b"
}
```

With nothing to list (`status=removed` on a server that has removed nothing):

```json
{
  "patterns": [],
  "next_after": null
}
```

Recent downvotes, from the contract fixture `admin_list_patterns/200_recent_downvotes`:

```bash
curl -sS -G "$ADSIEVE_URL/admin/patterns" -H "Authorization: Bearer $ADSIEVE_ADMIN_TOKEN" \
  --data-urlencode "status=active" --data-urlencode "downvoted_within_days=7" --data-urlencode "limit=50"
```

Paging: `next_after` is the last pattern on the page when more follow, and `null` on the last page. Pass it as `after` until it is `null`:

```bash
after=""
while :; do
  page=$(curl -sS -G "$ADSIEVE_URL/admin/patterns" -H "Authorization: Bearer $ADSIEVE_ADMIN_TOKEN" \
    --data-urlencode "status=active" --data-urlencode "limit=200" \
    ${after:+--data-urlencode "after=$after"})
  printf '%s\n' "$page" | jq -c '.patterns[] | {community_id, sponsor, sponsor_match}'
  after=$(printf '%s' "$page" | jq -r '.next_after // empty')
  [ -n "$after" ] || break
done
```

Errors:

| Status | `code` | When |
|---|---|---|
| 401 | `unauthorized` | Missing or wrong token |
| 422 | `invalid_request` | A filter value outside its allowed values or range, or `after` that is not a UUID |

## POST /admin/patterns/{community_id}/correct

Corrects the sponsor or category of a published pattern (status `active` or `archived`). Use it for a wrong spelling, a wrong category, or a sponsor that should not have been set, instead of removing the pattern and asking for a resubmission.

The corrected values pass the same checks as a submission: the sponsor name rule, the common-word check, the existing aliases, and the sponsor and alias text rules (no mixed scripts, no PII). The category rules apply too. A sponsor, cross promo or self promo needs a name that appears in the text, and intro, outro, recap and interaction carry none and are show tier only. The stored sponsor key and `sponsor_match` are recomputed from the new sponsor. An active pattern outside the show tier gets an `upsert` in the change log, so syncing instances receive the correction on their next sync. An archived pattern, and a show-tier pattern, is changed without a change log entry.

The sponsor is stored as sent. Unlike the display name in `GET /v1/sponsors`, it is not rewritten to the seed list's spelling; `sponsor_match` only records how it compares with the list. Aliases are not changed, so the new sponsor or an existing alias must still appear in the text. A category that carries no sponsor needs `"sponsor": null` in the same request when the pattern has one.

| Field | Type | Notes |
|---|---|---|
| `sponsor` | string or null | Optional. `null` clears the sponsor, which only the show-only categories allow |
| `category` | string | Optional. Sets or changes the category; it cannot be cleared |

Send at least one field. Nothing changes, and no change log entry is written, when the values already match; the pattern is returned as it is.

```bash
curl -sS -X POST "$ADSIEVE_URL/admin/patterns/0b6e5c1a-7d34-4f1e-9a52-3c8d1e6f7a40/correct" \
  -H "Authorization: Bearer $ADSIEVE_ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"sponsor": "ACME"}'
```

Response, `200`: `{"pattern": ...}` with the pattern as in the other pattern actions. Here `sponsor` is `ACME` and `sponsor_match` is `unknown`.

| Status | `code` | When |
|---|---|---|
| 401 | `unauthorized` | Missing or wrong token |
| 404 | `not_found` | No such pattern |
| 409 | `invalid_state` | The pattern is hidden or removed; or the sponsor key would change on a pattern that is linked, as a variant or duplicate or as the target of one (`A linked pattern keeps its sponsor; unlink it first.`); or another active or archived pattern holds the same text for that sponsor (the message names its `community_id`) |
| 422 | `rejected` | The corrected values fail a submission gate; `reasons` lists each by `code`, `field` and `message` |
| 422 | `invalid_request` | No field sent, `category` sent as `null`, or an unknown field |

A spelling that keeps the same sponsor key (a case change, for example) is allowed on a linked pattern. A lock does not block a correction, as it does not block a remove.

## POST /admin/patterns/{community_id}/link

Marks a pattern as a duplicate or variant of another. The scheduled [dedupe job](../jobs/README.md#dedupe-and-refresh) uses it. Both patterns must share sponsor and language.

| Field | Type | Notes |
|---|---|---|
| `kind` | string | Required. `duplicate` or `variant` |
| `target` | string | Required. The `community_id` the pattern duplicates or varies; it must be active |
| `remove_duplicate` | boolean | Default `false`. With `duplicate`: also remove the pattern, in the same batch, when it is active and unlocked |

Link a variant:

```bash
curl -sS -X POST "$ADSIEVE_URL/admin/patterns/2f6d0b81-c4a3-4e97-95b8-7a1e3d60c2f4/link" \
  -H "Authorization: Bearer $ADSIEVE_ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"kind": "variant", "target": "0b6e5c1a-7d34-4f1e-9a52-3c8d1e6f7a40"}'
```

Response, `200`:

```json
{
  "pattern": {
    "community_id": "2f6d0b81-c4a3-4e97-95b8-7a1e3d60c2f4",
    "text_template": "This episode is brought to you by Acme. Acme makes office supplies simple: order online, get free delivery in two days, and save twenty percent on your first order. Go to acme.example slash show and use code SHOW at checkout. That is acme.example slash show.",
    "intro_variants": [
      "This episode is brought to you by Acme. Acme makes"
    ],
    "outro_variants": [
      "SHOW at checkout. That is acme.example slash show."
    ],
    "avg_duration": 38.5,
    "category": "sponsor",
    "sponsor": "Acme",
    "sponsor_aliases": [
      "acme.example"
    ],
    "source_language": "en",
    "tier": "all",
    "network_id": null,
    "ad_platform_id": null,
    "variant_of": "0b6e5c1a-7d34-4f1e-9a52-3c8d1e6f7a40",
    "created_at": "2026-10-02T14:20:11Z",
    "last_confirmed_at": "2026-11-20T08:00:00Z",
    "upvotes": 4,
    "status": "active",
    "removal_reason": null,
    "locked": false,
    "submitter": "84417ae018498988190aa90073a1ca79a39da12f6b9833f45c2c51995e570d30",
    "sponsor_match": "unknown",
    "canonical_hash": "2d6087ce4c12f4685b760e2bbb10022394bdf6e36d2f4047a6ff1438a9778a05",
    "show_hash": null,
    "counted_strikes": 0,
    "downvotes": 0
  }
}
```

Link a duplicate and remove it (`removal_reason` becomes `duplicate`):

```bash
curl -sS -X POST "$ADSIEVE_URL/admin/patterns/2f6d0b81-c4a3-4e97-95b8-7a1e3d60c2f4/link" \
  -H "Authorization: Bearer $ADSIEVE_ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"kind": "duplicate", "target": "0b6e5c1a-7d34-4f1e-9a52-3c8d1e6f7a40", "remove_duplicate": true}'
```

Response, `200`:

```json
{
  "pattern": {
    "community_id": "2f6d0b81-c4a3-4e97-95b8-7a1e3d60c2f4",
    "text_template": "This episode is brought to you by Acme. Acme makes office supplies simple: order online, get free delivery in two days, and save twenty percent on your first order. Go to acme.example slash show and use code SHOW at checkout. That is acme.example slash show.",
    "intro_variants": [
      "This episode is brought to you by Acme. Acme makes"
    ],
    "outro_variants": [
      "SHOW at checkout. That is acme.example slash show."
    ],
    "avg_duration": 38.5,
    "category": "sponsor",
    "sponsor": "Acme",
    "sponsor_aliases": [
      "acme.example"
    ],
    "source_language": "en",
    "tier": "all",
    "network_id": null,
    "ad_platform_id": null,
    "variant_of": null,
    "created_at": "2026-10-02T14:20:11Z",
    "last_confirmed_at": "2026-11-20T08:00:00Z",
    "upvotes": 4,
    "status": "removed",
    "removal_reason": "duplicate",
    "locked": false,
    "submitter": "84417ae018498988190aa90073a1ca79a39da12f6b9833f45c2c51995e570d30",
    "sponsor_match": "unknown",
    "canonical_hash": "2d6087ce4c12f4685b760e2bbb10022394bdf6e36d2f4047a6ff1438a9778a05",
    "show_hash": null,
    "counted_strikes": 0,
    "downvotes": 0
  }
}
```

Errors:

| Status | `code` | When |
|---|---|---|
| 401 | `unauthorized` | Missing or wrong token |
| 404 | `not_found` | The pattern or the target does not exist (`No such pattern.`) |
| 409 | `invalid_state` | Different sponsor or language, or the target is the pattern itself (`A variant needs the same sponsor and language.`); the target is not active, or a duplicate removal was asked for on a pattern that is locked or not active |
| 422 | `invalid_request` | `kind` outside the two values; `remove_duplicate` with `variant`; a missing `target` |

## POST and DELETE /admin/patterns/{community_id}/lock

`POST` locks a pattern so strikes cannot remove it. `DELETE` removes the lock. Neither takes a body, and each answers with the pattern.

```bash
curl -sS -X POST "$ADSIEVE_URL/admin/patterns/0b6e5c1a-7d34-4f1e-9a52-3c8d1e6f7a40/lock" \
  -H "Authorization: Bearer $ADSIEVE_ADMIN_TOKEN"
```

Response, `200`:

```json
{
  "pattern": {
    "community_id": "0b6e5c1a-7d34-4f1e-9a52-3c8d1e6f7a40",
    "text_template": "This episode is brought to you by Acme. Acme makes office supplies simple: order online, get free delivery in two days, and save twenty percent on your first order. Go to acme.example slash show and use code SHOW at checkout. That is acme.example slash show.",
    "intro_variants": [
      "This episode is brought to you by Acme. Acme makes"
    ],
    "outro_variants": [
      "SHOW at checkout. That is acme.example slash show."
    ],
    "avg_duration": 38.5,
    "category": "sponsor",
    "sponsor": "Acme",
    "sponsor_aliases": [
      "acme.example"
    ],
    "source_language": "en",
    "tier": "all",
    "network_id": null,
    "ad_platform_id": null,
    "variant_of": null,
    "created_at": "2026-10-02T14:20:11Z",
    "last_confirmed_at": "2026-11-20T08:00:00Z",
    "upvotes": 4,
    "status": "active",
    "removal_reason": null,
    "locked": true,
    "submitter": "84417ae018498988190aa90073a1ca79a39da12f6b9833f45c2c51995e570d30",
    "sponsor_match": "unknown",
    "canonical_hash": "b0d8267e95bd32949727110cec94c9cfbf86da7ae20243f0e86fb86b0eae96db",
    "show_hash": null,
    "counted_strikes": 0,
    "downvotes": 0
  }
}
```

```bash
curl -sS -X DELETE "$ADSIEVE_URL/admin/patterns/0b6e5c1a-7d34-4f1e-9a52-3c8d1e6f7a40/lock" -H "Authorization: Bearer $ADSIEVE_ADMIN_TOKEN"
```

Response, `200`:

```json
{
  "pattern": {
    "community_id": "0b6e5c1a-7d34-4f1e-9a52-3c8d1e6f7a40",
    "text_template": "This episode is brought to you by Acme. Acme makes office supplies simple: order online, get free delivery in two days, and save twenty percent on your first order. Go to acme.example slash show and use code SHOW at checkout. That is acme.example slash show.",
    "intro_variants": [
      "This episode is brought to you by Acme. Acme makes"
    ],
    "outro_variants": [
      "SHOW at checkout. That is acme.example slash show."
    ],
    "avg_duration": 38.5,
    "category": "sponsor",
    "sponsor": "Acme",
    "sponsor_aliases": [
      "acme.example"
    ],
    "source_language": "en",
    "tier": "all",
    "network_id": null,
    "ad_platform_id": null,
    "variant_of": null,
    "created_at": "2026-10-02T14:20:11Z",
    "last_confirmed_at": "2026-11-20T08:00:00Z",
    "upvotes": 4,
    "status": "active",
    "removal_reason": null,
    "locked": false,
    "submitter": "84417ae018498988190aa90073a1ca79a39da12f6b9833f45c2c51995e570d30",
    "sponsor_match": "unknown",
    "canonical_hash": "b0d8267e95bd32949727110cec94c9cfbf86da7ae20243f0e86fb86b0eae96db",
    "show_hash": null,
    "counted_strikes": 0,
    "downvotes": 0
  }
}
```

Errors:

| Status | `code` | When |
|---|---|---|
| 401 | `unauthorized` | Missing or wrong token |
| 404 | `not_found` | No such pattern |
| 422 | `invalid_request` | `community_id` is not a lowercase UUID |

## POST /admin/patterns/{community_id}/remove

Removes a pattern with a reason. A `takedown` deletes the text and variants and keeps only a hash, so the same text is refused from then on; see [Privacy and retention](privacy.md).

| Field | Type | Notes |
|---|---|---|
| `reason` | string | Required. `takedown`, `duplicate`, `abuse` or `other`. `strikes` and `withdrawn` are set by the server only |
| `note` | string | Up to 500 characters |

```bash
curl -sS -X POST "$ADSIEVE_URL/admin/patterns/0b6e5c1a-7d34-4f1e-9a52-3c8d1e6f7a40/remove" \
  -H "Authorization: Bearer $ADSIEVE_ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"reason": "takedown", "note": "Rights holder request."}'
```

Response, `200`:

```json
{
  "pattern": {
    "community_id": "0b6e5c1a-7d34-4f1e-9a52-3c8d1e6f7a40",
    "text_template": "",
    "intro_variants": [],
    "outro_variants": [],
    "avg_duration": 38.5,
    "category": "sponsor",
    "sponsor": "Acme",
    "sponsor_aliases": [
      "acme.example"
    ],
    "source_language": "en",
    "tier": "all",
    "network_id": null,
    "ad_platform_id": null,
    "variant_of": null,
    "created_at": "2026-10-02T14:20:11Z",
    "last_confirmed_at": "2026-11-20T08:00:00Z",
    "upvotes": 4,
    "status": "removed",
    "removal_reason": "takedown",
    "locked": false,
    "submitter": "84417ae018498988190aa90073a1ca79a39da12f6b9833f45c2c51995e570d30",
    "sponsor_match": "unknown",
    "canonical_hash": "b0d8267e95bd32949727110cec94c9cfbf86da7ae20243f0e86fb86b0eae96db",
    "show_hash": null,
    "counted_strikes": 0,
    "downvotes": 0
  }
}
```

Errors:

| Status | `code` | When |
|---|---|---|
| 401 | `unauthorized` | Missing or wrong token |
| 404 | `not_found` | No such pattern |
| 409 | `invalid_state` | The pattern is already removed (`The pattern is already removed.`). A `takedown` is still accepted for a removed pattern, so its text can be erased |
| 422 | `invalid_request` | `reason` missing, unknown, `strikes` or `withdrawn`; `note` over 500 characters |

## POST /admin/patterns/{community_id}/restore

Republishes a removed pattern, voids its counted downvotes and locks it, so the same votes cannot remove it again. It takes no body. A restore never publishes text a new submission would be refused for.

```bash
curl -sS -X POST "$ADSIEVE_URL/admin/patterns/0b6e5c1a-7d34-4f1e-9a52-3c8d1e6f7a40/restore" \
  -H "Authorization: Bearer $ADSIEVE_ADMIN_TOKEN"
```

Response, `200`:

```json
{
  "pattern": {
    "community_id": "0b6e5c1a-7d34-4f1e-9a52-3c8d1e6f7a40",
    "text_template": "This episode is brought to you by Acme. Acme makes office supplies simple: order online, get free delivery in two days, and save twenty percent on your first order. Go to acme.example slash show and use code SHOW at checkout. That is acme.example slash show.",
    "intro_variants": [
      "This episode is brought to you by Acme. Acme makes"
    ],
    "outro_variants": [
      "SHOW at checkout. That is acme.example slash show."
    ],
    "avg_duration": 38.5,
    "category": "sponsor",
    "sponsor": "Acme",
    "sponsor_aliases": [
      "acme.example"
    ],
    "source_language": "en",
    "tier": "all",
    "network_id": null,
    "ad_platform_id": null,
    "variant_of": null,
    "created_at": "2026-10-02T14:20:11Z",
    "last_confirmed_at": "2026-11-20T08:00:00Z",
    "upvotes": 4,
    "status": "active",
    "removal_reason": null,
    "locked": true,
    "submitter": "84417ae018498988190aa90073a1ca79a39da12f6b9833f45c2c51995e570d30",
    "sponsor_match": "unknown",
    "canonical_hash": "b0d8267e95bd32949727110cec94c9cfbf86da7ae20243f0e86fb86b0eae96db",
    "show_hash": null,
    "counted_strikes": 0,
    "downvotes": 0
  }
}
```

Errors:

| Status | `code` | When |
|---|---|---|
| 401 | `unauthorized` | Missing or wrong token |
| 404 | `not_found` | No such pattern |
| 409 | `invalid_state` | The pattern is not removed; it was a takedown (its text is gone, or the text was taken down); another pattern holds the same text, or the same text is removed under another pattern; the pattern has no stored hash record yet (run the seed import) |
| 422 | `invalid_request` | `community_id` is not a lowercase UUID |

## POST /admin/shows/{show_hash}/archive

Archives a show, which moves its active patterns to `archived`, or unarchives it. Unarchiving publishes the show's archived patterns again where a fresh submission would be accepted.

| Field | Type | Notes |
|---|---|---|
| `archived` | boolean | Required. `true` archives, `false` unarchives |

```bash
curl -sS -X POST "$ADSIEVE_URL/admin/shows/87d96e07d1bf390d144fce80f3c634be66524878ea3133a800b7c597952fc714/archive" \
  -H "Authorization: Bearer $ADSIEVE_ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"archived": true}'
```

Response, `200`:

```json
{
  "show_hash": "87d96e07d1bf390d144fce80f3c634be66524878ea3133a800b7c597952fc714",
  "archived": true,
  "changed": 0
}
```

`changed` is the number of patterns moved.

Errors:

| Status | `code` | When |
|---|---|---|
| 401 | `unauthorized` | Missing or wrong token |
| 404 | `not_found` | No such show (`No such show.`) |
| 422 | `invalid_request` | `show_hash` is not 64 lowercase hex characters; `archived` missing |

## GET /admin/submitters

Lists every submitter in `public_id` order, 50 by default, with how many patterns they have in each status and how many votes they hold. A submitter has a row from their first write, so one who has only voted is listed too. The reserved `seed` submitter that owns the imported patterns is listed like any other, with `role` set to `seed`. The list holds no network hash and no instance ID.

| Query | Type | Notes |
|---|---|---|
| `shadowbanned` | boolean | `true` for banned submitters only, `false` for the others |
| `after` | string | A public submitter ID: return submitters after it. Use the previous `next_after` |
| `limit` | integer | 1 to 200, default 50 |

Each submitter has `public_id`, `role`, `shadowbanned`, `shadowbanned_at` (null while not banned), `first_seen`, `submissions` and `votes_cast`. `submissions` counts their patterns that are `active`, `hidden`, `removed` and `archived`. `votes_cast` counts the votes they hold now; an undone vote is deleted. `next_after` is null on the last page. Pass a `public_id` to [GET /admin/submitters/{public_id}](#get-adminsubmitterspublic_id) for their patterns and votes.

CPU cost: a page of 200 over 2,000 submitters, 20,000 patterns and 50,000 votes took about 1.2 ms unfiltered and about 1.5 ms with `shadowbanned=true`. That was measured on CPython with SQLite locally, not on the Worker, so the 10 ms free-tier fit is expected but not yet measured on the deployed runtime.

```bash
curl -sS -G "$ADSIEVE_URL/admin/submitters" -H "Authorization: Bearer $ADSIEVE_ADMIN_TOKEN" \
  --data-urlencode "limit=2"
```

Response, `200`:

```json
{
  "submitters": [
    {
      "public_id": "0000000000000000000000000000000000000000000000000000000000000000",
      "role": "seed",
      "shadowbanned": false,
      "shadowbanned_at": null,
      "first_seen": "1970-01-01T00:00:00Z",
      "submissions": {
        "active": 0,
        "hidden": 0,
        "removed": 0,
        "archived": 0
      },
      "votes_cast": 0
    },
    {
      "public_id": "84417ae018498988190aa90073a1ca79a39da12f6b9833f45c2c51995e570d30",
      "role": null,
      "shadowbanned": false,
      "shadowbanned_at": null,
      "first_seen": "2026-10-01T12:00:00Z",
      "submissions": {
        "active": 1,
        "hidden": 0,
        "removed": 0,
        "archived": 0
      },
      "votes_cast": 1
    }
  ],
  "next_after": "84417ae018498988190aa90073a1ca79a39da12f6b9833f45c2c51995e570d30"
}
```

Errors: 401 without the token, 422 for a `limit` outside 1 to 200, a malformed `after` or a `shadowbanned` that is not a boolean.

## GET /admin/submitters/{public_id}

Shows one submitter: whether they are shadowbanned, their newest 200 submissions and their newest 200 votes. `public_id` is the SHA-256 of the private instance ID, the `submitter` value on a pattern.

```bash
curl -sS "$ADSIEVE_URL/admin/submitters/0000000000000000000000000000000000000000000000000000000000000000" -H "Authorization: Bearer $ADSIEVE_ADMIN_TOKEN"
```

Response, `200`. This is the reserved `seed` submitter. Trimmed to 2 of its 197 submissions:

```json
{
  "public_id": "0000000000000000000000000000000000000000000000000000000000000000",
  "role": "seed",
  "shadowbanned": false,
  "first_seen": "1970-01-01T00:00:00Z",
  "submissions": [
    {
      "community_id": "3f2b8c1e-5a47-4d09-9e6b-0c1d2e3f4a5b",
      "status": "active",
      "created_at": "2026-06-19T02:23:14Z"
    },
    {
      "community_id": "7a9d4e2c-1b36-4f58-8c0a-9e8d7c6b5a41",
      "status": "active",
      "created_at": "2026-06-19T02:23:14Z"
    }
  ],
  "votes": []
}
```

A vote lists `community_id`, `value`, `reason`, `counted`, `hidden`, `created_at` and `ip_hash`; the contract fixture `admin_get_submitter/200_detail` has one.

Errors:

| Status | `code` | When |
|---|---|---|
| 401 | `unauthorized` | Missing or wrong token |
| 404 | `not_found` | No such submitter (`No such submitter.`) |
| 422 | `invalid_request` | `public_id` is not 64 lowercase hex characters |

## POST /admin/submitters/{public_id}/shadowban

Bans or unbans a submitter. A banned submitter's writes keep succeeding but are stored hidden and never count. The body is the same as for the IP hash route: `banned` (required), `purge` (with a ban) and `restore` (with an unban).

Ban and hide what they published:

```bash
curl -sS -X POST "$ADSIEVE_URL/admin/submitters/84417ae018498988190aa90073a1ca79a39da12f6b9833f45c2c51995e570d30/shadowban" \
  -H "Authorization: Bearer $ADSIEVE_ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"banned": true, "purge": true}'
```

Response, `200`:

```json
{
  "shadowbanned": true,
  "purged": 3,
  "restored": 0
}
```

Unban and publish it again:

```bash
curl -sS -X POST "$ADSIEVE_URL/admin/submitters/84417ae018498988190aa90073a1ca79a39da12f6b9833f45c2c51995e570d30/shadowban" \
  -H "Authorization: Bearer $ADSIEVE_ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"banned": false, "restore": true}'
```

Response, `200`:

```json
{
  "shadowbanned": false,
  "purged": 0,
  "restored": 3
}
```

Errors:

| Status | `code` | When |
|---|---|---|
| 401 | `unauthorized` | Missing or wrong token |
| 404 | `not_found` | No such submitter (`No such submitter.`) |
| 422 | `invalid_request` | `public_id` is not 64 lowercase hex characters; `purge` with an unban; `restore` with a ban |

## Common tasks

Replace the placeholders in angle brackets with values from the earlier answer.

**Review patterns with unknown sponsors.** List them, then remove or lock each one after reading it.

```bash
curl -sS -G "$ADSIEVE_URL/admin/patterns" -H "Authorization: Bearer $ADSIEVE_ADMIN_TOKEN" \
  --data-urlencode "status=active" --data-urlencode "sponsor_match=unknown"
curl -sS -X POST "$ADSIEVE_URL/admin/patterns/<community_id>/remove" -H "Authorization: Bearer $ADSIEVE_ADMIN_TOKEN" -H "Content-Type: application/json" \
  -d '{"reason": "other"}'
```

**Review recently downvoted patterns.**

```bash
curl -sS -G "$ADSIEVE_URL/admin/patterns" -H "Authorization: Bearer $ADSIEVE_ADMIN_TOKEN" \
  --data-urlencode "status=active" --data-urlencode "downvoted_within_days=7"
```

A pattern you decide to keep can be locked so strikes cannot remove it: `POST /admin/patterns/<community_id>/lock`.

**Fix a wrong sponsor or category.** Correct it in place. Clients receive the change as an upsert. A 409 that names another `community_id` means that pattern already holds the text for the corrected sponsor: remove or link one of them first.

```bash
curl -sS -X POST "$ADSIEVE_URL/admin/patterns/<community_id>/correct" -H "Authorization: Bearer $ADSIEVE_ADMIN_TOKEN" -H "Content-Type: application/json" \
  -d '{"sponsor": "Example Co"}'
```

**Take down text.** Remove with the reason `takedown`, then run the public mirror by hand so the text leaves the `data` branch ([Jobs > Public mirror](../jobs/README.md#public-mirror)).

```bash
curl -sS -X POST "$ADSIEVE_URL/admin/patterns/<community_id>/remove" -H "Authorization: Bearer $ADSIEVE_ADMIN_TOKEN" -H "Content-Type: application/json" \
  -d '{"reason": "takedown", "note": "Rights holder request."}'
```

**List every submitter.** Page with `after` until `next_after` is null. Add `shadowbanned=true` to see only the banned ones.

```bash
curl -sS -G "$ADSIEVE_URL/admin/submitters" -H "Authorization: Bearer $ADSIEVE_ADMIN_TOKEN" \
  --data-urlencode "limit=200"
curl -sS -G "$ADSIEVE_URL/admin/submitters" -H "Authorization: Bearer $ADSIEVE_ADMIN_TOKEN" \
  --data-urlencode "limit=200" --data-urlencode "after=<next_after>"
```

**Ban a submitter and hide what they published.** Read the submitter first, then ban with `purge`.

```bash
curl -sS "$ADSIEVE_URL/admin/submitters/<public_id>" -H "Authorization: Bearer $ADSIEVE_ADMIN_TOKEN"
curl -sS -X POST "$ADSIEVE_URL/admin/submitters/<public_id>/shadowban" -H "Authorization: Bearer $ADSIEVE_ADMIN_TOKEN" -H "Content-Type: application/json" \
  -d '{"banned": true, "purge": true}'
```

**Undo a ban.**

```bash
curl -sS -X POST "$ADSIEVE_URL/admin/submitters/<public_id>/shadowban" -H "Authorization: Bearer $ADSIEVE_ADMIN_TOKEN" -H "Content-Type: application/json" \
  -d '{"banned": false, "restore": true}'
```

**Approve a proposed network.** The candidates in the list are networks the refresh job proposed.

```bash
curl -sS "$ADSIEVE_URL/admin/ad-scopes" -H "Authorization: Bearer $ADSIEVE_ADMIN_TOKEN"
curl -sS -X POST "$ADSIEVE_URL/admin/ad-scopes" -H "Authorization: Bearer $ADSIEVE_ADMIN_TOKEN" -H "Content-Type: application/json" \
  -d '{"action": "approve", "kind": "network", "id": "<id>"}'
```

[Back to the README](../README.md)
