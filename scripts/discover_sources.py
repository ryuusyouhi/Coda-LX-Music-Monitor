#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Coda LX Music Monitor - safer GitHub source discovery.

This tool searches public GitHub repository metadata, downloads candidate
JavaScript files as text, and performs static inspection only.
It NEVER executes downloaded JavaScript.

A/B/C are structural confidence levels, not safety or playback ratings.
"""

import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen


# ------------------------------ Configuration ------------------------------

GITHUB_API = "https://api.github.com"
SEARCH_QUERIES = [
    '"LX Music" music source',
    "lx-music-source",
    "洛雪 音源",
    "洛雪音乐 源码",
    "LX 音源 latest.js",
]
MAX_REPOS_PER_QUERY = 15
MAX_TOTAL_REPOS = 40
MAX_FILE_SIZE = 500 * 1024
REQUEST_TIMEOUT = 25
OUTPUT_FILE = Path("web/data/candidates.json")
TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()

KNOWN_SOURCE_IDS = {
    "changqing", "feichangdao", "fish", "flower", "grass",
    "helloworld", "huanyin", "huibq", "hyw", "jiexiang",
    "juhe", "qdy", "qingliang", "suyin", "xinghai",
    "xinglan", "yuningxi",
}

# Exclude paths that are commonly not installable source entry points.
EXCLUDED_DIRS = {
    "test", "tests", "__tests__", "fixture", "fixtures",
    "node_modules", "vendor", "dist", "build", "coverage",
    "examples", "example", "demo", "sdk", "archive", "archives",
    "backup", "backups", "deprecated", "legacy", "old",
    ".github", ".git", "docs", "documentation",
}
TARGET_FILENAMES = {"latest.js", "source.js", "index.js"}

# Strong signals for dangerous or opaque code. These are review flags only.
SECURITY_PATTERNS = [
    ("dynamic_code_execution", "critical",
     r"\beval\s*\(|\bnew\s+Function\s*\("),
    ("node_process_access", "high",
     r"\brequire\s*\(\s*['\"](?:child_process|worker_threads|fs)['\"]\s*\)"),
    ("remote_script_injection", "high",
     r"(?:createElement\s*\(\s*['\"]script['\"]\s*\)|\.src\s*=.{0,200}(?:https?:|//)|appendChild\s*\()"),
    ("dynamic_remote_import", "high",
     r"\bimport\s*\(\s*(?!['\"])[^)]{1,200}\)"),
    ("encoded_payload_decode", "medium",
     r"\batob\s*\(|\bfromCharCode\s*\("),
    ("browser_storage_access", "medium",
     r"\b(?:localStorage|sessionStorage|document\.cookie)\b"),
    ("websocket_usage", "info",
     r"\bnew\s+WebSocket\s*\("),
]
OBFUSCATION_PATTERNS = [
    r"\\x[0-9a-fA-F]{2}",
    r"\\u[0-9a-fA-F]{4}",
    r"\b(?:_0x[0-9a-f]{3,}|webpackJsonp)\b",
]


# ------------------------------ HTTP helpers -------------------------------

def github_headers():
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "Coda-LX-Music-Monitor",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    return headers


def fetch_bytes(url, headers=None):
    request = Request(
        url,
        headers=headers or {"User-Agent": "Coda-LX-Music-Monitor"},
    )
    with urlopen(request, timeout=REQUEST_TIMEOUT) as response:
        return response.read()


def fetch_json(url):
    return json.loads(fetch_bytes(url, github_headers()).decode("utf-8"))


def fetch_text(url):
    data = fetch_bytes(url)
    if len(data) > MAX_FILE_SIZE:
        return None
    return data.decode("utf-8", errors="replace")


# ------------------------------ GitHub search -------------------------------

def search_repositories(query, errors):
    url = f"{GITHUB_API}/search/repositories?{urlencode({
        'q': query, 'sort': 'updated', 'order': 'desc',
        'per_page': MAX_REPOS_PER_QUERY,
    })}"
    try:
        return fetch_json(url).get("items", [])
    except Exception as exc:
        errors.append(f"repository_search: {query}: {exc}")
        return []


def collect_repositories(errors):
    repositories = {}
    for query in SEARCH_QUERIES:
        print(f"[SEARCH] {query}")
        for repo in search_repositories(query, errors):
            name = repo.get("full_name")
            if name:
                repositories[name.lower()] = repo
        time.sleep(1)

    result = list(repositories.values())
    result.sort(
        key=lambda item: item.get("stargazers_count", 0),
        reverse=True,
    )
    return result[:MAX_TOTAL_REPOS]


# ------------------------------ Path filtering ------------------------------

def is_candidate_path(path):
    parts = [part.lower() for part in Path(path).parts]
    if not parts:
        return False
    if any(part in EXCLUDED_DIRS for part in parts[:-1]):
        return False
    if parts[-1] not in TARGET_FILENAMES:
        return False
    # Ignore generated/minified bundles; prefer source entry files.
    if parts[-1].endswith(".min.js"):
        return False
    return True


def get_repository_files(repo, errors):
    full_name = repo["full_name"]
    branch = repo.get("default_branch") or "main"
    url = (
        f"{GITHUB_API}/repos/{full_name}/git/trees/"
        f"{quote(branch, safe='')}?recursive=1"
    )
    try:
        result = fetch_json(url)
    except Exception as exc:
        errors.append(f"repository_tree: {full_name}: {exc}")
        return [], branch

    if result.get("truncated"):
        errors.append(
            f"tree_truncated: {full_name}; some files may not have been scanned"
        )

    files = []
    for item in result.get("tree", []):
        if item.get("type") != "blob":
            continue
        path = item.get("path", "")
        if not is_candidate_path(path):
            continue
        size = item.get("size", 0)
        if size and size > MAX_FILE_SIZE:
            continue
        files.append(path)
    return files, branch


# ------------------------------ Metadata ------------------------------------

def extract_metadata(content):
    header = content[:30000]

    def value(pattern):
        match = re.search(
            pattern, header, re.IGNORECASE | re.MULTILINE
        )
        return match.group(1).strip() if match else ""

    return {
        "name": value(r"@name\s+([^\r\n*]+)"),
        "description": value(r"@description\s+([^\r\n*]+)"),
        "version": value(r"@version\s+([^\r\n*]+)"),
        "author": value(r"@author\s+([^\r\n*]+)"),
        "homepage": value(r"@homepage\s+([^\r\n*]+)"),
    }


def find_known_source_id(path):
    parts = [part.lower() for part in Path(path).parts[:-1]]
    for part in parts:
        if part in KNOWN_SOURCE_IDS:
            return part
    return None


# ------------------------------ Static analysis ----------------------------

def strip_js_comments(content):
    """Remove JavaScript line/block comments while preserving quoted strings."""
    result = []
    i = 0
    quote = None

    while i < len(content):
        ch = content[i]

        if quote:
            result.append(ch)
            if ch == "\\" and i + 1 < len(content):
                i += 1
                result.append(content[i])
            elif ch == quote:
                quote = None
            i += 1
            continue

        if ch in ("'", '"', "`"):
            quote = ch
            result.append(ch)
            i += 1
            continue

        if content.startswith("//", i):
            while i < len(content) and content[i] not in "\r\n":
                i += 1
            continue

        if content.startswith("/*", i):
            i += 2
            while i < len(content) and not content.startswith("*/", i):
                if content[i] in "\r\n":
                    result.append(content[i])
                i += 1
            i = min(i + 2, len(content))
            continue

        result.append(ch)
        i += 1

    return "".join(result)


def inspect_lx_contract(content):
    # Static heuristic only; comments are excluded before checking.
    sample = strip_js_comments(content[:2 * 1024 * 1024])

    # Support both renamed and shorthand destructuring:
    # { EVENT_NAMES: events, request: req, on: subscribe, send: emit }
    # { EVENT_NAMES: n, request: b, on, send: y }
    aliases = {}
    destructuring = re.search(
        r"\{([^}]*)\}\s*=\s*(?:globalThis\s*\.\s*)?lx\b",
        sample, re.IGNORECASE | re.DOTALL,
    )
    if destructuring:
        for part in destructuring.group(1).split(","):
            pair = re.fullmatch(
                r"\s*(EVENT_NAMES|request|on|send)"
                r"\s*(?::\s*([\w$]+))?\s*",
                part,
                re.IGNORECASE,
            )
            if pair:
                original = pair.group(1).lower()
                aliases[original] = pair.group(2) or pair.group(1)

    event_alias = aliases.get("event_names", "EVENT_NAMES")
    send_alias = aliases.get("send", "send")
    on_alias = aliases.get("on", "on")

    event_ref = rf"{re.escape(event_alias)}\s*\.\s*inited"
    request_ref = rf"{re.escape(event_alias)}\s*\.\s*request"

    inited_call = re.search(
        rf"\b{re.escape(send_alias)}\s*\(\s*"
        rf"{event_ref}\s*,\s*([^,)]+)",
        sample,
        re.IGNORECASE,
    )

    direct_inited = re.search(
        r"\bsend\s*\(\s*"
        r"(?:(?:[\w$]+\s*\.\s*)?EVENT_NAMES\s*\.\s*inited|['\"]inited['\"])",
        sample,
        re.IGNORECASE,
    )
    direct_request = re.search(
        r"\bon\s*\(\s*"
        r"(?:(?:[\w$]+\s*\.\s*)?EVENT_NAMES\s*\.\s*request|['\"]request['\"])",
        sample,
        re.IGNORECASE,
    )

    inited_event = bool(direct_inited or inited_call)
    request_handler = bool(
        direct_request or re.search(
            rf"\b{re.escape(on_alias)}\s*\(\s*{request_ref}",
            sample,
            re.IGNORECASE,
        )
    )

    # Static source-map declarations. Remote payloads are deliberately
    # not treated as statically verified source declarations.
    source_map_names = re.findall(
        r"\b(?:const|let|var)\s+([\w$]+)\s*=\s*"
        r"(?:\{|Object\.create\(\s*null\s*\))",
        sample,
        re.IGNORECASE,
    )
    source_map_passed = any(
        re.search(
            rf"\bsources\s*:\s*{re.escape(name)}\b",
            sample,
            re.IGNORECASE,
        )
        for name in source_map_names
    )
    sources_shorthand_passed = (
        "sources" in source_map_names
        and bool(re.search(
            r"\binited\b[\s\S]{0,3000}\bsources\b",
            sample,
            re.IGNORECASE,
        ))
    )
    sources_declared = (
        bool(re.search(r"\bsources\s*:\s*\{", sample, re.IGNORECASE))
        or source_map_passed
        or sources_shorthand_passed
    )

    # Dynamic initialization requires both a non-literal init payload
    # and explicit evidence of a remote initialization configuration.
    init_payload = inited_call.group(1).strip() if inited_call else ""
    remote_init_config = bool(re.search(
        r"""(?:init\.conf|['"][^'"]*init(?:ial)?\.json['"]|"""
        r"""['"][^'"]*/init(?:ial)?['"])""",
        sample,
        re.IGNORECASE,
    ))
    dynamic_init_payload = bool(
        inited_event
        and init_payload
        and not init_payload.startswith("{")
        and remote_init_config
    )

    checks = {
        "lx_host_api": bool(re.search(
            r"(?:globalThis|window)\s*\.\s*lx\b|"
            r"(?:const|let|var)\s*\{[^}]{0,600}\}\s*=\s*"
            r"(?:globalThis\s*\.\s*)?lx\b",
            sample,
            re.IGNORECASE | re.DOTALL,
        )),
        "inited_event": inited_event,
        "request_handler": request_handler,
        "sources_declaration": sources_declared,
        "music_url_action": bool(re.search(
            r"['\"]musicUrl['\"]|\bmusicUrl\s*[:(]",
            sample,
            re.IGNORECASE,
        )),
        "qualitys_descriptor": bool(re.search(
            r"\bqualitys\b", sample, re.IGNORECASE
        )),
    }

    # Obfuscated LX sources: identify structural clues without
    # treating computed or encoded properties as verified contract fields.
    # Use raw source for obfuscation clues. The comment stripper is
    # intentionally conservative and may alter heavily obfuscated syntax.
    obfuscated_sample = content[:2 * 1024 * 1024]
    obfuscated_signals = {
        "bracket_lx_host": bool(re.search(
            r"""globalThis\s*\[\s*['"]lx['"]\s*\]""",
            obfuscated_sample, re.IGNORECASE,
        )),
        "event_names": bool(re.search(
            r"\bEVENT_NAMES\b", obfuscated_sample, re.IGNORECASE
        )),
        "computed_event_listener": bool(re.search(
            r"\bon\s*\(\s*EVENT_NAMES\s*\[",
            obfuscated_sample, re.IGNORECASE,
        )),
        "sources_object": bool(re.search(
            r"\bSOURCES\b", obfuscated_sample
        )),
        "inited_data": bool(re.search(
            r"\binitedData\b", obfuscated_sample
        )),
        "music_url_resolver": bool(re.search(
            r"\bresolveMusicUrl\b", obfuscated_sample
        )),
    }

    obfuscated_count = sum(obfuscated_signals.values())
    obfuscated_contract = (
        obfuscated_count >= 4
        and obfuscated_signals["bracket_lx_host"]
        and obfuscated_signals["event_names"]
        and obfuscated_signals["computed_event_listener"]
        and obfuscated_signals["music_url_resolver"]
        and (
            obfuscated_signals["sources_object"]
            or obfuscated_signals["inited_data"]
        )
    )

    required = (
        "lx_host_api", "inited_event", "request_handler",
        "sources_declaration", "music_url_action",
    )
    missing = [name for name in required if not checks[name]]

    if not missing:
        contract_type = "static_complete"
    elif dynamic_init_payload:
        contract_type = "dynamic_unverified"
    elif obfuscated_contract:
        contract_type = "obfuscated_unverified"
    else:
        contract_type = "incomplete"

    return {
        "complete": not missing,
        "contract_type": contract_type,
        "dynamic_init_payload": dynamic_init_payload,
        "obfuscated_signals": obfuscated_signals,
        "checks": checks,
        "missing": missing,
        "warnings": [] if checks["qualitys_descriptor"]
        else ["qualitys_descriptor_not_detected"],
    }

def classify_source(path, content):
    metadata = extract_metadata(content)
    sample = content[:100000]
    reasons = []

    # More specific API/structure signals than the former generic "request".
    checks = {
        "metadata_name": bool(metadata["name"]),
        "lx_global": bool(re.search(
            r"(?:globalThis|window)\s*\.\s*lx\b|\blx\s*=\s*\{",
            sample,
        )),
        "inited_event": bool(re.search(
            r"\binited\b", sample, re.IGNORECASE
        )),
        "request_api": bool(re.search(
            r"\brequest\s*[:=(]", sample, re.IGNORECASE
        )),
        "music_api": bool(re.search(
            r"\b(?:musicUrl|music_url|qualitys|musicInfo|searchMusic|"
            r"getMusicUrl|lyric)\b",
            sample, re.IGNORECASE,
        )),
        "source_metadata": bool(re.search(
            r"@(?:name|description|version)\b", sample
        )),
    }

    score = 0
    weights = {
        "metadata_name": 2,
        "lx_global": 3,
        "inited_event": 2,
        "request_api": 2,
        "music_api": 2,
        "source_metadata": 1,
    }
    for key, found in checks.items():
        if found:
            score += weights[key]
            reasons.append(f"signal:{key}")

    # Index files are common SDK/module files; require stronger evidence.
    filename = Path(path).name.lower()
    if filename == "index.js" and score < 8:
        return "D", score, reasons + ["index_file_insufficient_evidence"], metadata

    if checks["metadata_name"] and checks["lx_global"] and (
        checks["inited_event"] or checks["request_api"]
    ) and score >= 9:
        grade = "A"
    elif score >= 6 and (
        checks["lx_global"] or checks["music_api"]
    ):
        grade = "B"
    elif score >= 3 and (
        checks["lx_global"] or checks["music_api"] or checks["inited_event"]
    ):
        grade = "C"
    else:
        grade = "D"
        reasons.append("insufficient_lx_source_evidence")

    return grade, score, reasons, metadata


def inspect_security(content):
    findings = []
    sample = content[:200000]

    for rule, severity, pattern in SECURITY_PATTERNS:
        if re.search(pattern, sample, re.IGNORECASE | re.DOTALL):
            findings.append({
                "rule": rule,
                "severity": severity,
            })

    obfuscation_hits = sum(
        1 for pattern in OBFUSCATION_PATTERNS
        if re.search(pattern, sample, re.IGNORECASE)
    )
    if obfuscation_hits >= 2:
        findings.append({
            "rule": "multiple_obfuscation_indicators",
            "severity": "medium",
        })

    severities = {item["severity"] for item in findings}
    if "critical" in severities or "high" in severities:
        risk = "high"
    elif "medium" in severities:
        risk = "medium"
    elif findings:
        risk = "review"
    else:
        risk = "no_obvious_static_flags"

    return risk, findings


def content_sha256(content):
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def valid_metadata_homepage(value):
    # Do not treat placeholder/example URLs as trusted project links.
    if not value:
        return ""
    if re.search(r"your[-_ ]?repo|example\.com|placeholder", value, re.I):
        return ""
    if not value.startswith(("https://", "http://")):
        return ""
    return value


# ------------------------------ Candidate scan ------------------------------

def requires_manual_contract_review(content, security_findings):
    """Return reasons why static contract detection is inconclusive."""
    rules = {item["rule"] for item in security_findings}
    reasons = []

    if "encoded_payload_decode" in rules:
        reasons.append("encoded_payload_decode")

    if "multiple_obfuscation_indicators" in rules:
        reasons.append("multiple_obfuscation_indicators")

    if any(item["severity"] in ("high", "critical")
           for item in security_findings):
        reasons.append("high_or_critical_security_finding")

    sample = strip_js_comments(content[:200000])
    match = re.search(
        r"\b(?:const|let|var)\s*\{([^}]*)\}\s*=\s*"
        r"(?:globalThis\s*\.\s*)?lx\b",
        sample, re.IGNORECASE | re.DOTALL,
    )
    if match and re.search(
        r"\b(?:EVENT_NAMES|request|on|send)\s*:\s*[\w$]+",
        match.group(1), re.IGNORECASE,
    ):
        reasons.append("aliased_lx_api_destructuring")

    return list(dict.fromkeys(reasons))


def inspect_repository(
    repo, errors, grade_counts, security_counts,
    completeness_counts, incomplete_candidates,
    review_required_candidates, non_source_files,
):
    full_name = repo["full_name"]
    files, branch = get_repository_files(repo, errors)
    results = []

    for path in files:
        raw_url = (
            "https://raw.githubusercontent.com/"
            f"{full_name}/{quote(branch, safe='')}/"
            f"{quote(path, safe='/')}"
        )
        try:
            content = fetch_text(raw_url)
            if content is None:
                errors.append(f"file_too_large: {full_name}/{path}")
                continue
        except Exception as exc:
            errors.append(f"file_download: {full_name}/{path}: {exc}")
            continue

        # Fingerprint every downloaded file for review history.
        digest = content_sha256(content)

        # Every downloaded file receives a security scan.
        security_risk, security_findings = inspect_security(content)
        security_counts[security_risk] = (
            security_counts.get(security_risk, 0) + 1
        )

        contract = inspect_lx_contract(content)
        review_reasons = requires_manual_contract_review(
            content, security_findings
        )
        if contract.get("dynamic_init_payload"):
            review_reasons.append("dynamic_init_payload")
        metadata = extract_metadata(content)
        known_id = find_known_source_id(path)

        # Identity gate:
        # known source IDs are retained for manual review because obfuscation
        # may hide their interface; unknown files need LX-specific evidence.
        checks = contract["checks"]
        required_signals = (
            "lx_host_api",
            "inited_event",
            "request_handler",
            "sources_declaration",
            "music_url_action",
        )
        detected_signal_count = sum(
            bool(checks.get(name)) for name in required_signals
        )
        has_lx_identity = bool(
            known_id
            or (
                checks.get("lx_host_api")
                and detected_signal_count >= 3
            )
        )

        if not has_lx_identity:
            completeness_counts["NON_SOURCE"] += 1
            non_source_files.append({
                "repository": full_name,
                "path": path,
                "source_url": raw_url,
                "metadata": metadata,
                "contract_checks": checks,
                "missing_contract_parts": contract["missing"],
                "security": {
                    "risk": security_risk,
                    "findings": security_findings,
                    "static_only": True,
                },
                "status": "NON_SOURCE",
            })
            continue

        if not contract["complete"]:
            if review_reasons or known_id:
                completeness_counts["REVIEW_REQUIRED"] += 1
                review_required_candidates.append({
                    "repository": full_name,
                    "path": path,
                    "source_url": raw_url,
                    "content_sha256": digest,
                    "metadata": metadata,
                    "known_source_id": known_id or "",
                    "contract_checks": checks,
                    "contract_type": contract.get("contract_type", "incomplete"),
                    "dynamic_init_payload": bool(contract.get("dynamic_init_payload")),
                    "missing_contract_parts": contract["missing"],
                    "warnings": contract["warnings"],
                    "review_reasons": review_reasons or [
                        "known_source_needs_interface_review"
                    ],
                    "security": {
                        "risk": security_risk,
                        "findings": security_findings,
                        "static_only": True,
                    },
                    "manual_security_review": False,
                    "manual_playback_test": False,
                    "mainland_china_test": False,
                    "executable": False,
                    "status": "REVIEW_REQUIRED",
                })
            else:
                completeness_counts["INCOMPLETE"] += 1
                incomplete_candidates.append({
                    "repository": full_name,
                    "path": path,
                    "source_url": raw_url,
                    "metadata": metadata,
                    "known_source_id": known_id or "",
                    "contract_checks": checks,
                    "contract_type": contract.get("contract_type", "incomplete"),
                    "dynamic_init_payload": bool(contract.get("dynamic_init_payload")),
                    "missing_contract_parts": contract["missing"],
                    "warnings": contract["warnings"],
                    "security": {
                        "risk": security_risk,
                        "findings": security_findings,
                        "static_only": True,
                    },
                    "status": "INCOMPLETE",
                })
            continue

        completeness_counts["COMPLETE"] += 1
        grade, score, reasons, metadata = classify_source(path, content)
        grade_counts[grade] += 1
        if grade == "D":
            continue

        if known_id:
            reasons.append("already_in_approved_17_sources")

        candidate_id = f"github:{full_name}:{path}"
        source_name = (
            metadata["name"] or Path(path).parent.name or Path(path).stem
        )

        if known_id:
            review_status = "known"
        elif security_risk == "high":
            review_status = "blocked_pending_security_review"
        else:
            review_status = "pending_manual_review"

        results.append({
            "id": candidate_id,
            "provider": "GitHub",
            "repository": full_name,
            "branch": branch,
            "path": path,
            "source_url": raw_url,
            "repository_url": repo.get("html_url", ""),
            "stars": repo.get("stargazers_count", 0),
            "repository_description": repo.get("description") or "",
            "source_name": source_name,
            "source_description": metadata["description"],
            "source_version": metadata["version"],
            "source_author": metadata["author"],
            "source_homepage": valid_metadata_homepage(metadata["homepage"]),
            "grade": grade,
            "structural_score": score,
            "grade_reasons": reasons,
            "contract_type": contract.get("contract_type", "incomplete"),
            "dynamic_init_payload": bool(contract.get("dynamic_init_payload")),
            "known_source_id": known_id or "",
            "review_status": review_status,
            "security": {
                "risk": security_risk,
                "findings": security_findings,
                "static_only": True,
            },
            "content_sha256": digest,
            "duplicate_count": 0,
            "duplicate_locations": [],
            "manual_security_review": False,
            "manual_playback_test": False,
            "mainland_china_test": False,
            "executable": False,
        })

    return results, len(files)


# ------------------------------ Deduplication -------------------------------

def deduplicate_candidates(items):
    """
    Merge byte-identical files only. Same-name sources are not merged because
    unrelated projects can legitimately use the same display name.
    """
    groups = {}
    for item in items:
        groups.setdefault(item["content_sha256"], []).append(item)

    unique = []
    duplicate_groups = 0

    for digest, group in groups.items():
        group.sort(
            key=lambda item: (
                item["known_source_id"] == "",
                -item["stars"],
                item["repository"].lower(),
            )
        )
        primary = dict(group[0])
        if len(group) > 1:
            duplicate_groups += 1
            primary["duplicate_count"] = len(group) - 1
            primary["duplicate_locations"] = [
                {
                    "repository": item["repository"],
                    "path": item["path"],
                    "source_url": item["source_url"],
                }
                for item in group[1:]
            ]
        unique.append(primary)

    unique.sort(
        key=lambda item: (
            item["known_source_id"] != "",
            item["security"]["risk"] == "high",
            item["grade"] not in ("A", "B"),
            -item["structural_score"],
            -item["stars"],
            item["source_name"].lower(),
        )
    )
    return unique, duplicate_groups



def update_review_records(candidates, review_required_candidates):
    """Maintain independent manual review records without losing human decisions."""
    review_file = Path("web/data/review_records.json")
    if review_file.exists():
        archive = json.loads(review_file.read_text(encoding="utf-8"))
    else:
        archive = {
            "schema_version": 1,
            "updated_at": None,
            "records": {},
        }

    if not isinstance(archive.get("records"), dict):
        raise ValueError("Invalid review_records.json: records must be an object")

    records = archive["records"]
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    stages = {
        "interface": "PENDING",
        "security": "PENDING",
        "playback": "NOT_TESTED",
        "mainland_china": "NOT_TESTED",
    }

    for item in candidates + review_required_candidates:
        known_id = item.get("known_source_id") or ""
        repository = item.get("repository", "")
        path = item.get("path", "")
        source_id = known_id or item.get("id") or f"github:{repository}:{path}"

        metadata = item.get("metadata") or {}
        fingerprint = item.get("content_sha256")

        record = records.get(source_id)

        if record is None:
            record = {
                "source_id": source_id,
                "source_name": (
                    item.get("source_name")
                    or metadata.get("name")
                    or Path(path).parent.name
                    or Path(path).stem
                ),
                "repository": repository,
                "path": path,
                "source_url": item.get("source_url", ""),
                "source_version": (
                    item.get("source_version")
                    or metadata.get("version")
                    or ""
                ),
                "content_sha256": fingerprint,
                "status": "PENDING",
                "review": {
                    name: {
                        "status": status,
                        "reviewer": None,
                        "reviewed_at": None,
                        "notes": "",
                    }
                    for name, status in stages.items()
                },
                "history": [],
                "created_at": now,
                "updated_at": now,
            }
            records[source_id] = record

        else:
            previous_fingerprint = record.get("content_sha256")

            if (
                previous_fingerprint
                and fingerprint
                and previous_fingerprint != fingerprint
            ):
                record.setdefault("history", []).append({
                    "content_sha256": previous_fingerprint,
                    "archived_at": now,
                    "status": record.get("status", "PENDING"),
                    "review": record.get("review", {}),
                })

                record["status"] = "PENDING"
                record["review"] = {
                    name: {
                        "status": status,
                        "reviewer": None,
                        "reviewed_at": None,
                        "notes": "",
                    }
                    for name, status in stages.items()
                }

            record.update({
                "source_name": (
                    item.get("source_name")
                    or metadata.get("name")
                    or record.get("source_name", "")
                ),
                "repository": repository,
                "path": path,
                "source_url": item.get("source_url", ""),
                "source_version": (
                    item.get("source_version")
                    or metadata.get("version")
                    or record.get("source_version", "")
                ),
                "content_sha256": fingerprint or previous_fingerprint,
                "updated_at": now,
            })

    archive["schema_version"] = 1
    archive["updated_at"] = now

    review_file.parent.mkdir(parents=True, exist_ok=True)
    temporary_file = review_file.with_suffix(".json.tmp")
    temporary_file.write_text(
        json.dumps(archive, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    temporary_file.replace(review_file)

    print(f"Manual review records maintained: {len(records)}")


# -------------------------------- Main ---------------------------------------

def main():
    print("=" * 64)
    print("Coda LX Music Source Discovery - upgraded filter")
    print("=" * 64)

    errors = []
    grade_counts = {"A": 0, "B": 0, "C": 0, "D": 0}
    security_counts = {}
    completeness_counts = {
        "COMPLETE": 0,
        "INCOMPLETE": 0,
        "REVIEW_REQUIRED": 0,
        "NON_SOURCE": 0,
    }
    incomplete_candidates = []
    review_required_candidates = []
    non_source_files = []

    print("\n[1/4] Searching GitHub repositories...")
    repositories = collect_repositories(errors)
    before_filter = len(repositories)
    repositories = [
        repo for repo in repositories
        if repo.get("full_name", "").lower()
        != "ryuusyouhi/coda-lx-music-monitor"
    ]
    print(f"Repositories found: {len(repositories)}")
    print(f"Own repository skipped: {before_filter - len(repositories)}")

    all_candidates = []
    repositories_scanned = 0
    files_scanned = 0

    print("\n[2/4] Static inspection (no JavaScript execution)...")
    for repo in repositories:
        full_name = repo.get("full_name")
        if not full_name:
            continue
        print(f"[SCAN] {full_name}")
        try:
            found, file_count = inspect_repository(
                repo, errors, grade_counts, security_counts,
                completeness_counts, incomplete_candidates,
                review_required_candidates, non_source_files,
            )
            repositories_scanned += 1
            files_scanned += file_count
            all_candidates.extend(found)
        except Exception as exc:
            errors.append(f"repository_inspection: {full_name}: {exc}")

    print("\n[3/4] Deduplicating identical source files...")
    candidates, duplicate_groups = deduplicate_candidates(all_candidates)

    known_count = sum(
        1 for item in candidates if item["known_source_id"]
    )
    new_ab_count = sum(
        1 for item in candidates
        if not item["known_source_id"]
        and item["grade"] in ("A", "B")
    )
    pending_security = sum(
        1 for item in candidates
        if not item["known_source_id"]
        and item["security"]["risk"] in ("high", "medium", "review")
    ) + len(review_required_candidates)
    pending_playback = sum(
        1 for item in candidates
        if not item["known_source_id"]
        and item["security"]["risk"] != "high"
    )

    output = {
        "schema_version": 2,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "provider": "GitHub",
        "discovery_scope": (
            "Public repositories returned by the configured GitHub "
            "repository metadata searches; not a complete GitHub/code-wide crawl."
        ),
        "repositories_found": len(repositories),
        "repositories_scanned": repositories_scanned,
        "files_scanned": files_scanned,
        "complete_file_count": completeness_counts["COMPLETE"],
        "incomplete_file_count": completeness_counts["INCOMPLETE"],
        "review_required_file_count": completeness_counts["REVIEW_REQUIRED"],
        "non_source_file_count": completeness_counts["NON_SOURCE"],
        "completeness_counts": completeness_counts,
        "incomplete_candidates": incomplete_candidates,
        "review_required_candidates": review_required_candidates,
        "non_source_files": non_source_files,
        "raw_candidate_count": len(all_candidates),
        "candidate_count": len(candidates),
        "new_candidate_count": new_ab_count,
        "known_source_count": known_count,
        "duplicate_content_groups": duplicate_groups,
        "pending_security_review_count": pending_security,
        "pending_playback_test_count": pending_playback,
        "grade_counts": grade_counts,
        "security_counts": security_counts,
        "safety": {
            "third_party_code_executed": False,
            "security_scan_type": "static_pattern_scan_only",
            "security_scan_is_not_a_guarantee": True,
            "manual_security_review_required": True,
            "manual_playback_test_required": True,
            "mainland_china_test_separate": True,
        },
        "errors": errors,
        "candidates": candidates,
    }

    update_review_records(candidates, review_required_candidates)

    print("\n[4/4] Saving results...")
    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_FILE.write_text(
        json.dumps(output, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print("\n" + "=" * 64)
    print("Discovery completed")
    print("=" * 64)
    print(f"Repositories: {repositories_scanned}/{len(repositories)}")
    print(f"Files scanned: {files_scanned}")
    print(f"Complete source files: {completeness_counts['COMPLETE']}")
    print(f"Incomplete files excluded: {completeness_counts['INCOMPLETE']}")
    print(f"Review required files: {completeness_counts['REVIEW_REQUIRED']}")
    print(f"Non-source files recorded: {completeness_counts['NON_SOURCE']}")
    print(f"Raw candidates: {len(all_candidates)}")
    print(f"Unique candidates: {len(candidates)}")
    print(f"New A/B candidates: {new_ab_count}")
    print(f"Known sources: {known_count}")
    print(f"Duplicate content groups: {duplicate_groups}")
    print(f"Pending security review: {pending_security}")
    print(f"Pending playback test: {pending_playback}")
    print(f"Grades: {json.dumps(grade_counts, ensure_ascii=False)}")
    print(f"Security flags: {json.dumps(security_counts, ensure_ascii=False)}")
    print(f"Errors: {len(errors)}")
    print(f"Output: {OUTPUT_FILE}")
    print("\nA/B/C are structural signals only, not safety or playback ratings.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nDiscovery interrupted.")
        sys.exit(1)
    except Exception as exc:
        print(f"\nFatal error: {exc}")
        sys.exit(1)
