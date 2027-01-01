ALTER TABLE movie_monitor ADD COLUMN mainland_status TEXT NOT NULL DEFAULT 'unverified';
ALTER TABLE movie_monitor ADD COLUMN mainland_latency_ms INTEGER;
ALTER TABLE movie_monitor ADD COLUMN mainland_checked_at TEXT;
ALTER TABLE movie_monitor ADD COLUMN probe_transport TEXT NOT NULL DEFAULT 'unknown';
