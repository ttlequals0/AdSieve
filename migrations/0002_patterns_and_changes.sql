-- Patterns, the change log and takedown hashes.

CREATE TABLE patterns (
    community_id     TEXT PRIMARY KEY CHECK (length(community_id) = 36),
    -- Emptied by a takedown; the hash below is kept.
    text_template    TEXT NOT NULL,
    intro_variants   TEXT NOT NULL DEFAULT '[]',
    outro_variants   TEXT NOT NULL DEFAULT '[]',
    avg_duration     REAL CHECK (avg_duration IS NULL OR (avg_duration > 0 AND avg_duration <= 300)),
    category         TEXT CHECK (category IS NULL OR category IN
                       ('sponsor', 'cross_promo', 'self_promo', 'interaction', 'intro', 'outro', 'recap')),
    sponsor          TEXT,
    -- Normalized sponsor name for the duplicate and similarity lookups; '' when there is none.
    sponsor_key      TEXT NOT NULL DEFAULT '',
    sponsor_aliases  TEXT NOT NULL DEFAULT '[]',
    sponsor_tags     TEXT NOT NULL DEFAULT '[]',
    -- Lowercased primary language subtag.
    source_language  TEXT NOT NULL CHECK (length(source_language) BETWEEN 2 AND 3),
    tier             TEXT NOT NULL CHECK (tier IN ('all', 'network', 'ad_platform', 'show')),
    network_id       TEXT REFERENCES ad_scope_networks (id),
    ad_platform_id   TEXT REFERENCES ad_scope_platforms (id),
    show_hash        TEXT REFERENCES shows (show_hash),
    canonical_hash   TEXT NOT NULL CHECK (length(canonical_hash) = 64),
    variant_of       TEXT REFERENCES patterns (community_id),
    -- open: the design has "link as duplicate or variant"; a duplicate link is its own column.
    duplicate_of     TEXT REFERENCES patterns (community_id),
    submitter_id     TEXT NOT NULL REFERENCES submitters (public_id),
    sponsor_match    TEXT NOT NULL DEFAULT 'unknown' CHECK (sponsor_match IN ('exact', 'alias', 'fuzzy', 'unknown')),
    submitted_app_version TEXT,
    status           TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'hidden', 'removed', 'archived')),
    removal_reason   TEXT CHECK (removal_reason IS NULL OR removal_reason IN
                       ('strikes', 'withdrawn', 'takedown', 'duplicate', 'abuse', 'other')),
    locked           INTEGER NOT NULL DEFAULT 0 CHECK (locked IN (0, 1)),
    created_at       TEXT NOT NULL,
    last_confirmed_at TEXT NOT NULL,
    -- Set when stored hidden under a shadowban; hidden rows are deleted after 90 days.
    hidden_at        TEXT,
    removed_at       TEXT,
    upvotes          INTEGER NOT NULL DEFAULT 0 CHECK (upvotes >= 0),
    downvotes        INTEGER NOT NULL DEFAULT 0 CHECK (downvotes >= 0),
    counted_strikes  INTEGER NOT NULL DEFAULT 0 CHECK (counted_strikes >= 0),
    -- A tier names exactly the scope it needs.
    CHECK ((tier = 'network') = (network_id IS NOT NULL)),
    CHECK ((tier = 'ad_platform') = (ad_platform_id IS NOT NULL)),
    CHECK ((tier = 'show') = (show_hash IS NOT NULL)),
    CHECK ((status = 'removed') = (removal_reason IS NOT NULL) OR status IN ('hidden', 'archived'))
) WITHOUT ROWID;

-- Exact-duplicate gate: the same canonical text for the same sponsor and
-- language. Hidden (shadowbanned) rows are left out so they never block anyone.
-- Removed rows stay in, so removed text cannot be resubmitted.
CREATE UNIQUE INDEX idx_patterns_duplicate
    ON patterns (canonical_hash, source_language, sponsor_key)
    WHERE status <> 'hidden';

-- Variant-link gate, the similarity signal and sponsor-grouped lookups.
CREATE INDEX idx_patterns_sponsor ON patterns (sponsor_key, source_language, status);

-- GET /v1/shows/{prefix}: the patterns of one show, active only.
CREATE INDEX idx_patterns_show ON patterns (show_hash, status);

-- Admin list by status, newest first, and keyset paging on community_id.
CREATE INDEX idx_patterns_status_created ON patterns (status, created_at DESC, community_id);

-- Admin list by submitter, and the submitter detail view.
CREATE INDEX idx_patterns_submitter ON patterns (submitter_id, status);

-- Admin list by sponsor match.
CREATE INDEX idx_patterns_sponsor_match ON patterns (sponsor_match, status);

-- Foreign-key lookups when a variant or duplicate target is checked or removed.
CREATE INDEX idx_patterns_variant_of ON patterns (variant_of) WHERE variant_of IS NOT NULL;
CREATE INDEX idx_patterns_duplicate_of ON patterns (duplicate_of) WHERE duplicate_of IS NOT NULL;

-- Hidden-item purge after 90 days.
CREATE INDEX idx_patterns_hidden ON patterns (hidden_at) WHERE hidden_at IS NOT NULL;

-- open: the change log keeps the latest change per pattern, which is what a
-- compacted log holds. A write replaces the row (INSERT OR REPLACE), so the
-- pattern gets a fresh seq. Only patterns outside the show tier are logged.
-- AUTOINCREMENT keeps seq from being reused after a tombstone is deleted.
CREATE TABLE changes (
    seq          INTEGER PRIMARY KEY AUTOINCREMENT,
    op           TEXT NOT NULL CHECK (op IN ('upsert', 'remove')),
    community_id TEXT NOT NULL UNIQUE REFERENCES patterns (community_id),
    changed_at   TEXT NOT NULL
);

-- Compaction: delete old tombstones, then raise settings.changes_floor to the
-- highest seq deleted.
CREATE INDEX idx_changes_tombstones ON changes (op, changed_at) WHERE op = 'remove';

-- The hash of taken-down text, refused whatever the sponsor or language.
CREATE TABLE takedown_hashes (
    canonical_hash TEXT PRIMARY KEY CHECK (length(canonical_hash) = 64),
    taken_down_at  TEXT NOT NULL
) WITHOUT ROWID;
