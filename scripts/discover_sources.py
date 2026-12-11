
#!/usr/bin/env python3
# LX Music source discovery and static classification.
# Never execute third-party JavaScript.

import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "web" / "data" / "candidates.json"

SEARCH_QUERIES = [
    '"LX Music" music source',
    "lx-music-source",
    "洛雪 音源",
    "洛雪音乐 源码",
    "LX 音源 latest.js",
]

MAX_REPOS_PER_QUERY = 15
MAX_REPOS_TOTAL = 40
MAX_FILES_PER_REPO = 30
MAX_FILE_BYTES = 500_000

TOKEN = os.environ.get("GITHUB_TOKEN", "")

HEADERS = {
    "Accept": "application/vnd.github+json",
    "User-Agent": "Coda-LX-Music-Monitor",
    "X-GitHub-Api-Version": "2022-11-28",
}
if TOKEN:
    HEADERS["Authorization"] = f"Bearer {TOKEN}"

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


def now():
    return datetime.now(timezone.utc).isoformat()


def request_json(url):
    req = Request(url, headers=HEADERS)
    with urlopen(req, timeout=25) as response:
        return json.loads(response.read().decode("utf-8"))


def request_text(url):
    req = Request(
        url,
        headers={"User-Agent": "Coda-LX-Music-Monitor"},
    )
    with urlopen(req, timeout=25) as response:
        data = response.read(MAX_FILE_BYTES + 1)

    if len(data) > MAX_FILE_BYTES:
        return ""

    return data.decode("utf-8", errors="replace")


def is_excluded_path(path):
    parts = [p.lower() for p in Path(path).parts]

    excluded = {
        "test", "tests", "__tests__", "fixtures",
        "fixture", "node_modules", "vendor",
        "dist", "build", "coverage", "examples",
        "example", "demo", "sdk",
    }

    return any(part in excluded for part in parts)


def extract_metadata(content):
    # Only inspect the initial comment block.
    header = content[:12000]

    def get_tag(tag):
        match = re.search(
            rf"^[ \t/*#]*@{tag}[ \t]+(.+?)\s*(?:\*/)?$",
            header,
            re.MULTILINE | re.IGNORECASE,
        )
        return match.group(1).strip() if match else ""

    return {
        "name": get_tag("name"),
        "description": get_tag("description"),
        "version": get_tag("version"),
        "author": get_tag("author"),
        "homepage": get_tag("homepage"),
    }


def classify_source(path, content):
    if is_excluded_path(path):
        return "C", ["excluded_test_or_sdk_path"]

    metadata = extract_metadata(content)

    has_name = bool(metadata["name"])
    has_lx_api = bool(
        re.search(r"globalThis\s*\.\s*lx|window\s*\.\s*lx", content)
    )
    has_inited = bool(
        re.search(r"EVENT_NAMES\s*\.\s*inited|['\"]inited['\"]", content)
    )
    has_request = bool(
        re.search(r"EVENT_NAMES\s*\.\s*request|['\"]request['\"]", content)
    )
    has_send = bool(
        re.search(r"\b(send|lx\.send)\s*\(", content)
    )

    # Strong evidence: source metadata plus LX initialization and
    # request/event interface. Still requires manual playback review.
    if has_name and has_lx_api and has_inited and has_request:
        return "A", ["metadata", "lx_api", "inited", "request"]

    # Partial evidence: likely source, but interface is incomplete.
    if has_name and (has_lx_api or has_inited or has_request):
        return "B", ["partial_lx_source_structure"]

    # Contains relevant concepts but not enough to identify a source.
    if (
        has_lx_api or has_inited or has_request or has_send
        or re.search(r"musicUrl|qualitys|sources\s*:", content)
    ):
        return "C", ["possible_sdk_or_incomplete_source"]

    return "D", ["insufficient_source_evidence"]


def main():
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)

    old = {}
    if OUTPUT.exists():
        try:
            old_data = json.loads(OUTPUT.read_text(encoding="utf-8"))
            old = {
                item["id"]: item
                for item in old_data.get("candidates", [])
                if item.get("id")
            }
        except (ValueError, OSError):
            pass

    repositories = {}
    errors = []

    for query in SEARCH_QUERIES:
        url = (
            "https://api.github.com/search/repositories?q="
            + quote(query)
            + f"&per_page={MAX_REPOS_PER_QUERY}&sort=updated"
        )

        try:
            result = request_json(url)
            for repo in result.get("items", []):
                repositories[repo["full_name"]] = repo
        except (HTTPError, URLError, TimeoutError, ValueError) as exc:
            errors.append(f"Repository search: {exc}")

        time.sleep(2)

    candidates = dict(old)
    scanned = 0
    current_time = now()

    for full_name, repo in list(repositories.items())[:MAX_REPOS_TOTAL]:
        if scanned >= MAX_REPOS_TOTAL:
            break

        scanned += 1
        branch = repo.get("default_branch") or "main"

        tree_url = (
            f"https://api.github.com/repos/{full_name}"
            f"/git/trees/{quote(branch, safe='')}?recursive=1"
        )

        try:
            tree = request_json(tree_url)
        except (HTTPError, URLError, TimeoutError, ValueError) as exc:
            errors.append(f"{full_name}: {exc}")
            continue

        files = [
            item for item in tree.get("tree", [])
            if item.get("type") == "blob"
            and item.get("path", "").lower().endswith(".js")
            and Path(item.get("path", "")).name.lower()
            in {"latest.js", "index.js", "source.js"}
            and not is_excluded_path(item.get("path", ""))
        ][:MAX_FILES_PER_REPO]

        for item in files:
            path = item["path"]

            raw_url = (
                f"https://raw.githubusercontent.com/{full_name}/"
                f"{quote(branch, safe='')}/{quote(path, safe='/')}"
            )

            try:
                content = request_text(raw_url)
            except (HTTPError, URLError, TimeoutError, ValueError):
                continue

            if not content:
                continue

            grade, reasons = classify_source(path, content)
            
source_folder = Path(path).parts[0].lower()

if source_folder in KNOWN_SOURCE_IDS:
    grade = "KNOWN"
    reasons.append("already_in_approved_17_sources")

            metadata = extract_metadata(content)

            if grade == "D":
                continue

            candidate_id = f"github:{full_name}:{path}"
            previous = candidates.get(candidate_id, {})

            candidates[candidate_id] = {
                "id": candidate_id,
                "provider": "GitHub",
                "repository": full_name,
                "branch": branch,
                "path": path,
                "source_url": raw_url,
                "repository_url": repo.get("html_url", ""),
                "stars": repo.get("stargazers_count", 0),
                "description": repo.get("description") or "",
                "source_name": metadata["name"],
                "source_description": metadata["description"],
                "source_version": metadata["version"],
                "source_author": metadata["author"],
                "source_homepage": metadata["homepage"],
                "grade": grade,
                "grade_reasons": reasons,
                "first_seen": previous.get("first_seen", current_time),
                "last_seen": current_time,
                "review_status": previous.get(
                    "review_status", "candidate"
                ),
                "static_check": "lx_structure_inspection",
                "executable": False,
                "manual_playback_test": False,
            }

        time.sleep(1)

    # Recalculate grade totals.
grade_counts = {
    grade: sum(
        1 for item in candidates.values()
        if item.get("grade") == grade
    )
    for grade in ("A", "B", "C", "D", "KNOWN")
}

new_candidate_count = sum(
    1 for item in candidates.values()
    if item.get("grade") in ("A", "B")
    and item.get("review_status") == "candidate"
)


    output = {
        "generated_at": current_time,
        "discovery_scope": "GitHub public repository search",
        "repositories_found": len(repositories),
        "repositories_scanned": scanned,
        "candidate_count": len(candidates),
        "new_candidate_count": new_candidate_count,
        "grade_counts": grade_counts,
        "errors": errors,
        "candidates": sorted(
            candidates.values(),
            key=lambda item: (
                item.get("grade", "Z"),
                item.get("last_seen", ""),
            ),
        ),
    }

    OUTPUT.write_text(
        json.dumps(output, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"Repositories found: {len(repositories)}")
    print(f"Repositories scanned: {scanned}")
    print(f"Candidates saved: {len(candidates)}")
    print(f"Grade counts: {grade_counts}")
    print(f"Output: {OUTPUT}")


if __name__ == "__main__":
    main()
