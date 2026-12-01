-- A pattern its owner withdrew no longer holds its text: anyone, the owner included, may
-- publish the same text again. Removal by strikes, an admin or a takedown still holds it, and so
-- does a withdrawal made while other networks' strikes were already counting (withdrawn_struck).
ALTER TABLE patterns ADD COLUMN withdrawn_struck INTEGER NOT NULL DEFAULT 0 CHECK (withdrawn_struck IN (0, 1));

DROP INDEX idx_patterns_duplicate;

CREATE UNIQUE INDEX idx_patterns_duplicate
    ON patterns (canonical_hash, source_language, sponsor_key)
    WHERE status <> 'hidden'
        AND NOT (status = 'removed' AND removal_reason = 'withdrawn' AND withdrawn_struck = 0);
