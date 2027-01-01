const states = [
  "available",
  "partial",
  "incomplete",
  "unknown",
  "unavailable",
  "quarantined",
];
const names = ["可用", "部分可用", "不完整", "未检测", "不可用", "已隔离"];

export function musicRow(source, result = {}) {
  const risk = result.security?.risk || source.security?.risk;
  const status = risk === "high" ? "quarantined" : result.status;
  const order = states.includes(status) ? states.indexOf(status) : 3;
  const latency = result.latency_ms;
  const upstream =
    result.failure_code?.includes("PROXY_FAILED") && result.fetch_ok;
  const ms = upstream
    ? latency?.upstream
    : (latency?.proxy ?? latency?.upstream);
  const url = source.import_url || source.upstream_url;
  return {
    name: source.name,
    url: /^https?:\/\//i.test(url) ? url : "",
    order,
    status: names[order],
    ms: Number.isFinite(ms) ? ms : null,
    via: upstream ? "上游" : "响应",
    warn: order === 5,
    review: ["review", "medium"].includes(risk),
    reason: result.failure_reason || "",
  };
}

export function compareMusic(mode) {
  return (a, b) => {
    const time = (a.ms ?? Infinity) - (b.ms ?? Infinity);
    const rank = a.order - b.order;
    return (
      (mode === "latency" ? time || rank : rank || time) ||
      a.name.localeCompare(b.name, "zh")
    );
  };
}

export async function readJSON(path) {
  const response = await fetch(path, { cache: "no-store" });
  if (!response.ok) throw new Error("读取失败");
  return response.json();
}

export async function snapshot() {
  const [catalog, old] = await Promise.all([
    readJSON("/data/catalog.json"),
    readJSON("/data/availability.json").catch(() => ({ items: [] })),
  ]);
  const results = new Map(old.items.map((row) => [row.source_id, row]));
  return catalog.items.map((source) => {
    const last = results.get(source.id);
    const matches = last && last.sha256 && last.sha256 === source.sha256;
    return musicRow(source, matches ? last.availability : {});
  });
}

export async function detect(update) {
  const response = await fetch("/api/refresh", { cache: "no-store" });
  if (!response.ok)
    throw new Error(
      response.status === 429 ? "检测冷却中，请稍后重试" : "检测失败",
    );
  let pending = "";
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  while (true) {
    const { done, value } = await reader.read();
    const lines = (pending + (value || "")).split("\n");
    pending = done ? "" : lines.pop();
    for (const line of lines.filter(Boolean)) {
      const event = JSON.parse(line);
      if (event.type === "progress") update(event.progress);
      if (event.type === "complete") return event.data;
    }
    if (done) throw new Error("检测未完成");
  }
}
