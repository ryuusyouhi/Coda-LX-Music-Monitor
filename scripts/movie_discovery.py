"""Resumable category searches. Discovery does not imply permission to redistribute."""

import json
import re
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import quote, urlsplit
from movie_analysis import Links, clean_urls
from movie_scoring import apply_score

ZONE=timezone(timedelta(hours=8))

CONFIG = re.compile(
    r"(?i)\.(?:json5?|m3u8?|txt)(?:$|\?)|/(?:api|config|playlist)(?:/|$|\?)"
)
DENY = re.compile(r"(?i)crack|bypass|pirat|paid channels|private|adult|破解|盗版")
BINARY = re.compile(
    r"(?i)\.(?:js|ts|py|jar|dex|so|apk|exe|dll|wasm|png|jpg|svg|mp4|zip|7z|rar|gz|lock|md|yml|yaml)$"
)


def as_object(r):
    try:
        v = json.loads(r.body)
        return v if isinstance(v, dict) else {}
    except (ValueError, RecursionError):
        return {}


def item(name, url, kind, origin=None):
    return dict(name=name[:100], url=url, type=kind, origin=origin or url)


def candidates(policy, client, notes):
    for page in policy.get("publicPages", []):
        yield item(page["name"], page["url"], "directory")
    for project in policy.get("gitlabProjects", []):
        # Opt-in public GitLab project metadata. No credentials or archive requests.
        root = project.get("host", "https://gitlab.com").rstrip("/")
        metadata = as_object(
            client.get(root + "/api/v4/projects/" + quote(project["path"], safe=""))
        )
        if metadata.get("visibility") == "public":
            origin = metadata["web_url"]
            branch = metadata.get("default_branch", "main")
            yield item(
                project["path"],
                origin + "/-/raw/" + quote(branch, safe="") + "/README.md",
                "readme",
                origin,
            )
    for project in policy.get("giteeProjects", []):
        metadata = as_object(client.get("https://gitee.com/api/v5/repos/" + project))
        if metadata.get("private") is False:
            origin = metadata["html_url"]
            branch = metadata.get("default_branch", "master")
            yield item(
                project,
                origin + "/raw/" + quote(branch, safe="") + "/README.md",
                "readme",
                origin,
            )
    for seed in policy["seeds"]:
        yield item(seed["name"], seed["url"], seed["type"], seed.get("origin"))
    tasks = policy.get("searchTasks") or {"single": policy["search"]}
    conf = policy.get("discovery", {})
    path = Path(policy.get("_checkpoint", ".wrangler/movie-discovery-state.json"))
    persist = policy.get("_persist", False)
    saved = (
        json.loads(path.read_text(encoding="utf8"))
        if persist and path.exists()
        else {"queries": {}, "repos": {}}
    )
    audit = {
        "searches": [],
        "repositories": [],
        "filters": {},
        "channels": ["github", "public-pages"],
    }
    client.discovery_audit = audit

    def save():
        if persist:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf8")
            tmp.replace(path)

    dynamic = saved.setdefault("dynamic_terms", {})
    def usable_dynamic(term):
        # Topic-derived terms must carry an explicit movie/playlist signal;
        # generic software words such as offline-first are not search tasks.
        return bool(re.search(r"(?i)tvbox|fongmi|iptv|m3u|影视|仓|playlist|spider|storehouse", term))

    tasks = {
        category: list(dict.fromkeys(terms + [t for t in dynamic.get(category, []) if usable_dynamic(t)]))
        for category, terms in tasks.items()
    }
    repos = {}
    used_now = getattr(client, "used", 0)
    search_budget_cap = used_now + max(
        10, int((getattr(client, "budget", 1000) - used_now) * conf.get("searchBudgetRatio", 0.25))
    )
    # One query per category each round, so one category cannot exhaust all search calls.
    for index in range(max(map(len, tasks.values()))):
        if getattr(client, "used", 0) >= search_budget_cap:
            notes["search_budget_capped"] += 1
            break
        for category, terms in tasks.items():
            if getattr(client, "used", 0) >= search_budget_cap:
                break
            if index >= len(terms):
                continue
            term = terms[index]
            query = term + " in:name,description,readme"
            key = category + ":" + term
            entry = saved["queries"].get(key, {})
            page = entry.get("next_page", 1)
            sort = entry.get("sort") or (
                "updated" if datetime.now(ZONE).isocalendar().week % 2 else "stars"
            )
            if (
                entry.get("completed")
                and entry.get("date") == datetime.now(ZONE).date().isoformat()
            ):
                continue
            for _ in range(conf.get("pages", 2)):
                if page > 10:
                    page = 1
                url = (
                    "https://api.github.com/search/repositories?q="
                    + quote(query)
                    + "&per_page="
                    + str(entry.get("per_page", min(100, conf.get("perPage", 100))))
                    + "&page="
                    + str(page)
                    + "&sort="
                    + sort
                )
                effective = entry.get("per_page", min(100, conf.get("perPage", 100)))
                r = client.get(url)
                if r.info.get("error") in (
                    "size or incomplete",
                    "timeout",
                    "TimeoutError",
                ):
                    # Retry the same page with a smaller response; persist effective page size.
                    smaller = url.replace("&per_page=100", "&per_page=30")
                    if smaller != url and page != 1:
                        smaller = smaller.replace(
                            "&page=" + str(page) + "&", "&page=1&"
                        )
                        page = 1
                    if smaller != url:
                        effective = 30
                        r = client.get(smaller)
                data = as_object(r)
                values = data.get("items", [])
                detail = dict(
                    category=category,
                    keyword=term,
                    page=page,
                    total_count=data.get("total_count"),
                    fetched=len(values),
                    http=r.info.get("http"),
                    error=r.info.get("error"),
                    remaining=r.info.get("rate_remaining"),
                    reset=r.info.get("rate_reset"),
                )
                audit["searches"].append(detail)
                saved.setdefault('search_audit',[]).append(dict(detail,recorded_at=datetime.now(timezone.utc).isoformat()))
                saved['search_audit']=saved['search_audit'][-1000:]
                save()
                notes["projects"] += len(values)
                if r.info.get("http") != 200 or not isinstance(data.get("items"), list):
                    notes["search_errors"] += 1
                    if r.info.get("http") in (403, 429):
                        notes["search_rate_limited"] += 1
                        if persist and r.info.get("rate_remaining") == "0":
                            time.sleep(
                                min(
                                    65,
                                    max(
                                        1,
                                        int(r.info.get("rate_reset") or 0)
                                        - time.time()
                                        + 1,
                                    ),
                                )
                            )
                    break
                for repo in values:
                    name = repo.get("full_name", "")
                    if not re.fullmatch(r"[\w.-]+/[\w.-]+", name):
                        notes["filter_invalid_repo"] += 1
                        continue
                    if DENY.search(repo.get("description") or ""):
                        notes["filter_explicit_abuse"] += 1
                        continue
                    if repo.get("archived") or repo.get("disabled"):
                        notes["filter_archived"] += 1
                        continue
                    value = dict(
                        name=name,
                        branch=repo.get("default_branch", "main"),
                        category=category,
                        pushed=repo.get("pushed_at"),
                        license=(repo.get("license") or {}).get("spdx_id"),
                        description=(repo.get("description") or "")[:300],
                        topics=list(repo.get("topics") or [])[:15],
                        keyword=term,
                        permission="unverified",
                    )
                    apply_score(value)
                    extra = [
                        t
                        for t in repo.get("topics", [])
                        if re.search(
                            r"(?i)tvbox|fongmi|iptv|m3u|playlist|影视|仓|spider|storehouse", t
                        )
                    ]
                    dynamic[category] = list(
                        dict.fromkeys(dynamic.get(category, []) + extra)
                    )[:20]
                    repos.setdefault(name, value)
                    saved["repos"].setdefault(name, value)
                completed = len(values) < effective or page * effective >= min(
                    1000, data.get("total_count", 1000)
                )
                saved["queries"][key] = dict(
                    next_page=1 if completed else page + 1,
                    completed=completed,
                    date=datetime.now(ZONE).date().isoformat(),
                    sort=sort,
                    per_page=effective,
                    last_response=detail,
                )
                save()
                entry = saved["queries"][key]
                page += 1
                if completed:
                    break
                remaining = r.info.get("rate_remaining")
                if remaining == "0":
                    notes["search_quota_exhausted"] += 1
                    if persist:
                        reset = int(r.info.get("rate_reset") or 0)
                        pause = min(65, max(1, reset - time.time() + 1))
                        time.sleep(pause)
                    break
                if persist:
                    time.sleep(7)
            if persist:
                time.sleep(7)
    if persist:
        for name, repo in saved["repos"].items():
            repos.setdefault(name, repo)
    for name in policy["repositories"]:
        repos.setdefault(
            name, dict(name=name, branch=None, category="live", permission="unverified")
        )
    notes["approved_projects"] = len(repos)
    notes["unique_repositories"] = len(repos)
    last = saved.setdefault("scanned", {})
    groups = {c: [] for c in tasks}
    for repo in repos.values():
        groups.setdefault(repo["category"], []).append(repo)
    for category, group in groups.items():
        eligible = []
        for repo in group:
            previous = last.get(repo["name"], {})
            unchanged = (
                time.time() - previous.get("epoch", 0)
            ) / 86400 < 7 and previous.get("pushed") == repo.get("pushed")
            if unchanged and policy.get("_mode") == "incremental":
                notes["unchanged_repository_deferred"] += 1
            else:
                eligible.append(repo)
        groups[category] = sorted(
            eligible,
            key=lambda r: (
                -int(r.get("relevance", 0)),
                last.get(r["name"], {}).get("at", ""),
            ),
        )
    limit = conf.get("repositoriesPerCategory", 3)
    for round_index in range(limit):
        for category, group in groups.items():
            if round_index >= len(group):
                continue
            repo = group[round_index]
            name = repo["name"]
            old = last.get(name, {})
            age = (time.time() - old.get("epoch", 0)) / 86400
            if (
                age < 7
                and old.get("pushed") == repo.get("pushed")
                and policy.get("_mode") == "incremental"
            ):
                notes["unchanged_repository_deferred"] += 1
                continue
            root = "https://api.github.com/repos/" + name
            branch = repo["branch"] or as_object(client.get(root)).get("default_branch")
            if not branch:
                notes["repo_metadata_failed"] += 1
                continue
            r = client.get(
                root + "/git/trees/" + quote(branch, safe="") + "?recursive=1"
            )
            tree = as_object(r)
            if not isinstance(tree.get("tree"), list):
                notes["tree_failed"] += 1
                continue
            notes["repositories_scanned"] += 1
            audit["repositories"].append(
                dict(
                    name=name,
                    category=category,
                    tree_entries=len(tree["tree"]),
                    truncated=bool(tree.get("truncated")),
                    permission=repo.get("permission"),
                )
            )
            origin = "https://github.com/" + name
            raw = (
                "https://raw.githubusercontent.com/"
                + name
                + "/"
                + quote(branch, safe="")
                + "/"
            )
            readmes = [
                f["path"]
                for f in tree["tree"]
                if re.search(r"(?i)(^|/)readme[^/]*\.md$", f.get("path", ""))
            ]
            for readme in readmes[:2] or ["README.md"]:
                yield item(name, raw + quote(readme), "readme", origin)
            files = []
            for f in tree["tree"]:
                p = f.get("path", "")
                if f.get("type") != "blob":
                    continue
                if f.get("size", 0) > getattr(client, "cap", 1048576):
                    notes["filter_file_size"] += 1
                    continue
                if re.search(r"(?i)(^|/)(node_modules|\.git|vendor)(/|$)", p):
                    notes["filter_dependency"] += 1
                    continue
                if re.search(r"(?i)\.(zip|7z|rar)$", p):
                    # Publish directory metadata, never fetch archive bytes.
                    if re.search(r"(?i)config|offline|tvbox|本地|配置", p):
                        yield dict(
                            item(
                                name + " · " + p.split("/")[-1],
                                origin
                                + "/tree/"
                                + quote(branch, safe="")
                                + "/"
                                + quote(p.rsplit("/", 1)[0] if "/" in p else ""),
                                "package",
                                origin,
                            ),
                            package_evidence=p,
                        )
                    continue
                if BINARY.search(p):
                    notes["filter_nonconfiguration_file"] += 1
                    continue
                if re.search(
                    r"(?i)(^|/)(package|tsconfig|manifest|schema)[^/]*\.json$", p
                ):
                    notes["filter_build_metadata"] += 1
                    continue
                files.append(p)
            notes["candidate_files"] += len(files)
            files.sort(key=lambda p: (not CONFIG.search(p), len(p)))
            for p in files[: conf.get("filesPerRepository", 8)]:
                yield item(
                    name + " · " + p.split("/")[-1], raw + quote(p), "tree", origin
                )
            notes["files_deferred"] += max(
                0, len(files) - conf.get("filesPerRepository", 8)
            )
            yield item(
                name + " · Release", root + "/releases/latest", "release", origin
            )
            last[name] = dict(
                at=datetime.now(timezone.utc).isoformat(),
                epoch=time.time(),
                pushed=repo.get("pushed"),
            )
            save()
    audit["filters"] = {k: v for k, v in notes.items() if k.startswith("filter_")}


def references(entry, text, category, urls, policy):
    base = entry["url"]
    if category in ("single", "multi"):
        links = urls
    elif entry["type"] in ("readme", "directory") or category == "site":
        if text.lstrip().startswith("<"):
            doc = Links()
            doc.feed(text)
            links = clean_urls(doc.links, base)
        else:
            links = clean_urls(re.findall(r'https?://[^\s<>"\x60\]\)]+', text), base)
    else:
        return
    for u in links:
        if u == base or DENY.search(urlsplit(u).path):
            continue
        if (
            category in ("single", "multi")
            or CONFIG.search(u)
            or re.search(r"(?i)config|tvbox|fongmi|影视|本地|release|/films/", u)
        ):
            yield item(
                entry["name"].split(" · ")[0] + " · reference", u, "reference", base
            )
