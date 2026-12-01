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

## Versioning

- Patch: wording, descriptions, new fixtures for existing behavior.
- Minor: a new route, a new optional field, a new enum value in a response.
- Major: a removed or renamed route or field, a new required request field, a
  changed meaning.

While the version is below 1.0.0 the minor number may carry breaking changes.
Every change to `openapi.json` or the fixtures bumps the version.
