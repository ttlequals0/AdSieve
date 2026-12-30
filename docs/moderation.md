# Moderation

What the votes do on their own, and the admin actions for the rest. [design.md](design.md), "Decision: moderation", contains the reasoning. Every action below is an [admin API](admin-api.md) route.

No submission waits for approval. Bad patterns are removed afterward.

- Three counted downvotes remove a pattern. One instance counts once, and
  instances behind one network count once.
- A submitter can withdraw their own pattern with a single downvote, and the
  text can be submitted again. When other networks' strikes are one short of
  removing it, the vote does not withdraw; the pattern waits for removal or
  the operator.
- A restored pattern is locked, so the same votes cannot remove it again until
  the operator unlocks it.
- The operator can remove, restore, lock, correct, and archive, and can shadowban
  a submitter or an IP hash. A shadowban is reversible.

## Operator actions

| Action | Route | Effect |
|---|---|---|
| Remove | `POST /admin/patterns/{community_id}/remove` | Sets the status to `removed` with a reason (`takedown`, `duplicate`, `abuse`, or `other`; `strikes` and `withdrawn` are set only by the server). A hidden pattern remains unpublished. The text is retained so it cannot be resubmitted |
| Takedown | the same route with `reason: takedown` | Deletes the text and variants, retains a hash of the text under both stopword modes, and marks every pattern with either hash removed (a hidden one remains hidden). The text is refused from then on and the pattern cannot be restored |
| Restore | `POST /admin/patterns/{community_id}/restore` | Republishes a removed pattern, voids its counted downvotes and locks it. Refused when a fresh submission of the same text would be refused, and always for a takedown |
| Correct | `POST /admin/patterns/{community_id}/correct` | Changes the sponsor or category of a published (active or archived) pattern in place, for an incorrect spelling or category. The new values must pass the submission gates, and the sponsor key and `sponsor_match` are recomputed. An active pattern outside the show tier gets an `upsert` in the change log, so syncing instances receive the correction. It is refused (409) for a hidden or removed pattern, for a sponsor key change on a linked pattern, and when another active or archived pattern already contains the text for that sponsor; a value that fails a gate is 422 with the reasons. The spelling is stored as sent, not rewritten to the seed list. A lock does not block it |
| Lock and unlock | `POST` and `DELETE /admin/patterns/{community_id}/lock` | A locked pattern is immune to strikes |
| Shadowban | `POST /admin/submitters/{public_id}/shadowban`, `POST /admin/ip-hashes/{hash}/shadowban` | Writes continue to succeed but are stored hidden and never count. `purge` hides what was published, and an unban with `restore` publishes it again. Strike removals that rested only on the banned actor's votes are undone |
| Archive a show | `POST /admin/shows/{show_hash}/archive` | Moves a show's active patterns to `archived`. With `archived: false`, it republishes them where a fresh submission would be accepted |

To ask for a takedown, open an issue with the [takedown request form](https://github.com/ttlequals0/AdSieve/issues/new?template=takedown-request.yml).
After a takedown, run the public mirror by hand so the text leaves the `data` branch ([Jobs > Public mirror](../jobs/README.md#public-mirror)).

[Back to the README](../README.md)
