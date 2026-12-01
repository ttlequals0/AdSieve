-- Removed copies may share text after withdrawal and resubmission.
DROP INDEX idx_patterns_duplicate;
CREATE UNIQUE INDEX idx_patterns_duplicate
    ON patterns (canonical_hash, source_language, sponsor_key)
    WHERE status IN ('active', 'archived');
