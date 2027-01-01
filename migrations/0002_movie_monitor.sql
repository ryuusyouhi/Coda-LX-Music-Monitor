-- One stable resource may have multiple independently checked mirrors.
CREATE TABLE movie_monitor (
  source_id TEXT PRIMARY KEY REFERENCES movie_sources(id),
  first_seen TEXT NOT NULL, last_seen TEXT NOT NULL, checked_at TEXT NOT NULL,
  last_success TEXT, status TEXT NOT NULL, latency_ms INTEGER,
  failures INTEGER NOT NULL DEFAULT 0, lifecycle TEXT NOT NULL DEFAULT 'visible',
  digest TEXT, risk TEXT NOT NULL, evidence TEXT NOT NULL,
  resource_count INTEGER, diagnostics TEXT NOT NULL
);
CREATE INDEX movie_visible ON movie_monitor(lifecycle,status,risk,latency_ms);
CREATE INDEX movie_digest ON movie_monitor(digest);
CREATE TABLE movie_origins (
  canonical TEXT NOT NULL, origin TEXT NOT NULL, original TEXT NOT NULL,
  source_id TEXT REFERENCES movie_sources(id), source_name TEXT NOT NULL,
  source_type TEXT NOT NULL, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL,
  checked_at TEXT NOT NULL, reason TEXT, digest TEXT, diagnostics TEXT NOT NULL,
  PRIMARY KEY(canonical,origin)
);
CREATE INDEX origins_source ON movie_origins(source_id,checked_at);
CREATE TABLE movie_checks (
  source_id TEXT NOT NULL REFERENCES movie_sources(id), day TEXT NOT NULL,
  checked_at TEXT NOT NULL, status TEXT NOT NULL, latency_ms INTEGER,
  risk TEXT NOT NULL, evidence TEXT NOT NULL, diagnostics TEXT NOT NULL,
  PRIMARY KEY(source_id,day)
);
CREATE INDEX checks_day ON movie_checks(day);
CREATE TABLE movie_runs (
  run_id TEXT PRIMARY KEY, started TEXT NOT NULL, finished TEXT,
  day TEXT NOT NULL, state TEXT NOT NULL, requests INTEGER NOT NULL DEFAULT 0,
  summary TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX runs_day ON movie_runs(day,started);
