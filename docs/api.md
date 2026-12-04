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
| `POST /v1/patterns` | Submit one pattern: 201 created or variant, 200 duplicate, 422 `rejected` with one reason per failed gate |
| `POST /v1/patterns/{community_id}/vote` | Cast, change or undo a vote. The answer is the same whether or not a downvote counted |

Writes carry the private instance ID in the `X-Instance-ID` header. The conventions, the error body and the status codes are in [contract/README.md > Conventions](../contract/README.md#conventions). The four [tiers](how-it-works.md#tiers) decide who a pattern reaches.

## Cache and write limits

The three public read routes use the Workers Cache API through a runtime seam.
Cloudflare documents the Cache API as functional on custom domains only, so
expect every read to reach D1 on `workers.dev`. Each network may make 1000
write attempts a day, refused ones included, so one user behind a shared
address can use up the attempts of everyone on it.

[Back to the README](../README.md)
