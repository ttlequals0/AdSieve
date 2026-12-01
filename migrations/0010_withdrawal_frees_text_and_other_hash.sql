-- A withdrawal always frees the text, so nothing records a "struck" withdrawal any more. 0007 added
-- patterns.withdrawn_struck and a duplicate index that mentions it; the index goes first because
-- SQLite refuses to drop an indexed column. Withdrawn rows stay out of the index, struck or not.
DROP INDEX idx_patterns_duplicate;

ALTER TABLE patterns DROP COLUMN withdrawn_struck;

CREATE UNIQUE INDEX idx_patterns_duplicate
    ON patterns (canonical_hash, source_language, sponsor_key)
    WHERE status <> 'hidden' AND NOT (status = 'removed' AND removal_reason = 'withdrawn');

-- The hash of the text under the other stopword mode, so a restore applies the same refusals as a
-- submission. NULL on earlier rows until the fill step runs (see the migrations README); a row
-- with no other hash is never republished.
ALTER TABLE patterns ADD COLUMN other_hash TEXT;

-- 0006 left a banned voter's uncounted downvote open so an unban could count it. Where the
-- pattern is locked or not active such a vote would count after an unban and an unlock, which a
-- vote cast today never does (it is stored void), so void those of banned voters and networks.
UPDATE votes SET void = 1 WHERE value = 'down' AND void = 0 AND counted = 0
    AND (EXISTS (SELECT 1 FROM submitters s WHERE s.public_id = votes.submitter_id AND s.shadowbanned = 1)
         OR EXISTS (SELECT 1 FROM ip_bans b WHERE b.ip_hash = votes.ip_hash))
    AND EXISTS (SELECT 1 FROM patterns p WHERE p.community_id = votes.community_id
                AND (p.locked = 1 OR p.status <> 'active'));
