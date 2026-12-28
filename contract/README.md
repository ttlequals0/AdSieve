# API contract

The contract is two generated OpenAPI documents plus request and response
fixtures for every route. AdSieve and MinusPod both test against it. The
client document contains the routes a MinusPod instance calls. The admin
document contains the routes the admin router guards, which only the operator
calls. Each has its own version, so an admin change never moves the version a
client pins. Current versions: client 0.19.0, admin 0.5.0.

## What is here

| Path | Holds |
|---|---|
| `openapi.json` | The client document: every route the admin router does not guard, generated from the app. Do not edit by hand |
| `admin-openapi.json` | The admin document: every route the admin router guards, generated from the app. Do not edit by hand |
| `fixtures/index.json` | One entry per client route, method, and status, with the request and response file names. An entry may add `clock_relative` (the body contains dates taken from the clock) and `volatile` (body fields that change with the release or environment); a replay reads both |
| `fixtures/admin-index.json` | The same for the admin routes |
| `fixtures/<operation_id>/` | The request and response files, for both documents |

`info.version` in `openapi.json` is `CONTRACT_VERSION` in
`backend/app/models/common.py`, and `index.json` contains the same value as
`contract_version`. `info.version` in `admin-openapi.json` is
`ADMIN_CONTRACT_VERSION` in the same file, and `admin-index.json` contains it
as `admin_contract_version`. A route is in the admin document when the admin
router guards it, whatever its path. The development-only `/openapi.json` serves
both in one document and states both versions in `info.version`. Every route is
in exactly one document, and a test fails when one is in neither or both. A
schema both documents use is in both, with the same definition.

[docs/api-reference.md](../docs/api-reference.md) and
[docs/admin-api-reference.md](../docs/admin-api-reference.md) render the two
documents as readable pages.

## Regenerate

```bash
uv run python scripts/generate_openapi.py          # rewrite both OpenAPI documents
uv run python scripts/generate_openapi.py --check  # exit 1 when either is out of date
uv run python scripts/generate_api_reference.py          # rewrite both reference pages
uv run python scripts/generate_api_reference.py --check  # exit 1 when either is out of date
```

After you change a model or route, regenerate, edit the fixtures, and bump the
version of the document that contains the route. `tests/test_contract.py` fails when a
checked-in file differs from what the app generates, when a route status has no
fixture, or when a fixture does not match its model.

## How MinusPod uses it

MinusPod retains a copy of `openapi.json` and the client fixtures (`fixtures/index.json` and the
directories it lists) in its own tree, pinned to an AdSieve commit, and records the contract version it copied. It ignores
`admin-openapi.json` and the admin fixtures. Its tests parse each response fixture
with its client code and build each request from the request fixtures. When
the server changes the contract, MinusPod copies the new files and bumps the
pinned version in the same change.

Clients ignore response fields they do not know. The server refuses request
fields it does not know.

## Checking the contract version

`GET /health` and `GET /health/ready` return `version` (the server version) and
`contract_version`, the version of the client document. They return no admin version, and
no client checks one. A client reads `/health` once at the start of a sync and
compares `contract_version` with the one it pinned. It continues to read but pauses
submissions and votes, and explains why, when the server's major differs from the
pinned major or the server's minor is lower than the pinned minor. A server
with the same major and an equal or newer minor is compatible. Older MinusPod
releases compare the minor exactly, so they pause on any minor bump until they
update. A failed read, or a response without `contract_version` (a server older
than 0.2.0), counts as unknown and pauses nothing.

`/health/ready` returns 200 with `status: ready`, or 503 with the same body
shape and `status: not_ready` when the database does not respond.

## Conventions

- Writes include the private instance ID in the `X-Instance-ID` header, 64
  lowercase hex characters. Reads include none, except `GET /v1/quota`, which
  identifies the caller the way a write does and counts nothing.
- A language tag is accepted in MinusPod's shape (`en`, `yue`, `pt-BR`). The
  server stores and returns the lowercased primary subtag.
- A write also requires the `CF-Connecting-IP` header, which Cloudflare sets. The
  server hashes it and never stores or logs the address. A write without a
  valid address is refused with 400 `invalid_request`.
- A refused submission is 422 `rejected` with one reason per failed gate. Each
  reason has the gate's own code (`characters`, `text_length`, `duration`,
  `language`, `category`, `sponsor_name`, `category_rule`, `pii`,
  `variants`, `taken_down`, `previously_removed`, `variant_link`, `tier`) or
  `shape_invalid`. Reasons come in the order of the design's gate table.
- A request with a body requires a valid `Content-Length`: 411 `length_required` without one, 413
  `payload_too_large` over 16 KB. A write on a server without its secret is 503 `unavailable`.
- A 429 includes `Retry-After` in seconds and the same value as `retry_after`.
- `GET /v1/changes` pages contain at most 100 changes, and 100 is the default.
  Edge caching keys on `since` and `limit`, so a client should send a single fixed
  limit. A cursor older than the floor or ahead of the log is 410; only the first is cached.

## Versioning

Each document has its own version, and it moves only with that document and
its fixtures. Every change to `openapi.json` or the client fixtures bumps
`CONTRACT_VERSION`. Every change to `admin-openapi.json` or the admin fixtures
bumps `ADMIN_CONTRACT_VERSION`. Only `CONTRACT_VERSION` is returned by the
health routes and checked by MinusPod, so an admin change cannot pause a
client.

For either document:

- Patch: wording, descriptions, new fixtures for existing behavior.
- Minor: a new route, a new optional field, a new enum value in a response.
- Major: a removed or renamed route or field, a new required request field, a
  changed meaning.

Patch, minor, and major mean what the list above indicates at every version, including below 1.0.0. A minor bump is always additive, and any breaking change bumps the major, so the first breaking change to the client contract makes it 1.0.0.

Recent bumps: client 0.19.0 added the 405 response (`ErrorResponse`, with an `Allow` header) to every route; 0.18.0 added `active_users` to `GET /v1/stats`; 0.17.0 added `GET /v1/sponsors`, `GET /v1/stats`, and `GET /v1/quota`. Clients that accept newer minors continue to write. Older MinusPod releases pause submissions and votes until they update, so deploy a minor bump only after a MinusPod release with the new rule is available. Admin 0.5.0 added the same 405 response; 0.4.0 added `POST /admin/patterns/{community_id}/correct`. No client checks the admin version.

Moving a route from one document to the other, with no change a client can see,
is a patch of the client document.
