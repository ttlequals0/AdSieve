# API contract

The contract is the generated OpenAPI document plus request and response
fixtures for every route. AdSieve and MinusPod both test against it.

## What is here

| Path | Holds |
|---|---|
| `openapi.json` | The OpenAPI document, generated from the app. Do not edit by hand |
| `fixtures/index.json` | One entry per route, method and status, with the request and response file names |
| `fixtures/<operation_id>/` | The request and response files |

`info.version` in `openapi.json` is `CONTRACT_VERSION` in
`backend/app/models/common.py`. `index.json` carries the same value.

## Regenerate

```bash
uv run python scripts/generate_openapi.py          # rewrite contract/openapi.json
uv run python scripts/generate_openapi.py --check  # exit 1 when it is out of date
```

Change a model or route, regenerate, edit the fixtures, bump the version.
`tests/test_contract.py` fails when the checked-in file differs from what the
app generates, when a route status has no fixture, or when a fixture does not
match its model.

## How MinusPod uses it

MinusPod keeps a copy of `openapi.json` and `fixtures/` in its own tree and
records the contract version it copied. Its tests parse each response fixture
with its client code and build each request from the request fixtures. When
the server changes the contract, MinusPod copies the new files and bumps the
pinned version in the same change.

Clients ignore response fields they do not know. The server refuses request
fields it does not know.

## Checking the contract version

`GET /health` and `GET /health/ready` return `version` (the server version) and
`contract_version`. A client reads `/health` once at the start of a sync and
compares `contract_version` with the one it pinned. When the major and minor
numbers differ, it keeps reading but pauses submissions and votes and says
why. A failed read, or an answer without `contract_version` (a server older
than 0.2.0), counts as unknown and pauses nothing.

`/health/ready` answers 200 with `status: ready`, or 503 with the same body
shape and `status: not_ready` when the database does not answer.

## Conventions

- Writes carry the private instance ID in the `X-Instance-ID` header, 64
  lowercase hex characters. Reads carry none.
- A language tag is accepted in MinusPod's shape (`en`, `yue`, `pt-BR`). The
  server stores and returns the lowercased primary subtag.
- A write also needs the `CF-Connecting-IP` header, which Cloudflare sets. The
  server hashes it and never stores or logs the address. A write without a
  valid address is refused with 400 `invalid_request`.
- A refused submission is 422 `rejected` with one reason per failed gate. Each
  reason has the gate's own code (`characters`, `text_length`, `duration`,
  `language`, `category`, `tags`, `sponsor_name`, `category_rule`, `pii`,
  `variants`, `taken_down`, `previously_removed`, `variant_link`, `tier`) or
  `shape_invalid`. Reasons come in the order of the design's gate table.
- A body-carrying request needs a valid `Content-Length`: 411 `length_required` without one, 413
  `payload_too_large` over 16 KB. A write on a server without its secret is 503 `unavailable`.
- A 429 carries `Retry-After` in seconds and the same value as `retry_after`.
- `GET /v1/changes` pages hold at most 100 changes, and 100 is the default.
  Edge caching keys on `since` and `limit`, so a client should send one fixed
  limit. A cursor older than the floor or ahead of the log is 410; only the first is cached.

## Versioning

- Patch: wording, descriptions, new fixtures for existing behavior.
- Minor: a new route, a new optional field, a new enum value in a response.
- Major: a removed or renamed route or field, a new required request field, a
  changed meaning.

While the version is below 1.0.0 the minor number may carry breaking changes.
Every change to `openapi.json` or the fixtures bumps the version.
