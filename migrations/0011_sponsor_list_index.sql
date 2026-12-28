-- GET /v1/sponsors: reads the visible sponsor rows in key order, with no sort or temp tree.
CREATE INDEX idx_patterns_sponsor_list ON patterns (sponsor_key) WHERE status = 'active' AND tier <> 'show' AND sponsor_key <> '';
