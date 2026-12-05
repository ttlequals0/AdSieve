# MinusPod app work for AdSieve, steps 1 and 2

Status: shipped. Step 1 arrived in MinusPod 2.103.x, through 2.103.5, and step 2
in 2.104.0. The item checkboxes below are the original plan and were not ticked as items shipped; [status.md](status.md) has the current summary.

Companion to the
[AdSieve design](design.md). That document holds the decisions and the reasons. The first two build steps
are broken into work items here.

## Scope

Both steps are changes to the MinusPod app only. Neither needs the pattern
server, AdSieve, to exist. The server is now deployed, and the client for it
shipped in MinusPod 2.104.1, which is outside these two steps.

- **Step 1** fixes things that are wrong or slow today and removes the
  out-of-date pull request submission path.
- **Step 2** adds what the app needs before it can share patterns in tiers.

Anything merged to `main` is released, so every item below has to be safe to
ship by itself. Where an item changes behavior on existing installs, it says
so under "Changes for existing installs".

File paths refer to the [MinusPod repository](https://github.com/ttlequals0/MinusPod).
Line numbers are from `main` at 2.103.2 and will drift. Function names are the
stable reference.

## Item format

Each item has an ID, the problem with where it lives in the code, the change,
and what proves it is done. IDs are stable so they can be used as issue
titles.

---

## Step 1: fixes that help today

### 1A. Remove the pull request submission path

The read side stays. `src/community_sync.py`, `patterns/community/` and the index keep working until
the server's read side replaces them. A new install that turns sync on gets
197 patterns today and should keep getting them.

- [ ] **R1. Replace "Submit to community" with "Check readiness".**
  - Problem: `PatternExportDialog.tsx` offers a "Submit to community"
    destination that downloads a bundle and prints git commands for a fork and
    pull request. The process is out of date and one person has ever used it.
  - Change: remove the bundle download and the git instructions. Keep the
    preview step as a read-only "Check readiness" view: the same ready and
    rejected lists, plus the new warnings list from G12. No file is produced.
  - Keep: `preview_export_to_community` in `src/api/patterns.py` and
    `build_export_payload` in `src/community_export.py`. They become the client
    half of the new submit.
  - Done when: the dialog has no download for the community destination and no
    git text, and the readiness view lists ready, warnings and rejected.

- [ ] **R2. Remove the submission tooling.**
  - Delete `src/tools/split_bundle.py`, `src/tools/scaffold_community_pattern.py`,
    `src/tools/community_pattern_validator.py` and their tests
    (`tests/unit/test_scaffold_community_pattern.py`,
    `tests/unit/test_community_pattern_validator.py`).
  - Delete `.github/workflows/validate-community-patterns.yml` and
    `.github/workflows/comment-community-patterns.yml`.
  - Keep until cutover: `src/tools/generate_manifest.py` and
    `.github/workflows/regenerate-manifest.yml`. The index has to stay valid
    while instances still sync from it.
  - Done when: CI passes with the files gone and nothing imports them.

- [ ] **R3. Remove the bundle download endpoint.**
  - Change: remove the route that returns a `minuspod-community-submission`
    bundle. Keep the preview route.
  - This is an API change. Update the OpenAPI document and list it in the
    changelog.
  - Done when: the route returns 404 and the OpenAPI document no longer lists
    it.

- [ ] **R4. Replace the contribution docs with a notice.**
  - Change: `patterns/CONTRIBUTING.md` becomes a short notice that pull request
    submissions are closed and in-app submission is coming. Remove the pull
    request sections from `patterns/README.md`. Keep the parts that explain
    sync, tags and categories.
  - Close any open submission pull requests with a pointer to the notice.
  - Done when: no doc tells a reader to fork the repository to submit.

### 1B. Languages

- [ ] **L1. Unicode-aware dedupe canonicalization.**
  - Problem: `canonicalize_for_dedupe` in `src/utils/pattern_similarity.py`
    runs `re.sub(r'[^a-z0-9\s]+', ' ', s)`. A Japanese, Russian or Arabic
    pattern canonicalizes to an empty string, so its similarity to anything is
    0 and it never dedupes. Accented Latin is damaged: "café" becomes "caf".
  - Change: normalize with NFKC, case-fold, and keep letters, marks and digits
    from every script. Apply the English stopword, day, month and
    relative-time lists only when the pattern's language is English or
    unknown. Add a `language` argument, defaulting to the current behavior.
  - Done when: tests cover accented Latin, Cyrillic, Arabic and CJK text, and
    none canonicalizes to empty. The canonical form of each of the 197 seed
    patterns is byte-identical before and after, which pins English.
  - Changes for existing installs: dedupe and merge results change for
    non-English patterns. English is unchanged.

- [ ] **L2. Sponsor matching in languages without word spacing.**
  - Problem: `word_boundary_re` in `src/utils/text.py` wraps each term in
    `(?<!\w)` and `(?!\w)`. In Chinese, Japanese or Thai text the characters
    on both sides of a sponsor name are word characters, so the term never
    matches. The "sponsor named in text" gate then rejects valid patterns.
  - Change: decide by the script of the term, not the language label. When a
    term contains characters from a script written without word spacing,
    compile it without the lookarounds. Other terms keep them.
  - Done when: a Japanese pattern with the sponsor name inside a sentence
    passes the sponsor-named gate, and "cramped" still does not match "Ramp".

- [ ] **L3. English stop words in both text matchers.**
  - Problem: `_ensure_initialized` in `src/text_pattern_matcher.py` builds the
    main index with `TfidfVectorizer(ngram_range=(1, 3), stop_words='english')`,
    and `matches_false_positive` builds its own with the same setting.
  - Change: do this together with P4 and P5, since all three change how the
    index is built. One vectorizer per language, with the English stop list on
    the English one only. The matcher already filters patterns by language
    before scoring, so each transcript is scored against one language's index.
  - Done when: English match results are unchanged on the benchmark
    transcripts, and a non-English pattern is indexed without English stop
    words.

- [ ] **L4. Require a language for anything shared.**
  - Problem: `_strip_metadata` in `src/community_export.py` passes
    `source_language` through even when it is null. 14 of 166 patterns in a
    sample bundle had none.
  - Change: when a pattern has no language, resolve it from the language of
    the podcast it was learned on. If that fails, the readiness view rejects
    it with "language unknown". The instance's own rows are not rewritten.
  - Done when: no pattern reaches the ready list without a language.

Not in these steps: setting `en` on the 197 published patterns. That is done
offline before the import to the server.

### 1C. Safety of shared data

- [ ] **S1. A name rule for sponsors that cross instances.**
  - Problem: a synced pattern creates its sponsor through
    `get_or_create_known_sponsor`. `sanitize_sponsor_name` in
    `src/sponsor_normalize.py` checks only for control characters and a
    100-character limit.
  - Change: add a separate validator for names that arrive from or leave for
    another instance. NFKC first. Letters, marks and digits from any script,
    spaces, and a small punctuation set. At most 60 characters and 6 words.
    Reject invisible and direction-override characters. Apply it on import,
    on sync, and in the readiness check. Do not apply it to names an operator
    types locally.
  - Open point: the design lists the punctuation set as `& . ' - + !`. Real
    sponsor names on the maintainer's instance also use `/` ("Care/of"), `,`
    and parentheses. Settle the set before building. `/` at least has to be
    allowed.
  - Done when: hostile names are rejected on import and sync, and the existing
    seed sponsor list passes in full.

- [ ] **S2. Keep synced sponsors out of LLM prompts.**
  - Problem: `get_claude_sponsor_list` in `src/sponsor_service.py` joins every
    sponsor name into the detection and reviewer prompts. A synced name is
    text written by someone else, placed in a prompt on every instance.
  - Change: a sponsor that exists only because a synced pattern created it,
    and is not in the seed list, is left out of the prompt list. This needs a
    record of how a sponsor row came to exist; add one if the table has none.
  - Done when: a test imports a pattern with an unknown sponsor and asserts
    the name is absent from the built prompt, while a seed sponsor is present.

- [ ] **S3. Character rules on import and sync.**
  - Change: one module with two functions over the same rules. `clean` strips
    and is used on what the instance sends. `validate` rejects and is used on
    what the instance receives: `import_community_pattern` in
    `src/pattern_service.py` and the sync path in `src/community_sync.py`.
  - Rules: reject HTML tags and angle brackets, control characters, null
    bytes, zero-width and other invisible characters, direction-override
    characters.
  - Done when: a pattern carrying any of these is refused on import and on
    sync with a logged reason, and the 197 seed patterns all pass.

- [ ] **S4. Tests that pin the rendering and regex assumptions.**
  - A frontend test that pattern text, sponsor name and aliases containing
    markup render as text.
  - A unit test that feeds regex metacharacters and very long alternations as
    sponsor names and aliases into `word_boundary_re` and the brand matchers.
    It asserts no error and no runaway match time.

### 1D. Readiness checks

Measured on the maintainer's instance before any change: 999 local patterns,
166 ready, 833 rejected. Rerun after each item below and record the new
numbers in the pull request. That run is the acceptance test for this section.

- [ ] **G1. Rules depend on category.**
  - Problem: `_quality_gates` in `src/community_export.py` requires a sponsor
    and requires its name in the text for every pattern. Intros, outros and
    recaps have no sponsor, so they carry a stand-in (the show's name, Patreon,
    YouTube, Acast) or are rejected with `sponsor_id is required`.
  - Change:
    - `sponsor`: sponsor required and named in the text.
    - `cross_promo`, `self_promo`: a name required and named in the text. Not
      checked against the sponsor list.
    - `intro`, `outro`, `recap`, `interaction`: no sponsor. Marked show tier
      only (see T5).
    - No category: treated as `sponsor`, as today.
  - Done when: an intro with no sponsor reaches the ready list.

- [ ] **G2. Drop the confirmation-count gate.**
  - Change: remove `confirmation_count must be >= 1`. Keep the rejection when
    `false_positive_count` exceeds `confirmation_count`. The per-pattern
    confirm in the review step (step 5) replaces the removed gate.

- [ ] **G3. Leave out patterns that should not be offered.**
  - Change: the list excludes disabled patterns, which covers ones Pattern
    Cleanup retired, and patterns not matched within the
    `pattern_cleanup_unused_days` setting. A pattern that never matched counts
    from its creation date. Use the same cutoff logic as `stats_suggestions`
    in `src/pattern_cleanup.py` so the two cannot disagree.
  - These are left out of the list, not shown as rejections.

- [ ] **G4. One definition of "another advertiser is in this text".**
  - Problem: the gate calls `find_foreign_sponsors`, which rejects on a single
    whole-word hit of any sponsor name. Pattern learning has used a stricter test since #1023, `_contaminating_brands`
    in `src/text_pattern_matcher.py`. It needs at least two mentions, and a
    one-word name needs brand evidence: a domain, a spoken "dot com", a promo
    code, or a sponsorship cue.
  - Change: the gate calls `_contaminating_brands`.
  - Done when: an ad that says "it's simple" or "your privacy" is no longer
    rejected because sponsors named Simple and Privacy exist.

- [ ] **G5. Ignore the show's own name.**
  - Change: when checking for other advertisers, drop the title of the show
    the pattern was learned on and the name of that show's network from the
    candidate list. The sponsor-label gate already refuses those as sponsor
    names.
  - Done when: a host read that says the show's name is not rejected for it.

- [ ] **G6. Names that contain each other are one advertiser.**
  - Change: when another sponsor's name contains the pattern's own sponsor
    name, or the reverse, it is not another advertiser ("Progressive" and
    "Progressive Insurance", "Hims" and "Hims.com").
  - Not covered: related names with no containment ("Rocket Mortgage" and
    "Quicken Loans"). Those are fixed by linking the sponsor rows as aliases.
    See T6.

- [ ] **G7. Duration in three bands.**
  - Problem: `MAX_DURATION_SECONDS = 120` is hard-coded and ignores the
    `learning_max_pattern_duration` setting, so an instance can learn patterns
    it can never share.
  - Change: up to 120 seconds, ready. 120 to 300, ready with the warning
    "long, check for more than one ad". Over 300, rejected. The 3,500
    character text limit stays.

- [ ] **G8. Normalize and classify the sponsor against the seed list.**
  - Problem: `_classify_sponsor` compares against the instance's own sponsor
    table, which already holds the misspelling, so every pattern is `exact`.
    All 166 in the sample were.
  - Change: run the name through `canonical_sponsor` in
    `src/utils/constants.py` first. Classify against `sponsor_seed()`. A
    sponsor that is not in the seed list gets the warning "new sponsor, check
    the spelling".

- [x] **G9. Tags.** Dropped: tags were removed in client contract 0.16.0, so the text below is history.
  - Problem: 77 of 166 sample patterns had no tags. They belong to sponsor
    rows created before tagging existed. An untagged pattern is eligible on
    every podcast.
  - Change: a pattern headed for the all tier needs at least one tag or
    `universal`. For a sponsor in the seed list, the outgoing payload takes
    the seed list's tags. Otherwise the warning is "add a tag". The instance's
    own sponsor table is not backfilled.

- [ ] **G10. Flag a likely stitched ad.**
  - Problem: a pattern holding two ads passes when the second brand is not a
    known sponsor. The sample had a Google laptop read followed by a USAA
    read, labelled USAA.
  - Change: warn when the text names a web domain that does not belong to the
    pattern's sponsor or its aliases. Reuse the label matching behind
    `has_brand_evidence` so a transcriber spelling of the sponsor's own domain
    does not trigger it. This is a warning, never a rejection.

- [ ] **G11. Flag ragged edges.**
  - Change: warn when the text starts with a lowercase word or a sentence
    fragment, or ends without sentence punctuation. Warn when an intro or
    outro contains an episode number or a date.

- [ ] **G12. A result with three lists.**
  - Change: the readiness result gains `warnings` beside `ready` and
    `rejected`. A pattern with warnings is ready. Each warning has a stable
    code so the review step in step 5 can attach an action to it.

### 1E. Matching performance

Already in place from earlier work: scope, tag and language filtering before
scoring, pattern vectors built once at load, window transforms batched per
bucket, and the pattern list read once per run. Fuzzy matching uses RapidFuzz
alignment (#766).

- [ ] **P1. Benchmark first.**
  - Change: a script under `benchmarks/` that builds a synthetic catalog from
    the 197 seed patterns at 1,000, 10,000 and 50,000 patterns and runs the
    text matcher over the benchmark transcripts. Vary sponsor names and
    sentence order so the copies are not identical.
  - Measure: match time per episode, matcher load time, and memory per worker
    process, at each size.
  - Done when: the numbers are committed with the script. P2 to P6 are sized
    from them, and the full-catalog tier is not safe to ship until this has
    run.

- [ ] **P2. Gate the fuzzy phrase search.**
  - Problem: `_find_phrase_matches` loops over every applicable pattern and
    runs a fuzzy alignment across the whole transcript for each intro and
    outro variant. Cost is patterns x variants x transcript length.
  - Change: run it only for patterns whose sponsor name or an alias appears in
    the transcript. One pass over the transcript finds which sponsors are
    present. Patterns with no sponsor (intros, outros) are already narrowed to
    one show by scope.

- [ ] **P3. Search each unique phrase once.**
  - Change: group identical intro and outro variants across patterns and run
    the alignment once per unique phrase.

- [ ] **P4. Stop refitting the index at every start.**
  - Problem: `_load_patterns_locked` fits the vectorizer on every pattern
    text, with trigrams, in each worker.
  - Change: rebuild when patterns change, and persist the fitted index so a
    worker loads it.

- [ ] **P5. Synced patterns must not move local scores.**
  - Problem: term weights are fitted on the pattern set, so adding thousands
    of synced patterns changes how a local pattern scores against the same
    episode.
  - Change: fix the weights so the catalog's size does not change them.
  - Done when: a test records a local pattern's score against a transcript,
    adds 10,000 synthetic patterns, and asserts the score is unchanged.

- [ ] **P6. Cap what is loaded per sponsor.**
  - Change: for synced patterns, load the best few per sponsor. Until votes
    exist, rank by last confirmed and created date. Local patterns are never
    capped.

---

## Step 2: groundwork for sharing

- [ ] **T1. Carry the tier through export and import.**
  - Problem: `_strip_metadata` writes `'scope': 'global'` and
    `import_community_pattern` forces `scope='global'`.
  - Change: an outgoing pattern carries a tier (`all`, `network`,
    `ad_platform`, `show`) and the ID that goes with it. Import maps the tier
    to the local scope. A pattern with no tier is `all`, so the current index
    keeps importing as before.
  - Done when: a round trip through export and import preserves the tier.

- [ ] **T2. Ad platform scope.**
  - Problem: patterns record `dai_platform`, and nothing scopes by it. The
    schema allows `scope IN ('global', 'network', 'podcast')`.
  - Change:
    - Schema: add the platform scope. Changing a CHECK constraint in SQLite
      means rebuilding the table, so this is a real migration.
    - `pattern_passes_scope` in `src/utils/pattern_scope.py` takes the feed's
      platform and passes a platform-scoped pattern only on that platform.
    - `_filter_patterns_by_scope` in the text matcher, and the fingerprint
      matcher's equivalent.
    - `get_patterns_for_podcast` in `src/pattern_service.py`: order becomes
      podcast, network, platform, global.
    - Patterns page: a Platform value in the scope filter and on the row.
  - Done when: a platform-scoped pattern matches on a feed served by that
    platform and not on any other.

- [ ] **T3. Network and platform lists in tables.**
  - Problem: `KNOWN_NETWORKS` (16 entries) and `DAI_PLATFORMS` (10) are
    dictionaries in `src/pattern_service.py`. A new one needs a release.
  - Change: tables `ad_scope_networks` and `ad_scope_platforms` with ID,
    name, signatures, added-in version, retired flag and a source (built in or
    server). Seed them from the two dictionaries on first run. `detect_network`
    and `detect_dai_platform` read the tables through a cache.
  - A network name the operator typed on a feed (`network_id_override`) stays
    local. A pattern from such a feed cannot use the network tier.
  - Done when: detection results are identical before and after on every feed
    in a test fixture, with the dictionaries no longer read at runtime.

- [ ] **T4. Store the upstream show guid.**
  - Problem: the feed MinusPod serves carries a guid minted from the
    instance's own served URL (`compute_feed_guid`, called in
    `_emit_channel_pc2_tags`). The source show's guid is not stored.
  - Change: a `source_guid` on the podcast row. Read `podcast:guid` from the
    upstream feed where it declares one. Otherwise derive it with
    `compute_feed_guid` from the canonical source URL: after permanent
    redirects and after any moved-feed notice in the feed. Record whether it
    was declared or derived. Private and paid feeds get none.
  - It fills in as feeds refresh. No separate backfill.
  - Done when: tests cover a declared guid, a derived one, a feed behind a
    permanent redirect, and a private feed. A further test asserts the stored
    source guid never equals the served one.

- [ ] **T5. Which tiers a pattern can use.**
  - Change: one helper that returns the allowed tiers for a pattern and the
    narrowest that fits.
    - `intro`, `outro`, `recap`, `interaction`: show only.
    - A feed with no source guid: no show tier.
    - A feed with a typed-in or undetected network: no network tier.
    - A feed with no detected platform: no ad platform tier.
  - The readiness view shows the result per pattern.

- [ ] **T6. Pattern Cleanup reviews sponsor names.**
  - Problem: sponsor names learned from transcripts carry transcription
    errors (Verbo, Thinks Canary, ThreadLocker, Cashfly). Shows and networks
    get stored as sponsors (Security Now, TWiT), and one company ends up under
    two rows (Rocket Mortgage and Quicken Loans, GRC and SpinRite).
  - Change: new proposal kinds in the LLM-based cleanup: rename a sponsor,
    merge two sponsor rows as aliases, and mark a row as not a sponsor. They
    go through the existing approve, reject and undo flow with snapshots.
  - The prompt holds only this instance's own data: the name, its aliases,
    the nearest seed-list names, and a sample of pattern text.
  - Done when: each kind can be approved and undone, and an approved merge
    stops G6's uncovered case from rejecting.

---

## Order and dependencies

- R1 to R4 first. They only remove things, and R1 gives the readiness view
  that the G items are verified against.
- P1 before P2 to P6. L3, P4 and P5 change the same code and go together.
- L1 and L2 before G1, G4 and G8, which rely on correct matching in every
  language.
- G12 before G7, G8, G9, G10 and G11, which all emit warnings.
- T3 before T2, since platform scope reads the platform list.
- T4 and T3 before T5.
- T1 after T2, so the platform tier has a local scope to map to.
- T6 has no dependency and can start any time.

## Not in these steps

- Anything that talks to the pattern server: sync by cursor, submit, votes,
  the consent prompt, the outbox, the hold, the System health row.
- Removing `patterns/community/`, `community_sync.py`'s index path,
  `generate_manifest.py` and its workflow. That is the cutover, done in MinusPod 2.104.1.
- Fixing the 197 published patterns (language, tags). Done offline before the
  server import.
- A backfill of tags on the instance's own sponsor table.
