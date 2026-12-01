-- void: a downvote that never counts as a strike: cast while the pattern was locked or not
-- active, cleared by an admin restore, or uncounted before this migration. `counted` is derived from the other columns on every
-- write, so one counted strike per network holds whatever order the writes arrive in.
ALTER TABLE votes ADD COLUMN void INTEGER NOT NULL DEFAULT 0 CHECK (void IN (0, 1));

-- The earlier code did not record why a visible downvote was uncounted: a restore that cleared
-- it, a lock, a removed pattern and a network mate that counted look the same. Void them all, so
-- nothing counts after this migration that did not count before. Only a banned voter's or banned
-- network's uncounted vote stays open, because the earlier unban counted it again.
UPDATE votes SET void = 1 WHERE value = 'down' AND counted = 0 AND hidden = 0
    AND NOT EXISTS (SELECT 1 FROM submitters s WHERE s.public_id = votes.submitter_id AND s.shadowbanned = 1)
    AND NOT EXISTS (SELECT 1 FROM ip_bans b WHERE b.ip_hash = votes.ip_hash);

-- The votes that can count, per pattern and network, for the one-per-network settle.
CREATE INDEX idx_votes_eligible ON votes (community_id, ip_hash, submitter_id)
    WHERE value = 'down' AND hidden = 0 AND void = 0;

-- Removed and taken-down text is refused on the canonical hash alone, whatever the
-- sponsor or language.
CREATE INDEX idx_patterns_canonical_hash ON patterns (canonical_hash);
