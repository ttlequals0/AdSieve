-- The IP hash of the write that created a pattern, so an IP shadowban can purge and
-- restore what came from it, and the maintainer's note on a removal.
-- open: the design's data model lists no IP hash on patterns; "stores ... a salted IP hash
-- on writes" and the IP ban's purge and restore need one. NULL for imported patterns.
ALTER TABLE patterns ADD COLUMN ip_hash TEXT;

ALTER TABLE patterns ADD COLUMN removal_note TEXT;

-- IP ban purge and restore: the patterns that came from one IP hash.
CREATE INDEX idx_patterns_ip_hash ON patterns (ip_hash) WHERE ip_hash IS NOT NULL;
