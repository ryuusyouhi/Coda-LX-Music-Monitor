CREATE TABLE IF NOT EXISTS vpn_services (
 id TEXT PRIMARY KEY, name TEXT NOT NULL, service_type TEXT NOT NULL, min_monthly_price TEXT,
 min_price_value REAL, price_currency TEXT, min_traffic TEXT, stability TEXT, operating_age TEXT,
 protocols TEXT NOT NULL DEFAULT '[]', clients TEXT NOT NULL DEFAULT '[]', platforms TEXT NOT NULL DEFAULT '[]',
 dedicated_app INTEGER NOT NULL DEFAULT 0, import_methods TEXT NOT NULL DEFAULT '[]',
 requires_conversion INTEGER NOT NULL DEFAULT 0, official_url TEXT NOT NULL, campaign_url TEXT,
 status TEXT NOT NULL, confidence TEXT NOT NULL, evidence_source TEXT NOT NULL,
 checked_at TEXT NOT NULL, price_history TEXT NOT NULL DEFAULT '[]', plan_history TEXT NOT NULL DEFAULT '[]',
 longevity_evidence TEXT, archived_at TEXT
);
CREATE INDEX IF NOT EXISTS vpn_type ON vpn_services(service_type);
