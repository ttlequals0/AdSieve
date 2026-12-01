-- void: a downvote cast while the pattern was locked or not active, or cleared by an admin
-- restore, never counts as a strike. `counted` is derived from the other columns on every
-- write, so one counted strike per network holds whatever order the writes arrive in.
ALTER TABLE votes ADD COLUMN void INTEGER NOT NULL DEFAULT 0 CHECK (void IN (0, 1));

-- Votes already stored on a pattern that is locked or not active were never counted.
UPDATE votes SET void = 1 WHERE value = 'down' AND counted = 0 AND hidden = 0
    AND community_id IN (SELECT community_id FROM patterns WHERE status <> 'active' OR locked = 1);

-- The votes that can count, per pattern and network, for the one-per-network settle.
CREATE INDEX idx_votes_eligible ON votes (community_id, ip_hash, submitter_id)
    WHERE value = 'down' AND hidden = 0 AND void = 0;

-- Removed and taken-down text is refused on the canonical hash alone, whatever the
-- sponsor or language.
CREATE INDEX idx_patterns_canonical_hash ON patterns (canonical_hash);
