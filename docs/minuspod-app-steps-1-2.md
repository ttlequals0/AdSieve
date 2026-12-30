# MinusPod app work for AdSieve, steps 1 and 2

Steps 1 and 2 shipped in MinusPod 2.103.x (through 2.103.5), 2.104.0, and 2.104.16. No items are open. See [status.md](status.md) for the summary and [design.md](design.md) for the decisions.

Both steps changed the MinusPod app only. Paths refer to the [MinusPod repository](https://github.com/ttlequals0/MinusPod) at 2.104.16, and function names are the stable reference. `[x]` means built, with the code that does it.

---

## Step 1: fixes that help today

### 1A. Remove the pull request submission path

- [x] **R1. Replace "Submit to community" with "Check readiness".**
  - Problem: `PatternExportDialog.tsx` offered a bundle download and git commands for a fork and pull request. The process was outdated.
  - Done when: the dialog has no download or git text for the community destination, and the readiness view lists ready, warnings, and rejected.
  - Built: `frontend/src/components/PatternExportDialog.tsx` ("Check readiness"); `preview_export_to_community` in `src/api/patterns.py`; `build_export_payload` in `src/community_export.py`.

- [x] **R2. Remove the submission tooling.**
  - Problem: `split_bundle.py`, `scaffold_community_pattern.py`, `community_pattern_validator.py`, their tests, and the two community-pattern workflows served the closed path.
  - Done when: CI passes with the files gone and nothing imports them.
  - Built: `src/tools/` contains only `reviewer_calibration.py`, and `.github/workflows/` contains neither community-pattern workflow. `generate_manifest.py` and `regenerate-manifest.yml` went with the cutover in 2.104.1.

- [x] **R3. Remove the bundle download endpoint.**
  - Problem: a route returned a `minuspod-community-submission` bundle.
  - Done when: the route returns 404 and the OpenAPI document does not list it.
  - Built: only the preview route remains. `tests/integration/test_pattern_readiness_routes.py:29` asserts the old routes are gone.

- [x] **R4. Replace the contribution docs with a notice.**
  - Problem: docs told readers to fork the repository to submit patterns.
  - Done when: no doc tells a reader to fork the repository to submit.
  - Built: `patterns/` no longer exists, and `README.md` (Contributing) says ad pattern pull requests are closed.

### 1B. Languages

- [x] **L1. Unicode-aware dedupe canonicalization.**
  - Problem: `re.sub(r'[^a-z0-9\s]+', ' ', s)` emptied Japanese, Russian, and Arabic patterns, so they never deduped, and turned "cafe" with an accent into "caf".
  - Done when: tests cover accented Latin, Cyrillic, Arabic, and CJK with no empty result, and English output is unchanged.
  - Built: `canonicalize_for_dedupe(text, language=None)` in `src/utils/shared_rules.py:142`, re-exported by `src/utils/pattern_similarity.py`. English lists apply only to English or unknown language. Tests: `tests/unit/test_pattern_similarity_unicode.py`, `tests/unit/test_shared_rules_vendored.py:59`.

- [x] **L2. Sponsor matching in languages without word spacing.**
  - Problem: `word_boundary_re` wrapped every term in `(?<!\w)` and `(?!\w)`, so a sponsor name inside Chinese, Japanese, or Thai text never matched.
  - Done when: a Japanese pattern with the sponsor name inside a sentence passes the sponsor-named gate, and "cramped" does not match "Ramp".
  - Built: `word_boundary_re` in `src/utils/text.py:60` drops the lookaround on any edge written in an unspaced script. Tests: `tests/unit/test_utils_text.py:31` and `:40`; `tests/unit/test_community_export.py:64`.

- [x] **L3. English stop words in both text matchers.**
  - Problem: `_ensure_initialized` builds the main index with `TfidfVectorizer(ngram_range=(1, 3), stop_words='english')`, and `matches_false_positive` does the same.
  - Done when: English results are unchanged on the benchmark transcripts, and a non-English pattern is indexed without English stop words.
  - Built in MinusPod 2.104.16: only English patterns receive the English stop words, each language group has its own index, and the false-positive check receives the feed language. Tests: `tests/unit/test_text_matcher_index.py`, `tests/unit/test_false_positive_language.py`.

- [x] **L4. Require a language for anything shared.**
  - Problem: `_strip_metadata` passed `source_language` through when null.
  - Done when: no pattern reaches the ready list without a language.
  - Built: `_learned_language` in `src/community_export.py:454` fills it from the podcast, and `valid_language` rejects with "language unknown" (`:202`). The stored row is not rewritten. Tests: `tests/unit/test_community_export.py:549` to `:584`.

Not in these steps: setting `en` on the 197 published patterns, done offline before the server import.

### 1C. Safety of shared data

- [x] **S1. A name rule for sponsors that cross instances.**
  - Problem: `sanitize_sponsor_name` checked only control characters and 100 characters.
  - Done when: hostile names are rejected on import and sync, and the seed sponsor list passes.
  - Built: `validate_sponsor_name` in `src/utils/shared_rules.py:310`. Limits are 60 characters and 6 words. The punctuation set is `& . ' - + ! / , ( )`. `src/community_export.py` and `src/community_network.py` apply it, and operator-typed names are not checked.

- [x] **S2. Keep synced sponsors out of LLM prompts.**
  - Problem: `get_claude_sponsor_list` put every sponsor name, including text from other instances, in the detection and reviewer prompts.
  - Done when: a test imports a pattern with an unknown sponsor and asserts that the name is absent from the prompt, while a seed sponsor is present.
  - Built: sponsor rows have an `origin`; `prompt_sponsor_name` (`src/sponsor_service.py:80`) drops sync-only names. Test: `tests/unit/test_synced_sponsor_prompt.py`.

- [x] **S3. Character rules on import and sync.**
  - Problem: imported and synced text was not checked for markup, control, or invisible characters.
  - Done when: a pattern containing any of these is refused on import and sync with a logged reason.
  - Built: `validate_pattern` in `src/community_text_rules.py:110` runs inside `import_community_pattern` (`src/pattern_service.py:1018`), which the sync path calls (`src/community_sync.py:123`). `clean` strips on the way out. Tests: `tests/unit/test_community_text_rules.py`.

- [x] **S4. Tests that pin the rendering and regex assumptions.**
  - Done when: a frontend test shows that markup in pattern text, sponsor name, and aliases renders as text, and a unit test feeds hostile sponsor names to the regex builders with no error or runaway time.
  - Built: `frontend/src/test/untrustedMarkup.ts`, used by `PatternDetailModal.test.tsx`, `PatternExportDialog.test.tsx`, and `PatternImportDialog.test.tsx`; `tests/unit/test_brand_matchers_hostile_terms.py`.

### 1D. Readiness checks

Measured on the maintainer's instance before any change: 999 local patterns, 166 ready, 833 rejected. The rerun after each item was the acceptance test for this section.

- [x] **G1. Rules depend on category.**
  - Problem: intros, outros, and recaps have no sponsor, so they had a stand-in or were rejected with `sponsor_id is required`.
  - Done when: an intro with no sponsor reaches the ready list.
  - Built: `_resolve_subject` and `_quality_gates` in `src/community_export.py` (`SHOW_TIER_CATEGORIES`, `NAMED_PROMO_CATEGORIES`); no category counts as `sponsor`. Tests: `tests/unit/test_community_export.py:632` to `:674`.

- [x] **G2. Drop the confirmation-count gate.**
  - Done when: zero confirmations is ready, and more false positives than confirmations is still rejected.
  - Built: `tests/unit/test_community_export.py:92` and `:97`.

- [x] **G3. Leave out patterns that should not be offered.**
  - Done when: disabled, queued, and long-unused patterns are omitted, not rejected, using the cutoff that `stats_suggestions` uses.
  - Built: `is_unused` in `src/pattern_usage.py:11`, shared with `src/pattern_cleanup.py:291`; the omissions are in `src/community_export.py` (around `:624`). Tests: `tests/unit/test_community_export.py:700` to `:744`.

- [x] **G4. One definition of "another advertiser is in this text".**
  - Problem: the gate rejected on a single whole-word hit of any sponsor name, where pattern learning requires two mentions or brand evidence.
  - Done when: an ad that says "it's simple" or "your privacy" is not rejected because sponsors named Simple and Privacy exist.
  - Built: `_foreign_advertisers` (`src/community_export.py:102`) calls `contaminating_brands`, which moved to `src/brand_contamination.py:73`. Test: `tests/unit/test_community_export.py:899`.

- [x] **G5. Ignore the show's own name.**
  - Done when: a host read that says the show's name is not rejected for it.
  - Built: `_own_show_names` passes the show title and network to `_foreign_advertisers`. Tests: `tests/unit/test_community_export.py:798` and `:822`.

- [x] **G6. Names that contain each other are one advertiser.**
  - Done when: "Progressive" and "Progressive Insurance", or "Hims" and "Hims.com", are not foreign to each other.
  - Built: `_names_contain` in `src/community_export.py`. Tests: `:857` and `:869`. Names with no containment are fixed by T6.

- [x] **G7. Duration in three bands.**
  - Problem: a hard-coded 120 seconds ignored `learning_max_pattern_duration`.
  - Done when: up to 120 seconds is ready, 120 to 300 is ready with "long, check for more than one ad", over 300 is rejected.
  - Built: `LONG_DURATION_SECONDS` (`src/community_export.py:41`) and `MAX_DURATION_SECONDS = 300` (`src/community_text_rules.py:25`). Tests: `tests/unit/test_community_export.py:960`.

- [x] **G8. Normalize and classify the sponsor against the seed list.**
  - Problem: `_classify_sponsor` compared against the instance's own table, so every pattern was `exact`.
  - Done when: a misspelling is classified by its canonical name, and a sponsor outside the seed list receives "new sponsor, check the spelling".
  - Built: `_classify_sponsor` (`src/community_export.py:251`) uses `canonical_sponsor_key` and the seed index; `_sponsor_warnings` adds `new_sponsor` and `sponsor_spelling`. Tests: `tests/unit/test_community_export.py:992` to `:1048`.

- [x] **G9. Tags.** Dropped: tags were removed in client contract 0.16.0.

- [x] **G10. Flag a likely stitched ad.**
  - Done when: text naming a web domain that is not the sponsor's or an alias's receives a warning, never a rejection, and a transcriber spelling of the sponsor's own domain does not.
  - Built: `foreign_domain` warning in `_readiness_warnings` (`src/community_export.py:409`). Tests: `tests/unit/test_community_export.py:1089` to `:1132`.

- [x] **G11. Flag ragged edges.**
  - Done when: text that starts mid-sentence or ends without sentence punctuation is warned, and so is an intro or outro with an episode number or date.
  - Built: `_ragged_edge_warnings` (`src/community_export.py:438`) emits `ragged_start`, `ragged_end`, and `episode_specific`. Tests: `:1157` to `:1229`.

- [x] **G12. A result with three lists.**
  - Done when: the readiness result includes `warnings` alongside `ready` and `rejected`, each warning with a stable code.
  - Built: `Readiness` in `src/community_export.py` also includes `omitted` and `tiers`.

### 1E. Matching performance

Already in place before these steps: scope, tag, and language filtering before scoring, pattern vectors built once at load, window transforms batched per bucket, a single pattern list read per run, and RapidFuzz alignment (#766).

- [x] **P1. Benchmark first.**
  - Done when: the numbers are committed with the script, at 1,000, 10,000, and 50,000 patterns.
  - Built: `benchmarks/patterns/run_benchmark.py`, results in `benchmarks/patterns/results/results.md`. The synthetic catalog is built from an AdSieve mirror `catalog.json` (`benchmarks/patterns/catalog.py`).

- [x] **P2. Gate the fuzzy phrase search.**
  - Problem: `_find_phrase_matches` runs a fuzzy alignment over the entire transcript for every intro and outro variant of every applicable pattern.
  - Done when: it runs only for patterns whose sponsor name or alias appears in the transcript.
  - Built in MinusPod 2.104.16: the search skips a sponsor pattern when the transcript never names the sponsor or an alias. Tests: `tests/unit/test_text_matcher_index.py`.

- [x] **P3. Search each unique phrase once.**
  - Built: `_phrase_search` (`src/text_pattern_matcher.py:1273`) caches each distinct phrase per transcript. Test: `tests/unit/test_phrase_search_reuse.py`.

- [x] **P4. Stop refitting the index at every start.**
  - Problem: `_load_patterns` fits the vectorizer on every pattern text, with trigrams, in each worker.
  - Done when: it rebuilds only when patterns change and a worker loads a persisted index.
  - Built: `_refresh_catalog` rebuilds only when the catalog version or pattern snapshot changes. Since MinusPod 2.104.16, the fitted index is also saved under the data directory, keyed on a catalog digest, and reused across starts. Tests: `tests/unit/test_text_matcher_catalog.py`, `tests/unit/test_text_matcher_index.py`.

- [x] **P5. Synced patterns must not move local scores.**
  - Problem: term weights are fitted on the pattern set, so synced patterns change how a local pattern scores.
  - Done when: a test records a local pattern's score, adds 10,000 synthetic patterns, and asserts that the score is unchanged.
  - Built in MinusPod 2.104.16: synced and local patterns are fitted separately. Test: `tests/unit/test_text_matcher_index.py`.

- [x] **P6. Cap what is loaded per sponsor.**
  - Problem: a full catalog loads every synced pattern.
  - Done when: synced patterns load at most a fixed number per sponsor, and local patterns are never capped.
  - Built: `cap_synced_patterns` (`src/text_pattern_matcher.py:68`) retains `SYNCED_PATTERNS_PER_SPONSOR = 10` per sponsor and language, ranked by last-confirmed date, then creation date, then ID. Upvotes are excluded, as in design.md. Test: `tests/unit/test_text_matcher_sponsor_cap.py`.

---

## Step 2: groundwork for sharing

- [x] **T1. Preserve the tier through export and import.**
  - Problem: `_strip_metadata` wrote `'scope': 'global'` and import forced `scope='global'`.
  - Done when: a round trip through export and import preserves the tier, and a pattern with no tier is `all`.
  - Built: `_strip_metadata` (`src/community_export.py`) writes `tier` and its ID field; import maps tier to scope. Tests: `tests/unit/test_community_tier_roundtrip.py`.

- [x] **T2. Ad platform scope.**
  - Problem: patterns record `dai_platform`, and nothing scoped by it.
  - Done when: a platform-scoped pattern matches on a feed served by that platform and not on any other.
  - Built: the scope constraint allows `'platform'` (`src/database/schema/tables.py:446`); `pattern_passes_scope` (`src/utils/pattern_scope.py:6`), both matchers, `get_patterns_for_podcast` (`src/pattern_service.py:190`, podcast, network, platform, global), and the Patterns page filter (`frontend/src/pages/PatternsPage.tsx:55`). Tests: `tests/unit/test_pattern_scope_filter.py`.

- [x] **T3. Network and platform lists in tables.**
  - Problem: `KNOWN_NETWORKS` and `DAI_PLATFORMS` were dictionaries, so a new entry required a release.
  - Done when: detection results are identical before and after, with the dictionaries no longer read at runtime.
  - Built: tables `ad_scope_networks` and `ad_scope_platforms` (`src/database/ad_scope.py`), seeded from `src/ad_scope_seed.py`; `detect_network` and `detect_dai_platform` (`src/pattern_service.py:142`, `:171`) read them via a cache. A typed-in network (`network_id_override`) remains local. Tests: `tests/unit/test_ad_scope_lists.py`, `tests/unit/test_ad_scope_server_refresh.py`.

- [x] **T4. Store the upstream show GUID.**
  - Problem: only the GUID minted from the instance's served URL (`compute_feed_guid`) was known.
  - Done when: tests cover a declared GUID, a derived GUID, a feed behind a permanent redirect, and a private feed, and the stored GUID never equals the served GUID.
  - Built: `source_guid` and `source_guid_status` on the podcast row (`src/database/schema/tables.py:84`); `resolve_source_guid` in `src/utils/source_guid.py`, called from `src/main_app/feeds.py:374`. Status is `declared`, `derived`, `private`, or `self`. Tests: `tests/unit/test_source_guid.py`, `tests/integration/test_source_guid_refresh.py:104`.

- [x] **T5. Which tiers a pattern can use.**
  - Done when: a single helper returns the allowed tiers and the narrowest that fits, and the readiness view displays it per pattern.
  - Built: `pattern_tiers` in `src/utils/pattern_tiers.py`; `Readiness.tiers` in `src/community_export.py`. Rules: show-only categories, no show tier without a source GUID, no network tier for a typed-in or undetected network, no platform tier without a detected platform. Tests: `tests/unit/test_pattern_tiers.py`, `tests/unit/test_share_tiers.py`.

- [x] **T6. Pattern Cleanup reviews sponsor names.**
  - Problem: learned sponsor names contain transcription errors, shows and networks are stored as sponsors, and a single company ends up under two rows.
  - Done when: rename, merge-as-alias, and not-a-sponsor can each be approved and undone, and an approved merge stops G6's uncovered case from rejecting.
  - Built: `src/sponsor_cleanup.py` (rename, merge, and not-a-sponsor proposal kinds); suggestions at `GET /api/v1/patterns/cleanup/sponsor-suggestions`. Tests: `tests/unit/test_sponsor_cleanup.py:97`.

---

## Not in these steps

- Anything that communicates with the pattern server: sync by cursor, submit, votes, the consent prompt, the outbox, the hold, the System health row. Built in MinusPod 2.104.1.
- Removing `patterns/community/`, the `community_sync.py` index path, and `generate_manifest.py`. Done at the cutover in 2.104.1.
- Fixing the 197 published patterns (language, tags). Done offline before the server import.
- A backfill of tags on the instance's own sponsor table.
