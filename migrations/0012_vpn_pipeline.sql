CREATE TABLE IF NOT EXISTS vpn_rates(
 day TEXT NOT NULL, currency TEXT NOT NULL, cny REAL NOT NULL CHECK(cny>0),
 source TEXT NOT NULL, fetched_at TEXT NOT NULL, PRIMARY KEY(day,currency));
CREATE TABLE IF NOT EXISTS vpn_origin_dates(
 service_id TEXT PRIMARY KEY REFERENCES vpn_services(id), since TEXT NOT NULL,
 basis TEXT NOT NULL CHECK(basis IN ('launch','earliest')), source TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS vpn_requirements(
 benefit_id TEXT PRIMARY KEY REFERENCES vpn_benefits(id),
 access TEXT NOT NULL CHECK(access IN ('free','signup','invite','code','payment_method','paid','discount','education','unknown')),
 evidence TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS vpn_observations(
 url TEXT NOT NULL, origin TEXT NOT NULL, channel TEXT NOT NULL,
 grade TEXT NOT NULL, service_id TEXT, first_seen TEXT NOT NULL,last_seen TEXT NOT NULL,
 reason TEXT, retry_at TEXT, PRIMARY KEY(url,origin));
CREATE INDEX IF NOT EXISTS vpn_observe_retry ON vpn_observations(retry_at);
CREATE TABLE IF NOT EXISTS vpn_progress(key TEXT PRIMARY KEY,value TEXT NOT NULL);
