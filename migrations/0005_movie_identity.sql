CREATE TABLE IF NOT EXISTS movie_identity (
  identity_id TEXT PRIMARY KEY, standard_name TEXT NOT NULL, aliases TEXT NOT NULL DEFAULT '[]',
  original_url TEXT NOT NULL, canonical_url TEXT NOT NULL, content_hash TEXT,
  source_url TEXT NOT NULL, evidence TEXT NOT NULL, confidence TEXT NOT NULL,
  verified_at TEXT NOT NULL, conflict TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS movie_identity_url ON movie_identity(canonical_url);
CREATE INDEX IF NOT EXISTS movie_identity_hash ON movie_identity(content_hash);
