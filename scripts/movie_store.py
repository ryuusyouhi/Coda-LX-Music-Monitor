"""Persist public metadata only. Never accept SQL text from a source."""

from collections import Counter, defaultdict
from datetime import date, timedelta
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
from movie_scan import now
from movie_identity import lookup
from public_report import safe

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / ".wrangler/v22"
RANK = {"passed": 0, "partial": 1, "unknown": 2, "failed": 3}
KINDS = ("single", "multi", "local", "site", "live")


def execute(sql):
    STATE.mkdir(parents=True, exist_ok=True)
    env = dict(
        os.environ,
        WRANGLER_SEND_METRICS="false",
        WRANGLER_LOG_PATH=str(ROOT / ".wrangler/logs"),
    )
    with tempfile.TemporaryDirectory(dir=STATE) as tmp:
        path = Path(tmp) / "batch.sql"
        path.write_text(sql, encoding="utf8")
        p = subprocess.run(
            [
                "node",
                "node_modules/wrangler/bin/wrangler.js",
                "d1",
                "execute",
                "MOVIES_DB",
                "--local",
                "--persist-to",
                str(STATE),
                "--file",
                str(path),
                "--json",
            ],
            cwd=ROOT,
            env=env,
            capture_output=True,
            timeout=110,
        )
        if p.returncode:
            raise RuntimeError("local D1 operation failed")
        results = json.loads(p.stdout)
        if not all(r.get("success") for r in results):
            raise RuntimeError("local D1 rejected batch")
        return [r["results"] for r in results]


def lit(v):
    if v is None:
        return "NULL"
    if isinstance(v, int):
        return str(int(v))
    if isinstance(v, (list, dict)):
        v = json.dumps(v, ensure_ascii=False, separators=(",", ":"))
    # Binary-safe text literals keep arbitrary data outside the SQL grammar.
    return "CAST(X'" + v.encode("utf8").hex() + "' AS TEXT)"


def put(table, values, keys):
    cols = list(values)
    return (
        "INSERT INTO "
        + table
        + "("
        + ",".join(cols)
        + ") VALUES ("
        + ",".join(map(lit, values.values()))
        + ") ON CONFLICT("
        + ",".join(keys)
        + ") DO UPDATE SET "
        + ",".join(c + "=excluded." + c for c in cols if c not in keys)
        + ";"
    )


def lifecycle(days):
    return "archived" if days >= 30 else "hidden" if days >= 7 else "visible"


def failures(days, today, status):
    if status != "failed":
        return 0
    cursor = date.fromisoformat(today)
    count = 1
    while days.get(str(cursor - timedelta(days=count))) == "failed" and count < 30:
        count += 1
    return count


def state():
    return execute("""SELECT s.*,m.* FROM movie_sources s LEFT JOIN movie_monitor m ON s.id=m.source_id;
        SELECT * FROM movie_origins ORDER BY checked_at,canonical;
        SELECT source_id,day,status FROM movie_checks;
        SELECT day,SUM(requests) AS used FROM movie_runs GROUP BY day;""")


def plan(rows, notes, existing, started, requests):
    sources, origins, history, _ = existing
    day = started[:10]
    sql = []
    old = {r["id"]: r for r in sources}
    by_url = {r["canonical"]: r["source_id"] for r in origins if r["source_id"]}
    by_url.update({s["import_url"] or s["upstream_url"]: s["id"] for s in sources})
    hashes = {(r["category"], r["digest"]): r["id"] for r in sources if r["digest"]}
    groups = defaultdict(list)
    assigned = {}
    moved = set()
    days = defaultdict(dict)
    for h in history:
        days[h["source_id"]][h["day"]] = h["status"]
    origin_map = {(o["canonical"], o["origin"]): o for o in origins}
    pending = []
    stats = Counter(
        {
            k: 0
            for k in (
                *KINDS,
                "candidates",
                "identified",
                "unique",
                "passed",
                "partial",
                "failed",
                "unknown",
                "risk",
                "unanalyzed",
            )
        }
    )
    stats.update(notes)
    # Prefer the principal URL when a previously identical mirror diverges.
    principal = {s["import_url"] or s["upstream_url"] for s in sources}
    rows = sorted(rows, key=lambda r: (not r["category"], r["url"] not in principal))
    for r in rows:
        if r["type"] in ("readme", "directory"):
            continue
        stats["candidates"] += 1
        prior = by_url.get(r["canonical"])
        ident = prior
        if r["category"]:
            stats["identified"] += 1
            digest = (r["category"], r["digest"])
            ident = hashes.get(digest) if r["digest"] else None
            if ident and ident in assigned and assigned[ident] != digest:
                ident = None
            if not ident:
                ident = prior
                if not ident or (ident in assigned and assigned[ident] != digest):
                    ident = hashlib.sha256(r["canonical"].encode()).hexdigest()[:32]
                    if ident in assigned:
                        ident = hashlib.sha256(
                            (r["canonical"] + str(digest)).encode()
                        ).hexdigest()[:32]
                if r["digest"]:
                    hashes[digest] = ident
            assigned[ident] = digest
            if prior and prior != ident:
                moved.add(prior)
        if ident:
            groups[ident].append(r)
        else:
            stats["unclassified"] += 1
            stats["unanalyzed"] += int(r["risk"] == "unknown")
            stats["unclassified_" + r["status"]] += 1
        for link in r["origins"]:
            last = origin_map.get((r["canonical"], link["origin"]), {})
            pending.append(
                put(
                    "movie_origins",
                    dict(
                        canonical=r["canonical"],
                        origin=link["origin"],
                        original=link["url"],
                        source_id=ident,
                        source_name=link["name"],
                        source_type=link["type"],
                        first_seen=last.get("first_seen", started),
                        last_seen=started
                        if link.get("rediscovered", r["found"])
                        else last.get("last_seen", started),
                        checked_at=r["diagnostics"]["checked"],
                        reason=r["diagnostics"]["reason"],
                        digest=r["digest"],
                        diagnostics=safe(dict(
                            r["diagnostics"], risk=r["risk"], evidence=r["evidence"]
                        )),
                    ),
                    ["canonical", "origin"],
                )
            )
    for ident, mirrors in groups.items():
        prev = old.get(ident, {})
        r = min(
            mirrors,
            key=lambda v: (RANK[v["status"]], v["diagnostics"].get("ms", 10**9)),
        )
        info = r["diagnostics"]
        cat = r["category"] or prev["category"]
        status = r["status"]
        stats["unique"] += 1
        stats[cat] += 1
        stats[status] += 1
        # A transport outage must not silently remove an earlier warning.
        risk = r["risk"]
        evidence = r["evidence"]
        if status in ("failed", "unknown") and prev.get("risk") in ("medium", "high"):
            risk = prev["risk"]
            evidence = json.loads(prev["evidence"])
        for mirror in mirrors:
            if mirror["risk"] == "high" or (
                mirror["risk"] == "medium" and risk != "high"
            ):
                risk = mirror["risk"]
                evidence = list(dict.fromkeys(evidence + mirror["evidence"]))
        warn = risk in ("medium", "high") or bool(
            prev.get("suspicious") and not prev.get("risk")
        )
        stats["risk"] += int(warn)
        stats["unanalyzed"] += int(risk == "unknown")
        upstream = cat in ("site", "local") or prev.get("delivery") == "upstream"
        check = info["checked"]
        streak = failures(days[ident], day, status)
        phase = lifecycle(streak)
        if (
            status in ("unknown", "failed")
            and prev.get("lifecycle") in ("hidden", "archived")
            and streak < 7
        ):
            phase = prev["lifecycle"]
            streak = prev["failures"] if status == "unknown" else streak
        if prev.get("lifecycle") == "archived" and status not in ("passed", "partial"):
            phase = "archived"
        sql.append(
            put(
                "movie_sources",
                (lambda ident: dict(
                    id=ident,
                    name=r["name"],
                    display_name=(lookup(r["url"]) or {}).get("name") or r.get("display_name") or r["name"],
                    original_name=r["name"],
                    name_source=(lookup(r["url"]) or {}).get("source") or r.get("name_source") or "source-derived",
                    name_confidence=(lookup(r["url"]) or {}).get("confidence") or r.get("name_confidence") or "low",
                    category=cat,
                    delivery="upstream" if upstream else "import",
                    import_url=None if upstream else r["url"],
                    upstream_url=info.get("upstream")
                    or (prev.get("upstream_url") if cat == "local" else None)
                    or (r["url"] if upstream else r["origin"]),
                    suspicious=warn,
                ))(ident),
                ["id"],
            )
        )
        common = dict(
            source_id=ident,
            checked_at=check,
            status=status,
            latency_ms=info.get("ms"),
            risk=risk,
            evidence=evidence,
            diagnostics=safe(info),
        )
        sql.append(
            put(
                "movie_monitor",
                dict(
                    **common,
                    first_seen=prev.get("first_seen") or started,
                    last_seen=started
                    if any(x["found"] for x in mirrors)
                    else prev.get("last_seen") or started,
                    last_success=check
                    if status == "passed"
                    else prev.get("last_success"),
                    failures=streak,
                    lifecycle=phase,
                    digest=r["digest"] if r["category"] else prev.get("digest"),
                    resource_count=r["resource_count"]
                    if r["category"]
                    else prev.get("resource_count"),
                ),
                ["source_id"],
            )
        )
        sql.append(put("movie_checks", dict(day=day, **common), ["source_id", "day"]))
    sql.extend(pending)
    for duplicate in moved - groups.keys():
        sql.append(
            "UPDATE movie_monitor SET lifecycle='merged' WHERE source_id="
            + lit(duplicate)
            + " AND NOT EXISTS(SELECT 1 FROM movie_origins WHERE source_id="
            + lit(duplicate)
            + ");"
        )
    sql.append(
        "DELETE FROM movie_checks WHERE day < date(" + lit(day) + ",'-29 days');"
    )
    sql.append("DELETE FROM movie_runs WHERE day < date(" + lit(day) + ",'-29 days');")
    sql.append(
        put(
            "movie_runs",
            dict(
                run_id=started,
                started=started,
                day=day,
                finished=now(),
                state="complete" if stats["passed"] + stats["partial"] else "degraded",
                requests=requests,
                summary=dict(stats),
            ),
            ["run_id"],
        )
    )
    return "\n".join(sql), dict(stats)
