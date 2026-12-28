-- GET /v1/sponsors: lists the visible sponsor rows in key order from the index alone, with no sort or temp tree.
CREATE INDEX idx_patterns_sponsor_list ON patterns (sponsor_key) WHERE status = 'active' AND tier <> 'show' AND sponsor_key <> '';
