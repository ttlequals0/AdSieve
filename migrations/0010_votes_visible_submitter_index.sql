-- GET /v1/stats active_users: does this submitter have a vote that was not stored hidden, read from the index alone.
CREATE INDEX idx_votes_submitter_visible ON votes (submitter_id) WHERE hidden = 0;
