"""Explainable repository relevance scoring for Lumos Hub movie discovery."""

from datetime import datetime, timezone, timedelta
import re

SCORE_VERSION = "v2.0"
ZONE = timezone(timedelta(hours=8))

# High-confidence domain signals: (pattern, weight, label)
STRONG_SIGNALS = [
    (r"(?i)\btvbox\b|电视盒子", 8, "命中核心词 TVBox/电视盒子"),
    (r"(?i)\bfongmi\b|蜂蜜", 8, "命中核心词 FongMi"),
    (r"影视仓|影视配置|影视接口|影视源", 8, "命中核心词 影视仓/影视配置/接口"),
    (r"单元仓|多元仓", 7, "命中核心词 单元仓/多元仓"),
    (r"单仓|多仓|多线配置|单线配置", 5, "命中仓储结构词 单仓/多仓"),
    (r"本地包|离线配置|本地仓", 6, "命中离线包关键词"),
    (r"(?i)\bstorehouse\b|\bsourceurl\b", 7, "命中多仓字段 storeHouse/sourceUrl"),
    (r"(?i)\biptv\b|公开直播源|电视直播", 6, "命中直播源核心词 IPTV"),
    (r"(?i)\bm3u8?\b", 5, "命中播放列表格式 M3U/M3U8"),
    (r"(?i)\b(?:vod|catvod|drpy|py_?cms|xbpq|xyq)\b", 6, "命中点播爬虫/规则标识"),
]

# Contextual signals: only strong when paired with at least one domain signal,
# otherwise given minimal weight to avoid matching generic software repos.
CONTEXT_SIGNALS = [
    (r"(?i)\bspider\b", 4, 1, "命中 spider 标识"),
    (r"(?i)\bsites\b", 3, 0, "命中 sites 配置特征"),
    (r"(?i)\blives\b", 3, 0, "命中 lives 直播特征"),
    (r"(?i)\bjar\b", 3, 0, "命中 jar 扩展特征"),
    (r"影视|电影|剧集|动漫|番剧|直播源", 4, 1, "命中泛影视关键词"),
]

# Config / structure evidence in README, tree file names, or content snippets.
CONTENT_SIGNALS = [
    (r'(?i)"(?:sites|urls|storeHouse|stores|lives|channels)"\s*:', 6, "包含标准影视配置 JSON 字段"),
    (r"(?i)#EXTM3U|#EXTINF:", 6, "包含 M3U 直播列表头部"),
    (r"(?i)(?:^|/)(?:tvbox|fongmi|iptv|live|tv|dc|duocang|dancang|config|api)[^/]*\.(?:json5?|m3u8?|txt)$", 5, "包含影视配置文件命名"),
]

# Negative signals for non-movie software/infra/finance/generic-offline projects.
NEGATIVE_SIGNALS = [
    (r"(?i)\b(?:monorepo|turborepo|nx|lerna|pnpm-workspace|changeset)\b", -8, "排除工程化 Monorepo 项目"),
    (r"(?i)\b(?:kubernetes|k8s|terraform|ansible|helm|prometheus|grafana)\b", -8, "排除运维/云原生项目"),
    (r"(?i)\b(?:accounting|finance|invoice|ledger|billing|erp|crm|tax|payroll)\b|财务|记账|发票", -8, "排除财务/企业管理项目"),
    (r"(?i)\b(?:bitcoin|btc|ethereum|crypto|mining|blockchain|web3|defi|nft)\b", -8, "排除区块链/挖矿项目"),
    (r"(?i)\b(?:offline-first|service-worker|workbox|indexeddb|pwa)\b", -6, "排除通用离线 Web 应用"),
    (r"(?i)\b(?:webpack|vite|rollup|esbuild|babel|eslint|prettier|tsconfig)\b", -6, "排除前端构建工具项目"),
    (r"(?i)\b(?:llm|rag|langchain|agent|skill|prompt|mcp-server|benchmark)\b", -6, "排除 AI/Agent 工具项目"),
    (r"(?i)\b(?:minecraft|unity|unreal|godot|steam|game-engine)\b", -6, "排除游戏开发项目"),
]


def _text_fields(repo, extra=None):
    extra = extra or {}
    name = repo.get("name") or ""
    desc = repo.get("description") or extra.get("description") or ""
    topics = repo.get("topics") or extra.get("topics") or []
    readme = extra.get("readme") or ""
    files = extra.get("files") or []
    keyword = repo.get("keyword") or extra.get("keyword") or ""
    return {
        "name": name,
        "desc": desc,
        "topics": " ".join(topics) if isinstance(topics, list) else str(topics),
        "readme": readme[:8000],
        "files": "\n".join(files[:200]),
        "keyword": keyword,
    }


def score_repository(repo, extra=None):
    """Compute explainable relevance score, tier, and reasons for a candidate repo."""
    fields = _text_fields(repo, extra)
    primary_text = " ".join([fields["name"], fields["desc"], fields["topics"], fields["keyword"]]).strip()
    full_text = "\n".join([primary_text, fields["readme"], fields["files"]]).strip()

    has_rich_metadata = bool(
        fields["desc"]
        or fields["topics"]
        or fields["readme"]
        or fields["files"]
    )

    raw_score = 0
    reasons = []
    strong_hits = 0

    for pattern, weight, label in STRONG_SIGNALS:
        if re.search(pattern, full_text):
            raw_score += weight
            strong_hits += 1
            reasons.append(f"+{weight} {label}")

    for pattern, ctx_weight, base_weight, label in CONTEXT_SIGNALS:
        if re.search(pattern, full_text):
            w = ctx_weight if strong_hits > 0 else base_weight
            if w:
                raw_score += w
                reasons.append(f"+{w} {label}")

    for pattern, weight, label in CONTENT_SIGNALS:
        if re.search(pattern, full_text):
            raw_score += weight
            strong_hits += 1
            reasons.append(f"+{weight} {label}")

    for pattern, penalty, label in NEGATIVE_SIGNALS:
        if re.search(pattern, primary_text):
            raw_score += penalty
            reasons.append(f"{penalty} {label}")

    if not has_rich_metadata and raw_score == 0:
        return {
            "relevance": 0,
            "raw_score": 0,
            "score_version": SCORE_VERSION,
            "score_status": "unscored",
            "relevance_tier": "unscored",
            "score_reasons": ["缺少描述/Topics/README/目录树等元数据，暂无法评分"],
            "scored_at": datetime.now(ZONE).isoformat(timespec="seconds"),
        }

    relevance = max(0, raw_score)
    if raw_score <= 0:
        tier = "irrelevant"
        if not reasons:
            reasons.append("0 未命中影视资源相关特征")
    elif relevance >= 12 and strong_hits >= 1:
        tier = "high"
    elif relevance >= 6:
        tier = "medium"
    else:
        tier = "low"

    return {
        "relevance": relevance,
        "raw_score": raw_score,
        "score_version": SCORE_VERSION,
        "score_status": "scored",
        "relevance_tier": tier,
        "score_reasons": reasons,
        "scored_at": datetime.now(ZONE).isoformat(timespec="seconds"),
    }


def apply_score(repo, extra=None):
    """Score a repo dict in-place and return the score payload."""
    result = score_repository(repo, extra)
    repo.update(result)
    return result
