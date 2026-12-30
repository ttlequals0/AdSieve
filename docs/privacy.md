# Privacy and retention

What the server retains about people with no account, for how long, and how a takedown works. The reasons are explained in [design.md](design.md), "Decision: identity" and "Decision: retention and transparency".

## What the server stores

- Reads store nothing and include no ID, except `GET /v1/quota`, covered below.
- Writes store a hashed instance ID and a salted hash of the IP address. The instance generates the ID at random. The app never stores or logs the raw IP address. An IPv6 address is truncated to its /48 before hashing, and one network counts once for strikes and daily caps.
- The Worker disables Cloudflare's per-request invocation logs, so request
  headers and client IPs are not stored there. `wrangler tail` can still show
  them live to the account owner, and the app's own log lines are retained.
- A show-tier submission names the show, so the server knows that instance processes it. A list of shows tied to one ID is a listening profile.
- A pattern removed by votes or an admin is retained, text included, so the same
  known-bad pattern cannot be resubmitted. A withdrawn pattern is also retained, and
  its text can be submitted again.
- A takedown deletes the text immediately and retains only a hash of it, so the same
  text is still refused. Cached sync pages can continue to serve it for up to the
  cache lifetime: 300 s for the first page of a full sync, shows, ad scopes, the sponsor list, and stats; 60 s for a delta or a later page.
  An instance that already synced it retains it until its next sync.
- Submissions and votes from a shadowbanned submitter are stored hidden and deleted after 90 days. Rate counters from earlier days are deleted hourly.
- Backups use a 30-day retention window, with daily expiry and a bucket lifecycle rule. B2 applies lifecycle deletion periodically, not at the exact age boundary.
- The public mirror has no history. Active patterns are published on the `data` branch, replaced by a single commit on each export. Old commit objects, caches, and copies may remain accessible.

## What the public read routes expose

`GET /v1/sponsors` and `GET /v1/stats` are public, need no ID, and are cached.

- `GET /v1/sponsors` returns a sponsor's display name, its aliases, a count of its visible patterns, and whether the name is on the seed list. It covers only patterns a client can already sync.
- `GET /v1/stats` returns counts: patterns by tier and category, sponsors, shows with an active show-tier pattern, contributors, active users, patterns added per day for 7 days, the head of the change log, and the versions.
- The `shows` figure is a single total. No show name, show hash, or per-show count is published.
- Neither route returns an instance ID, an IP hash, a per-submitter count, a shadowban flag, a strike count, or the number of removed or hidden patterns. The response models have no field for them, and pattern and sponsor counts cover only active patterns outside the show tier.
- `contributors` and `active_users` are the only aggregates about submitters, each a single total.
- `contributors` counts distinct submitters with an active pattern, show tier included, the reserved seed submitter excluded.
- `active_users` counts distinct submitters with a pattern in any status but `hidden` or a vote not stored hidden, the seed submitter excluded. A shadowban alone leaves both totals unchanged because the banned writer's later writes are stored hidden. A ban with `purge` hides the submitter's active patterns, so `contributors` falls, and `active_users` falls unless the submitter has a removed or archived pattern or an earlier vote. A fall in `active_users` is therefore a public trace that a purge happened, though it names no submitter. Counting purged rows would count the banned writer, so the query does not hide it. Hidden rows are deleted after the retention period, and withdrawing a vote deletes it, so "ever" is bounded by both.
- A removed, hidden, taken-down, or shadowbanned pattern is not counted or listed.

`GET /v1/quota` is the one read that includes the `X-Instance-ID` header. It identifies the caller the way a submission does: the server hashes the ID and the client address and reads the counters under those hashes. It stores nothing, creates no counter or submitter row, and charges nothing, so a caller that never wrote is not recorded by asking. The response is `no-store` and returns only that caller's own limits, in the same shape for a shadowbanned caller.

## Takedown requests

Ask for a takedown with the [takedown request form](https://github.com/ttlequals0/AdSieve/issues/new?template=takedown-request.yml), a GitHub issue. The issue is public, so omit private information and the full text of the pattern.
On a valid request, the maintainer [removes the pattern](admin-api.md#post-adminpatternscommunity_idremove) with the reason `takedown`, which deletes the text and retains only a hash.
The maintainer then runs the [public mirror](../jobs/README.md#public-mirror) by hand so the text leaves the `data` branch.

[Back to the README](../README.md)
