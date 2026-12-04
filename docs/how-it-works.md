# How it works

The flow of a pattern from one MinusPod instance to the others, and the four tiers a pattern can be shared at.
[design.md](design.md) holds the decisions behind it and the [glossary](glossary.md) defines the terms.

1. An operator picks patterns in MinusPod, reviews each one, and confirms it.
   The instance cleans the text, checks it against the catalog for duplicates,
   and sends it. This needs no account and no git.
2. The server validates the submission and publishes it at once if it passes.
   There is no approval queue.
3. Other instances pull changes since their last sync, daily or weekly.
   Matching happens on the instance, so the server never sees what an instance
   listens to.
4. An operator can upvote or downvote a synced pattern. Three downvotes from
   different instances on different networks remove it.

The model follows [SponsorBlock](https://sponsor.ajay.app/), which MinusPod
already uses for YouTube feeds. SponsorBlock stores timestamps for one video.
AdSieve stores text that can match across many shows.

AdSieve is an independent project. It is not affiliated with SponsorBlock and
uses none of its code.

## Tiers

A pattern is shared at one of four tiers.

| Tier | Holds | Reaches |
|---|---|---|
| All | Sponsor reads that air on any show | Every instance, filtered locally by tags and language |
| Network | Patterns for one publisher's shows | Every instance, applied only to matching feeds |
| Ad platform | Patterns for one ad-insertion service | Every instance, applied only to feeds on that platform |
| Show | Intros, outros, recaps and host reads for one show | Instances that have that show, fetched by hash prefix |

[Back to the README](../README.md)
