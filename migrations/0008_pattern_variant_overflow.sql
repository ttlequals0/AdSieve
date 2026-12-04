-- Variants removed from a stored pattern by the cap repair. No foreign key: a purge or takedown
-- deletes these rows with the pattern's text, and a hard link would block the purge.
CREATE TABLE pattern_variant_overflow (
    community_id TEXT NOT NULL CHECK (length(community_id) = 36),
    side         TEXT NOT NULL CHECK (side IN ('intro', 'outro')),
    original     TEXT NOT NULL,
    repaired_at  TEXT NOT NULL,
    PRIMARY KEY (community_id, side)
) WITHOUT ROWID;
