-- Votes, strikes and daily rate counters.

-- One vote per submitter per pattern; a new vote replaces the old row and an
-- undo deletes it. A strike is a counted downvote, so there is no strikes table.
CREATE TABLE votes (
    community_id TEXT NOT NULL REFERENCES patterns (community_id),
    submitter_id TEXT NOT NULL REFERENCES submitters (public_id),
    ip_hash      TEXT NOT NULL CHECK (length(ip_hash) = 64),
    value        TEXT NOT NULL CHECK (value IN ('up', 'down')),
    reason       TEXT CHECK (reason IS NULL OR reason IN
                   ('false_positive', 'wrong_sponsor', 'not_an_ad', 'contaminated_text', 'other')),
    counted      INTEGER NOT NULL DEFAULT 0 CHECK (counted IN (0, 1)),
    hidden       INTEGER NOT NULL DEFAULT 0 CHECK (hidden IN (0, 1)),
    created_at   TEXT NOT NULL,
    hidden_at    TEXT,
    PRIMARY KEY (community_id, submitter_id),
    CHECK (reason IS NULL OR value = 'down')
) WITHOUT ROWID;

-- "That IP hash has no other counted downvote on the pattern."
CREATE INDEX idx_votes_counted_ip ON votes (community_id, ip_hash)
    WHERE value = 'down' AND counted = 1;

-- Admin submitter detail, and re-counting a submitter's votes on ban or unban.
CREATE INDEX idx_votes_submitter ON votes (submitter_id, created_at);

-- Admin list by recent downvotes.
CREATE INDEX idx_votes_recent_down ON votes (created_at) WHERE value = 'down';

-- Hidden-item purge after 90 days.
CREATE INDEX idx_votes_hidden ON votes (hidden_at) WHERE hidden_at IS NOT NULL;

-- Daily caps. key is the kind, scope and hashed ID, such as
-- 'submissions:submitter:<public_id>'; window is the UTC date.
-- One upsert per write: INSERT ... ON CONFLICT (key, window) DO UPDATE SET count = count + 1.
CREATE TABLE rate_counters (
    key    TEXT NOT NULL,
    window TEXT NOT NULL,
    count  INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (key, window)
) WITHOUT ROWID;

-- Old windows are deleted by date.
CREATE INDEX idx_rate_counters_window ON rate_counters (window);
