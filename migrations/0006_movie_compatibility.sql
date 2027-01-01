CREATE TABLE IF NOT EXISTS movie_compatibility (
  source_id TEXT NOT NULL REFERENCES movie_sources(id), client_id TEXT NOT NULL,
  platform TEXT NOT NULL, status TEXT NOT NULL, evidence TEXT NOT NULL,
  checked_at TEXT NOT NULL, PRIMARY KEY(source_id,client_id,platform)
);
CREATE INDEX IF NOT EXISTS movie_compatibility_client ON movie_compatibility(client_id,platform,status);
