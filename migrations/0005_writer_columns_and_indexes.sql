-- Columns and indexes added after the first three migrations, and the attempt cap setting.

-- The IP hash of the write that created a pattern, so an IP shadowban can purge and restore what
-- came from it, and the maintainer's note on a removal.
-- open: the design's data model lists no IP hash on patterns; "stores ... a salted IP hash
-- on writes" and the IP ban's purge and restore need one. NULL for imported patterns.
ALTER TABLE patterns ADD COLUMN ip_hash TEXT;

ALTER TABLE patterns ADD COLUMN removal_note TEXT;

-- The canonical text, stored at insert so the similarity signal compares rows without
-- canonicalising each. NULL after a takedown, which clears the text.
ALTER TABLE patterns ADD COLUMN canonical_text TEXT;

-- The hash of the text under the other stopword mode, so a restore applies the same refusals as a
-- submission. Filled by every write and by the seed import; a row without it is never republished.
ALTER TABLE patterns ADD COLUMN other_hash TEXT;

-- A downvote that never counts as a strike: cast while the pattern was locked or not active, or
-- cleared by an admin restore. `counted` is derived from the other columns on every write, so one
-- counted strike per network holds whatever order the writes arrive in.
ALTER TABLE votes ADD COLUMN void INTEGER NOT NULL DEFAULT 0 CHECK (void IN (0, 1));

-- IP ban purge and restore: the patterns that came from one IP hash.
CREATE INDEX idx_patterns_ip_hash ON patterns (ip_hash) WHERE ip_hash IS NOT NULL;

-- The votes that can count, per pattern and network, for the one-per-network settle.
CREATE INDEX idx_votes_eligible ON votes (community_id, ip_hash, submitter_id)
    WHERE value = 'down' AND hidden = 0 AND void = 0;

-- Removed and taken-down text is refused on the canonical hash alone, whatever the sponsor or
-- language.
CREATE INDEX idx_patterns_canonical_hash ON patterns (canonical_hash);

-- The similarity signal reads a sponsor's newest rows in order, without sorting them.
CREATE INDEX idx_patterns_similar ON patterns (sponsor_key, source_language, created_at DESC);

-- A withdrawn pattern no longer holds its text: anyone, its owner included, may publish it again.
-- Removal by strikes, an admin or a takedown still holds it.
DROP INDEX idx_patterns_duplicate;

CREATE UNIQUE INDEX idx_patterns_duplicate
    ON patterns (canonical_hash, source_language, sponsor_key)
    WHERE status <> 'hidden' AND NOT (status = 'removed' AND removal_reason = 'withdrawn');

-- Daily write attempts per network, counted before any gate runs.
INSERT OR IGNORE INTO settings (key, value) VALUES ('cap_attempts_per_ip_hash', '1000');
