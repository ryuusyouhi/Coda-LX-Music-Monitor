"""Serial, capped discovery and checks. No links are sent to stdout."""

from collections import Counter, deque
from datetime import datetime, timezone, timedelta
import base64
import hashlib
from urllib.parse import quote, urlsplit
from movie_http import DAILY, canonical
from movie_analysis import classify, analyze
from movie_discovery import candidates, references, as_object, item

ZONE = timezone(timedelta(hours=8))


def now():
    return datetime.now(ZONE).isoformat(timespec="seconds")


def inspect(entry, client, policy):
    url = entry["url"]
    if entry.get("package_evidence"):
        from movie_http import Reply

        r = Reply(
            url,
            "public repository archive metadata",
            dict(
                http=200,
                mime="application/json",
                transport="github-tree-metadata",
                upstream_page="untested",
            ),
        )
    else:
        retries = getattr(client, "retries", None)
        try:
            if (
                url.startswith("https://raw.githubusercontent.com/")
                and retries is not None
            ):
                client.retries = 0
            r = client.get(url)
        finally:
            if retries is not None:
                client.retries = retries
    info = r.info
    text = r.body
    # Official repository contents API is an alternative for transport errors only.
    if (
        not text
        and url.startswith("https://raw.githubusercontent.com/")
        and info.get("error")
        in (
            "TimeoutError",
            "ConnectionResetError",
            "ConnectionAbortedError",
            "SSLEOFError",
            "OSError",
        )
    ):
        parts = url.split("/")
        owner, repo = parts[3], parts[4]
        if len(parts) > 7 and parts[5:7] == ["refs", "heads"]:
            branch = parts[7]
            path = "/".join(parts[8:])
        else:
            branch = parts[5]
            path = "/".join(parts[6:])
        backup = client.get(
            "https://api.github.com/repos/"
            + owner + "/" + repo
            + "/contents/"
            + quote(path, safe="/")
            + "?ref="
            + quote(branch, safe="")
        )
        payload = as_object(backup)
        if payload.get("encoding") == "base64" and payload.get("size", 0) <= getattr(
            client, "cap", 1048576
        ):
            content = base64.b64decode(payload["content"])
            text = content.decode("utf-8-sig", "replace")
            info = dict(backup.info, transport="github-contents-api", raw_error=info.get("error"))
            info["sha256"] = hashlib.sha256(content).hexdigest()
        else:
            info["fallback_error"] = backup.info.get("error") or backup.info.get("http")
    if (
        entry["type"] == "readme"
        and url.startswith("https://raw.githubusercontent.com/")
        and not text
        and info.get("error") not in ("robots", "non-public DNS", "invalid or blocked")
    ):
        parts = url.split("/")
        readme = as_object(
            client.get(
                "https://api.github.com/repos/" + "/".join(parts[3:5]) + "/readme"
            )
        )
        if readme.get("encoding") == "base64":
            text = base64.b64decode(readme["content"]).decode("utf8", "replace")
    cat, n, urls, reason = (
        classify(text, url, entry["type"])
        if entry["type"] not in ("readme", "directory")
        else (None, 0, [], "发现入口")
    )
    if cat == "local":
        upstream = canonical(as_object(r)["html_url"])
        if urlsplit(upstream).hostname != "github.com":
            raise ValueError("release host")
        info["upstream"] = upstream
    if entry.get("package_evidence") and text and info.get("http") == 200:
        cat, n, urls, reason = "local", 1, [], ""
        info["upstream"] = url
    digest = info.pop("sha256", None)
    risk, evidence = analyze(text, url, digest, policy)
    if not cat and risk in ("normal", "low"):
        risk = "unknown"
    if info.get("error") or info.get("http") != 200:
        reason = info.get("error", "HTTP " + str(info.get("http")))
    info.update(
        accessible=info.get("http") == 200, valid=bool(cat), samples=[], category=cat
    )
    # Never request a playable body. HEAD of one public endpoint is a transport check only.
    if cat in ("single", "multi", "live"):
        for endpoint in urls[:1]:
            sampled = client.get(endpoint, "sample").info
            if sampled.get("http") in (405, 501) and not sampled.get("error"):
                sampled_get = client.get(endpoint, "sample_get").info
                if sampled_get.get("http") in (200, 206) or not sampled_get.get("error"):
                    sampled = sampled_get
            info["samples"].append(
                {
                    "http": sampled.get("http"),
                    "ms": sampled.get("ms"),
                    "error": sampled.get("error"),
                    "reachable": 200 <= sampled.get("http", 0) < 300
                    and not sampled.get("error"),
                }
            )
    info["reachable"] = info["samples"][0]["reachable"] if info["samples"] else None
    if cat == "site":
        n = None
    if cat:
        if info.get("transport") == "github-contents-api":
            info["import_url_access"] = "untested"
        status = (
            "partial"
            if cat in ("single", "multi", "live") and not info["reachable"]
            else "passed"
        )
    elif info.get("error") in (
        "origin unavailable",
        "robots",
        "budget",
        "non-public DNS",
        "invalid or blocked",
        "size",
        "non-text",
    ) or info.get("http") in (401, 403, 429):
        status = "unknown"
    elif info.get("error"):
        status = "unknown"
    else:
        status = "failed"
    info['parsed']=bool(cat) or (text.lstrip().startswith(('{','[')) and reason in ('无可识别的公开站点或仓库列表','无法确认配置结构'))
    info["permission"] = "unverified"
    info["reason"] = reason
    info["checked"] = now()
    result = dict(
        entry,
        canonical=canonical(url),
        category=cat,
        resource_count=n,
        diagnostics=info,
        risk=risk,
        evidence=evidence,
        digest=digest,
        status=status,
    )
    return result, references(entry, text, cat, urls, policy)


def scan(policy, previous, client):
    notes = Counter()
    queue = deque()
    records = {}

    def add(entry, depth, found=True):
        try:
            key = canonical(entry["url"])
            canonical(entry["origin"])
        except ValueError:
            notes["blocked"] += 1
            return
        if key not in records:
            records[key] = {"origins": {}, "found": False}
            queue.append((key, entry, depth))
        else:
            notes["duplicate_url_occurrences"] += 1
        record = records[key]
        record["found"] |= found
        record["origins"][entry["origin"]] = dict(entry, rediscovered=found)

    for row in sorted(previous, key=lambda x: (not x["source_id"], x["checked_at"])):
        add(
            item(
                row["source_name"], row["original"], row["source_type"], row["origin"]
            ),
            0,
            False,
        )
    for entry in candidates(policy, client, notes):
        add(entry, 0)
    # Balance known rechecks, new config files, discovery entries, and references
    # so deep references are not starved across batches.
    known = {row["canonical"] for row in previous if row.get("source_id")}
    buckets = {0: deque(), 1: deque(), 2: deque(), 3: deque()}
    for entry in queue:
        tier = (
            0
            if entry[0] in known
            else 1
            if entry[1]["type"] in ("tree", "package", "release")
            else 2
            if entry[1]["type"] in ("readme", "directory")
            else 3
        )
        buckets[tier].append(entry)
    ordered = deque()
    batch_limit = policy.get("_candidates", 48)
    quotas = {0: max(1, batch_limit // 2), 1: max(1, batch_limit // 3), 2: max(1, batch_limit // 6), 3: max(1, batch_limit // 5)}
    for tier, limit_n in quotas.items():
        for _ in range(limit_n):
            if buckets[tier]:
                ordered.append(buckets[tier].popleft())
    for tier in (0, 1, 2, 3):
        ordered.extend(buckets[tier])
    queue = ordered
    output = []
    while (
        queue
        and client.used < getattr(client, "budget", DAILY)
        and len(output) < policy.get("_candidates", 48)
    ):
        key, entry, depth = queue.popleft()
        try:
            result, refs = inspect(entry, client, policy)
            if depth < policy.get("_depth", 2):
                for i, ref in enumerate(refs):
                    if i >= policy.get("_references", 5):
                        break
                    add(ref, depth + 1)
            if result["diagnostics"].get("error") == "budget":
                break
            output.append(result)
        except (ValueError, KeyError, TypeError, RecursionError, OverflowError):
            notes["parse_errors"] += 1
    for row in output:
        record = records[row["canonical"]]
        row.update(found=record["found"], origins=list(record["origins"].values()))
    notes["access_success_urls"] = sum(
        r["diagnostics"].get("http") == 200 for r in output
    )
    notes["access_failed_urls"] = len(output) - notes["access_success_urls"]
    notes["classified_urls"] = sum(bool(r["category"]) for r in output)
    notes["risk_urls"] = sum(r["risk"] in ("medium", "high") for r in output)
    from collections import Counter as Count

    notes["parsed_urls"] = sum(bool(r["diagnostics"].get("parsed")) for r in output)
    notes["unique_url_results"] = len(output)
    for reason, count in Count(
        r["diagnostics"].get("error")
        or (
            "http_" + str(r["diagnostics"].get("http"))
            if r["diagnostics"].get("http") != 200
            else "ok"
        )
        for r in output
    ).items():
        notes["transport_" + reason] += count
    for category, count in Count(
        r["category"] or "unclassified"
        for r in output
        if r["type"] not in ("readme", "directory")
    ).items():
        notes["classified_" + category] += count
    notes["deferred_urls"] = len(queue)
    client.scan_audit = [
        dict(
            url_id=hashlib.sha256(r["url"].encode()).hexdigest()[:12],
            type=r["type"],
            category=r["category"],
            http=r["diagnostics"].get("http"),
            error=r["diagnostics"].get("error"),
            reason=r["diagnostics"].get("reason"),
            risk=r["risk"],
            transport=r["diagnostics"].get("transport"),
            exception=r["diagnostics"].get("exception"),
        )
        for r in output
    ]
    notes["queued"] = len(records)
    return output, notes
