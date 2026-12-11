
#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Coda LX Music Monitor
GitHub public repository source discovery.

Safety:
- Never executes third-party JavaScript.
- Only downloads and statically inspects source files.
- Discovery results are candidates, not verified playable sources.
"""

import json
import os
import re
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen


# --------------------------------------------------
# Configuration
# --------------------------------------------------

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

KNOWN_SOURCE_IDS = {
    "changqing",
    "feichangdao",
    "fish",
    "flower",
    "grass",
    "helloworld",
    "huanyin",
    "huibq",
    "hyw",
    "jiexiang",
    "juhe",
    "qdy",
    "qingliang",
    "suyin",
    "xinghai",
    "xinglan",
    "yuningxi",
}

EXCLUDED_DIRS = {
    "test",
    "tests",
    "fixture",
    "fixtures",
    "node_modules",
    "vendor",
    "dist",
    "build",
    "coverage",
    "examples",
    "example",
    "demo",
    "sdk",
}

TARGET_FILENAMES = {
    "latest.js",
    "index.js",
    "source.js",
}


# --------------------------------------------------
# HTTP helpers
# --------------------------------------------------

TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()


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
        headers=headers or {
            "User-Agent": "Coda-LX-Music-Monitor"
        },
    )

    with urlopen(request, timeout=REQUEST_TIMEOUT) as response:
        return response.read()


def fetch_json(url):
    data = fetch_bytes(url, github_headers())
    return json.loads(data.decode("utf-8"))


def fetch_text(url):
    data = fetch_bytes(url)

    if len(data) > MAX_FILE_SIZE:
        return None

    return data.decode("utf-8", errors="replace")


# --------------------------------------------------
# GitHub repository search
# --------------------------------------------------

def search_repositories(query, errors):
    params = urlencode({
        "q": query,
        "sort": "updated",
        "order": "desc",
        "per_page": MAX_REPOS_PER_QUERY,
    })

    url = f"{GITHUB_API}/search/repositories?{params}"

    try:
        result = fetch_json(url)
        return result.get("items", [])

    except Exception as exc:
        errors.append(
            f"Repository search failed: {query}: {exc}"
        )
        return []


def collect_repositories(errors):
    repositories = {}

    for query in SEARCH_QUERIES:
        print(f"[SEARCH] {query}")

        items = search_repositories(query, errors)

        for repo in items:
            full_name = repo.get("full_name")

            if not full_name:
                continue

            repositories[full_name] = repo

        time.sleep(1)

    result = list(repositories.values())

    result.sort(
        key=lambda item: item.get("stargazers_count", 0),
        reverse=True,
    )

    return result[:MAX_TOTAL_REPOS]


# --------------------------------------------------
# Repository file discovery
# --------------------------------------------------

def is_candidate_path(path):
    parts = Path(path).parts

    if not parts:
        return False

    if any(
        part.lower() in EXCLUDED_DIRS
        for part in parts[:-1]
    ):
        return False

    filename = parts[-1].lower()

    return filename in TARGET_FILENAMES


def get_repository_files(repo, errors):
    full_name = repo["full_name"]
    branch = repo.get("default_branch") or "main"

    url = (
        f"{GITHUB_API}/repos/{full_name}"
        f"/git/trees/{quote(branch, safe='')}?recursive=1"
    )

    try:
        result = fetch_json(url)

    except Exception as exc:
        errors.append(
            f"Tree request failed: {full_name}: {exc}"
        )
        return [], branch

    if result.get("truncated"):
        errors.append(
            f"Tree was truncated: {full_name}"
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


# --------------------------------------------------
# Metadata extraction
# --------------------------------------------------

def extract_metadata(content):
    def get_value(pattern):
        match = re.search(
            pattern,
            content[:20000],
            re.IGNORECASE | re.MULTILINE,
        )

        if not match:
            return ""

        return match.group(1).strip()

    return {
        "name": get_value(
            r"@name\s+([^\r\n*]+)"
        ),
        "description": get_value(
            r"@description\s+([^\r\n*]+)"
        ),
        "version": get_value(
            r"@version\s+([^\r\n*]+)"
        ),
        "author": get_value(
            r"@author\s+([^\r\n*]+)"
        ),
        "homepage": get_value(
            r"@homepage\s+([^\r\n*]+)"
        ),
    }


# --------------------------------------------------
# Static source classification
# --------------------------------------------------

def classify_source(path, content):
    reasons = []

    sample = content[:50000]

    metadata = extract_metadata(content)

    has_name = bool(metadata["name"])

    has_lx_global = bool(
        re.search(
            r"(globalThis|window)\s*\.\s*lx",
            sample,
        )
    )

    has_inited = bool(
        re.search(
            r"\binited\b",
            sample,
            re.IGNORECASE,
        )
    )

    has_request = bool(
        re.search(
            r"\brequest\b",
            sample,
            re.IGNORECASE,
        )
    )

    has_music_api = bool(
        re.search(
            r"musicUrl|music_url|qualitys|musicInfo",
            sample,
            re.IGNORECASE,
        )
    )

    if has_name:
        reasons.append("metadata_name_found")

    if has_lx_global:
        reasons.append("lx_global_found")

    if has_inited:
        reasons.append("inited_marker_found")

    if has_request:
        reasons.append("request_marker_found")

    if has_music_api:
        reasons.append("music_api_marker_found")

    if (
        has_name
        and has_lx_global
        and has_inited
        and has_request
    ):
        grade = "A"

    elif (
        has_name
        and (
            has_lx_global
            or has_inited
            or has_request
            or has_music_api
        )
    ):
        grade = "B"

    elif (
        has_lx_global
        or has_music_api
        or has_inited
    ):
        grade = "C"

    else:
        grade = "D"
        reasons.append("insufficient_lx_structure")

    return grade, reasons, metadata


# --------------------------------------------------
# Known source detection
# --------------------------------------------------

def find_known_source_id(path):
    parts = [
        part.lower()
        for part in Path(path).parts[:-1]
    ]

    for part in parts:
        if part in KNOWN_SOURCE_IDS:
            return part

    return None


# --------------------------------------------------
# Candidate inspection
# --------------------------------------------------

def inspect_repository(repo, errors, grade_counts):
    full_name = repo["full_name"]

    files, branch = get_repository_files(
        repo,
        errors,
    )

    results = []

    for path in files:
        raw_url = (
            "https://raw.githubusercontent.com/"
            f"{full_name}/"
            f"{quote(branch, safe='')}/"
            f"{quote(path, safe='/')}"
        )

        try:
            content = fetch_text(raw_url)

            if content is None:
                continue

        except Exception as exc:
            errors.append(
                f"File download failed: "
                f"{full_name}/{path}: {exc}"
            )
            continue

        grade, reasons, metadata = classify_source(
            path,
            content,
        )

        grade_counts[grade] += 1

        known_id = find_known_source_id(path)

        if known_id:
            grade = "KNOWN"
            reasons.append(
                "already_in_approved_17_sources"
            )

        if grade == "D":
            continue

        candidate_id = (
            f"github:{full_name}:{path}"
        )

        results.append({
            "id": candidate_id,
            "provider": "GitHub",
            "repository": full_name,
            "branch": branch,
            "path": path,
            "source_url": raw_url,
            "repository_url": repo.get(
                "html_url", ""
            ),
            "stars": repo.get(
                "stargazers_count", 0
            ),
            "description": repo.get(
                "description"
            ) or "",
            "source_name": metadata["name"],
            "source_description": metadata[
                "description"
            ],
            "source_version": metadata["version"],
            "source_author": metadata["author"],
            "source_homepage": metadata["homepage"],
            "grade": grade,
            "grade_reasons": reasons,
            "known_source_id": known_id or "",
            "review_status": (
                "known" if known_id else "candidate"
            ),
            "manual_playback_test": False,
            "executable": False,
        })

    return results, len(files)


# --------------------------------------------------
# Main
# --------------------------------------------------

def main():
    print("=" * 60)
    print("Coda LX Music Source Discovery")
    print("=" * 60)

    errors = []

    grade_counts = {
        "A": 0,
        "B": 0,
        "C": 0,
        "D": 0,
    }

    print("\n[1/3] Searching GitHub repositories...")

    repositories = collect_repositories(errors)

    print(
        f"Repositories found: {len(repositories)}"
    )

    candidates = {}
    repositories_scanned = 0
    files_scanned = 0

    print("\n[2/3] Inspecting repository files...")

    for repo in repositories:
        full_name = repo.get("full_name")

        if not full_name:
            continue

        print(f"[SCAN] {full_name}")

        try:
            results, file_count = inspect_repository(
                repo,
                errors,
                grade_counts,
            )

            repositories_scanned += 1
            files_scanned += file_count

            for item in results:
                candidates[item["id"]] = item

        except Exception as exc:
            errors.append(
                f"Repository inspection failed: "
                f"{full_name}: {exc}"
            )

    candidate_list = list(candidates.values())

    candidate_list.sort(
        key=lambda item: (
            item["grade"] not in ("A", "B"),
            -item["stars"],
            item["source_name"].lower(),
        )
    )

    new_candidate_count = sum(
        1
        for item in candidate_list
        if item["grade"] in ("A", "B")
        and item["review_status"] == "candidate"
    )

    known_count = sum(
        1
        for item in candidate_list
        if item["grade"] == "KNOWN"
    )

    output = {
        "generated_at": time.strftime(
            "%Y-%m-%dT%H:%M:%SZ",
            time.gmtime(),
        ),
        "provider": "GitHub",
        "repositories_found": len(repositories),
        "repositories_scanned": repositories_scanned,
        "files_scanned": files_scanned,
        "candidate_count": len(candidate_list),
        "new_candidate_count": new_candidate_count,
        "known_source_count": known_count,
        "grade_counts": {
            **grade_counts,
            "KNOWN": known_count,
        },
        "safety": {
            "third_party_code_executed": False,
            "manual_playback_test_required": True,
        },
        "errors": errors,
        "candidates": candidate_list,
    }

    print("\n[3/3] Saving discovery results...")

    OUTPUT_FILE.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    OUTPUT_FILE.write_text(
        json.dumps(
            output,
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    print("\n" + "=" * 60)
    print("Discovery completed")
    print("=" * 60)

    print(
        f"Repositories found: "
        f"{output['repositories_found']}"
    )

    print(
        f"Repositories scanned: "
        f"{output['repositories_scanned']}"
    )

    print(
        f"Files scanned: "
        f"{output['files_scanned']}"
    )

    print(
        f"Candidates: "
        f"{output['candidate_count']}"
    )

    print(
        f"New A/B candidates: "
        f"{output['new_candidate_count']}"
    )

    print(
        f"Known sources: "
        f"{output['known_source_count']}"
    )

    print(
        f"Grade counts: "
        f"{json.dumps(output['grade_counts'], ensure_ascii=False)}"
    )

    print(
        f"Errors: {len(errors)}"
    )

    print(
        f"Output: {OUTPUT_FILE}"
    )

    print("\nNote: A/B/C are static structural classifications.")
    print("They do not mean a source is safe or playable.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nDiscovery interrupted.")
        sys.exit(1)
    except Exception as exc:
        print(f"\nFatal error: {exc}")
        sys.exit(1)
