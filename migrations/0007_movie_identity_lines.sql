ALTER TABLE movie_sources ADD COLUMN identity_id TEXT;
CREATE TABLE IF NOT EXISTS movie_identity_lines (
  line_id TEXT PRIMARY KEY, identity_id TEXT NOT NULL, label TEXT NOT NULL,
  role TEXT NOT NULL, url TEXT NOT NULL, original_name TEXT NOT NULL,
  is_config INTEGER NOT NULL DEFAULT 1, status TEXT NOT NULL DEFAULT 'unverified',
  latency_ms INTEGER, mainland_status TEXT NOT NULL DEFAULT 'unverified',
  compatibility TEXT NOT NULL DEFAULT '[]', diagnostics TEXT NOT NULL DEFAULT '{}',
  checked_at TEXT, created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS movie_identity_lines_unique ON movie_identity_lines(identity_id,url);
