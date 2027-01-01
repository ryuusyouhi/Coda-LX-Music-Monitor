"""One local-only batch. No remote mode or Worker write endpoint."""

from contextlib import contextmanager
import json
from public_report import safe
import time
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".wrangler/movie-libs"))

from movie_http import Client, DAILY  # noqa: E402
from movie_scan import scan, now  # noqa: E402
from movie_store import STATE, state, execute, put, plan  # noqa: E402


@contextmanager
def lock():
    STATE.mkdir(exist_ok=True, parents=True)
    file = STATE / "movie-update.lock"
    try:
        file.touch(exist_ok=False)
    except FileExistsError:
        raise SystemExit("Another update holds the local lock.")
    try:
        yield
    finally:
        file.unlink(missing_ok=True)


def main():
    import argparse

    args = argparse.ArgumentParser()
    args.add_argument("--diagnostic", action="store_true")
    args.add_argument("--mode", choices=("full", "daily", "debug"), default=None)
    args.add_argument("--status", action="store_true")
    options = args.parse_args()
    if options.status:
        existing = state()
        print(json.dumps({
            "resources": len(existing[0]),
            "origins": len(existing[1]),
            "checks": len(existing[2]),
            "runs": existing[3],
            "checkpoint": ".wrangler/movie-discovery-state.json",
        }, ensure_ascii=False, indent=2))
        return
    with lock():
        start = now()
        existing = state()
        initial_resources = len(existing[0])
        used = sum(d["used"] for d in existing[3] if d["day"] == start[:10])
        mode = options.mode or ("debug" if options.diagnostic else "daily")
        budgets = {"full": 5000, "daily": 1000, "debug": 500}
        budget = budgets[mode]
        if used >= budget:
            raise SystemExit("Daily request limit reached")
        client = Client(
            used,
            budget=budget,
            timeout=15 if options.diagnostic else 7,
            cap=4 * 1024 * 1024 if options.diagnostic else 1024 * 1024,
            retries=3 if options.diagnostic else 1,
        )
        policy = json.loads(
            (ROOT / "scripts/movie_policy.json").read_text(encoding="utf8")
        )
        from datetime import datetime

        checkpoint = ROOT / ".wrangler/movie-discovery-state.json"
        weekly = datetime.fromisoformat(start).weekday() == policy.get("discovery", {}).get(
            "weeklyDay", 6
        )
        discovery_mode = (
            "full"
            if mode == "full" or not checkpoint.exists() or weekly
            else "incremental"
        )
        policy.update(_persist=True, _mode=discovery_mode, _run_mode=mode)
        if weekly and checkpoint.exists():
            data = json.loads(checkpoint.read_text(encoding="utf8"))
            week = datetime.fromisoformat(start).strftime("%G-%V")
            if data.get("wide_week") != week:
                data["queries"] = {}
                data["wide_week"] = week
                checkpoint.write_text(
                    json.dumps(data, ensure_ascii=False), encoding="utf8"
                )
        if mode in ("full", "debug"):
            policy.update(_candidates=200, _depth=4, _references=20)
        job = dict(
            run_id=start,
            started=start,
            day=start[:10],
            state="running",
            requests=budget - used,
        )
        execute(put("movie_runs", job, ["run_id"]))
        try:
            deadline = time.monotonic() + ({"full": 7200, "daily": 1800, "debug": 1200}[mode])
            client.deadline = deadline
            total = {}
            report = {}
            batches = 0
            reason = "completed"
            while client.used < budget and time.monotonic() < deadline:
                batches += 1
                rows, notes = scan(policy, existing[1], client)
                if not rows:
                    reason = "no_progress_or_queue_exhausted"
                    break
                sql, report = plan(rows, notes, existing, start, client.used - used)
                execute(sql)
                after = state()
                for k, v in report.items():
                    total[k] = total.get(k, 0) + (v if isinstance(v, int) else 0)
                print(json.dumps({"batch": batches, "scanned": notes.get("repositories_scanned", 0),
                                  "requests": client.used - used, "resources": len(after[0]),
                                  "remaining_budget": budget - client.used}, ensure_ascii=False), flush=True)
                batch_dir = ROOT / ".wrangler/movie-diagnostics/batches"
                batch_dir.mkdir(parents=True, exist_ok=True)
                (batch_dir / f"{start.replace(':', '-')}-batch-{batches:03d}.json").write_text(
                    json.dumps(safe({"started": start, "batch": batches, "summary": report,
                                "search": getattr(client, "discovery_audit", {}),
                                "urls": getattr(client, "scan_audit", [])}), ensure_ascii=False, indent=2),
                    encoding="utf8")
                existing = after
                if notes.get("deferred_urls", 0) == 0 and notes.get("queued", 0) == 0:
                    reason = "queue_exhausted"
                    break
            else:
                reason = "budget_exhausted" if client.used >= budget else "time_limit"
            report = total or report
            report["exit_reason"] = reason
            report["batches"] = batches
            # A terminal empty batch can still spend requests. Release any unused
            # reservation without discarding the previous batch's summary.
            from movie_store import lit
            execute("UPDATE movie_runs SET requests=" + str(client.used-used)
                    + ",finished=" + lit(now())
                    + ",state=CASE WHEN state='running' THEN 'degraded' ELSE state END"
                    + " WHERE run_id=" + lit(start) + ";")
            after = state()
            audit = dict(
                started=start,
                requests=client.used - used,
                summary=report,
                search=getattr(client, "discovery_audit", {}),
                urls=getattr(client, "scan_audit", []),
                database=dict(
                    resources=len(after[0]),
                    source_associations=len(after[1]),
                    visible=sum(s["lifecycle"] == "visible" for s in after[0]),
                    categories={
                        k: sum(s["category"] == k for s in after[0])
                        for k in ("single", "multi", "local", "site", "live")
                    },
                ),
                new_resources=len(after[0]) - initial_resources,
            )
            target = ROOT / ".wrangler/movie-diagnostics"
            target.mkdir(exist_ok=True, parents=True)
            (target / (start.replace(":", "-") + ".json")).write_text(
                json.dumps(safe(audit), ensure_ascii=False, indent=2), encoding="utf8"
            )
            print(json.dumps(safe(report), sort_keys=True))
            if not report.get("passed",0) + report.get("partial",0):
                raise SystemExit("No valid resources")
        except Exception:
            execute(
                put(
                    "movie_runs",
                    dict(
                        job, state="failed", finished=now(), requests=client.used - used
                    ),
                    ["run_id"],
                )
            )
            raise SystemExit("Movie update failed; inspect local runtime and policy.")


if __name__ == "__main__":
    main()
