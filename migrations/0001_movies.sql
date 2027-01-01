CREATE TABLE IF NOT EXISTS movie_sources (
  id TEXT PRIMARY KEY NOT NULL,
  name TEXT NOT NULL CHECK(length(trim(name)) > 0),
  category TEXT NOT NULL CHECK(category IN ('single','multi','local','site','live')),
  delivery TEXT NOT NULL CHECK(delivery IN ('import','upstream')),
  import_url TEXT,
  upstream_url TEXT,
  suspicious INTEGER NOT NULL DEFAULT 0 CHECK(suspicious IN (0,1)),
  CHECK(delivery = 'upstream' OR category NOT IN ('local','site')),
  CHECK(CASE delivery WHEN 'import' THEN import_url IS NOT NULL ELSE upstream_url IS NOT NULL END)
);
