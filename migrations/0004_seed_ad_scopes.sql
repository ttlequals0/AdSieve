-- The built-in ad platform and network lists, as shipped in MinusPod's
-- src/ad_scope_seed.py (ids, signatures and order). The display names are
-- AdSieve's own: MinusPod's lists carry none. Published at ad_scopes_version 1.
-- See docs/design.md, "Decision: ad scopes".

INSERT INTO ad_scope_platforms (id, name, signatures, position, added_in, retired, status) VALUES ('megaphone', 'Megaphone', '["megaphone.fm", "megaphone.co", "traffic.megaphone.fm", "cdn.megaphone.fm"]', 0, 1, 0, 'published');
INSERT INTO ad_scope_platforms (id, name, signatures, position, added_in, retired, status) VALUES ('acast', 'Acast', '["acast.com", "shows.acast.com", "open.acast.com"]', 1, 1, 0, 'published');
INSERT INTO ad_scope_platforms (id, name, signatures, position, added_in, retired, status) VALUES ('art19', 'Art19', '["art19.com", "rss.art19.com", "content.art19.com"]', 2, 1, 0, 'published');
INSERT INTO ad_scope_platforms (id, name, signatures, position, added_in, retired, status) VALUES ('omny', 'Omny Studio', '["omny.fm", "omnycontent.com", "omnyfm.com"]', 3, 1, 0, 'published');
INSERT INTO ad_scope_platforms (id, name, signatures, position, added_in, retired, status) VALUES ('simplecast', 'Simplecast', '["simplecast.com", "cdn.simplecast.com"]', 4, 1, 0, 'published');
INSERT INTO ad_scope_platforms (id, name, signatures, position, added_in, retired, status) VALUES ('spreaker', 'Spreaker', '["spreaker.com", "www.spreaker.com"]', 5, 1, 0, 'published');
INSERT INTO ad_scope_platforms (id, name, signatures, position, added_in, retired, status) VALUES ('podbean', 'Podbean', '["podbean.com", "www.podbean.com"]', 6, 1, 0, 'published');
INSERT INTO ad_scope_platforms (id, name, signatures, position, added_in, retired, status) VALUES ('anchor', 'Anchor', '["anchor.fm", "d3t3ozftmdmh3i.cloudfront.net"]', 7, 1, 0, 'published');
INSERT INTO ad_scope_platforms (id, name, signatures, position, added_in, retired, status) VALUES ('spotify', 'Spotify', '["spotify.com", "spotifyanchor-web.app.link"]', 8, 1, 0, 'published');
INSERT INTO ad_scope_platforms (id, name, signatures, position, added_in, retired, status) VALUES ('triton', 'Triton Digital', '["tritondigital.com", "tdsdk.com"]', 9, 1, 0, 'published');

INSERT INTO ad_scope_networks (id, name, signatures, position, added_in, retired, status) VALUES ('twit', 'TWiT', '["twit.tv", "twit.am", "twit network"]', 0, 1, 0, 'published');
INSERT INTO ad_scope_networks (id, name, signatures, position, added_in, retired, status) VALUES ('relay_fm', 'Relay FM', '["relay.fm", "relay fm"]', 1, 1, 0, 'published');
INSERT INTO ad_scope_networks (id, name, signatures, position, added_in, retired, status) VALUES ('gimlet', 'Gimlet', '["gimlet", "gimletmedia"]', 2, 1, 0, 'published');
INSERT INTO ad_scope_networks (id, name, signatures, position, added_in, retired, status) VALUES ('the_ringer', 'The Ringer', '["theringer.com", "ringer podcast network"]', 3, 1, 0, 'published');
INSERT INTO ad_scope_networks (id, name, signatures, position, added_in, retired, status) VALUES ('wondery', 'Wondery', '["wondery.com", "wondery"]', 4, 1, 0, 'published');
INSERT INTO ad_scope_networks (id, name, signatures, position, added_in, retired, status) VALUES ('npr', 'NPR', '["npr.org", "national public radio"]', 5, 1, 0, 'published');
INSERT INTO ad_scope_networks (id, name, signatures, position, added_in, retired, status) VALUES ('nyt', 'The New York Times', '["nytimes.com", "new york times"]', 6, 1, 0, 'published');
INSERT INTO ad_scope_networks (id, name, signatures, position, added_in, retired, status) VALUES ('parcast', 'Parcast', '["parcast.com", "parcast network"]', 7, 1, 0, 'published');
INSERT INTO ad_scope_networks (id, name, signatures, position, added_in, retired, status) VALUES ('pushkin', 'Pushkin Industries', '["pushkin.fm", "pushkin industries"]', 8, 1, 0, 'published');
INSERT INTO ad_scope_networks (id, name, signatures, position, added_in, retired, status) VALUES ('crooked_media', 'Crooked Media', '["crooked.com", "crooked media"]', 9, 1, 0, 'published');
INSERT INTO ad_scope_networks (id, name, signatures, position, added_in, retired, status) VALUES ('earwolf', 'Earwolf', '["earwolf.com", "earwolf"]', 10, 1, 0, 'published');
INSERT INTO ad_scope_networks (id, name, signatures, position, added_in, retired, status) VALUES ('maximum_fun', 'Maximum Fun', '["maximumfun.org", "maximum fun"]', 11, 1, 0, 'published');
INSERT INTO ad_scope_networks (id, name, signatures, position, added_in, retired, status) VALUES ('radiotopia', 'Radiotopia', '["radiotopia.fm", "radiotopia"]', 12, 1, 0, 'published');
INSERT INTO ad_scope_networks (id, name, signatures, position, added_in, retired, status) VALUES ('vox', 'Vox', '["vox.com", "vox media podcast network"]', 13, 1, 0, 'published');
INSERT INTO ad_scope_networks (id, name, signatures, position, added_in, retired, status) VALUES ('slate', 'Slate', '["slate.com", "slate podcasts"]', 14, 1, 0, 'published');
INSERT INTO ad_scope_networks (id, name, signatures, position, added_in, retired, status) VALUES ('iheart', 'iHeart', '["iheart.com", "iheartradio", "iheartpodcast"]', 15, 1, 0, 'published');
