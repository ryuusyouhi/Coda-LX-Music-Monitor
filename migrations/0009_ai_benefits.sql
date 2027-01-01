CREATE TABLE IF NOT EXISTS ai_benefits (
 id TEXT PRIMARY KEY, platform_name TEXT NOT NULL, display_name TEXT NOT NULL,
 english_name TEXT, category TEXT NOT NULL, benefit_type TEXT NOT NULL,
 quota_value TEXT, quota_unit TEXT, refresh_period TEXT, validity_period TEXT,
 region_scope TEXT NOT NULL DEFAULT 'global', requires_phone INTEGER NOT NULL DEFAULT 0,
 requires_card INTEGER NOT NULL DEFAULT 0, requires_student INTEGER NOT NULL DEFAULT 0,
 requires_invite INTEGER NOT NULL DEFAULT 0, requires_payment INTEGER NOT NULL DEFAULT 0,
 official_url TEXT NOT NULL, campaign_url TEXT, rules_url TEXT, description TEXT NOT NULL,
 status TEXT NOT NULL, confidence TEXT NOT NULL, source_url TEXT NOT NULL,
 source_type TEXT NOT NULL, checked_at TEXT NOT NULL, expires_at TEXT, archived_at TEXT,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ai_benefits_category ON ai_benefits(category,status);
CREATE INDEX IF NOT EXISTS ai_benefits_checked ON ai_benefits(checked_at);
INSERT OR IGNORE INTO ai_benefits (id,platform_name,display_name,english_name,category,benefit_type,quota_value,quota_unit,region_scope,official_url,rules_url,description,status,confidence,source_url,source_type,checked_at) VALUES
 ('colab-free','Google Colab','Google Colab','Google Colab','gpu','free_plan','动态分配 GPU','动态','global','https://colab.research.google.com/','https://research.google.com/colaboratory/faq.html','免费层资源按运行时容量动态分配，不保证型号或时长。','official_free_plan','high','https://research.google.com/colaboratory/faq.html','official','2026-12-30'),
 ('hf-zerogpu','Hugging Face ZeroGPU','Hugging Face ZeroGPU','Hugging Face','gpu','free_plan','免费账户额度','分钟','global','https://huggingface.co/spaces/enzostvs/zero-gpu-spaces','https://huggingface.co/docs/hub/spaces-zerogpu','共享 GPU Space，额度与排队情况以官方规则为准。','official_confirmed','high','https://huggingface.co/docs/hub/spaces-zerogpu','official','2026-12-30'),
 ('openrouter-free','OpenRouter 免费模型','OpenRouter','OpenRouter','api','free_model','免费模型路由','动态','global','https://openrouter.ai/openrouter/free','https://openrouter.ai/docs/guides/routing/routers','免费模型路由，模型和限额可能变化。','official_confirmed','high','https://openrouter.ai/openrouter/free','official','2026-12-30');
