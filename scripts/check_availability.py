#!/usr/bin/env python3
"""Safely check discovered LX sources without executing third-party JavaScript."""
import json
import re
import subprocess
import time
import tempfile
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from discover_sources import inspect_lx_contract, inspect_security

ROOT = Path(__file__).resolve().parents[1]
CANDIDATES_FILE = ROOT / "web/data/candidates.json"
CATALOG_FILE = ROOT / "web/data/catalog.json"
AVAILABILITY_FILE = ROOT / "web/data/availability.json"

PROXY_PREFIX = "https://gh-proxy.org/"
TIMEOUT = 15
MAX_BYTES = 512 * 1024
MAX_FULL_BYTES = 2 * 1024 * 1024

STATUS_ORDER = {
    "available": 0,
    "partial": 1,
    "incomplete": 2,
    "unknown": 3,
    "unavailable": 4,
    "quarantined": 5,
}


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def read_json(path):
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def safe_url(url):
    if not isinstance(url, str) or not url.startswith("https://"):
        return False
    return urlparse(url).hostname in {
        "raw.githubusercontent.com",
        "gh-proxy.org",
    }


def make_proxy_url(upstream):
    if not safe_url(upstream):
        return ""
    if urlparse(upstream).hostname == "gh-proxy.org":
        return upstream
    return PROXY_PREFIX + upstream


def fetch_sample(url):
    if not safe_url(url):
        return {"ok": False, "reason": "URL 不在允许检测的域名范围"}

    def request_range(start, end):
        request = Request(
            url,
            headers={
                "User-Agent": "Coda-LX-Music-Monitor/1.0",
                "Range": f"bytes={start}-{end}",
                "Accept": "text/javascript, application/javascript, */*",
            },
        )
        with urlopen(request, timeout=TIMEOUT) as response:
            status = response.status
            headers = response.headers
            read_limit = (
                MAX_FULL_BYTES + 1
                if status == 200 and start == 0
                else end - start + 2
            )
            data = response.read(read_limit)
        return status, headers, data

    try:
        status, headers, data = request_range(0, MAX_BYTES - 1)
        content_type = headers.get("Content-Type", "")

        if status == 200:
            content_length = headers.get("Content-Length")
            if content_length:
                try:
                    if int(content_length) > MAX_FULL_BYTES:
                        return {
                            "ok": False,
                            "status": status,
                            "too_large": True,
                            "reason": "文件超过完整检测上限（2 MB）",
                        }
                except ValueError:
                    pass


            if len(data) > MAX_FULL_BYTES:
                return {
                    "ok": False,
                    "status": status,
                    "too_large": True,
                    "reason": "文件超过完整检测上限（2 MB）",
                }

        elif status == 206:
            content_range = headers.get("Content-Range", "")
            match = re.fullmatch(r"bytes 0-(\d+)/(\d+)", content_range)

            if not match:
                return {
                    "ok": False,
                    "status": status,
                    "reason": "服务器返回的 Content-Range 无法验证",
                }

            first_end = int(match.group(1))
            total_size = int(match.group(2))

            if total_size > MAX_FULL_BYTES:
                return {
                    "ok": False,
                    "status": status,
                    "too_large": True,
                    "reason": "文件超过完整检测上限（2 MB）",
                }

            if first_end + 1 != len(data) or first_end >= total_size:
                return {
                    "ok": False,
                    "status": status,
                    "reason": "首段文件长度与 Content-Range 不一致",
                }

            if first_end != min(MAX_BYTES, total_size) - 1:
                return {
                    "ok": False,
                    "status": status,
                    "reason": "服务器未返回完整的首段文件",
                }

            chunks = [data]
            offset = len(data)

            while offset < total_size:
                chunk_end = min(offset + MAX_BYTES, total_size) - 1
                chunk_status, chunk_headers, chunk_data = request_range(
                    offset, chunk_end
                )

                expected_range = (
                    f"bytes {offset}-{chunk_end}/{total_size}"
                )

                if chunk_status != 206:
                    return {
                        "ok": False,
                        "status": chunk_status,
                        "reason": "服务器不支持可靠的分段读取",
                    }

                if chunk_headers.get("Content-Range") != expected_range:
                    return {
                        "ok": False,
                        "status": chunk_status,
                        "reason": "分段响应的 Content-Range 不匹配",
                    }

                expected_length = chunk_end - offset + 1
                if len(chunk_data) != expected_length:
                    return {
                        "ok": False,
                        "status": chunk_status,
                        "reason": "分段文件长度不完整",
                    }

                chunks.append(chunk_data)
                offset += len(chunk_data)

            data = b"".join(chunks)

            if len(data) != total_size:
                return {
                    "ok": False,
                    "status": status,
                    "reason": "合并后的文件长度与声明大小不一致",
                }

        else:
            return {
                "ok": False,
                "status": status,
                "reason": f"HTTP {status}",
            }

        return {
            "ok": 200 <= status < 300,
            "status": status,
            "content_type": content_type,
            "content": data.decode("utf-8-sig", errors="replace"),
            "reason": "",
        }

    except HTTPError as exc:
        return {
            "ok": False,
            "status": exc.code,
            "reason": f"HTTP {exc.code}",
        }
    except (TimeoutError, URLError, OSError) as exc:
        return {
            "ok": False,
            "status": None,
            "reason": f"网络请求失败：{str(exc)[:180]}",
        }
    except Exception as exc:
        return {
            "ok": False,
            "status": None,
            "reason": f"检测异常：{str(exc)[:180]}",
        }


def valid_javascript(content):
    if not content or not content.strip():
        return False, "文件内容为空"

    sample = content[:MAX_BYTES].lstrip().lower()

    if sample.startswith(("<!doctype html", "<html", "<head", "<body")):
        return False, "服务器返回了 HTML 页面，不是 JavaScript"

    if len(content.strip()) < 30:
        return False, "文件内容过短，疑似错误响应"

    if re.search(r'^\\s*\\{\\s*"(?:error|message|status)"\\s*:', content):
        return False, "服务器返回了 JSON 错误信息"

    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            suffix=".js",
            encoding="utf-8",
            delete=False,
        ) as temp:
            temp.write(content)
            temp_path = Path(temp.name)

        result = subprocess.run(
            ["node", "--check", str(temp_path)],
            capture_output=True,
            text=True,
            timeout=15,
        )

        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "未知语法错误").strip()
            return False, "JavaScript 语法检查失败：" + detail[:300]

        return True, ""

    except FileNotFoundError:
        return False, "无法验证 JavaScript 语法：当前环境没有 Node.js"
    except subprocess.TimeoutExpired:
        return False, "JavaScript 语法检查超时"
    finally:
        if temp_path and temp_path.exists():
            temp_path.unlink()


def normalize_sources(catalog, discovered, previous):
    merged = {}

    def add(item, source_type):
        repository = item.get("repository", "")
        path = item.get("path", "")
        known_id = item.get("known_source_id") or ""

        source_id = (
            known_id
            or item.get("source_id")
            or item.get("id")
            or (f"github:{repository}:{path}" if repository and path else "")
        )

        if not source_id:
            return

        upstream = (
            item.get("upstream_url")
            or item.get("source_url")
            or ""
        )
        import_url = item.get("import_url") or make_proxy_url(upstream)

        normalized = {
            "source_id": source_id,
            "name": (
                item.get("name")
                or item.get("source_name")
                or (item.get("metadata") or {}).get("name")
                or source_id
            ),
            "version": (
                item.get("version")
                or item.get("source_version")
                or (item.get("metadata") or {}).get("version")
                or ""
            ),
            "author": (
                item.get("author")
                or item.get("source_author")
                or (item.get("metadata") or {}).get("author")
                or ""
            ),
            "upstream_url": upstream,
            "import_url": import_url,
            "sha256": item.get("sha256") or item.get("content_sha256") or "",
            "platforms": item.get("platforms") or [],
            "platform_detection": item.get("platform_detection") or "unknown",
            "security": item.get("security") or {},
            "source_type": source_type,
        }

        if source_id in merged:
            old = merged[source_id]
            for key, value in normalized.items():
                if value and (not old.get(key) or key == "source_type"):
                    old[key] = value
        else:
            merged[source_id] = normalized

    for item in catalog.get("items", []):
        add(item, "catalog")

    for item in discovered.get("candidates", []):
        add(item, "candidate")

    for item in discovered.get("review_required_candidates", []):
        add(item, "review_required")

    for item in discovered.get("incomplete_candidates", []):
        add(item, "incomplete")

    # Keep historical sources even if they disappear from a later scan.
    for item in previous:
        source_id = item.get("source_id")
        if source_id and source_id not in merged:
            merged[source_id] = dict(item)
            merged[source_id]["discovered_this_run"] = False

    return list(merged.values())


def inspect_source(item, old):
    upstream = item.get("upstream_url", "")
    proxy = item.get("import_url") or make_proxy_url(upstream)

    upstream_result = fetch_sample(upstream) if upstream else {
        "ok": False, "reason": "没有上游地址"
    }
    proxy_result = fetch_sample(proxy) if proxy else {
        "ok": False, "reason": "没有代理地址"
    }

    selected = proxy_result if proxy_result.get("ok") else upstream_result
    reasons = []
    failure_code = []

    if not upstream_result.get("ok"):
        reasons.append("上游：" + upstream_result.get("reason", "请求失败"))
        failure_code.append("UPSTREAM_FAILED")

    if not proxy_result.get("ok"):
        reasons.append("代理：" + proxy_result.get("reason", "请求失败"))
        failure_code.append("PROXY_FAILED")

    too_large = (
        upstream_result.get("too_large", False)
        or proxy_result.get("too_large", False)
    )

    valid = False
    invalid_reason = ""
    contract = {"complete": False, "checks": {}, "missing": []}
    security_risk = "unknown"
    security_findings = []

    # 只有完整获取的文件才允许进入静态语法、接口和安全检查。
    if selected.get("ok"):
        valid, invalid_reason = valid_javascript(selected.get("content", ""))
        if valid:
            contract = inspect_lx_contract(selected["content"])
            security_risk, security_findings = inspect_security(selected["content"])
        else:
            reasons.append(invalid_reason)
            failure_code.append("INVALID_SCRIPT")

    if security_risk == "high":
        status = "quarantined"
        reasons.append("静态安全扫描发现高风险代码，已隔离")
        failure_code.append("SECURITY_HIGH")
    elif not selected.get("ok") and too_large:
        status = "incomplete"
        reasons.append("文件超过检测大小上限，无法完成完整性、语法、接口及安全检查")
        failure_code.append("FILE_TOO_LARGE")
    elif not selected.get("ok"):
        statuses = [
            upstream_result.get("status"),
            proxy_result.get("status"),
        ]
        if any(code in (404, 410) for code in statuses):
            status = "unavailable"
        else:
            status = "unknown"
    elif not valid:
        status = "unavailable"
    else:
        if not contract.get("complete"):
            status = "partial"
            if contract.get("contract_type") == "dynamic_unverified":
                reasons.append(
                    "检测到远程动态初始化，但远程音源列表和 musicUrl 动作尚未验证"
                )
                failure_code.append("LX_DYNAMIC_CONTRACT_UNVERIFIED")
            elif contract.get("contract_type") == "obfuscated_unverified":
                reasons.append(
                    "检测到洛雪接口的混淆结构线索，但事件、音源字段及播放动作无法静态验证"
                )
                failure_code.append("LX_OBFUSCATED_CONTRACT_UNVERIFIED")
            else:
                reasons.append("文件可获取且语法有效，但洛雪接口结构检查未完整通过")
                failure_code.append("LX_CONTRACT_INCOMPLETE")
        elif not proxy_result.get("ok"):
            status = "partial"
            reasons.append("上游可访问，但代理地址检测失败")
            failure_code.append("PROXY_FAILED")
        elif security_risk in ("medium", "review"):
            status = "partial"
        else:
            status = "available"

        if security_risk in ("medium", "review"):
            rules = [
                finding.get("rule", "unknown")
                for finding in security_findings
            ]
            detail = "、".join(rules) if rules else "存在待复核项目"
            reasons.append(f"安全待确认：{detail}")
            failure_code.append("SECURITY_REVIEW")

    checked = now()
    last_success = old.get("last_success_at")

    if status == "available":
        last_success = checked

    return {
        "status": status,
        "checked_at": checked,
        "last_success_at": last_success,
        "failure_reason": "；".join(dict.fromkeys(reasons)),
        "failure_code": list(dict.fromkeys(failure_code)),
        "http_status": {
            "upstream": upstream_result.get("status"),
            "proxy": proxy_result.get("status"),
        },
        "fetch_ok": bool(selected.get("ok")),
        "script_valid": bool(selected.get("ok") and valid),
        "lx_contract_complete": bool(contract.get("complete")),
        "contract_type": contract.get("contract_type", "incomplete"),
        "dynamic_init_payload": bool(contract.get("dynamic_init_payload")),
        "obfuscated_signals": contract.get("obfuscated_signals", {}),
        "contract_checks": contract.get("checks", {}),
        "missing_contract_parts": contract.get("missing", []),
        "security": {
            "risk": security_risk,
            "findings": security_findings,
            "static_only": True,
        },
        "playback_confirmed": False,
        "playback_note": "未执行第三方代码，未确认 Coda 实际播放",
    }

def main():
    catalog = read_json(CATALOG_FILE)
    discovered = read_json(CANDIDATES_FILE)

    previous_data = read_json(AVAILABILITY_FILE)
    previous_items = previous_data.get("items", [])
    previous_map = {
        item.get("source_id"): item.get("availability", {})
        for item in previous_items
        if item.get("source_id")
    }

    sources = normalize_sources(catalog, discovered, previous_items)
    results = []

    print(f"待检测音源：{len(sources)}")

    for index, source in enumerate(sources, 1):
        old = previous_map.get(source["source_id"], {})
        print(f"[{index}/{len(sources)}] {source['name']}")

        try:
            availability = inspect_source(source, old)
        except Exception as exc:
            availability = {
                "status": "unknown",
                "checked_at": now(),
                "last_success_at": old.get("last_success_at"),
                "failure_reason": f"检测程序异常：{str(exc)[:180]}",
                "failure_code": ["CHECK_ERROR"],
                "playback_confirmed": False,
            }

        source["availability"] = availability
        source["discovered_this_run"] = True
        results.append(source)

    results.sort(key=lambda item: (
        STATUS_ORDER.get(item["availability"]["status"], 9),
        item["name"].lower(),
    ))

    counts = {}
    for item in results:
        status = item["availability"]["status"]
        counts[status] = counts.get(status, 0) + 1

    availability_data = {
        "checked_at": now(),
        "total": len(results),
        "counts": counts,
        "items": results,
        "rules": {
            "available": "代理可访问、JavaScript 语法有效、洛雪接口结构完整且未发现明显静态风险",
            "partial": "文件可获取，但部分检测未通过或存在安全待确认项目",
            "unknown": "网络或检测异常，暂时无法判断",
            "unavailable": "文件不存在、无法获取或内容无效",
            "quarantined": "静态安全扫描发现高风险，禁止提供导入",
            "playback_confirmed": False,
        },
    }

    AVAILABILITY_FILE.write_text(
        json.dumps(availability_data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print("\n检测完成")
    print(f"总数：{len(results)}")
    print("状态统计：" + json.dumps(counts, ensure_ascii=False))
    print(f"结果已保存：{AVAILABILITY_FILE.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
