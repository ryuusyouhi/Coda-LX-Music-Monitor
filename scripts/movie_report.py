"""Generate a credential-free diagnostic report from a completed local run."""

from collections import Counter
from pathlib import Path
import json


def render(audit):
    search = audit["search"].get("searches", [])
    latest = {r["category"] + ":" + r["keyword"]: r for r in search}
    lines = [
        "# 影视发现修复真实运行报告",
        "",
        f"运行时间 {audit['started']}",
        "",
        "搜索总量按每词 GitHub total_count 记录。不同关键词会重叠，不能当成不同仓库数量。",
        "",
        "| 分类 | 关键词 | 原始总量 | 本次读取页数 | 实际条目 | 剩余额度 |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for k, r in latest.items():
        pages = [x for x in search if x["category"] + ":" + x["keyword"] == k]
        lines.append(
            f"| {r['category']} | {r['keyword']} | {r.get('total_count')} | {len(pages)} | {sum(x['fetched'] for x in pages)} | {r.get('remaining')} |"
        )
    lines += ["", "## 本次阶段统计", "", "| 指标 | 数量 |", "|---|---:|"]
    for k, v in audit["summary"].items():
        lines.append(f"| {k} | {v} |")
    lines += ["", "## 数据库实际状态", "", "| 单位 | 数量 |", "|---|---:|"]
    for k, v in audit["database"].items():
        lines.append(f"| {k} | {v} |")
    lines += ["", "## 未分类与访问错误", "", "| 原因 | URL 数量 |", "|---|---:|"]
    errors = Counter(
        (r["error"] or r["reason"] or str(r["http"]))
        for r in audit["urls"]
        if not r["category"]
    )
    for k, v in errors.items():
        lines.append(f"| {k} | {v} |")
    lines += [
        "",
        "完整逐页记录与 URL 摘要编号保存在本地诊断 JSON，未公开原始候选链接。",
        "本地库包含以前已收录资源。本轮识别数、数据库总数和来源关联条数采用不同单位。",
        "许可证尚未核实的公开项目只作为候选，不代表获得重新分发内容的许可。",
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    from public_report import safe
    source = max(
        Path(".wrangler/movie-diagnostics").glob("*.json"),
        key=lambda p: p.stat().st_mtime,
    )
    target = Path("reports/movie-discovery-repair.md")
    target.parent.mkdir(exist_ok=True)
    target.write_text(
        render(safe(json.loads(source.read_text(encoding="utf8")))), encoding="utf8"
    )
    print(target)
