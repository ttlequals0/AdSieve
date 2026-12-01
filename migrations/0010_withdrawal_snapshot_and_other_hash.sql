-- The strikes that justified a struck withdrawal, recorded at the moment of withdrawal so a
-- later vote cannot free the text. Only a ban of the striker or its network does, and lifting
-- the ban blocks the text again; patterns.withdrawn_struck is derived from these rows.
CREATE TABLE withdrawal_strikes (
    community_id TEXT NOT NULL REFERENCES patterns (community_id) ON DELETE CASCADE,
    submitter_id TEXT NOT NULL,
    ip_hash      TEXT NOT NULL,
    PRIMARY KEY (community_id, submitter_id)
) WITHOUT ROWID;

-- Set by the request that withdraws and cleared by the same batch, so only that request records.
ALTER TABLE patterns ADD COLUMN withdrawing INTEGER NOT NULL DEFAULT 0 CHECK (withdrawing IN (0, 1));

-- Legacy flags came from the earlier rule (any other counted strike). Keep one only where
-- the pattern's counted strikes from other networks now reach the new floor, and record them.
INSERT OR IGNORE INTO withdrawal_strikes (community_id, submitter_id, ip_hash)
SELECT x.community_id, x.submitter_id, x.ip_hash FROM votes x JOIN patterns p USING (community_id)
WHERE p.status = 'removed' AND p.removal_reason = 'withdrawn' AND p.withdrawn_struck = 1
  AND x.counted = 1 AND x.hidden = 0 AND x.ip_hash <> COALESCE(p.ip_hash, '')
  AND x.ip_hash NOT IN (SELECT w.ip_hash FROM votes w WHERE w.community_id = p.community_id AND w.submitter_id = p.submitter_id);

UPDATE patterns SET withdrawn_struck = 0
WHERE withdrawn_struck = 1 AND (SELECT COUNT(*) FROM withdrawal_strikes w WHERE w.community_id = patterns.community_id)
    < MAX(1, COALESCE((SELECT CAST(value AS INTEGER) FROM settings WHERE key = 'strike_threshold'), 3) - 1);

-- The hash of the text under the other stopword mode, so a restore applies the same refusals as a
-- submission. NULL on earlier rows; an unban restore fills them in from the stored text first.
ALTER TABLE patterns ADD COLUMN other_hash TEXT;

-- 0006 left a banned voter's uncounted downvote open so an unban could count it. Where the
-- pattern is locked or not active such a vote would count after an unban and an unlock, which a
-- vote cast today never does (it is stored void), so void them now.
UPDATE votes SET void = 1 WHERE value = 'down' AND void = 0 AND counted = 0
    AND EXISTS (SELECT 1 FROM patterns p WHERE p.community_id = votes.community_id
                AND (p.locked = 1 OR p.status <> 'active'));
