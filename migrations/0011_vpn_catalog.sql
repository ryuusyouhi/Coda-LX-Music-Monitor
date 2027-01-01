-- 0010 stays intact. Never infer a launch date from insertion time.
CREATE TABLE IF NOT EXISTS vpn_profiles(
 service_id TEXT PRIMARY KEY REFERENCES vpn_services(id), english_name TEXT NOT NULL,
 domains TEXT NOT NULL, started TEXT, first_seen TEXT NOT NULL, free_plan INTEGER,
 non_expiring_pack INTEGER, has_app INTEGER, app_url TEXT, protocols TEXT, formats TEXT,
 platforms TEXT, modified TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS vpn_plans(
 id TEXT PRIMARY KEY, service_id TEXT NOT NULL REFERENCES vpn_services(id), name TEXT NOT NULL,
 cycle TEXT NOT NULL CHECK(cycle IN ('month','quarter','year','one_time','free','trial')),
 amount REAL NOT NULL CHECK(amount>=0), currency TEXT, cny REAL, fx_date TEXT, fx_source TEXT,
 traffic_gb REAL, unlimited INTEGER, reset_period TEXT, speed TEXT, devices TEXT,
 source TEXT NOT NULL, checked_at TEXT NOT NULL, archived_at TEXT);
CREATE INDEX IF NOT EXISTS vpn_plan_service ON vpn_plans(service_id,cycle);
CREATE TABLE IF NOT EXISTS vpn_benefits(
 id TEXT PRIMARY KEY,service_id TEXT NOT NULL REFERENCES vpn_services(id), title TEXT NOT NULL,
 category TEXT NOT NULL, quota TEXT, unit TEXT, conditions TEXT, requires_card INTEGER,
 requires_payment INTEGER,new_only INTEGER,region TEXT,starts_at TEXT,expires_at TEXT,
 campaign_url TEXT NOT NULL,source TEXT NOT NULL,first_seen TEXT NOT NULL,checked_at TEXT NOT NULL,
 status TEXT NOT NULL,archived_at TEXT);
CREATE INDEX IF NOT EXISTS vpn_active ON vpn_benefits(status,expires_at);
CREATE TABLE IF NOT EXISTS vpn_compat(
 service_id TEXT NOT NULL REFERENCES vpn_services(id),client TEXT NOT NULL,
 mode TEXT NOT NULL CHECK(mode IN ('direct','convert','manual','unsupported','unknown')),
 instructions TEXT,source TEXT NOT NULL,checked_at TEXT NOT NULL,PRIMARY KEY(service_id,client));
CREATE TABLE IF NOT EXISTS vpn_evidence(
 service_id TEXT NOT NULL REFERENCES vpn_services(id),url TEXT NOT NULL,kind TEXT NOT NULL,
 summary TEXT NOT NULL,confidence TEXT NOT NULL,checked_at TEXT NOT NULL,PRIMARY KEY(service_id,url));
CREATE TABLE IF NOT EXISTS vpn_history(
 seq INTEGER PRIMARY KEY,service_id TEXT NOT NULL,kind TEXT NOT NULL,entity TEXT NOT NULL,
 snapshot TEXT NOT NULL,recorded_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS vpn_timeline ON vpn_history(service_id,recorded_at);
CREATE TABLE IF NOT EXISTS vpn_checks(
 seq INTEGER PRIMARY KEY,service_id TEXT NOT NULL,kind TEXT NOT NULL CHECK(kind IN ('website','api','connection')),
 region TEXT NOT NULL,checked_at TEXT NOT NULL,success INTEGER NOT NULL,latency_ms REAL,
 failure TEXT,authorization_ref TEXT,CHECK(kind!='connection' OR length(trim(coalesce(authorization_ref,'')))>0));
CREATE INDEX IF NOT EXISTS vpn_period ON vpn_checks(service_id,kind,checked_at);
CREATE TABLE IF NOT EXISTS vpn_runs(id INTEGER PRIMARY KEY,started TEXT NOT NULL,report TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS vpn_sources(url TEXT PRIMARY KEY,digest TEXT,last_attempt TEXT,last_success TEXT,error TEXT);
CREATE TABLE IF NOT EXISTS vpn_leads(url TEXT PRIMARY KEY,origin TEXT NOT NULL,kind TEXT NOT NULL,
 first_seen TEXT NOT NULL,last_seen TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'pending_review',signals TEXT);
