-- Independent playlist/sample playback evidence.  Never overwrites movie_monitor.
CREATE TABLE IF NOT EXISTS movie_playback_samples (
  sample_id TEXT PRIMARY KEY,
  source_id TEXT REFERENCES movie_sources(id),
  playlist_url TEXT NOT NULL,
  playlist_accessible INTEGER NOT NULL DEFAULT 0,
  channel_name TEXT,
  media_url_hash TEXT NOT NULL,
  media_accessible INTEGER NOT NULL DEFAULT 0,
  decode_status TEXT NOT NULL DEFAULT 'unverified',
  first_frame_ms INTEGER,
  audio_stream INTEGER,
  video_stream INTEGER,
  resolution TEXT,
  failure_reason TEXT,
  checked_at TEXT NOT NULL,
  diagnostics TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS playback_source ON movie_playback_samples(source_id, checked_at);
CREATE INDEX IF NOT EXISTS playback_playlist ON movie_playback_samples(playlist_url, checked_at);
