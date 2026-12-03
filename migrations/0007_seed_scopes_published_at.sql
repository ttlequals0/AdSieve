-- The seed lists went out at version 1 on 2026-12-02 with the epoch placeholder as their time.
-- Stamp that day once; a time set by an admin scope action is left alone.
UPDATE settings
    SET value = '2026-12-02T00:00:00Z',
        updated_at = '2026-12-02T00:00:00Z'
    WHERE key = 'ad_scopes_published_at' AND value = '1970-01-01T00:00:00Z';
