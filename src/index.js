import { movies } from './movies.js';
import { aiBenefits } from './ai_benefits.js';
import { vpnServices } from './vpn.js';
import { parse } from "acorn";

const PROXY_PREFIX = "https://gh-proxy.org/";
// One range request per URL keeps each file check to one external subrequest.
const CHUNK_BYTES = 2 * 1024 * 1024;
const MAX_FILE_BYTES = 2 * 1024 * 1024;
const TIMEOUT_MS = 10000;
// Limit in-flight source checks; URL requests within a source run sequentially.
const CONCURRENCY = 1;
const MAX_EXTERNAL_SUBREQUESTS = 50;

const STATUS_ORDER = { available: 0, partial: 1, incomplete: 2, unknown: 3, unavailable: 4, quarantined: 5 };
const SECURITY_PATTERNS = [
  ["dynamic_code_execution", "critical", /\beval\s*\(|\bnew\s+Function\s*\(/i],
  ["node_process_access", "high", /\brequire\s*\(\s*['"](?:child_process|worker_threads|fs)['"]\s*\)/i],
  ["remote_script_injection", "high", /(?:createElement\s*\(\s*['"]script['"]\s*\)|\.src\s*=.{0,200}(?:https?:|\/\/)|appendChild\s*\()/is],
  ["dynamic_remote_import", "high", /\bimport\s*\(\s*(?!['"])[^)]{1,200}\)/i],
  ["encoded_payload_decode", "medium", /\batob\s*\(|\bfromCharCode\s*\(/i],
  ["browser_storage_access", "medium", /\b(?:localStorage|sessionStorage|document\.cookie)\b/i],
  ["websocket_usage", "info", /\bnew\s+WebSocket\s*\(/i]
];
const OBFUSCATION_PATTERNS = [/\\x[0-9a-f]{2}/i, /\\u[0-9a-f]{4}/i, /\b(?:_0x[0-9a-f]{3,}|webpackJsonp)\b/i];

function stripComments(source) {
  let result = "";
  let quote = "";
  for (let i = 0; i < source.length;) {
    const char = source[i];
    if (quote) {
      result += char;
      if (char === "\\" && i + 1 < source.length) result += source[++i];
      else if (char === quote) quote = "";
      i++;
    } else if (char === "'" || char === '"' || char === "`") {
      quote = char; result += char; i++;
    } else if (source.startsWith("//", i)) {
      while (i < source.length && source[i] !== "\n" && source[i] !== "\r") i++;
    } else if (source.startsWith("/*", i)) {
      i += 2;
      while (i < source.length && !source.startsWith("*/", i)) { if (source[i] === "\n" || source[i] === "\r") result += source[i]; i++; }
      i = Math.min(i + 2, source.length);
    } else { result += char; i++; }
  }
  return result;
}

async function readBounded(response, limit) {
  if (!response.body) return new Uint8Array();
  const reader = response.body.getReader();
  const chunks = [];
  let size = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.length;
      if (size > limit) { await reader.cancel(); return null; }
      chunks.push(value);
    }
  } catch (error) {
    await reader.cancel().catch(() => {});
    throw error;
  } finally { reader.releaseLock(); }
  const result = new Uint8Array(size);
  let offset = 0;
  for (const chunk of chunks) { result.set(chunk, offset); offset += chunk.length; }
  return result;
}
async function sha256(bytes) {
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return [...new Uint8Array(digest)].map(value => value.toString(16).padStart(2, "0")).join("");
}

function json(data, status = 200) {
  return new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" } });
}
const now = () => new Date().toISOString();
function safeUrl(value) {
  try { const u = new URL(value); return u.protocol === "https:" && !u.username && !u.password && !u.port && ["raw.githubusercontent.com", "gh-proxy.org"].includes(u.hostname); }
  catch { return false; }
}
function makeProxyUrl(upstream) {
  if (!safeUrl(upstream)) return "";
  return new URL(upstream).hostname === "gh-proxy.org" ? upstream : PROXY_PREFIX + upstream;
}

function normalizeSources(catalog, discovered, previous) {
  const merged = new Map();
  const add = (item, sourceType) => {
    const meta = item.metadata || {};
    const sourceId = item.known_source_id || item.source_id || item.id || (item.repository && item.path ? `github:${item.repository}:${item.path}` : "");
    if (!sourceId) return;
    const upstream = item.upstream_url || item.source_url || "";
    const normalized = {
      source_id: sourceId,
      name: item.name || item.source_name || meta.name || sourceId,
      version: item.version || item.source_version || meta.version || "",
      author: item.author || item.source_author || meta.author || "",
      upstream_url: upstream,
      import_url: item.import_url || makeProxyUrl(upstream),
      sha256: item.sha256 || item.content_sha256 || "",
      platforms: item.platforms || [],
      platform_detection: item.platform_detection || "unknown",
      security: item.security || {}, source_type: sourceType
    };
    const old = merged.get(sourceId);
    if (!old) merged.set(sourceId, normalized);
    else for (const [key, value] of Object.entries(normalized)) if (value && (!old[key] || key === "source_type")) old[key] = value;
  };
  for (const item of catalog.items || []) add(item, "catalog");
  for (const item of discovered.candidates || []) add(item, "candidate");
  for (const item of discovered.review_required_candidates || []) add(item, "review_required");
  for (const item of discovered.incomplete_candidates || []) add(item, "incomplete");
  for (const item of previous) if (item.source_id && !merged.has(item.source_id)) merged.set(item.source_id, { ...item, discovered_this_run: false });
  return [...merged.values()];
}

async function fetchComplete(url, budget) {
  if (!safeUrl(url)) return { ok: false, status: null, reason: "URL 不在允许检测的域名范围" };
  if (!budget.consume()) return { ok: false, status: null, budget_exhausted: true, reason: "本次外部请求预算不足，未发送请求" };
  const chunks = [];
  let offset = 0;
  let status = null;
  let contentType = "";
  let timeout = null;
  const started = Date.now();
  try {
    while (offset < MAX_FILE_BYTES) {
      const end = Math.min(offset + CHUNK_BYTES, MAX_FILE_BYTES) - 1;
      const controller = new AbortController();
      timeout = setTimeout(() => controller.abort(), TIMEOUT_MS);
      const response = await fetch(url, {
        headers: { "User-Agent": "Coda-LX-Music-Monitor/1.0", Range: `bytes=${offset}-${end}`, Accept: "text/javascript, application/javascript, */*" },
        signal: controller.signal, redirect: "manual", cf: { cacheTtl: 0 }
      });
      status = response.status;
      contentType = response.headers.get("content-type") || "";
      if (status >= 300 && status < 400) {
        const location = response.headers.get("location") || "";
        await response.body?.cancel();
        clearTimeout(timeout);
        let safeSameHost = false;
        try { safeSameHost = new URL(location, url).hostname === new URL(url).hostname; } catch {}
        return { ok: false, status, reason: safeSameHost ? "拒绝跟随重定向" : "已拦截到白名单域名之外的重定向", latency_ms: Date.now() - started };
      }
      if (response.status === 200) {
        const lengthHeader = response.headers.get("content-length");
        const length = lengthHeader === null ? Number.NaN : Number(lengthHeader);
        if (Number.isFinite(length) && length > MAX_FILE_BYTES) { await response.body?.cancel(); clearTimeout(timeout); return { ok: false, status, too_large: true, reason: "文件超过完整检测上限（2 MB）", latency_ms: Date.now() - started }; }
        const bytes = await readBounded(response, MAX_FILE_BYTES);
        clearTimeout(timeout);
        if (!bytes) return { ok: false, status, too_large: true, reason: "文件超过完整检测上限（2 MB）", latency_ms: Date.now() - started };
        const encoding = response.headers.get("content-encoding");
        if (Number.isFinite(length) && !encoding && bytes.length !== length) {
          return { ok: false, status, reason: "响应体长度与 Content-Length 不一致", latency_ms: Date.now() - started };
        }
        return { ok: true, status, content_type: contentType, content: new TextDecoder("utf-8", { fatal: false }).decode(bytes).replace(/^\uFEFF/, ""), sha256: await sha256(bytes), bytes: bytes.length, latency_ms: Date.now() - started };
      }
      if (response.status !== 206) { await response.body?.cancel(); clearTimeout(timeout); return { ok: false, status, reason: `HTTP ${status}`, latency_ms: Date.now() - started }; }
      const range = response.headers.get("content-range") || "";
      const match = range.match(/^bytes (\d+)-(\d+)\/(\d+)$/i);
      if (!match || Number(match[1]) !== offset) { await response.body?.cancel(); clearTimeout(timeout); return { ok: false, status, reason: "服务器返回的 Content-Range 无法验证", latency_ms: Date.now() - started }; }
      const actualEnd = Number(match[2]);
      const total = Number(match[3]);
      if (total > MAX_FILE_BYTES) { await response.body?.cancel(); clearTimeout(timeout); return { ok: false, status, too_large: true, reason: "文件超过完整检测上限（2 MB）", latency_ms: Date.now() - started }; }
      const bytes = await readBounded(response, Math.min(CHUNK_BYTES, total - offset));
      clearTimeout(timeout);
      if (!bytes) return { ok: false, status, reason: "服务器返回的文件分段超过请求范围", latency_ms: Date.now() - started };
      if (bytes.length !== actualEnd - offset + 1 || actualEnd >= total || actualEnd !== Math.min(end, total - 1)) return { ok: false, status, reason: "分段响应长度与 Content-Range 不一致", latency_ms: Date.now() - started };
      chunks.push(bytes);
      offset += bytes.length;
      if (offset === total) {
        const all = new Uint8Array(total);
        let position = 0;
        for (const chunk of chunks) { all.set(chunk, position); position += chunk.length; }
        return { ok: true, status, content_type: contentType, content: new TextDecoder("utf-8", { fatal: false }).decode(all).replace(/^\uFEFF/, ""), sha256: await sha256(all), bytes: all.length, latency_ms: Date.now() - started };
      }
      if (actualEnd !== end) return { ok: false, status, reason: "服务器未返回完整的文件分段", latency_ms: Date.now() - started };
    }
    return { ok: false, status, too_large: true, reason: "文件超过完整检测上限（2 MB）", latency_ms: Date.now() - started };
  } catch (error) {
    clearTimeout(timeout);
    return { ok: false, status, reason: error?.name === "AbortError" ? "网络请求超时" : `网络请求失败：${String(error?.message || error).slice(0, 180)}`, latency_ms: Date.now() - started };
  }
}

function inspectContract(content) {
  const sample = stripComments(content.slice(0, 2 * 1024 * 1024));
  const aliases = {};
  const destructuring = sample.match(/\{([^}]*)\}\s*=\s*(?:globalThis\s*\.\s*)?lx\b/i);
  if (destructuring) for (const part of destructuring[1].split(",")) {
    const match = part.match(/^\s*(EVENT_NAMES|request|on|send)\s*(?::\s*([\w$]+))?\s*$/i);
    if (match) aliases[match[1].toLowerCase()] = match[2] || match[1];
  }
  const eventAlias = aliases.event_names || "EVENT_NAMES";
  const sendAlias = aliases.send || "send";
  const onAlias = aliases.on || "on";
  const eventRef = `${eventAlias}\\s*\\.\\s*inited`;
  const requestRef = `${eventAlias}\\s*\\.\\s*request`;
  const initedCall = sample.match(new RegExp(`\\b${sendAlias}\\s*\\(\\s*${eventRef}\\s*,\\s*([^,)]+)`, "i"));
  const inited = /\bsend\s*\(\s*(?:(?:[\w$]+\s*\.\s*)?EVENT_NAMES\s*\.\s*inited|['"]inited['"])/i.test(sample) || Boolean(initedCall);
  const directRequest = /\bon\s*\(\s*(?:(?:[\w$]+\s*\.\s*)?EVENT_NAMES\s*\.\s*request|['"]request['"])/i.test(sample);
  const request = directRequest || new RegExp(`\\b${onAlias}\\s*\\(\\s*${requestRef}`, "i").test(sample);
  const maps = [...sample.matchAll(/\b(?:const|let|var)\s+([\w$]+)\s*=\s*(?:\{|Object\.create\(\s*null\s*\))/gi)].map(m => m[1]);
  const sources = /\bsources\s*:\s*\{/i.test(sample) || maps.some(name => new RegExp(`\\bsources\\s*:\\s*${name}\\b`, "i").test(sample)) || (maps.includes("sources") && /\binited\b[\s\S]{0,3000}\bsources\b/i.test(sample));
  const remoteConfig = /(?:init\.conf|['"][^'"]*init(?:ial)?\.json['"]|['"][^'"]*\/init(?:ial)?['"])/i.test(sample);
  const dynamic = Boolean(initedCall && !initedCall[1].trim().startsWith("{") && remoteConfig);
  const checks = {
    lx_host_api: /(?:globalThis|window)\s*\.\s*lx\b|(?:const|let|var)\s*\{[^}]{0,600}\}\s*=\s*(?:globalThis\s*\.\s*)?lx\b/i.test(sample),
    inited_event: inited, request_handler: request, sources_declaration: sources,
    music_url_action: /['"]musicUrl['"]|\bmusicUrl\s*[:(]/i.test(sample), qualitys_descriptor: /\bqualitys\b/i.test(sample)
  };
  const raw = content.slice(0, MAX_FILE_BYTES);
  const signals = {
    bracket_lx_host: /globalThis\s*\[\s*['"]lx['"]\s*\]/i.test(raw), event_names: /\bEVENT_NAMES\b/i.test(raw),
    computed_event_listener: /\bon\s*\(\s*EVENT_NAMES\s*\[/i.test(raw), sources_object: /\bSOURCES\b/.test(raw),
    inited_data: /\binitedData\b/.test(raw), music_url_resolver: /\bresolveMusicUrl\b/.test(raw)
  };
  const obfuscated = Object.values(signals).filter(Boolean).length >= 4 && signals.bracket_lx_host && signals.event_names && signals.computed_event_listener && (signals.sources_object || signals.inited_data) && signals.music_url_resolver;
  const missing = ["lx_host_api", "inited_event", "request_handler", "sources_declaration", "music_url_action"].filter(key => !checks[key]);
  return { complete: !missing.length, contract_type: !missing.length ? "static_complete" : dynamic ? "dynamic_unverified" : obfuscated ? "obfuscated_unverified" : "incomplete", dynamic_init_payload: dynamic, obfuscated_signals: signals, checks, missing, warnings: checks.qualitys_descriptor ? [] : ["qualitys_descriptor_not_detected"] };
}

function inspectSecurity(content) {
  const sample = content.slice(0, 200000);
  const findings = [];
  for (const [rule, severity, pattern] of SECURITY_PATTERNS) if (pattern.test(sample)) findings.push({ rule, severity });
  if (OBFUSCATION_PATTERNS.filter(pattern => pattern.test(sample)).length >= 2) findings.push({ rule: "multiple_obfuscation_indicators", severity: "medium" });
  const severities = new Set(findings.map(item => item.severity));
  const risk = severities.has("critical") || severities.has("high") ? "high" : severities.has("medium") ? "medium" : findings.length ? "review" : "no_obvious_static_flags";
  return { risk, findings };
}

async function inspectSource(item, old = {}, budget) {
  const upstream = item.upstream_url || "";
  const proxy = item.import_url || makeProxyUrl(upstream);
  const beforeRequests = budget.used;
  const proxyResult = proxy ? await fetchComplete(proxy, budget) : { ok: false, status: null, reason: "没有代理地址" };
  let upstreamResult = { ok: false, status: null, reason: "代理成功，未请求上游" };
  if (!proxyResult.ok && upstream && upstream !== proxy && !proxyResult.budget_exhausted) upstreamResult = await fetchComplete(upstream, budget);
  else if (!upstream) upstreamResult = { ok: false, status: null, reason: "没有上游地址" };
  else if (proxyResult.budget_exhausted) upstreamResult = proxyResult;
  const selected = proxyResult.ok ? proxyResult : upstreamResult;
  const reasons = [];
  const codes = [];
  const integrityMismatch = Boolean(selected.ok && item.sha256 && selected.sha256 !== String(item.sha256).toLowerCase());
  if (integrityMismatch) { reasons.push("文件 SHA-256 与目录记录不一致"); codes.push("CONTENT_HASH_MISMATCH"); }
  if (!proxyResult.ok && proxyResult.reason !== "没有代理地址") { reasons.push(`代理：${proxyResult.reason}`); codes.push("PROXY_FAILED"); }
  if (!selected.ok && upstreamResult.reason !== "代理成功，未请求上游") {
    reasons.push(`上游：${upstreamResult.reason}`);
    codes.push(upstreamResult.budget_exhausted ? "SUBREQUEST_BUDGET_EXHAUSTED" : "UPSTREAM_FAILED");
  }
  let scriptValid = false;
  let contract = { complete: false, contract_type: "incomplete", checks: {}, missing: [], obfuscated_signals: {} };
  let security = { risk: "unknown", findings: [], static_only: true };
  if (selected.ok) {
    const content = selected.content;
    if (!content.trim()) reasons.push("文件内容为空");
    else if (/^\s*(?:<!doctype\s+html|<html|<head|<body)/i.test(content.slice(0, CHUNK_BYTES))) reasons.push("服务器返回了 HTML 页面，不是 JavaScript");
    else if (content.trim().length < 30) reasons.push("文件内容过短，疑似错误响应");
    else if (/^\s*\{\s*"(?:error|message|status)"\s*:/i.test(content)) reasons.push("服务器返回了 JSON 错误信息");
    else {
      try { parse(content, { ecmaVersion: "latest", sourceType: "module", allowHashBang: true }); scriptValid = true; }
      catch (error) { reasons.push(`JavaScript 语法检查失败：${String(error.message).slice(0, 240)}`); }
    }
    if (!scriptValid) codes.push("INVALID_SCRIPT");
    else { contract = inspectContract(content); security = { ...inspectSecurity(content), static_only: true }; }
  }
  const tooLarge = upstreamResult.too_large || proxyResult.too_large;
  let status;
  if (security.risk === "high") { status = "quarantined"; reasons.push("静态安全扫描发现高风险代码，已隔离"); codes.push("SECURITY_HIGH"); }
  else if (!selected.ok && tooLarge) { status = "incomplete"; reasons.push("文件超过检测大小上限，无法完成完整性、语法、接口及安全检查"); codes.push("FILE_TOO_LARGE"); }
  else if (!selected.ok && (proxyResult.budget_exhausted || upstreamResult.budget_exhausted)) { status = "incomplete"; reasons.push("因请求预算不足，本次未能完成该音源检测"); codes.push("CHECK_SKIPPED_BUDGET"); }
  else if (!selected.ok) status = [upstreamResult.status, proxyResult.status].filter(Boolean).length >= 2 && [upstreamResult.status, proxyResult.status].every(code => [404, 410].includes(code)) ? "unavailable" : "unknown";
  else if (!scriptValid || integrityMismatch) status = "unavailable";
  else {
    if (!contract.complete) {
      status = "partial";
      const labels = { dynamic_unverified: ["检测到远程动态初始化，但远程音源列表和 musicUrl 动作尚未验证", "LX_DYNAMIC_CONTRACT_UNVERIFIED"], obfuscated_unverified: ["检测到洛雪接口的混淆结构线索，但事件、音源字段及播放动作无法静态验证", "LX_OBFUSCATED_CONTRACT_UNVERIFIED"], incomplete: ["文件可获取且语法有效，但洛雪接口结构检查未完整通过", "LX_CONTRACT_INCOMPLETE"] };
      const [reason, code] = labels[contract.contract_type]; reasons.push(reason); codes.push(code);
    } else if (!proxyResult.ok) { status = "partial"; reasons.push("上游可访问，但代理地址检测失败"); codes.push("PROXY_FAILED"); }
    else status = ["medium", "review"].includes(security.risk) ? "partial" : "available";
    if (["medium", "review"].includes(security.risk)) { reasons.push(`安全待确认：${security.findings.map(x => x.rule).join("、") || "存在待复核项目"}`); codes.push("SECURITY_REVIEW"); }
  }
  const checked = now();
  return {
    status, checked_at: checked, last_success_at: status === "available" ? checked : old.last_success_at || null,
    detection: selected.ok ? (status === "available" || (scriptValid && !integrityMismatch && contract.complete) ? "complete" : "partial") : (tooLarge ? "file_too_large" : budget.used === beforeRequests && codes.includes("CHECK_SKIPPED_BUDGET") ? "skipped_budget" : "network_failed"),
    detection_reason: reasons.join("；"), network_requests: budget.used - beforeRequests,
    failure_reason: [...new Set(reasons)].join("；"), failure_code: [...new Set(codes)],
    http_status: { upstream: upstreamResult.status, proxy: proxyResult.status },
    file_integrity: { complete: Boolean(selected.ok), bytes: selected.bytes ?? null, sha256: selected.sha256 || null, expected_sha256: item.sha256 || null, matches_expected: item.sha256 ? !integrityMismatch : null },
    fetch_ok: Boolean(selected.ok), script_valid: scriptValid, lx_contract_complete: Boolean(contract.complete),
    contract_type: contract.contract_type || "incomplete", dynamic_init_payload: Boolean(contract.dynamic_init_payload),
    obfuscated_signals: contract.obfuscated_signals || {}, contract_checks: contract.checks || {}, missing_contract_parts: contract.missing || [],
    security, latency_ms: { upstream: upstreamResult.latency_ms ?? null, proxy: proxyResult.latency_ms ?? null },
    playback_confirmed: false, playback_note: "未执行第三方代码，未确认 Coda 实际播放"
  };
}

async function runPool(items, worker, onProgress) {
  let cursor = 0;
  const results = new Array(items.length);
  async function run() {
    while (true) {
      const index = cursor++;
      if (index >= items.length) return;
      try { results[index] = await worker(items[index], index); }
      catch (error) { results[index] = { status: "unknown", detection: "network_failed", checked_at: now(), failure_reason: `检测程序异常：${String(error?.message || error).slice(0, 180)}`, failure_code: ["CHECK_ERROR"], playback_confirmed: false }; }
      onProgress(index + 1, results.slice(0, index + 1));
    }
  }
  await Promise.all(Array.from({ length: Math.min(CONCURRENCY, items.length) }, run));
  return results;
}

let refreshInFlight = false;
let lastRefreshStartedAt = 0;
const REFRESH_COOLDOWN_MS = 15000;

async function refresh(request, env, lease) {
  const started = Date.now();
  const encoder = new TextEncoder();
  let cancelled = false;
  const body = new ReadableStream({
    cancel() { cancelled = true; },
    start(controller) {
      const send = value => { if (!cancelled) controller.enqueue(encoder.encode(`${JSON.stringify(value)}\n`)); };
      (async () => {
        const progress = { processed_sources: 0, completed_requests: 0, fully_checked_sources: 0, unchecked_sources: 0, request_budget_remaining: MAX_EXTERNAL_SUBREQUESTS, total_sources: 0, percent: 0 };
        try {
    const [catalogResponse, candidatesResponse, oldResponse] = await Promise.all([
      env.ASSETS.fetch(new Request(new URL("/data/catalog.json", request.url))),
      env.ASSETS.fetch(new Request(new URL("/data/candidates.json", request.url))),
      env.ASSETS.fetch(new Request(new URL("/data/availability.json", request.url)))
    ]);
    if (!catalogResponse.ok || !candidatesResponse.ok) throw new Error("音源目录数据读取失败");
    const catalog = await catalogResponse.json();
    const discovered = await candidatesResponse.json();
    const previousData = oldResponse.ok ? await oldResponse.json() : {};
    const previous = previousData.items || [];
    const oldMap = new Map(previous.map(item => [item.source_id, item.availability || {}]));
    const sources = normalizeSources(catalog, discovered, previous);
    progress.total_sources = sources.length;
    const budget = { used: 0, consume() { if (this.used >= MAX_EXTERNAL_SUBREQUESTS) return false; this.used++; return true; } };
    const availabilities = await runPool(sources, item => inspectSource(item, oldMap.get(item.source_id) || {}, budget), (processed, results) => {
      progress.processed_sources = processed;
      progress.completed_requests = budget.used;
      progress.fully_checked_sources = results.filter(result => result?.detection === "complete").length;
      progress.unchecked_sources = results.filter(result => result?.detection === "skipped_budget").length;
      progress.request_budget_remaining = MAX_EXTERNAL_SUBREQUESTS - budget.used;
      progress.percent = sources.length ? Math.round(progress.fully_checked_sources / sources.length * 100) : 100;
      send({ type: "progress", progress: { ...progress } });
    });
    const items = sources.map((item, index) => ({ ...item, availability: availabilities[index], discovered_this_run: true }));
    items.sort((a, b) => (STATUS_ORDER[a.availability.status] ?? 9) - (STATUS_ORDER[b.availability.status] ?? 9) || a.name.toLowerCase().localeCompare(b.name.toLowerCase()));
    const counts = {};
    for (const item of items) counts[item.availability.status] = (counts[item.availability.status] || 0) + 1;
    progress.processed_sources = items.length;
    progress.completed_requests = budget.used;
    progress.fully_checked_sources = availabilities.filter(result => result?.detection === "complete").length;
    progress.unchecked_sources = availabilities.filter(result => result?.detection === "skipped_budget").length;
    progress.request_budget_remaining = MAX_EXTERNAL_SUBREQUESTS - budget.used;
    progress.percent = items.length ? Math.round(progress.fully_checked_sources / items.length * 100) : 100;
    send({ type: "complete", data: { checked_at: now(), duration_ms: Date.now() - started, total: items.length, counts, progress: { ...progress }, items, rules: { playback_confirmed: false, third_party_code_executed: false, security_scan_type: "static_pattern_scan_only" } } });
        } catch (error) {
          send({ type: "error", error: "REFRESH_FAILED", message: "刷新失败，保留上次结果", checked_at: now(), progress });
        } finally {
          if (refreshInFlight === lease) refreshInFlight = false;
          if (!cancelled) controller.close();
        }
      })();
    }
  });
  return new Response(body, { headers: { "Content-Type": "application/x-ndjson; charset=utf-8", "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff" } });
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === "/api/movies") return movies(request, env);
    if (url.pathname === "/api/ai-benefits") return aiBenefits(request, env);
    if (["/api/vpn-services","/api/vpn-benefits"].includes(url.pathname)) return vpnServices(request, env);
    if (url.pathname === "/api/refresh" && request.method === "GET") {
      const current = Date.now();
      if ((refreshInFlight && current - lastRefreshStartedAt < 180000) || current - lastRefreshStartedAt < REFRESH_COOLDOWN_MS) return json({ error: "REFRESH_RATE_LIMITED", message: "刷新正在进行或刚刚完成，请稍后重试。" }, 429);
      refreshInFlight = Symbol();
      lastRefreshStartedAt = current;
      return refresh(request, env, refreshInFlight);
    }
    if (url.pathname.startsWith("/api/")) return json({ error: "NOT_FOUND" }, 404);
    return env.ASSETS.fetch(request);
  }
};
