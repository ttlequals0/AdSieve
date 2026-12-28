# AdSieve, the community pattern server: design

Terms used here are defined in the [glossary](glossary.md).

Status: design agreed and built. The server is deployed. Its read, write, and admin routes and its cleanup and repair tasks run.
The backup, mirror export and dedupe jobs are enabled. Ad scope refresh completed its first report-only run on 2026-12-09 and changes nothing until the maintainer chooses thresholds.
MinusPod 2.104.1 ships the client for sync, submission, and votes.
[Implementation status](status.md) has the table; this document holds decisions.
The app-side work for build steps 1 and 2 is itemized in
[MinusPod app work, steps 1 and 2](minuspod-app-steps-1-2.md).

File paths such as `src/community_sync.py` refer to the
[MinusPod repository](https://github.com/ttlequals0/MinusPod).

## Context

Community patterns were shared through the main repository. A contributor
exported a bundle from the Patterns page, forked the repo, committed the file under
`patterns/community/`, and opened a pull request. CI
(`src/tools/community_pattern_validator.py` and three workflows) re-ran the
quality gates and the dedupe check, and a maintainer merged by hand. Instances
that opted in pulled a thin index from `raw.githubusercontent.com` on a cron
(`src/community_sync.py`).

It got little use. The catalog held 197 patterns for 139 sponsors, 196 of
them in the `sponsor` category, and the directory's history showed a single
committer. Three things held it back:

- Submitting required git, a GitHub account, and a pull request.
- Nothing flowed back. `confirmation_count`, `false_positive_count`, and
  `last_matched_at` were stripped on export and never returned, so a bad pattern
  left the catalog only through another pull request.
- Sync was disabled by default, and nothing told the operator it existed.

MinusPod already communicates with a server of this shape for YouTube feeds.
`src/youtube/sponsorblock.py` and `src/youtube/sponsorblock_submit.py` read and
submit SponsorBlock segments with an anonymous user ID and handle 409, 403, and
429 outcomes.

## Goal

An operator can submit a human-verified pattern and upvote or downvote a
synced one from the UI with no account and no git. Submissions
reach other instances on their next sync without a maintainer in the path. Bad
patterns leave the catalog through downvotes from other instances, with an admin
API as the backstop.

## Non-goals

- A quorum before a pattern goes live. The user base is too small.
- An approval queue.
- VIP users, reputation scores, or warnings. The schema leaves room for a
  role; nothing reads it yet.
- Automatic telemetry. No match counts or usage reports are sent.
- An LLM on the server.
- Editing a published pattern. A changed ad script is a new pattern.
- Sharing audio fingerprints. Unchanged from the
  [audio fingerprint spec](https://github.com/ttlequals0/MinusPod/blob/main/docs/specs/2026-11-11-audio-fingerprint-design.md).
- A web UI for moderation.
- Porting code from SponsorBlockServer. It is AGPL-3.0, and MinusPod is MIT.
  It is a design reference only.

## Decision: where it runs

The service is named AdSieve. It is a Cloudflare Worker with a D1 database, in
its own repository (`ttlequals0/AdSieve`), served from
`adsieve.minuspod.app`. The README states that it is independent of
SponsorBlock.

It is written in Python with FastAPI, on Cloudflare's Python Workers runtime.
See "Decision: language and repository layout".

Both run on the free tier. The limits that shape the design
(https://developers.cloudflare.com/workers/platform/limits/,
https://developers.cloudflare.com/d1/platform/pricing/):

| Limit | Free | Consequence |
|---|---|---|
| CPU per request | 10 ms | The expensive similarity comparison runs on the client. One pattern per submit request. Python and FastAPI run over it on the deployed Worker; see "Decision: language and repository layout" |
| D1 rows read | 5 million per day | Full-sync pages are cached at the edge. Delta syncs read only new change rows |
| D1 rows written | 100,000 per day | Not a constraint |
| D1 database size | 500 MB | Not a constraint at a few KB per pattern |
| D1 queries per request | 50 | Not a constraint at one pattern per request |

Exceeding a daily D1 limit blocks queries until 00:00 UTC. Workers Paid is $5
per month per account and lifts every limit above; moving to it requires no
redesign.

D1 is the source of truth. A public mirror of active patterns and a private
daily backup of the entire database are implemented in `jobs/`; see "pattern data,
mirror and backup". D1's own point-in-time restore covers 7 days on the free tier.

The server URL is a client setting, so an operator can point an install at a
self-hosted server or a fork.

## Decision: language and repository layout

Python with FastAPI, laid out after
[python-webapp-template](https://github.com/ttlequals0/python-webapp-template).
The template supplies structure and conventions. Hosting remains on Workers.

Kept from the template:

- The package layout under `backend/app/`: `api/` with a versioned router,
  `core/`, `models/`, `services/`, `utils/`, `config.py`, `main.py`.
- Health endpoints, environment-based settings, a 404 and 500 handler.
  `/health/ready` runs one query and logs only the exception type when it fails.
- Ruff, Black, mypy in strict mode, pytest, pre-commit, and a local script
  (`scripts/run_ci_checks.sh`) that runs what CI runs. CI
  (`.github/workflows/main.yml`) runs it on Python 3.14 with read-only
  `contents` permission.

Changed because the target is a Worker:

| Template | AdSieve | Reason |
|---|---|---|
| SQLAlchemy and Alembic | A small `Database` interface over the D1 binding and plain SQL migration files | D1 is reached through a binding, not a driver |
| Docker, nginx, Supervisor | `wrangler.toml` and a Worker deploy | A Worker is not a container |
| React frontend | None | There is no web UI |
| Poetry | uv and pywrangler | Cloudflare's Python tooling |
| JWT and user model | A hashed instance ID and an admin token | No accounts |

```
backend/
  entry.py           Worker entry point; the only file that imports the runtime
  app/
    main.py          FastAPI app
    config.py
    api/
      health.py
      v1/            patterns, votes, sync, shows, ad_scopes, sponsors, stats, quota
      admin/         patterns, submitters, ip_bans, ad_scopes
    core/            database (D1), migrations, runtime seams, security (ID and IP hashing, admin token)
    models/          request and response schemas
    services/        gates, variants, similarity, pii, common_words, submit, voting, strikes,
                     refusals, limits, rate_limits, notifications, moderation, shadowban,
                     catalog, maintenance, admin_scopes
    utils/           shared_rules (vendored into MinusPod), variant_rules, clock
migrations/          SQL files for D1
contract/            client and admin OpenAPI documents and fixtures
scripts/             contract and reference generators, seed import, vendoring, replay and CI scripts
tests/               pytest suite, kept out of the Worker bundle
jobs/                backup, mirror export, dedupe, ad scope refresh
docs/
assets/
```

`backend/entry.py` wraps the FastAPI app for the runtime. Keeping that import
out of `app/` lets the app run under plain Python.

Tests run against the standard library's SQLite behind the same `Database`
interface. D1 is SQLite, so the same SQL and the same migration files run on
both.

CPU time on the deployed Worker was measured on 2026-12-09 with `pywrangler tail`, three requests to each read route at version 0.7.0. It was 10 to 159 ms per request, and `/health` took 56, 76, and 102 ms. On every route at least two of the three exceeded the 10 ms free-tier figure, and every request returned 200. Cloudflare documents some tolerance for a Worker that runs over and gives no amount. Its pages do not say whether the tail figure includes loading the Python snapshot.
If the tolerance ends, Workers Paid at $5 per month is the fallback, and nothing
else in the design changes.

Decided 2026-12-09: the overrun is an accepted risk while AdSieve is in beta. Workers Paid or a CPU reduction is revisited before general release.

Both sides are Python, so the small rules that client and server must agree
on are written once, in `backend/app/utils/shared_rules.py`. The module uses
the standard library only and exports:

- Canonicalization: `canonicalize_for_dedupe`, `canonical_forms` (the canonical
  text under both stopword modes), `drop_stopwords`, `hash_canonical` and
  `canonical_hash`.
- Character rules: `clean`, `validate_text` and `validate_text_fields`.
- The sponsor name rule: `validate_name_chars`, `validate_sponsor_name` and its
  limits (60 characters, 6 words, 10 aliases).
- `names_in_text`, the whole-word name match, which needs no word boundary
  at the edge of a name in an unspaced script.

The module is vendored into MinusPod as a byte-identical copy. It contains
`SHARED_RULES_VERSION` (`1.1.0`), and any change to it bumps that
constant. The test vectors in `tests/vectors/` are recorded from MinusPod's own
functions by `scripts/generate_shared_rules_vectors.py` and include the version they
were recorded at, and a test fails when it differs from the constant. The
mixed-script word check is not part of the module: it runs on the server only.

## Decision: identity

SponsorBlock model. When the operator chooses "receive and contribute", the
instance generates a private ID of 32 random bytes, hex encoded, with no
operator step. It is stored the way the SponsorBlock user ID is
(`set_or_clear_secret`). Choosing "receive" alone generates nothing. The
client sends the private ID on every write. The server stores only
`SHA-256(private ID)` as the public submitter ID. One round is enough because
the input is 256 random bits, not a user-chosen string.

Reads include no ID. The server cannot tell which instance synced.

The server also stores `HMAC-SHA256(IP, server secret)` on each write, taken
from `CF-Connecting-IP`. An IPv6 address is reduced to its /48 first, so one
network is a /48 for strikes and for caps. The raw address is never stored or
logged.

Settings displays the ID for copying and accepts a pasted one, so an operator can
keep an identity across a reinstall and still withdraw earlier submissions.
There is no reset button. A reset cannot be prevented, since the ID is made on
the operator's own machine, so the control that holds against a repeat abuser
is the IP hash.

## Decision: submission

`POST /v1/patterns` accepts one pattern per request. The client loops over a
selection.

The client builds the payload with the existing export pipeline
(`src/community_export.py`): quality gates, PII strip, metadata strip, sponsor
classification. These things change:

- The server assigns `community_id`. The client stops generating one.
- A pattern is eligible only after the operator confirms it in the review
  step. The confirm is a step in the UI; the app's own API accepts a queued
  pattern without it. The `confirmation_count >= 1` gate is dropped. More false positives
  than confirmations still rejects.
- Disabled and retired patterns, and patterns not matched within Pattern
  Cleanup's "Retire after (days unused)" setting, are left out of the list.
- `source_language` is required.
- A community pattern the operator edited locally can be submitted. It is
  sent as a variant of the pattern it came from.
- The client syncs to the latest cursor and runs dedupe before sending. See
  the dedupe section.

The server trusts nothing from the client and validates before anything is
written to D1:

| Gate | Rule |
|---|---|
| Shape | Known fields only, correct types, body under 16 KB, at most 500 entries in a variant list |
| Characters | See the sanitization section |
| Length | `text_template` 50 to 3500 characters |
| Duration | `avg_duration` above 0 and at most 300 seconds when present |
| Language | `source_language` present, in MinusPod's tag shape: two or three letters and optional subtags (`en`, `yue`, `pt-BR`). The server retains the lowercased primary subtag and checks no code list |
| Category | One of the seven segment categories, or absent |
| Sponsor name | Passes the sponsor name rule in the sanitization section. A name or alias made only of common words is refused, also once a domain suffix (a two-letter country suffix or a listed generic one) is removed ("show.com"), unless it is on the seed list. An alias has at least 3 characters |
| Category rules | `sponsor`: sponsor required and named in the text. `cross_promo`, `self_promo`: a name required and named, not checked against the sponsor list. `intro`, `outro`, `recap`, `interaction`: no sponsor, show tier only |
| PII | Consumer-domain email or non-toll-free phone number rejects the pattern |
| Exact duplicate | Hash of the canonical text is not already published for that sponsor and language. Removed and taken-down text is refused on the hash alone, whatever the sponsor or language, under both stopword modes (`previously_removed`, `taken_down`). Withdrawn text is not refused |
| Variants | A variant that fails is dropped and the pattern is accepted. A variant requires at least 20 characters after trimming, at least 3 distinct canonical words (6 distinct character chunks for scripts written without spaces), and at least 30 percent of its distinct words occurring in the text, wherever they sit. MinusPod merges variants from several episodes into one pattern, so they differ in wording from the template, and position says little. Exact copies collapse into the first, and more than 5 distinct variants on a side refuse the submission. A published pattern never holds more than 5 variants on a side. The seed import retains the first 5 distinct, using the same collapse as the gate (`variant_rules.capped`), and a scheduled repair caps older rows. A forbidden character, personal data, or a mixed-script word in a variant also refuses it, as it does in the text. The server cannot tell generic speech from ad speech in a variant that is part of the template. The defenses are strikes, the client's own check before it cuts, and the admin lock |
| Variant link | A claimed `variant_of` is an active pattern with the same sponsor and language |
| Tier | All, network, ad platform, or show. A network or ad platform ID must be a published, non-retired ad scope |

The other-advertiser check is not a server gate. The client runs the same
test pattern learning uses (`_contaminating_brands`), and the server runs a
cheap version as a notification signal, so the two do not have to agree
exactly.

The client's review step displays each pattern's cleaned text, dedupe result, tier, a
"long" flag from 120 to 300 seconds, and a "new sponsor, check the spelling"
flag. Each pattern gets its own confirm because the automatic checks cannot
tell a clean pattern from a stitched one.

The client cleans and the server rejects. A pattern that still fails on
arrival came from a modified client or a hand-built request, and silently
fixing it would hide that.

The sponsor seed list is vendored into the server
repository from `src/seed_data/` by a script. Server CI fails when the
vendored copy differs from the main repository's.

A sponsor that is not in the seed list is accepted, as today, and marked
`sponsor_match = unknown` for the admin listing. The values are `exact`, `alias`,
`fuzzy`, and `unknown`. A non-seed name that contains a seed name, or sits inside
one, is `fuzzy`. The Unknown Sponsor webhook fires for `unknown` only.

Results:

| Result | HTTP status | Meaning |
|---|---|---|
| `created` | 201 | Published. Response includes the `community_id` |
| `variant` | 201 | Published and linked to the pattern it resembles |
| `duplicate` | 200 | Exact duplicate. Not stored. Counted as a confirm on the existing pattern, whose `community_id` is returned |
| `rejected` | 422 | Failed a gate. Reasons listed |
| `rate_limited` | 429 | With `Retry-After` |

A request can also fail before the gates: 400 for a missing or malformed
instance ID or client address, 411 and 413 for the body rules under "abuse
limits", 503 on a server without its secret.

Every `created`, `variant`, and `duplicate` response includes `dropped_variants`: the variants not kept, each with its side, its position in the submitted list, and a reason (`duplicate` for an exact copy after canonicalization, `too_short`, `no_words`, `too_few_words`, or `no_overlap`). It is empty when nothing was dropped. Variants are not part of any hash, so the same text with and without a weak variant is the same pattern.

A shadowbanned submitter receives the response an unbanned one would get for the
same request. A duplicate of a published pattern returns `duplicate`, repeating
their own held text returns `duplicate` with the earlier ID, and a new text
returns `created` or `variant` with a `community_id` that is never published.
The same variants are dropped and listed. Their writes are stored hidden and
count for nothing.

## Decision: dedupe

The client does the comparison. It already holds the entire catalog, and its
Python comparison would not fit in the Worker's CPU limit.

Before submitting, the client syncs to the latest cursor, then compares the
pattern against its local community patterns for the same sponsor and
language, on text canonicalized by `canonicalize_for_dedupe`:

- 95% or more similar: nothing is submitted. The client sends a confirm on the
  existing pattern, and the dialog shows which one.
- 75% to 94%: submitted with `variant_of` set.
- Below 75%: submitted as new.

The existing cutoffs and comparison are retained, so the bands mean what they mean
today.

The client is open source and a request can be built by hand, so the server
does not believe a claim of "new". It keeps three safeguards:

- The exact-duplicate and variant-link gates in the submission table. Both are
  single lookups.
- A cheap similarity signal against the same sponsor's patterns: word overlap,
  or character chunks for scripts without word spacing. It never rejects. When
  a pattern submitted as new looks like a near-duplicate, the server publishes
  it and notifies the maintainer by webhook.
- A scheduled job outside the Worker runs the client's Python comparison
  over active patterns and marks late duplicates and variants via the
  admin API. It keeps scopes separate and respects locked rows. Duplicate
  linking and removal commit together, while the target is still active.
  This catches two honest clients submitting the same new ad between syncs.

Variant text is never merged into an existing pattern. Anonymous input does
not modify a live pattern.

## Decision: sanitization

Pattern text and sponsor names are anonymous free text that ends up in a
database, a web UI, a webhook, file names, regular expressions, and LLM
prompts. It is checked at three points with the same rules:

1. The client cleans the text before sending and displays the cleaned text in
   the submit dialog.
2. The server validates before the insert and rejects on failure.
3. The client validates again on sync, before writing to its own database. A
   self-hosted or compromised server is untrusted input as well.

Character rules for every text field:

- Unicode is normalized to one form first, so lookalike encodings cannot dodge
  the exact-duplicate hash.
- Rejected: HTML tags and angle brackets, control characters, null bytes,
  zero-width and other invisible characters, direction-override characters,
  and a word that mixes Latin letters with Cyrillic or Greek ones. The last
  rule is server-only, so older local text on a client is never hidden by it.

Sponsor name and alias rule:

- Letters, marks, and digits from any script, spaces, and a small punctuation
  set (`& . ' - + ! / , ( )`).
- At most 60 characters and 6 words. At most 10 aliases.
- Not only common words: English stopwords in every language, the stopwords
  of the declared language where the server has a list, and generic podcast
  words, such as show, episode, and today. The list is in one place in the server.

Per destination:

| Destination | Protection |
|---|---|
| D1 | Bound parameters only. No query is built by joining strings; CI lints for it. Category and downvote reason are checked against fixed lists first |
| Browsers | The API returns JSON only, with `nosniff` and a strict content type |
| MinusPod UI | React escaping. A test pins that pattern fields are never rendered as raw HTML |
| Webhook | Markdown and mentions are escaped |
| GitHub export | The mirror writes one `catalog.json`, so no file name comes from sponsor text. Show-tier rows include their show hash |
| Client regex | Sponsor names and aliases are escaped before use. A test feeds hostile input |
| LLM prompts | See below |

Prompt injection. Importing a community pattern creates its sponsor in
`known_sponsors` (`get_or_create_known_sponsor`), and
`get_claude_sponsor_list` in `src/sponsor_service.py` joins sponsor names
into the detection and reviewer prompts. Without a rule, a synced name of up to
100 characters would reach the model on every instance. Two fixes, both required:

- The sponsor name rule above.
- A sponsor created by sync is excluded from the prompt sponsor list unless it
  is in the seed list.

Character rules cannot stop an instruction written in ordinary words, in any
language. The second fix is the protection; the first limits the damage.

Pattern text does not reach a prompt through sync. It enters a prompt only in
Pattern Cleanup, which reviews local learned patterns.

## Decision: languages

Every language works correctly from the first release, with no per-language
tuning. SponsorBlock offers nothing to copy: it stores timestamps, not text,
so it has no language handling.

- Canonicalization is Unicode-aware: case-folded, keeping letters and digits
  from every script.
- Every new submission includes `source_language`.
- Dedupe compares within a language.
- For languages written without spaces between words (Chinese, Japanese,
  Thai), the "sponsor named" and "foreign sponsor" gates use substring
  matching, and the server's similarity signal uses character chunks.
- The English stopword, day and month lists remain and apply to English only.
  Other languages dedupe without them.
- The toll-free list covers the US, Canada, the UK, and Australia. Elsewhere a
  sponsor's phone number is stripped as PII. That is a safe failure and is
  left as it is.
- The client retains only patterns in languages its podcasts use, decided
  locally like the category filter. The server never learns which.
- A pattern with no language retains its current meaning on the client: it is
  tried against every language.

## Main app to-do

Work in the main app that the pattern server depends on, each a bug or gap in the code released at the time. Ticked items are verified at MinusPod `HEAD`. Every item is built as of 2.104.16.

### Languages

- [x] `canonicalize_for_dedupe` (now in `src/utils/shared_rules.py`, tested in `tests/unit/test_pattern_similarity_unicode.py`) kept
  only `a-z`, `0-9`, and whitespace. A Japanese, Russian, or Arabic pattern
  canonicalized to an empty string and never deduped; an accented "e" was dropped from a word.
  Make it Unicode-aware. This changes dedupe and merge results for existing
  non-English patterns on every install.
- [x] `word_boundary_re` (`src/utils/text.py`, tested in `tests/unit/test_utils_text.py`) required a non-word character
  on both sides of a sponsor name. In Chinese or Japanese text, the neighbors
  are always word characters, so the sponsor-named gate rejected valid
  patterns. Use substring matching for languages without word spacing.
- [x] The main text matcher builds its TF-IDF index with
  `stop_words='english'` (`_ensure_initialized` in
  `src/text_pattern_matcher.py`), and so does the false-positive matcher
  (`matches_false_positive`). Apply the English list to English patterns only.
  Built in MinusPod 2.104.16: only English patterns receive the English list, and the false-positive check receives the feed language.
- [x] All 197 published patterns had `source_language` null, so they were
  tried against podcasts in every language. They are all English; set `en` on
  import to the server (`--fill-language en`).
- [x] The export pipeline allowed a null `source_language`. Require it
  (`_quality_gates`, `check_readiness` in `src/community_export.py`), and
  fill it from the transcript language for patterns learned before the field
  existed.

### Safety of synced data

- [x] Synced sponsor names reached the detection and reviewer prompts through
  `get_claude_sponsor_list` in `src/sponsor_service.py`. Apply the sponsor
  name rule in `sanitize_sponsor_name` and exclude sync-created sponsors that
  are not in the seed list from the prompt list
  (`tests/unit/test_synced_sponsor_prompt.py`).
- [x] Add the character rules to the client's import and sync paths
  (`validate_pattern` in `src/pattern_service.py`,
  `tests/integration/test_pattern_import_characters.py`).
- [x] Test that pattern fields are never rendered as raw HTML in the UI
  (`frontend/src/test/untrustedMarkup.ts`, used by the pattern, sponsor, and
  export dialog tests).
- [x] Test the regex builders against hostile sponsor names and aliases
  (`tests/unit/test_brand_matchers_hostile_terms.py`).

### Scope

- [x] The upstream show GUID was not stored. `rss_parser` minted a GUID for the
  served feed and parsed upstream tags for passthrough only. Store the
  upstream GUID per podcast, declared or derived from the canonical source
  URL (`source_guid` in `src/api/feeds.py`, `src/utils/source_guid.py`).
- [x] Test that the served GUID is never sent to the pattern server.
  `tests/unit/test_served_guid_never_sent.py` checks the GUID, its hash, and its
  prefix against outgoing requests.
- [x] Community patterns were forced to `global` on export and on import.
  The tier is preserved (`src/community_import_scope.py`).
- [x] `pattern_passes_scope` in `src/utils/pattern_scope.py` understood
  global, network, and podcast. Ad platform scope is in the scope check, the
  `ad_patterns` scope constraint, and the text matcher.
- [x] A network name typed by the operator on a feed is local and cannot be
  shared. Only IDs from the ad scope lists are shareable
  (`_feed_facts_for` in `src/community_export.py`).
- [x] Move `KNOWN_NETWORKS` and `DAI_PLATFORMS` out of code into
  `ad_scope_networks` and `ad_scope_platforms`, seeded from the built-in
  lists (`src/ad_scope_seed.py`, `src/database/ad_scope.py`), and updated
  from `GET /v1/ad-scopes` on sync. Neither name remains in `src/`.

### Submission gates

Running the validation of the time on 999 local patterns gave 166 ready and
833 rejected. Most rejections were not bad patterns. All items below are
ticked at `HEAD` (`src/community_export.py`) unless marked.

- [x] `sponsor_id is required` and "sponsor name does not appear in text"
  reject every pattern that has no sponsor by nature: intros, outros, recaps, and
  interaction. Make the gates depend on category.
- [x] `confirmation_count must be >= 1` is the most common rejection. It is
  replaced by the per-pattern confirm in the submit review.
- [x] The foreign-sponsor gate is mostly false alarms, of three types:
  - Sponsor names that are ordinary words: Simple, Privacy, Keeps, Jobs, Calm,
    Native, Sync, Session, Ring, Levels.
  - The show's or network's own name in a host read: Security Now, TWiT.
  - One company under two sponsor rows: Rocket Mortgage and Quicken Loans,
    Progressive and Progressive Insurance, GRC and SpinRite, DraftKings and
    DraftKings Sportsbook, Hims and Hims.com.
- [x] `avg_duration` over 120 seconds rejects long host reads, many by a few
  seconds. The submit gate hard-codes 120 and ignores the
  `learning_max_pattern_duration` setting. New rule: ready up to 120 seconds;
  120 to 300 allowed and flagged "long, check for more than one ad" in the
  review step; over 300 rejected.
- [x] Sponsor names learned from transcripts contain transcription errors
  (Verbo, Thinks Canary, ThreadLocker, Cashfly, Zip Recruiter, Mintmobile).
  Submitting them would spread junk sponsors. Before submission, run the name through the existing canonical lookup
  (`canonical_sponsor`, `SPONSOR_ALIASES`). In the review step, show a sponsor
  that is not in the seed list as "new sponsor, check the spelling", with the
  name editable.

- [x] The submit gate (`_quality_gates` in `src/community_export.py`) rejects
  on any single whole-word hit of another sponsor's name. Pattern learning has had a stricter test since #1023, `_contaminating_brands`
  in `src/text_pattern_matcher.py`. It requires at least two mentions, and a
  one-word name requires brand evidence: a domain, a spoken "dot com", a promo
  code, or a sponsorship cue. Make the submit gate call the same function. On the
  server this check is a notification signal, not a rejection.
- [x] The category rules:
  - `sponsor`: sponsor required and named in the text.
  - `cross_promo`, `self_promo`: a name required and named, not checked
    against the sponsor list.
  - `intro`, `outro`, `recap`, `interaction`: no sponsor, show tier only.
- [x] Drop the confirmation-count gate. Keep the rejection for more false
  positives than confirmations.
- [x] Exclude disabled and retired patterns from the submit list. Also exclude
  patterns not matched within Pattern Cleanup's "Retire after (days unused)"
  setting, counting from creation for a pattern that never matched.

- [x] When checking a pattern for other advertisers, ignore the name of the show
  it was learned from and of that show's network. The sponsor-label gate
  already refuses those as sponsor names.
- [x] When one sponsor name contains the pattern's own sponsor name, or the
  reverse (Progressive and Progressive Insurance, Hims and Hims.com), do not
  treat it as another advertiser. Related names with no containment (Rocket
  Mortgage and Quicken Loans, GRC and SpinRite) are fixed by linking them as
  aliases, not by loosening the gate.
- [x] Extend the LLM-based Pattern Cleanup (`src/sponsor_cleanup.py`) to review sponsor names as well as
  pattern text. It should catch transcription misspellings (Verbo, Thinks
  Canary, ThreadLocker, Cashfly), a show or network name stored as a sponsor
  (Security Now, TWiT), and one company under two sponsor rows. Proposals go
  through the same approve, reject, and undo flow.

Found in a sample bundle of the 166 patterns that passed then:

- [x] A stitched ad passes when the second brand is not a known sponsor. One
  pattern is a Google laptop read followed by a USAA read, labeled USAA;
  another opens with the tail of a Cash App disclaimer. The foreign-sponsor
  gate cannot catch these. Offer cleanup in the review step and flag a
  pattern whose text names a web domain that is not the sponsor's.
- [x] 77 of 166 have no tags. This was settled by removing tags in client contract 0.16.0: tier scoping
  does their job. See "Decision: tags removed".
- [x] 14 of 166 have no `source_language` and 14 have no `avg_duration`.
- [x] `sponsor_match` is `exact` on all 166 because it is checked against the
  instance's own sponsor table, which already contains the misspelled name. Check
  it against the seed list.
- [x] Non-sponsor patterns include a stand-in sponsor to pass the gate: the
  show for an intro, Patreon or YouTube for self promo, Acast for a
  cross-promo.
- [x] Every one is scope `global`, including a show's intro and its Patreon
  plug. These belong to the show tier, and the Acast cross-promo to the ad
  platform tier.
- [x] Some patterns start or end mid-sentence, and one intro includes an
  episode number and date.

### Matching performance

The indexing side was already covered: scope and language
filtering before scoring, pattern vectors built once at load, window
transforms batched per bucket, one pattern read per run, and RapidFuzz alignment (#766). Items:

- [x] Benchmark the text matcher at 1,000, 10,000, and 50,000 synced patterns
  against the benchmark transcripts, measuring time per episode, load time,
  and memory per worker. The full-catalog tier is not safe to ship until this
  has been run (`benchmarks/patterns/`, with results at all three sizes).
- [x] `_find_phrase_matches` loops over every applicable pattern and runs a
  fuzzy search across the entire transcript for each intro and outro variant.
  Cost is patterns x variants x transcript length. Add a cheap gate: run the
  fuzzy search only for patterns whose sponsor name or alias appears in the
  transcript. Built in MinusPod 2.104.16: the search skips a sponsor pattern when the transcript never names the sponsor or an alias.
- [x] Search each unique intro or outro phrase once. Many patterns share one
  (`src/text_pattern_matcher.py`, "runs each distinct phrase once").
- [x] `_load_patterns` refits the vectorizer on every pattern text, with
  trigrams, in each worker at startup. Rebuild on sync or pattern change and
  persist it between starts. Built in MinusPod 2.104.16: the fitted index is saved under the data directory, keyed on a catalog digest, and reused across starts.
- [x] TF-IDF weights are fitted on the pattern set itself, so adding synced
  patterns changes the score of an existing local pattern against the same
  episode. Fix the weights so synced patterns cannot move local scores and
  add a test that pins a local pattern's score before and after a large sync.
  Built in MinusPod 2.104.16: synced and local patterns are fitted separately.
- [x] Cap what the matcher loads: per sponsor, the best few synced patterns by
  last-confirmed date, then creation date. Upvotes are excluded: the app does
  not store the server's count, and an upvote is cheap to cast
  (`SYNCED_PATTERNS_PER_SPONSOR` is 10, per sponsor and language).

## Decision: tiers

MinusPod patterns have a scope of global, network, platform, or podcast
(`src/utils/pattern_scope.py`). Community patterns used to be forced to global.
The server preserves the scope in three tiers:

| Tier | Holds | How instances get it |
|---|---|---|
| All | Sponsor reads that air on any show | Synced to everyone, filtered locally by language |
| Network or ad platform | Patterns that apply only within a publisher's shows (Wondery, NPR) or one ad-insertion service (Acast, Megaphone) | Synced to everyone, filtered locally by the scope check |
| Show | Intros, outros, recaps, self promo, and host reads for one show | Fetched per show by hash prefix. See the show tier section |

Everything is not scoped per show, the way SponsorBlock scopes per video,
because a sponsor read airs across many shows, and that shared coverage is the
reason to share patterns.

The submit dialog shows which tiers a pattern can use and preselects the
narrowest that fits. A pattern from a show whose network was typed in by the
operator, or was not detected, can be submitted as all or show, not network.

## Decision: show tier

Identifier. A show is identified by the `podcast:guid` of its upstream source
feed. When the source feed declares none, the GUID is derived from the canonical
source feed URL with the standard UUIDv5 method (`compute_feed_guid` in
`src/utils/feed_guid.py`). Canonical means after permanent redirects and any
moved-feed notice in the feed.

The GUID MinusPod puts in the feed it serves must never be used. It is minted
from the instance's own served URL, so it differs on every instance and
identifies the instance.

A derived GUID is only as stable as the URL: two instances subscribed to one
show through different addresses can derive different GUIDs and not share its
patterns. Shows that declare a GUID do not have this problem.

Private and paid feeds are excluded from the show tier. Their patterns can go
to the all, network, or ad platform tier.

Fetch. SponsorBlock style, reusing `hash_prefix` from
`src/youtube/sponsorblock.py`: the instance hashes the show GUID with SHA-256
and sends the first 4 characters.

`GET /v1/shows/{prefix}` returns every show whose hash starts with the prefix,
each with its full hash and its patterns, up to 200 patterns per show and 2,000 in all.
Rank in a show is counted strikes (fewest first; one per network, never the owner's),
then creation time, then ID. Upvotes play no part, since the owner's own and a fresh
ID's upvotes are cheap. Across the bucket the cut is by rank first: every show's first pattern, then every
show's second, and so on. Ties go to the show with the oldest active pattern, then by hash,
so a flood of new shows is thinned before established ones. The response is sorted by show hash, then rank. The remaining limit is
that junk submitted to a show before any honest pattern remains ahead until other networks
strike it. The instance retains the entry for its
own show and discards the rest. The request includes no instance ID, and the
response is cached at the edge. It runs once per subscribed show during the
regular sync and when a show is first added.

The server learns a bucket, not the show. 4 characters is 65,536 buckets, so,
across a few million public shows, a bucket holds dozens. When few shows have
patterns, a bucket with patterns for only one show lets the server guess which
show was meant. SponsorBlock has the same property, and it improves as the
catalog grows.

Submission. A show-tier submission includes the show GUID, so the server knows
that instance processes that show. SponsorBlock works the same way. One show
name is not sensitive; a list of shows tied to one instance ID is a listening
profile. The submit dialog and the privacy section say so, and the tier is the
operator's choice on each submission.

## Decision: ad scopes

The server accepts a network or ad platform ID only from its published lists.
The app's built-in lists (16 networks, 10 ad platforms) are the starting
point and remain as the fallback for instances that do not sync.

`GET /v1/ad-scopes`, public and cached at the edge:

```json
{
  "ad_scopes_version": 7,
  "published_at": "2026-11-29T00:00:00Z",
  "ad_platforms": [
    {
      "id": "megaphone",
      "name": "Megaphone",
      "signatures": ["megaphone.fm", "megaphone.co"],
      "added_in": 1,
      "retired": false
    }
  ],
  "networks": [
    {
      "id": "wondery",
      "name": "Wondery",
      "signatures": ["wondery.com", "wondery"],
      "added_in": 1,
      "retired": false
    }
  ]
}
```

- `ad_scopes_version` increases by one on any change. The sync response includes
  it, so an instance fetches the lists only when it moves.
- `id` is permanent: lowercase letters, digits, and underscores. Never renamed or
  reused.
- `name` is a display label and can be corrected.
- `signatures` are the strings an instance looks for in a feed's URL and
  metadata, the role the built-in lists play today.
- `retired` marks an entry that fell below the minimum. Existing patterns
  under it remain valid; it is not offered for new submissions.
- Per-show figures are not published: no show names, hashes, or per-show
  counts. They remain in the job output and the admin API. Aggregate network
  totals, including one count of shows with at least one active show-tier
  pattern, are published through `GET /v1/stats` (see "Decision: network
  stats").

On the instance the lists live in `ad_scope_networks` and
`ad_scope_platforms`, seeded from the built-in lists on first run, and the
detector reads those tables. Instances validate IDs, names, and signatures on
sync like all other server data.

Refresh job. A scheduled GitHub Actions job in the server repository downloads
the Podcast Index database file, computes the lists, and pushes the result
via the admin API. It cannot run in the Worker: the file is several GB.
Podcast Index is the only source.

- A show with no new episode in 12 months is dead and is not counted.
- An entry is proposed only above a minimum number of active shows. The first
  run reports ranked counts without a minimum applied, and the maintainer sets
  the minimum from that. It is a job setting.
- IDs are append-only. The job adds entries and marks them retired. It never
  renames or removes one.
- Ad platforms with reviewed name and signature mappings in
  `jobs/platform-candidates.json` (empty so far) are added automatically once they exceed the
  minimum. Unknown domains appear in reports and are not assumed to be ad platforms.
- Networks are proposed by webhook and added only after approval via the
  admin API. Publisher is not a consistent key: feeds include an author name, an
  owner name, an owner email, and a copyright line, all free text. On its first
  runs, the job groups shows by publisher tag, owner email domain, feed URL
  domain, and author name, and reports each grouping side by side. The
  maintainer selects the key from that. Until then, the app's 16 networks remain
  the list.
- Each report lists the source columns and unavailable fields. Unknown shows
  remain unchanged; only shows matched in the dump can be archived or resumed.

Pruning:

- An ad platform that falls below the minimum is marked retired. A network is
  retired below the minimum only once a grouping key is chosen.
- When a show goes dead, its show-tier patterns are archived on the server and
  leave the synced catalog. If the show publishes again, they return. An
  instance working through a dead show's back catalog retains the patterns it
  learned itself; only the shared copies go.

## Decision: retention and transparency

- A pattern removed by strikes or by an admin is kept, text included, so it can
  be restored and so the same text cannot be resubmitted. A withdrawn pattern is
  kept as well, and its text can be submitted again.
- A takedown deletes the text immediately and retains only the canonical-text hash,
  so the content is gone, and the same text is still refused. Cached sync pages
  can keep serving it for up to the cache lifetime: 300 s for the first page of a full sync
  (`since=0`), shows, ad scopes, sponsors, and stats, 60 s for a delta or a subsequent page of a full sync. An instance that already synced it retains it
  until its next sync. The text leaves the current public mirror on the next
  export. The mirror runs daily; after a takedown, run it by hand. Old GitHub objects and copies can remain accessible. Backup expiry
  runs daily, and the bucket lifecycle remains active if the job stops.
- Submissions and votes stored hidden under a shadowban are deleted after 90
  days (`hidden_retention_days`) by an hourly cron task, in batches of at most
  100 patterns and 500 votes per run. A second hourly task deletes up to 1000
  rate counters from earlier days.
- The server stores a hashed instance ID and a salted IP hash on writes, and
  nothing on reads.

This is documented publicly in `docs/privacy.md` here and `docs/adsieve.md` in
MinusPod: what is stored, for how long, what a takedown deletes, and what a kept hash is
used for.

## Decision: votes and strikes

Confirms and flags are a single concept, a vote, as in SponsorBlock.

`POST /v1/patterns/{community_id}/vote` with `up`, `down` or `undo`. A
downvote may include a reason from a fixed list: `false_positive`,
`wrong_sponsor`, `not_an_ad`, `contaminated_text`, `other`.

One vote per submitter per pattern. A new vote replaces the old vote.

An upvote updates the pattern's `last_confirmed_at` and its change row at most
once every 24 hours per pattern, and upvotes count once per network. Clients
already use the date to badge a stale pattern (`compute_pattern_trust` in `src/pattern_service.py`).
Upvotes do not cancel strikes.

A downvote is a counted strike when all of the following hold:

- The submitter is not shadowbanned and the IP hash is not banned.
- It is not the pattern owner's own vote.
- It is not void. A downvote is void when it was cast on a locked pattern or
  one that was not active, or when an admin restore cleared it.
- Among the eligible downvotes from one network, it has the lowest submitter ID.

Counting is derived. Every vote, ban, unban, and restore recomputes which
downvotes count, so one network gives one counted strike whatever order the
votes arrived in. The response is the same either way.

At 3 counted strikes, the pattern's status becomes `removed` with reason
`strikes`, and a removal is written to the change log.

- Undoing a downvote before removal removes the strike.
- Undoing one after removal does not restore the pattern. Only the admin API
  restores, so patterns do not flap in and out of every instance.
- Strikes never expire.
- A downvote from the pattern's own submitter removes it immediately with reason
  `withdrawn`, and the text can be submitted again. One case differs. When
  counted strikes from other networks (not the network recorded on the owner's
  submission) number at least one and at least the strike threshold minus one,
  the vote does not withdraw. It is stored as an ordinary vote that never
  counts as a strike, and the pattern waits for removal or an admin. A pattern
  with no recorded network, such as an imported one, counts every strike as
  another network's. This guard against an owner dodging an imminent removal
  keeps no state, so nothing depends on the threshold setting later, and no
  text is made unsubmittable. It has two costs. An owner cannot pull a pattern
  that is one strike from removal without the admin. And the vote response
  (`withdrawn: false`) tells the owner the pattern is near removal; hiding that
  would need the same answer either way, which would hide a real withdrawal
  from the owner's client as well.
- A locked pattern records downvotes, and they never count.
- A vote on a pattern that does not exist, was taken down, or is hidden from
  the voter returns 404.

How votes are cast on an instance:

| Operator action | Vote |
|---|---|
| Upvote or downvote button on a synced pattern | Sent as cast |
| Per-ad confirm of a match made by a synced pattern | Upvote, sent automatically |
| Per-ad false positive on a match made by a synced pattern | The UI offers a downvote. It is not sent unless accepted |
| Episode thumbs-up, which confirms every cut in bulk | Upvote, once per matched synced pattern. A thumbs-up confirms the cuts, so it confirms the patterns that made them |
| Episode thumbs-down, or a rating with `confirm_markers: false` | No vote |

A downvote also disables the pattern locally immediately and keeps it disabled
across syncs.

## Decision: sync

`GET /v1/changes?since=<seq>&limit=<n>` returns changes in sequence order:

```json
{
  "changes": [
    {"seq": 412, "op": "upsert", "community_id": "...", "pattern": {}},
    {"seq": 413, "op": "remove", "community_id": "...", "reason": "strikes"}
  ],
  "next": 413,
  "has_more": false,
  "ad_scopes_version": 1
}
```

`since=0` returns every active pattern as upserts, paged. A page holds at
most 100 changes, and 100 is the default. Only the `since=0` page is cached at
the edge for 300 s. Subsequent pages include a cursor and receive the 60 s delta lifetime.
The show tier is not in this log. The client stores
`next` as its cursor and asks for changes after it on subsequent syncs.

The change log retains the latest change per pattern. The compaction floor
(`changes_floor`) increases only when the retention purge deletes a removal row;
a cursor below it cannot be served. When a
client's cursor is older than the compaction floor, or ahead of the log, the
server returns 410 with `cursor_expired` and the floor as `oldest_seq`, and
the client runs a full resync. Only the stale-cursor response is cached. The full resync pages from `since=0` and then
reconciles deletes. The existing guard still applies: it refuses to delete
more than half of the non-protected community rows, and all of them when the
incoming set is empty. A change of server URL lifts it.

The client retains the entire catalog and filters locally, as it does today:
`protected_from_sync` and the per-category acceptance setting are unchanged, and a language filter is added. Every incoming
pattern passes the sanitization rules before it is written. The server never
learns an instance's categories, languages, or podcasts.

A removal deletes the local row unless it is protected. A protected or locally
edited row is kept active and receives a "removed from community" badge that displays
the reason. A removal with reason `takedown` is the exception: it always
disables the row.

A pattern the operator downvoted remains disabled when an upsert for it arrives.

Sync runs daily or weekly, chosen in Settings, daily by default, at a minute
selected at random per instance. This replaces the free-form cron expression.
The client also syncs immediately before a submission, because dedupe requires
the current catalog.

An upsert whose `community_id` matches a local row with `source = 'local'` is
the instance's own submission coming back. The client skips it.

## Decision: moderation

Admin routes use a bearer token held as a Worker secret. There is no web UI;
the maintainer uses curl or a small script in the server repository.

| Route | Purpose |
|---|---|
| `GET /admin/patterns` | List by status, submitter, sponsor match, or recent downvotes |
| `POST /admin/patterns/{id}/remove` | Remove with a reason and an optional note, including `takedown`. A takedown empties the text and retains the hash under both stopword modes. Removing a removed pattern is 409, except as a takedown |
| `POST /admin/patterns/{id}/correct` | Fix the sponsor or category of a published pattern under the submission rules. See "Decision: quota and pattern correction" |
| `POST /admin/patterns/{id}/restore` | Republish a removed pattern, clear its counted strikes, and lock it, so the same votes cannot remove it until an admin unlocks. 409 for taken-down text, text removed under another pattern, text another pattern holds, or a row with no other-mode hash yet |
| `POST /admin/patterns/{id}/lock` | Make the pattern immune to strikes. `DELETE` unlocks |
| `GET/POST /admin/ad-scopes` | Read candidates; add, approve, retire, or refresh a scope. Refresh updates counts and can reactivate a published scope |
| `POST /admin/patterns/{id}/link` | Link to an active pattern with the same sponsor and language. Optional `remove_duplicate` removes an unlocked duplicate atomically |
| `POST /admin/shows/{show_hash}/archive` | Archive a known show or resume eligible patterns when it returns |
| `GET /admin/submitters` | List every submitter in `public_id` order, with counts of their patterns by status and of their votes, optionally only banned ones. Paged like the pattern list. The reserved `seed` submitter is listed with its role |
| `GET /admin/submitters/{public_id}` | Submissions and votes for one submitter |
| `POST /admin/submitters/{public_id}/shadowban` | Ban or unban a submitter |
| `POST /admin/ip-hashes/{hash}/shadowban` | Ban or unban every write from an IP hash. Covers an abuser who keeps generating new IDs |

Shadowban:

- Blocks new submissions and votes. It cannot block sync because reads include
  no ID.
- The banned user's writes return success. They are stored hidden, not
  published and not counted.
- `purge: true` on a ban also removes everything the user already published.
  A purge is visible to the banned instance: its patterns leave sync as removals
  with the neutral reason `other`, and its own earlier text is refused as
  removed. Only a ban without a purge is indistinguishable.
- When a ban takes effect, the user's earlier downvotes stop counting as strikes, and
  a pattern removed only because of those strikes is restored.

Unban:

- New submissions and votes count again.
- Earlier downvotes count as strikes again.
- `restore: true` publishes what was stored hidden during the ban and restores
  purged patterns. No restore publishes text a fresh submission would be
  refused for, whether it is this one, the undo of a strike removal when a ban
  takes effect, or an admin restore. That means removed or taken-down text, in either
  stopword mode. A row whose other-mode hash is not yet filled in is not
  republished. A restored variant whose parent is not published loses its link.
  An admin who wants an exception clears the blocking row first.

Per-category bans, VIP moderators, and warnings, which SponsorBlock has, are
not built.

Notifications. With no queue, the server tells the maintainer when something
needs a look. It follows MinusPod's own webhooks (`src/webhook_service.py`). The server
posts a default JSON payload to one webhook URL. Each payload includes an `event`
name, a timestamp, and fields for that event: pattern ID, sponsor, language,
submitter public ID, and reason. An optional signing secret produces the same
HMAC signature header MinusPod sends. Pushover ingests this directly with
its own field extraction, as documented for MinusPod. There are no custom
payload templates at first; MinusPod's use Jinja2, which does not run in a
Worker.

| Event | Fires when |
|---|---|
| `Pattern Published First Time` | A submitter publishes for the first time |
| `Pattern Removed` | A pattern is removed by strikes |
| `Unknown Sponsor` | A published pattern's sponsor is not in the seed list |
| `Possible Duplicate` | A pattern submitted as new trips the similarity signal |
| `Network Proposed` | A network candidate is added for review |
| `Notifications Suppressed` | An event name has sent 5 webhooks in one UTC hour. One notice goes out, and the rest of that hour are dropped |

## Decision: abuse limits

Daily caps. A row in the `settings` table (`cap_submissions_per_submitter`,
`cap_votes_per_submitter`, `cap_submissions_per_ip_hash`, `cap_votes_per_ip_hash`)
overrides the default, so the caps change without a deploy:

| Scope | Submissions | Votes |
|---|---|---|
| Per submitter | 50 | 200 |
| Per IP hash | 100 | 400 |

Over a cap, the server returns 429 with a `Retry-After` header and a JSON body:

```json
{
  "code": "rate_limited",
  "message": "Daily submissions cap reached.",
  "kind": "submissions",
  "scope": "submitter",
  "limit": 50,
  "retry_at": "2026-11-30T00:00:00Z",
  "retry_after": 22800
}
```

On the client, a 429 uses the existing hold mechanism
(`src/rate_limit_hold.py`). The hold lives in `src/community_hold.py` with its
own setting keys and reuses only the check from that module, so it cannot collide
with a processing hold. It stamps a hold-until time for the pattern
server, and queued submissions and votes remain in the outbox until it passes.
The status bar displays it in the existing style ("Pattern server rate limit.
Resumes 6:40 PM."). The banner can be dismissed. Dismissing hides the message
only; the hold remains in effect, and a subsequent hold displays the banner again.

A pattern server hold, or an unreachable pattern server, never pauses or
blocks episode processing. This is a hard rule with a test behind it.

Other limits:

- One pattern per request.
- 16 KB per request body, counted in wire bytes.
  - Measured on 2026-12-09 on one live instance: 322 submission bodies that
    pass readiness were 0.57 to 3.29 KB (median 1.27 KB, 95th percentile
    2.12 KB, 99th percentile 2.82 KB). The largest local pattern with the
    readiness gates skipped was 3.86 KB. An earlier bundle of 166 patterns gave
    0.6 to 3.5 KB. The cap remains.
  - MinusPod before 2.104.15 escaped each non-ASCII character as 6 bytes, so a
    3,500-character text in a non-Latin script was about 21 KB and was
    refused. From 2.104.15 it sends UTF-8, 2 to 3 bytes per character, about 7
    to 10.5 KB for the same text.
  - Validation allows 5 variants per side at 3,500 characters each, about 39 KB
    in ASCII, so the byte cap is the size guard, and a pattern with several
    long variants can still be refused.
  - A request
  with a body requires a valid Content-Length, for every method. One over the
  limit is 413 and one without a length is 411, both before the route runs and before the attempt is counted.
  A write on a server without its secret is 503.
- 1000 attempts per network per day (`cap_attempts_per_ip_hash`), counted before any check, so refused
  requests count as well. One user behind a shared address can use up the network's
  attempts for the day, and everyone on it is then refused.
- A write without a well-formed 64-character hex ID is refused.
- Unknown fields are refused, not ignored.
- Read routes require no ID, are public, and are cacheable at the edge: 300 s for
  the `since=0` page of a full sync, shows, ad scopes, sponsors, and stats, 60 s for a delta or a
  subsequent page of a full sync.

## Decision: data model

| Table | Holds |
|---|---|
| `patterns` | `community_id`, text and variants, sponsor fields and `sponsor_key`, category, `avg_duration`, `source_language`, tier and its network, ad platform or show hash, `canonical_hash`, `canonical_text` and `other_hash` (the hash under the other stopword mode), `variant_of`, `duplicate_of`, submitter, `ip_hash` of the writing network (null for imported patterns), status (active, hidden, removed, archived), removal reason and note, locked, `created_at`, `last_confirmed_at`, `hidden_at`, `removed_at`, upvote, downvote, and counted-strike counts |
| `submitters` | Public ID, role (unused for now), shadowbanned and when, first seen. The reserved `seed` submitter is a row here |
| `votes` | Pattern, submitter, IP hash, value, reason, counted, hidden, void, time, hidden time |
| `ip_bans` | IP hash, time |
| `changes` | Sequence number, op, `community_id`, time. One row per pattern, replaced by its latest change. The show tier is not logged |
| `takedown_hashes` | Canonical hash of taken-down text, time |
| `shows` | Show hash, first seen, archived time |
| `rate_counters` | Key, window, count |
| `pattern_variant_overflow` | Variants the cap repair removed from a pattern, one row per repair |
| `ad_scope_networks`, `ad_scope_platforms` | ID, name, signatures, position, added-in version, retired, status (published or candidate), active show count |
| `settings` | Rate caps, strike threshold, hidden retention days, ad scope version, the change log floor |

The `patterns.sponsor_tags` column and the `vocabulary_version` setting are retained but unused since client contract 0.16.0. Nothing reads or writes them, and existing rows keep their values.

The refresh job archives a dead show's active patterns via the admin API.
When it returns, only patterns that pass the stored hash and ban checks resume.

Migrations are plain SQL in `migrations/`, applied in name order:

| File | Does |
|---|---|
| `0001_identity_and_scopes.sql` | Settings with defaults, submitters with the seed row, IP bans, ad scope tables, shows |
| `0002_patterns_and_changes.sql` | Patterns with their indexes and constraints, the change log, takedown hashes |
| `0003_votes_and_rate_limits.sql` | Votes and rate counters |
| `0004_seed_ad_scopes.sql` | The 10 ad platforms and 16 networks of MinusPod's built-in lists, published at version 1 |
| `0005_writer_columns_and_indexes.sql` | `ip_hash`, `removal_note`, `canonical_text`, `other_hash`, and `void` columns, supporting indexes, the duplicate index that frees withdrawn text, the attempt cap setting |
| `0006_published_duplicate_index.sql` | Limits duplicate uniqueness to active and archived rows, allowing a takedown to erase withdrawn and resubmitted copies |
| `0007_seed_scopes_published_at.sql` | Replaces the epoch placeholder in `ad_scopes_published_at` with the seed publish date, 2026-12-02; an admin-set time remains |
| `0008_pattern_variant_overflow.sql` | Adds `pattern_variant_overflow`, where the variant cap repair saves the original list before it caps a row |
| `0009_submitters_shadowbanned_index.sql` | Adds an index on `submitters (shadowbanned, public_id)` so `GET /admin/submitters?shadowbanned=` reads only the matching rows |
| `0010_votes_visible_submitter_index.sql` | Adds a partial index on `votes (submitter_id) WHERE hidden = 0` so the `active_users` count reads the vote probe from the index alone |
| `0011_sponsor_list_index.sql` | Adds a partial index on `patterns (sponsor_key)` for active, non-show rows with a sponsor key so `GET /v1/sponsors` reads its rows in key order from the index |

`tests/schema_snapshot.json` pins the schema these files produce, for a fresh
database and for one at 0003 holding the seed patterns, and a test fails when
either differs. Migration 0009 shipped with 0.4.0, 0010 with 0.7.0, and 0011 with 0.7.2, and a deploy applies any migration not yet applied.

## Decision: pattern data, mirror and backup

No pattern data remains in the main repository.

- The 197 existing patterns are imported to the server once, with their
  `community_id` values kept, under a reserved `seed` submitter, with
  `source_language` set to `en` (`--fill-language en`). They are not locked, so downvotes
  can remove the ones that have gone stale. `scripts/import_seed_patterns.py`
  writes the SQL and contacts nothing; the SQL runs with `pywrangler d1 execute`.
  It is safe to repeat: on a row that exists, it fills `canonical_text` and
  `other_hash` where they are empty and changes nothing else. It retains at most
  5 distinct variants per side, as a submission does, and reports each loss.
  It reads a MinusPod checkout that still contains `patterns/community/`.
- Rows stored over that limit are repaired by a scheduled task, not by a
  migration, because SQL cannot reproduce the canonical collapse. It saves the original list in `pattern_variant_overflow` and stores the capped list. An all, network, or ad platform pattern in the changes feed is logged as a change so clients receive it again. A show-tier pattern is not in the feed, so
  clients receive the repaired version at their next show lookup. It acts on every
  pattern that still holds text and never on a taken-down one, and writes only
  when the row still holds the text it read. It is a no-op once no row is over
  the limit. The saved copy is deleted after `hidden_retention_days` (90 by
  default), by a takedown, and by the retention purge. A run takes at most 5 patterns
  in one database batch and one page, and a backlog drains over subsequent runs.
  Five patterns with 8 variants per side took about 1.4 ms of wall and process
  time (1.34 to 1.50 ms over 4 runs). That is a local SQLite and CPython
  measurement; a Worker's figure is not measured.
- Deploy order: apply the migrations, then run the seed import again so every
  row has its other-mode hash. A row without it is not republished: restore
  returns 409, a ban or unban skips it, and the similarity signal ignores it.
  Every new write stores both.
- `patterns/community/` and its index were deleted from the main repository
  at cutover (2.104.1). The three pattern workflows and the submission
  tooling (`community_pattern_validator.py`, `generate_manifest.py`,
  `split_bundle.py`, `scaffold_community_pattern.py`) go with them.
- `src/seed_data/` remains. The app requires the sponsor list.
- A released app version that still syncs from the index receives a 404. `sync_now`
  logs that quietly and changes nothing, so the instance retains the patterns it
  has and receives no more until it is upgraded.

Public mirror. The pattern repository holds the server code on `main` with
normal history, and the catalog on a `data` branch that each export replaces
with a single fresh commit. Old objects, caches, forks, and copies can remain accessible.
Replacing branch history does not guarantee their deletion; see
[GitHub's deletion limits](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository).
The mirror holds active patterns only and omits writer IDs and IP hashes.
It is one `catalog.json`. It runs daily.

Private backup. A scheduled GitHub Actions job in the pattern repository
exports the entire database daily to a private Backblaze B2 bucket. A bucket
lifecycle rule expires uploads within a configured 30-day window, with daily
cleanup of versions at least 30 days old. The job verifies bucket privacy and
the lifecycle before uploading. The backup holds everything,
including votes, bans, hidden submissions, removed patterns, hashed instance
IDs, and IP hashes. Successful daily backups provide a recovery point from
the preceding day. B2 applies lifecycle rules
periodically, so deletion at the age boundary is not instantaneous.

## Decision: consent and defaults

On the first load after upgrade, the UI displays a single prompt. No request goes to
AdSieve before the operator answers. No option is preselected.

The prompt says:

- **What this is:** shared ad patterns from other MinusPod users, so a new
  install recognizes common ads sooner.
- **Receive:** downloads patterns from the pattern server. Sends nothing about
  the operator or their podcasts.
- **Receive and contribute:** also allows submitting confirmed patterns and
  voting on received patterns. The server stores a random ID for the instance and
  a scrambled form of its IP address. A show-specific submission names the
  show.
- **Neither:** no contact with the server. This can be changed later in Settings.
- A link to the community patterns documentation.

Closing the prompt without choosing counts as "neither". It is not shown
again. Settings displays the current choice and lets the operator change it.

An install with earlier community rows or an earlier sync time receives the same
prompt, worded to indicate that community patterns have moved to a new server. The test is
the history because `community_sync_enabled` was forced off in 2.104.0. Its sync is
paused until the operator answers; it retains the patterns it has.

Changing the choice later:

- **Contribute to receive:** submitting and voting stop. Anything waiting in
  the outbox is discarded, not sent. Patterns already published remain
  published. The instance ID is retained, so turning contribute on restores
  the same identity.
- **Any mode to neither:** all contact stops. Synced patterns already on the
  instance remain and continue to match; they stop updating. Removing them is a
  separate action, as it is today.
- **Neither to receive:** a full sync runs.

## Decision: client changes

- `src/community_sync.py`: cursor sync against the server, daily or weekly.
  The index path is removed at cutover.
- New `src/community_client.py`: submit and vote. Shaped like
  `sponsorblock_submit.py`: it never raises on HTTP or network errors and
  returns a status.
- New `community_outbox` table. Submissions and votes are queued and retried
  in the background, so a server outage or a hold never blocks a correction in
  the UI.
- Pattern server hold, through the existing hold mechanism, never touching the
  processing queue.
- `ad_patterns`: local rows record the returned `community_id` and a
  `community_submitted_at`; synced rows record the operator's own vote and a
  community removal reason.
- New API route to vote on a synced pattern. The pattern's data includes the
  current vote.
- Status API: a pattern server block, absent when consent is unset or neither, with:
  - reachability and when it was last checked
  - mode: receive, or receive and contribute
  - last successful sync and how many patterns changed
  - any active hold and when it resumes
  - the outbox count
- Settings: `community_server_url`, `community_instance_id` (secret),
  `community_consent`, `community_sync_cursor`, sync frequency.
- Contract check: the server returns `version` and `contract_version` on
  `/health`. The client reads it at most once an hour, from a sync or the outbox
  drain. When the server's major differs from its pinned
  major, or its minor is lower, sync continues, submissions and
  votes pause with their queue intact, and Settings and the system health row
  explain why. A failed read, or a response without `contract_version`, pauses
  nothing.
- Demo mode responds to every write with 403.

## Decision: Pattern Cleanup in the review step

A sample of 166 patterns that passed every check included a Google laptop read
followed by a USAA read, labeled USAA. Pattern Cleanup's split and trim catches these.

When a chat provider is configured, the review step offers "Review with
cleanup first" for the selected patterns. Cleanup runs on those patterns only
and shows each proposed trim, split, rename, or category change. The operator
approves or rejects each. Approval applies the change locally through the
existing approve path, so it can be undone, and the submission uses the
resulting text.

With no chat provider, the option is not shown and submission proceeds on the
automatic checks and the per-pattern confirm. System One is not supported for
cleanup.

On its schedule, cleanup reviews only `created_by = 'auto'`,
`source = 'local'` patterns. From the review step, it reviews whatever was
selected, including patterns made by hand and synced patterns the operator
edited.

Cleanup also reviews sponsor names (`src/sponsor_cleanup.py`): transcription misspellings,
a show or network stored as a sponsor, and one company under two sponsor rows.

## Decision: UI

- Selection works as it does today in `PatternExportDialog.tsx`: filter the
  Patterns page, open the dialog, and every pattern matching the filter is
  listed with a checkbox. Disabled, retired, and old patterns are excluded.
- The "Submit to community" destination with its bundle download and git
  instructions is removed. "Check readiness" is a read-only view with three lists:
  ready, warnings, rejected.
- Review step. Each ready pattern shows its cleaned text, its dedupe result, and its tier
  with the narrowest allowed one preselected. It also shows any warnings:
  "long, check for more than one ad", "new sponsor, check the spelling" with
  the name editable, a web domain that is not the sponsor's, and
  ragged edges. Each pattern has its own
  confirm. The optional cleanup pass sits before the confirm. Results come
  back from the server per pattern.
- Patterns page and pattern detail: a "Submitted" badge on local rows. On
  synced rows, upvote and downvote buttons that show the current vote and
  toggle to undo, and a "removed from community" badge with the reason. A
  Platform value in the scope filter.
- Marking one ad as a false positive, when a synced pattern made the match,
  offers a downvote.
- Status bar: the dismissible pattern server hold message.
- System health panel (`SystemHealthPanel.tsx`): a "Pattern server" row,
  hidden when the feature is disabled. It does not count toward the panel's overall
  health badge because the pattern server is not on the processing path.
- Settings, Community patterns section: consent choice, server URL, sync
  frequency (daily or weekly), last sync, copy and paste of the instance ID.
- The one-time prompt.

## Build order

Each step is usable by itself. Steps 1 and 2 require no server and are broken
into work items in the companion document for the MinusPod app.

1. **App fixes that help today.** Shipped in 2.103.x and 2.104.16. Remove the pull request submission path and
   replace it with the readiness view. Language handling, the readiness
   checks, sponsor names excluded from prompts, matching performance, and its
   benchmark.
2. **App groundwork for sharing.** Shipped in 2.104.0. Tier preservation, ad platform scope,
   network and platform lists in tables, the upstream show GUID, and sponsor-name
   review in Pattern Cleanup.
3. **Server.** Starts with deploying the skeleton to measure CPU time on the
   free tier (the skeleton is deployed; CPU time was measured on 2026-12-09 and exceeds the limit). An API contract with request and response fixtures comes next, and both
   repositories test against it (built: `contract/`, client version 0.19.0, admin version 0.5.0). The server is then built as one piece, with
   moderation from the first day:
   - database and seed import, with language fixed offline (built)
   - sync, ad scopes and show lookup (built)
   - submit with its gates, votes and strikes (built)
   - admin API, shadowban and notifications (built)
   - the `data` branch mirror and the B2 backup (built, enabled)
   - the scheduled dedupe job (built, enabled) and the ad scope refresh from Podcast Index (built, report only)
4. **App sync against the server,** with the consent prompt and the System
   health row. Shipped in MinusPod 2.104.1.
5. **App submit.** The review step with cleanup and client-side dedupe.
   Shipped in 2.104.1, as a persistent queue.
6. **App votes,** with the outbox, the hold and the banner. Shipped in 2.104.1.
7. **Cutover** (shipped in 2.104.1). The community patterns documentation page; pattern data, the
   index generator, and its workflow removed from the main repository.

Reading comes before writing on the app side, so the catalog is useful the day
submission opens.

## Tests

- Contract fixtures run in both repositories.
- Main app (all present at `HEAD`):
  - Unicode canonicalization on Latin with accents, Cyrillic, Arabic, and CJK
    text
  - the sponsor-named gate on unspaced scripts
  - hostile sponsor names against the sanitizer, the regex builder, and the
    prompt list
- Server tests include the schema snapshot, the contract check
  (`tests/test_contract.py`), and the shared-rules vectors.
- Server:
  - every gate, and sanitization rejects
  - exact-duplicate hash on non-Latin text, and the variant-link check
  - the similarity signal
  - strike counting across shared IDs and shared IP hashes
  - own-submitter withdrawal and locked patterns
  - shadowban hiding and restore
  - cursor paging, and 410 on a compacted cursor
- Client:
  - cursor sync insert, update, and remove
  - protected rows and the category filter
  - the mass-delete guard on full resync
  - own-submission skip and outbox retry
  - no network call before consent
  - a pattern server hold or outage leaving the episode queue running
  - the removed-from-community badge on protected rows
  - a downvoted row staying disabled across syncs

## Docs

All shipped with cutover in 2.104.1 unless noted.

- MinusPod `docs/adsieve.md`, titled "AdSieve": how it works, the four tiers
  (all, network, ad platform, show), how to take part, votes and strikes, and the
  privacy and retention section. It replaced `patterns/README.md` and
  `patterns/CONTRIBUTING.md`.
- The privacy section states that the server sees the instance's IP address on
  writes and stores a salted hash of it, that a show-tier submission names the
  show, what is kept and for how long, what a takedown deletes, and the 30-day
  backup window.
- MinusPod `docs/pattern-cleanup.md` (the submit dialog step),
  `docs/configuration.md` (the settings), and `docs/api-and-webhooks.md` (the vote
  route and the status block).
- This repository: `README.md` (API, self-hosting, takedown contact) and
  `docs/` (moderation, operations, privacy).

## Alternatives considered

- **Quorum before publish.** Rejected: too few instances for N independent
  submissions of the same ad.
- **Approval queue.** Rejected: keeps the maintainer bottleneck.
- **Strikes counted per ID only.** Rejected: IDs are free, so one person could
  remove any pattern.
- **Reputation-weighted strikes.** Deferred until there are regular
  contributors.
- **Automatic match-count reporting.** Rejected: only operator actions are
  sent.
- **Lookup at match time by sponsor hash.** Rejected: adds a network
  dependency to processing and does not help when the sponsor is unknown.
- **A TypeScript Worker.** Rejected: Python Workers support FastAPI and D1,
  and one language across MinusPod and AdSieve lets the shared rules be a single
  module.
- **The template as it stands: a Docker image with Postgres or SQLite.**
  Rejected: it requires a host to run and maintain, and gives up the free
  serverless tier. Its layout and conventions are kept.
- **Server-side dedupe as the authority.** Rejected: the comparison does not
  fit the free tier's CPU limit, and a cheaper measure would change what the
  cutoffs mean.
- **Scoping every pattern per show, as SponsorBlock scopes per video.**
  Rejected: sponsor reads air across shows.
- **FeedSpot's network directory as a source for the network list.**
  Rejected: names and counts only, no detection data, a paid export, and the
  same duplicate-name problem.
- **Names built on "Block", or a plain descriptive name.** The service is
  AdSieve: in the SponsorBlock style of naming without borrowing its name.
- **A reset button for the instance ID.** Rejected: its main use is ban
  evasion.
- **Per-language stopword and phone rules.** Deferred.
- **Server-side cleanup with an LLM.** Rejected: anonymous input would drive a
  paid call.
- **Auto-merging variants.** Rejected: anonymous input would edit a live
  pattern.
- **Keeping pull request submission alongside the server.** Rejected: two
  sources of truth.

## Decision: versioning

The server version is semver for the deployed Worker and jobs. A patch is a
fix, a minor is new behavior or a contract change, and a major is a breaking
contract change after 1.0. It lives in `backend/app/version.py`, inside the
Worker bundle, and `pyproject.toml` must match; a test checks it. `/health`
returns it. `CONTRACT_VERSION` is semver for the client contract alone and moves
on any change to `openapi.json` or the client fixtures. `ADMIN_CONTRACT_VERSION`
is semver for the admin contract and moves on any change to `admin-openapi.json`
or the admin fixtures. A contract minor bump is always additive, at every
major including 0, and any breaking change bumps the major; the first breaking
change to the client contract makes it 1.0.0. Every contract bump implies at
least a server minor bump.

A MinusPod client pauses submissions and votes when the server's contract major
differs from its pinned major, or the server's minor is lower than its pinned
minor. A same-major server with an equal or newer minor is compatible, and reads
continue in every case. Reason: additive server changes should not stop
contributors from writing, and a breaking change still pauses outdated clients
via the major. Older MinusPod releases compare the minor exactly and pause
on any minor bump until they update.

`CHANGELOG.md` lists each release, and
`scripts/publish_release.sh <version>` tags it from main.

Version 0.7.0 received no tag. Version 0.7.2 is tagged after its pull request merges.

## Decision: deploy safety

A pull request and a push to main run the Worker locally before anything is
deployed, and a deploy whose health check fails is rolled back by the workflow.

- **Worker smoke test.** `scripts/smoke_worker.py` runs the bundle under
  `pywrangler dev` and checks health, a database read, an admin 401, and the
  contract fixtures. The `smoke` job runs `pywrangler sync --force` first, so
  the test runs the bundle built from the `pylock.toml` that sync wrote, and it
  saves that file. The `lock` job ("Worker lock check") runs the same sync on a
  fresh runner with the saved lock in place and requires the result to be
  byte-identical. It runs on pull requests as well as main, so the
  reproduction is tested before a merge. The `deploy` job requires `checks`,
  `smoke`, and `lock`, restores the same lock, and fails before any production
  step if it is missing, empty, or changed by a second sync. A sync retains the
  versions in an existing `pylock.toml`, and two syncs in fresh copies gave
  identical bytes.
- **Not covered.** The smoke test migrates an empty local database and uses
  throwaway secrets and a local D1, so it does not see production data or
  migration history, real secrets and bindings, Cloudflare upload limits such
  as bundle size and startup time, routes and custom domains, or scheduled
  handlers. It runs with the edge cache disabled (`EDGE_CACHE=off`). The route
  check sends no admin token, so it sees only the 401.
- **Automatic rollback.** The deploy job records the live Worker version
  before it backs up or migrates, and fails there, with production untouched,
  if it cannot read the deployment status or its output. The error indicates what was
  read, that nothing changed, and where the token requirements are listed, and
  wrangler output in it is redacted. When the health check fails, it rolls back to that version
  using `pywrangler rollback`, checks `/health` again for the earlier app version,
  and still ends as failed. Migrations are not rolled back: they are additive
  and run first, so the earlier Worker works against the migrated schema.
- **Why.** The Worker bundle resolves from `pyproject.toml`, not `uv.lock`. A
  newer FastAPI and OpenTelemetry API passed every test on CPython and responded to
  every request with a 500 on the Workers runtime. That Worker remained
  live until a fix was merged.

Rejected:
- **Pin every transitive package in `pyproject.toml`.** The smoke test runs
  the bundle the saved lock describes, so it catches any package that breaks. Pins for packages the app does not import require
  upkeep and hold back security updates.
- **Commit `pylock.toml`.** `pywrangler` generates it for the Pyodide runtime,
  and a committed copy would be one more file to update by hand.
- **A staged rollout with `wrangler versions deploy`.** One Worker with a few
  requests per hour gains nothing from a gradual split.
- **Rolling migrations back.** A down migration can lose data. A destructive
  change already takes two releases.

## Decision: two contract documents

The contract is two generated documents. `contract/openapi.json`
holds the routes a MinusPod instance calls; `contract/admin-openapi.json` holds
the routes the admin router guards. The fixture index is split the same way. Each has its own version.

MinusPod pauses voting and submitting when the major number of
`contract_version` differs from the one it pinned, or the minor is lower. It
compares only that string (older releases compared the minor exactly). With one document, a new admin route was a minor bump and paused every
client for a route none of them calls. At the time, ten of the 17 routes were admin routes. Only the client version is returned by the health routes and checked by
MinusPod. The admin version is for the operator's own tooling and moves freely.

- Rejected: one document with a version for each section. The version in the
  health body is a single string, so a client could not tell which part changed.
- Rejected: a client check that ignores admin routes by reading the document.
  MinusPod reads only the version, and teaching it to read documents adds a
  second way for the check to fail.
- Moving a route between documents without a change a client can see is a patch
  of the client document, so it never pauses anyone.
- Both documents are built from a single FastAPI app. A route is in the admin document when the admin router guards it,
  whatever its path, and in the client document otherwise. A route is therefore in
  exactly one, and a schema both use is in both. A test fails otherwise.
- Readable pages, `docs/api-reference.md` and `docs/admin-api-reference.md`,
  are generated from the two documents. They require no hosting and no server
  change, and a check fails when either is outdated.

## Maintainer to-do

No open items. The 16 KB request cap is decided; see "Other limits" above.

## Decision: tags removed

Sponsor tags (`sponsor_tags`, the tag vocabulary, the `universal` tag and
`vocabulary_version`) were removed in contract 0.16.0. They were meant to
scope a shared pattern to podcasts by content. Tier scoping does that now: a
pattern is for one show, one network, one ad platform, or every show.

- A text or audio match is already specific to the ad, so a content filter on
  top of it adds little.
- The all tier no longer requires a tag, and there is no `tags` gate code.
- A request that still includes `sponsor_tags` is refused as an unknown field.
- The `patterns.sponsor_tags` column and the `vocabulary_version` setting remain
  in D1, unread, so no data is lost and no migration runs.
- Rejected: keeping the field as ignored input. A client would believe its
  tags were used.

## Decision: sponsor list

- `GET /v1/sponsors` lists a sponsor when one of its patterns passes the rule `/v1/changes` applies (`VISIBLE_SQL` in `catalog.py`: status `active` and not show tier). A removed, hidden, or taken-down pattern does not count, and a shadowbanned writer's rows are stored hidden, so they do not either.
- Only the `sponsor` category and patterns without a category count, since cross and self promo names are show or network names. The Worker reads the visible sponsor rows in a single flat statement in sponsor key order and groups them by `sponsor_key`. Migration 0011 adds the partial index `idx_patterns_sponsor_list` on `patterns (sponsor_key)`, so that statement reads the rows in key order from the index. It reads at most 20,000 rows (`SPONSORS_MAX_ROWS`), a safety bound on a public route. If the bound is reached, the sponsor whose rows were truncated and every higher key are omitted, so a listed count is never partial.
- The display name is the seed list's spelling when a spelling is on it, else the most used spelling, then the earliest, then the text. Each sponsor includes up to 20 sorted aliases, its pattern count, and a `seed` flag. A single response contains at most 2,000 sponsors, taken in sponsor key order.
- Reason: an instance can treat a sponsor another contributor got accepted as known, so the "new sponsor, check the spelling" prompt does not fire for it.
- Cached 300 s, the lifetime of the other full reads.
- CPU: measured once on a synthetic catalog of 2,000 patterns and 500 sponsors in native Python (`scripts/bench_changes.py`), the route took 4.74 ms. At the 2,000-sponsor cap with 20 aliases each, it took 17.8 ms, and the response is about 895 KB. Native Python is a floor, since Workers Python is slower, and D1 query time is not billed as CPU. The 300 s edge cache keeps most requests off this path.

## Decision: network stats

- `GET /v1/stats` counts only what the feed exposes: patterns by tier and category, sponsors, patterns added per day over 7 UTC days, the change log head, and the versions. It publishes no submitter ID, address, instance, shadowban, strike, removed, or hidden figure.
- It publishes one aggregate contributor total, `contributors`: distinct submitters with at least one active pattern, in the feed tiers or the show tier. The identity decision retains only hashed IDs and does not forbid a count of them. It is acceptable because it is a single number with no per-submitter data: no ID and no per-submitter pattern count. The reserved seed submitter that owns the imported patterns is excluded, so the figure counts people who submitted, not the import. A submitter counts only through active patterns, so removed, hidden, and taken-down patterns add nobody, and neither do a shadowbanned writer's rows, which are stored hidden.
- It also publishes `active_users`: distinct submitters that have taken part, counted once each. A submitter counts once it has a pattern in any status but `hidden` or a vote not stored hidden, ever. Removed and archived patterns count because the instance did take part. The reserved seed submitter is excluded. The rule is acceptable on the same grounds as `contributors`: one aggregate, no per-submitter data, and the seed excluded. A shadowban alone leaves both totals unchanged because the banned writer's later patterns and votes are stored hidden and never count, and the query never reads a submitter's standing. A ban with `purge` hides the submitter's active patterns, so `contributors` falls, and `active_users` falls as well unless the submitter has a removed or archived pattern or an earlier vote. A fall in `active_users` is therefore a public trace that a purge happened, though it names no submitter. The query is not changed to hide that trace because counting purged rows would count the banned writer. "Ever" has two limits: hidden rows are deleted after the retention period, and withdrawing a vote deletes it.
- Caveat: on a small network, the total is small. It then reveals only how many submitters contribute, which is the same level of detail as the patterns total, and it identifies no one.
- Cached 300 s, as the other full reads. A network total requires no minute freshness, and the longer lifetime cuts the rows read per day about fivefold compared with 60 s.
- CPU: measured once on the same synthetic catalog in native Python, the route took 2.58 ms, one pass over the active patterns. `active_users` adds one probe per submitter into the submitter and vote indexes. Migration 0010 adds the partial index `idx_votes_submitter_visible` on `votes (submitter_id) WHERE hidden = 0`, so the vote probe is a covering index search. Over 5,000 submitters, 20,000 patterns, and 20,000 votes, the statement took about 2.9 ms before the index and 2.0 ms after. The hidden-only worst case has 2,000 submitters with 5 hidden patterns and 20 hidden votes each, and one with 5,000 of each. There it took about 16 ms before and 1.1 ms after. What remains is the pattern probe, which reads every index entry of a submitter that holds only hidden patterns, a number the 90-day retention purge bounds. The index costs one more entry per visible vote, and none for a vote stored hidden. These are local native-CPython figures, not Worker CPU, with the caveats of the sponsor list above. The deployed Worker measured 10 to 159 ms per request on 2026-12-09 (see "Decision: language and repository layout").
- The response includes `shows`, a single count of shows with at least one active show-tier pattern. The ad scope rule bans only per-show data. Reason: a total helps operators and the health check and reveals nothing about any one show.

## Decision: quota and pattern correction

- `GET /v1/quota` returns the caps in "Decision: abuse limits" for the caller, read from the same counters and settings the write routes charge, so it agrees with enforcement. It identifies the caller as a write does (hashed instance ID and IP hash), creates no row and charges nothing, and a shadowbanned caller sees the same shape. It is never cached.
- `POST /admin/patterns/{id}/correct` fixes a published pattern's sponsor or category under the submission gates, and logs an `upsert` for an active pattern outside the show tier. The submit path applies no seed-spelling rewrite, only a `sponsor_match` classification, so a correction does the same. A sponsor key change is refused for a linked pattern and for text another pattern already holds. A lock does not block it, as it does not block a remove.

## Open questions

1. The minimum active-show count for ad scopes, set after the first refresh
   run.
2. The grouping key for networks, chosen after the first refresh runs. The
   2026-12-09 report had no publisher tag or owner email in the Podcast Index
   file, so feed URL domain and author name are the keys on offer.
   The choice was deferred on 2026-12-09, so the job remains report-only and
   `SCOPE_MINIMUM` and `NETWORK_GROUPING` remain unset.

Python 3.14 is the minimum for the package, tooling, and CI.
