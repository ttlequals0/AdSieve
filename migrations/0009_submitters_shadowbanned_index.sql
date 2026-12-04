-- GET /admin/submitters?shadowbanned=...: reads the matching submitters in public_id order without scanning the rest.
CREATE INDEX idx_submitters_shadowbanned ON submitters (shadowbanned, public_id);
