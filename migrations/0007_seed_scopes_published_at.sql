-- The seed lists were published at version 1 with the epoch placeholder as their publish time.
-- Stamp it once; a time set by an admin scope action is left alone.
UPDATE settings
    SET value = strftime('%Y-%m-%dT%H:%M:%SZ', 'now'),
        updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
    WHERE key = 'ad_scopes_published_at' AND value = '1970-01-01T00:00:00Z';
