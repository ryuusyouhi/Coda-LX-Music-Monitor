
#!/usr/bin/env python3
# Discover public LX Music source candidates on GitHub.
# This script NEVER executes downloaded JavaScript.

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


def looks_like_source(path, content):
    name = Path(path).name.lower()
    path_lower = path.lower()

    if not name.endswith(".js"):
        return False

    filename_match = name in {
        "latest.js",
        "index.js",
        "source.js",
    }

    directory_match = any(
        word in path_lower
        for word in ("source", "sources", "music", "lx")
    )

    # Static keyword inspection only; never execute the file.
    content_match = bool(
        re.search(
            r"music.?u|platforms?|searchMusic|lyric|album|"
            r"getMusicUrl|LX.?Music|洛雪",
            content,
            re.IGNORECASE,
        )
    )

    return content_match and (filename_match or directory_match)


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

            if not content or not looks_like_source(path, content):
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
                "first_seen": previous.get(
                    "first_seen",
                    datetime.now(timezone.utc).isoformat(),
                ),
                "last_seen": datetime.now(timezone.utc).isoformat(),
                "review_status": previous.get(
                    "review_status", "candidate"
                ),
                "static_check": "keyword_match_only",
                "executable": False,
            }

        time.sleep(1)

    output = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "discovery_scope": "GitHub public repository search",
        "repositories_found": len(repositories),
        "repositories_scanned": scanned,
        "candidate_count": len(candidates),
        "errors": errors,
        "candidates": sorted(
            candidates.values(),
            key=lambda item: item.get("last_seen", ""),
            reverse=True,
        ),
    }

    OUTPUT.write_text(
        json.dumps(output, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"Repositories found: {len(repositories)}")
    print(f"Repositories scanned: {scanned}")
    print(f"Candidates saved: {len(candidates)}")
    print(f"Output: {OUTPUT}")


if __name__ == "__main__":
    main()
