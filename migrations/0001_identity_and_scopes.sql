-- Settings, submitters, IP bans, ad scopes and shows.
-- Designed for D1: foreign keys are enforced, a Worker has no interactive
-- transactions (multi-statement writes go through one db.batch call), a query
-- binds at most 100 parameters and a statement is at most 100 KB. See
-- docs/design.md, "Decision: data model".

-- Values changed without a deploy: rate caps, versions, the compaction floor.
CREATE TABLE settings (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT '1970-01-01T00:00:00Z'
) WITHOUT ROWID;

INSERT OR IGNORE INTO settings (key, value) VALUES
    ('vocabulary_version', '1'),
    ('ad_scopes_version', '1'),
    -- open: before the first refresh run there is no publish time; the epoch stands in.
    ('ad_scopes_published_at', '1970-01-01T00:00:00Z'),
    ('changes_floor', '0'),
    ('cap_submissions_per_submitter', '50'),
    ('cap_votes_per_submitter', '200'),
    ('cap_submissions_per_ip_hash', '100'),
    ('cap_votes_per_ip_hash', '400'),
    ('strike_threshold', '3'),
    ('hidden_retention_days', '90');

-- One row per submitter. public_id is SHA-256 of the private instance ID, so
-- the raw ID is never stored.
CREATE TABLE submitters (
    public_id      TEXT PRIMARY KEY CHECK (length(public_id) = 64),
    role           TEXT,
    shadowbanned   INTEGER NOT NULL DEFAULT 0 CHECK (shadowbanned IN (0, 1)),
    shadowbanned_at TEXT,
    first_seen     TEXT NOT NULL DEFAULT '1970-01-01T00:00:00Z'
) WITHOUT ROWID;

-- The reserved submitter that owns the imported seed patterns.
INSERT OR IGNORE INTO submitters (public_id, role)
VALUES ('0000000000000000000000000000000000000000000000000000000000000000', 'seed');

-- A banned IP hash: every write from it is stored hidden. Reads carry no ID.
-- Serves: the per-write ban check by primary key.
CREATE TABLE ip_bans (
    ip_hash   TEXT PRIMARY KEY CHECK (length(ip_hash) = 64),
    banned_at TEXT NOT NULL
) WITHOUT ROWID;

-- Published ad scope lists. Compatible with the MinusPod tables of the same
-- name (id, name, signatures, added-in version, retired); `source` is a
-- client-side column and is not kept here.
-- status: published entries are served; candidates await approval.
CREATE TABLE ad_scope_networks (
    id                TEXT PRIMARY KEY CHECK (id GLOB '[a-z0-9_]*' AND id NOT GLOB '*[^a-z0-9_]*'),
    name              TEXT NOT NULL,
    signatures        TEXT NOT NULL DEFAULT '[]',
    position          INTEGER NOT NULL,
    added_in          INTEGER NOT NULL CHECK (added_in >= 1),
    retired           INTEGER NOT NULL DEFAULT 0 CHECK (retired IN (0, 1)),
    status            TEXT NOT NULL DEFAULT 'published' CHECK (status IN ('candidate', 'published')),
    active_show_count INTEGER NOT NULL DEFAULT 0
) WITHOUT ROWID;

-- Serves GET /v1/ad-scopes (published, in position order) and the admin
-- candidate listing.
CREATE INDEX idx_ad_scope_networks_status_position ON ad_scope_networks (status, position);

CREATE TABLE ad_scope_platforms (
    id                TEXT PRIMARY KEY CHECK (id GLOB '[a-z0-9_]*' AND id NOT GLOB '*[^a-z0-9_]*'),
    name              TEXT NOT NULL,
    signatures        TEXT NOT NULL DEFAULT '[]',
    position          INTEGER NOT NULL,
    added_in          INTEGER NOT NULL CHECK (added_in >= 1),
    retired           INTEGER NOT NULL DEFAULT 0 CHECK (retired IN (0, 1)),
    status            TEXT NOT NULL DEFAULT 'published' CHECK (status IN ('candidate', 'published')),
    active_show_count INTEGER NOT NULL DEFAULT 0
) WITHOUT ROWID;

CREATE INDEX idx_ad_scope_platforms_status_position ON ad_scope_platforms (status, position);

-- A show is known by SHA-256 of its upstream guid. The raw guid is not kept.
-- The primary key doubles as the index for prefix lookups: a 4-character
-- prefix is a BETWEEN range on show_hash.
-- archived_at: set when the show goes dead; its patterns are archived with it.
CREATE TABLE shows (
    show_hash   TEXT PRIMARY KEY CHECK (length(show_hash) = 64),
    first_seen  TEXT NOT NULL,
    archived_at TEXT
) WITHOUT ROWID;
