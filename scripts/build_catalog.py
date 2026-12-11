#!/usr/bin/env python3
"""Build a safe, static catalog from the already-synced LX Music source files.

This script NEVER executes third-party JavaScript. It only reads headers and
recognizable source declarations, and marks ambiguous files for manual review.
"""
import json
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "dist" / "manifest.json"
SOURCES = ROOT / "Sources"
OUTPUT = ROOT / "web" / "data" / "catalog.json"

PLATFORMS = {
    "kw": "酷我音乐",
    "kg": "酷狗音乐",
    "tx": "QQ音乐",
    "wy": "网易云音乐",
    "mg": "咪咕音乐",
    "local": "本地音乐",
}
EXTENDED = {
    "qs": "汽水音乐",
    "bili": "哔哩哔哩",
    "ytb": "YouTube",
    "xm": "喜马拉雅",
}
ALL_CODES = set(PLATFORMS) | set(EXTENDED)

def metadata(text, key):
    m = re.search(r"@"+re.escape(key)+r"\s+([^\r\n*]+)", text, re.I)
    return m.group(1).strip() if m else ""

def balanced_object(text, start):
    """Return a brace-balanced JS object starting at the first { at/after start."""
    i = text.find("{", start)
    if i < 0:
        return ""
    depth = 0
    quote = None
    escaped = False
    line_comment = False
    block_comment = False
    j = i
    while j < len(text):
        c = text[j]
        n = text[j+1] if j+1 < len(text) else ""
        if line_comment:
            if c == "\n": line_comment = False
        elif block_comment:
            if c == "*" and n == "/":
                block_comment = False
                j += 1
        elif quote:
            if escaped:
                escaped = False
            elif c == "\\":
                escaped = True
            elif c == quote:
                quote = None
        else:
            if c == "/" and n == "/":
                line_comment = True
                j += 1
            elif c == "/" and n == "*":
                block_comment = True
                j += 1
            elif c in ("'", '"', "`"):
                quote = c
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    return text[i:j+1]
        j += 1
    return ""

def extract_platforms(text):
    found = set()
    evidence = []

    # Explicit human-readable support comments.
    for m in re.finditer(r"支持平台\s*[:：]\s*([^\r\n*]+)", text, re.I):
        chunk = m.group(1)
        for code in ALL_CODES:
            if re.search(r"(?<![A-Za-z0-9_])"+re.escape(code)+r"(?![A-Za-z0-9_])", chunk, re.I):
                found.add(code)
        if found:
            evidence.append("支持平台注释")

    # JSON-encoded MUSIC_QUALITY declarations.
    for m in re.finditer(r"MUSIC_QUALITY\s*=\s*JSON\.parse\(\s*(['\"])(.*?)\1\s*\)", text, re.S):
        try:
            obj = json.loads(m.group(2))
            if isinstance(obj, dict):
                keys = set(obj) & ALL_CODES
                if keys:
                    found.update(keys)
                    evidence.append("MUSIC_QUALITY JSON")
        except Exception:
            pass

    # Common literal arrays used as platform lists.
    for pat in (
        r"MUSIC_SOURCE\s*=\s*\[([^\]]{1,2000})\]",
        r"const\s+platforms?\s*=\s*\[([^\]]{1,2000})\]",
    ):
        for m in re.finditer(pat, text, re.I | re.S):
            keys = set(re.findall(r"['\"]([a-zA-Z][a-zA-Z0-9_]*)['\"]", m.group(1))) & ALL_CODES
            if keys:
                found.update(keys)
                evidence.append("平台数组")

    # Known source-map object declarations / inited payloads.
    starts = []
    for pat in (
        r"(?:sources|sourceConfig|registeredSources|musicSources|MUSIC_QUALITY)\s*[:=]\s*",
        r"(?:const|let|var)\s+(?:sources|sourceConfig|registeredSources|musicSources)\s*=\s*",
    ):
        starts.extend(m.end() for m in re.finditer(pat, text, re.I))
    for start in starts:
        # Only inspect a literal object immediately after the declaration.
        # This avoids scanning unrelated later function bodies in obfuscated JS.
        if not re.match(r"\s*\{", text[start:]):
            continue
        obj = balanced_object(text, start)
        if obj:
            keys = set(re.findall(r"(?<![A-Za-z0-9_$])([A-Za-z][A-Za-z0-9_]*)\s*:", obj)) & ALL_CODES
            if keys:
                found.update(keys)
                evidence.append("音源配置对象")

    # Do not infer a platform from arbitrary endpoint text. That creates false positives.
    return sorted(found, key=lambda x: (x not in PLATFORMS, x)), sorted(set(evidence))

def main():
    if not MANIFEST.exists():
        raise SystemExit("Missing dist/manifest.json. Run the existing sync workflow first.")
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    items = []
    for entry in manifest.get("sources", []):
        sid = entry.get("id", "")
        path = ROOT / entry.get("local_path", f"Sources/{sid}/latest.js")
        if not path.exists():
            continue
        raw = path.read_text(encoding="utf-8-sig", errors="replace")
        codes, evidence = extract_platforms(raw)
        std = [c for c in codes if c in PLATFORMS]
        ext = [c for c in codes if c in EXTENDED]
        lx_api = ("globalThis.lx" in raw or "globalThis['lx']" in raw or "globalThis[\"lx\"]" in raw)
        items.append({
            "id": sid,
            "name": metadata(raw, "name") or sid,
            "version": metadata(raw, "version") or "未声明",
            "author": metadata(raw, "author") or "未声明",
            "description": metadata(raw, "description"),
            "platforms": [{"id": c, "name": PLATFORMS.get(c, EXTENDED.get(c)), "class": "standard" if c in PLATFORMS else "extended"} for c in codes],
            "platform_detection": "identified" if codes else "needs_review",
            "platform_evidence": evidence,
            "lx_api_marker": bool(lx_api),
            "compatibility": "candidate" if lx_api else "unknown",
            "tested": False,
            "import_url": entry.get("proxy_url", ""),
            "upstream_url": entry.get("raw_url", ""),
            "sha256": entry.get("sha256", ""),
            "synced_at_utc": entry.get("synced_at_utc", ""),
            "note": "静态识别结果；未执行脚本，未验证 Coda 导入或实际播放。"
        })
    payload = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "discovery_scope": "LX Music compatible candidates only",
        "platform_keys_documented": PLATFORMS,
        "items": sorted(items, key=lambda x: x["name"].lower()),
        "summary": {
            "count": len(items),
            "platform_identified": sum(x["platform_detection"] == "identified" for x in items),
            "needs_review": sum(x["platform_detection"] != "identified" for x in items),
            "tested": 0
        }
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Catalog built: {len(items)} sources -> {OUTPUT.relative_to(ROOT)}")

if __name__ == "__main__":
    main()
