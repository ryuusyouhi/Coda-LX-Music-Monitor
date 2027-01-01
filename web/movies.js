const statusNames = {
  passed: "检测通过",
  partial: "部分可用",
  failed: "检测失败",
  unknown: "待确认",
};
const riskNames = {
  normal: "未发现明确异常",
  low: "低风险提示",
  medium: "存在可疑行为",
  high: "明显风险证据",
  unknown: "未完成分析",
};
const mainlandNames = {
  direct: "大陆直连",
  partial: "大陆部分可用",
  unverified: "大陆待验证",
  proxy: "代理可达",
  overseas: "仅境外检测",
  failed: "大陆直连失败",
};
const rank = (values, key) => values.indexOf(key);
export const label = (r) => statusNames[r.status] || "待确认";
export function compareMovies(mode) {
  return (a, b) => {
    const latency = (a.ms ?? Infinity) - (b.ms ?? Infinity);
    const state =
      rank(["passed", "partial", "unknown", "failed"], a.status) -
      rank(["passed", "partial", "unknown", "failed"], b.status);
    const risk =
      rank(["normal", "low", "unknown", "medium", "high"], a.risk) -
      rank(["normal", "low", "unknown", "medium", "high"], b.risk);
    const rate = (b.rate ?? -1) - (a.rate ?? -1);
    return (
      (mode === "latency"
        ? latency
        : mode === "rate"
          ? rate
          : mode === "risk"
            ? risk
            : state) ||
      state ||
      risk ||
      latency ||
      a.name.localeCompare(b.name, "zh")
    );
  };
}
function add(parent, tag, text, cls) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (cls) node.className = cls;
  parent.append(node);
  return node;
}
function outbound(parent, url, title) {
  const a = add(parent, "a", title + " ↗");
  a.href = url;
  a.target = "_blank";
  a.rel = "noopener noreferrer";
}
export function stamp(value) {
  return value
    ? new Date(value).toLocaleString("zh-CN", {
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        timeZone: "Asia/Shanghai",
      })
    : "";
}
function graph(parent, history) {
  const points = history.filter((h) => Number.isFinite(h.ms));
  if (points.length < 2) return;
  const plot = add(parent, "div", null, "plot");
  add(plot, "small", "延迟 · " + points.length + " 天");
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 120 30");
  svg.setAttribute("preserveAspectRatio", "none");
  svg.setAttribute("aria-label", "历史响应延迟，单位毫秒");
  const min = Math.min(...points.map((h) => h.ms)),
    max = Math.max(...points.map((h) => h.ms));
  const first = Date.parse(points[0].day),
    span = Date.parse(points.at(-1).day) - first;
  const path = document.createElementNS(ns, "path");
  path.setAttribute("fill", "none");
  path.setAttribute("pathLength", "1");
  path.setAttribute(
    "d",
    points
      .map(
        (h, i) =>
          (i ? "L" : "M") +
          (120 * (Date.parse(h.day) - first)) / span +
          " " +
          (max === min ? 15 : 27 - (24 * (h.ms - min)) / (max - min)),
      )
      .join(" "),
  );
  svg.append(path);
  plot.append(svg);
}
export function metrics(card, r) {
  const block = add(card, "div", null, "stats");
  function metric(name, value) {
    add(add(block, "div", name, "metric"), "b", value);
  }
  metric("响应延迟", r.ms == null ? "—" : r.ms + " ms");
  if (r.rate != null) metric("检测通过率", r.rate + "%");
  graph(block, r.history || []);
  const details = add(card, "details", null, "inspection");
  details.open = r.warn;
  add(details, "summary", riskNames[r.risk] + " · 检测详情");
  add(details, "p", "网络区域：" + (mainlandNames[r.mainlandStatus] || "大陆待验证"));
  for (const reason of r.evidence || []) add(details, "p", reason);
  const value = (v) => (v == null ? "未抽样" : v ? "是" : "否");
  add(
    details,
    "p",
    "内容可访问 " + value(r.accessible) + " · 结构有效 " + value(r.valid),
  );
  add(
    details,
    "p",
    "接口抽样可达 " +
      (r.sampleBlocked ? "未能确认" : value(r.reachable)) +
      " · 播放未验证",
  );
  if (r.sampleCode) add(details, "p", "抽样 HTTP " + r.sampleCode);
  if (r.http)
    add(
      details,
      "p",
      "HTTP " +
        r.http +
        (r.count != null && r.category !== "site"
          ? " · " + r.count + " 个条目"
          : ""),
    );
  if (r.checked)
    add(details, "p", "最近检测 " + stamp(r.checked) + "（北京时间）");
  if (r.source) add(details, "p", "来源 · " + r.source);
  if (r.origin && r.delivery === "import" && r.origin !== r.url)
    outbound(details, r.origin, "查看上游");
  for (const [i, url] of (r.alternatives || []).entries())
    outbound(details, url, "备用地址 " + (i + 1));
  if (r.history?.length) {
    add(details, "p", "近 30 天 · 按日统计，待确认不计入通过率");
    const list = add(details, "div", null, "check-list");
    for (const h of [...r.history].reverse())
      add(
        list,
        "p",
        h.day + " · " + label(h) + (h.ms == null ? "" : " · " + h.ms + " ms"),
      );
  }
}
