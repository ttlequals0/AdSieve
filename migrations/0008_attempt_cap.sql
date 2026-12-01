-- Daily attempts per network: every write request counts, refused or not, before any gate runs.
INSERT OR IGNORE INTO settings (key, value) VALUES ('cap_attempts_per_ip_hash', '1000');
