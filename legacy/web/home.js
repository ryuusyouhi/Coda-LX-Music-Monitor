"use strict";

const $ = selector => document.querySelector(selector);

const stages = [
  "interface",
  "security",
  "playback",
  "mainland_china"
];

function escapeHTML(value = "") {
  return String(value).replace(/[&<>"']/g, char => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;"
  })[char]);
}

function sanitizeDetailText(value) {
  if (typeof value !== "string") return "";

  return value
    .replace(/["']?(?:rule|severity)["']?\s*:\s*(?:"[^"]*"|'[^']*'|[a-z][a-z0-9_-]*)/gi, "")
    .replace(/\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b/gi, " ")
    .replace(/安全待确认\s*[:：]\s*(?=\s*(?:$|[、，,；;。]))/g, "")
    .replace(/[{}\[\]"]/g, " ")
    .replace(/\s*([、，,；;：:。])\s*/g, "$1 ")
    .replace(/^[\s、，,；;：:。]+|[\s、，,；;：:。]+$/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

function allStagesPassed(record) {
  return stages.every(
    key => record.review?.[key]?.status === "PASS"
  );
}

function matchesSource(item, record) {
  if (!item.upstream_url || !record.repository || !record.path) {
    return false;
  }

  try {
    const url = new URL(item.upstream_url);
    if (url.hostname !== "raw.githubusercontent.com") return false;

    const parts = url.pathname.split("/").filter(Boolean);
    const repository = parts.slice(0, 2).join("/");
    const filePath = parts.slice(3).join("/");

    return repository === record.repository &&
      filePath === record.path &&
      String(item.sha256 || "").toLowerCase() ===
      String(record.content_sha256 || "").toLowerCase();
  } catch {
    return false;
  }
}

function formatBeijingTime(value) {
  if (!value) return "未知";

  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "未知";

  return new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false
  }).format(date);
}

function numericCount(value) {
  return Number.isFinite(value) && value >= 0 ? Math.floor(value) : null;
}

function percentage(count, total) {
  if (count === null || total === null) return null;
  if (total === 0) return 100;
  return Math.round(Math.min(count, total) / total * 100);
}

function formatPercent(value) {
  return value === null ? "未知" : `${value}%`;
}

function getDetectionStats(items) {
  if (!Array.isArray(items)) return null;

  const counts = {
    complete: 0,
    partial: 0,
    skipped_budget: 0,
    network_failed: 0,
    file_too_large: 0
  };
  let classified = 0;

  for (const item of items) {
    const detection = item?.availability?.detection;
    if (Object.hasOwn(counts, detection)) {
      counts[detection] += 1;
      classified += 1;
    }
  }

  return { counts, classified, unknown: items.length - classified };
}

function formatDetectionCount(count, unknown) {
  if (count === null || (unknown > 0 && count === 0)) return "未知";
  return unknown > 0 ? `至少 ${count}` : String(count);
}

function progressSnapshot(progress = {}, data = null, elapsedMs = 0) {
  const items = data?.items;
  const detectionStats = getDetectionStats(items);
  const total = numericCount(data?.total) ??
    numericCount(progress.total_sources);
  const processed = numericCount(progress.processed_sources) ??
    (Array.isArray(items) ? items.length : null);
  const reportedComplete = numericCount(progress.fully_checked_sources);
  const complete = detectionStats && detectionStats.unknown === 0
    ? detectionStats.counts.complete
    : reportedComplete ?? (
      detectionStats?.classified
        ? detectionStats.counts.complete
        : null
    );

  return {
    total,
    processed,
    complete,
    incomplete: processed === null || complete === null
      ? null
      : Math.max(processed - complete, 0),
    unprocessed: processed === null || total === null
      ? null
      : Math.max(total - processed, 0),
    requests: numericCount(progress.completed_requests),
    budget: numericCount(progress.request_budget_remaining),
    elapsedSeconds: Math.floor(Math.max(elapsedMs, 0) / 1000),
    processingRate: percentage(processed, total),
    completionRate: percentage(complete, total),
    detectionStats
  };
}

function initializeRefreshProgress(element) {
  element.innerHTML = `
    <div class="refresh-progress-head">
      <strong>首页刷新进度</strong>
      <span id="refresh-progress-label">云端准备中…</span>
    </div>
    <div class="refresh-progress-track">
      <progress id="refresh-progress-bar" max="100"></progress>
      <span id="refresh-progress-rates"></span>
    </div>
    <div class="refresh-metrics">
      <div><span>已处理 / 总音源</span><strong id="refresh-sources-count"></strong></div>
      <div><span>完整检测数量</span><strong id="refresh-complete-count"></strong></div>
      <div><span>未完整检测数量</span><strong id="refresh-incomplete-count"></strong></div>
      <div><span>尚未处理数量</span><strong id="refresh-unprocessed-count"></strong></div>
      <div><span>已完成网络请求</span><strong id="refresh-requests-count"></strong></div>
      <div><span>剩余请求预算</span><strong id="refresh-budget-count"></strong></div>
      <div><span>已用时间</span><strong id="refresh-elapsed-time"></strong></div>
    </div>
    <div class="refresh-detection-stats" id="refresh-detection-stats" hidden></div>
  `;
}

function renderRefreshProgress(element, snapshot, state, final = false) {
  const setText = (selector, value) => {
    element.querySelector(selector).textContent = value;
  };
  const progressBar = element.querySelector("#refresh-progress-bar");
  const processingRate = snapshot.processingRate;

  if (processingRate === null) {
    progressBar.removeAttribute("value");
  } else {
    progressBar.value = processingRate;
  }

  setText("#refresh-progress-label", state);
  setText(
    "#refresh-progress-rates",
    `处理进度 ${formatPercent(processingRate)} · 完整检测率 ${formatPercent(snapshot.completionRate)}`
  );
  setText(
    "#refresh-sources-count",
    `${snapshot.processed ?? "未知"} / ${snapshot.total ?? "未知"}`
  );
  setText("#refresh-complete-count", String(snapshot.complete ?? "未知"));
  setText("#refresh-incomplete-count", String(snapshot.incomplete ?? "未知"));
  setText("#refresh-unprocessed-count", String(snapshot.unprocessed ?? "未知"));
  setText("#refresh-requests-count", String(snapshot.requests ?? "未知"));
  setText("#refresh-budget-count", String(snapshot.budget ?? "未知"));
  setText("#refresh-elapsed-time", `${snapshot.elapsedSeconds} 秒`);

  const statsElement = element.querySelector("#refresh-detection-stats");
  if (!final || !snapshot.detectionStats) {
    statsElement.hidden = true;
    statsElement.textContent = "";
    return;
  }

  const { counts, unknown } = snapshot.detectionStats;
  const labels = [
    ["完整检测", counts.complete],
    ["部分检测", counts.partial],
    ["预算跳过", counts.skipped_budget],
    ["网络失败", counts.network_failed],
    ["文件超限", counts.file_too_large]
  ];
  statsElement.innerHTML = labels.map(([label, count]) =>
    `<span>${label}：${escapeHTML(formatDetectionCount(count, unknown))}</span>`
  ).join("");
  if (unknown > 0) {
    statsElement.innerHTML += `<span>检测类型未知：${unknown}</span>`;
  }
  statsElement.hidden = false;
}

function renderSources(sources) {
  $("#available-count").textContent = sources.length;

  if (!sources.length) {
    $("#available-cards").innerHTML = "";
    return;
  }

  $("#available-cards").innerHTML = sources.map(item => {
    const importUrl = /^https:\/\//i.test(item.import_url || "")
      ? item.import_url
      : "";

    const upstreamUrl = /^https:\/\//i.test(item.upstream_url || "")
      ? item.upstream_url
      : "";

    return `
      <article class="card">
        <div class="card-head">
          <div>
            <h3>${escapeHTML(item.name)}</h3>
            <div class="meta">
              版本：${escapeHTML(item.version || "未知")}
              · 作者：${escapeHTML(item.author || "未知")}
            </div>
          </div>
          <span class="pill">四项验证通过</span>
        </div>
        <div class="actions">
          ${importUrl
            ? `<a href="${escapeHTML(importUrl)}" target="_blank" rel="noopener">打开导入链接</a>
               <button type="button" data-copy="${escapeHTML(importUrl)}">复制导入链接</button>`
            : '<span class="empty">暂无安全有效的导入链接</span>'}
          ${upstreamUrl
            ? `<a href="${escapeHTML(upstreamUrl)}" target="_blank" rel="noopener">查看上游文件</a>`
            : ""}
        </div>
        <div class="small">
          最近同步：${escapeHTML(formatBeijingTime(item.synced_at_utc))}
        </div>
        <div class="small">
          SHA256：${escapeHTML(item.sha256 || "未知")}
        </div>
      </article>
    `;
  }).join("");

  document.querySelectorAll("[data-copy]").forEach(button => {
    button.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(button.dataset.copy);
        button.textContent = "已复制";
      } catch {
        button.textContent = "复制失败，请手动打开链接";
      }
    });
  });
}




function availabilityLabel(status) {
  return ({
    available: "自动检测通过",
    partial: "部分检查未通过",
    incomplete: "检测不完整",
    unknown: "状态未知",
    unavailable: "当前不可用",
    quarantined: "安全隔离"
  })[status] || "状态未知";
}

function contractLabel(type) {
  return ({
    static_complete: "洛雪接口静态结构完整",
    dynamic_unverified: "动态初始化尚未验证",
    obfuscated_unverified: "检测到混淆接口，静态验证未完成",
    incomplete: "洛雪接口结构不完整"
  })[type] || "接口结构未确认";
}

function renderAutomaticSources(data) {
  const items = [...(data.items || [])];
  const order = {
    available: 0,
    partial: 1,
    incomplete: 2,
    unknown: 3,
    unavailable: 4,
    quarantined: 5
  };

  items.sort((a, b) =>
    (order[a.availability?.status] ?? 3) -
    (order[b.availability?.status] ?? 3)
  );

  $("#auto-count").textContent = items.length;
  const detectionStats = getDetectionStats(items);
  if (detectionStats) {
    const { counts, unknown } = detectionStats;
    $("#auto-summary").textContent =
      `完整检测 ${formatDetectionCount(counts.complete, unknown)} · ` +
      `部分检测 ${formatDetectionCount(counts.partial, unknown)} · ` +
      `预算跳过 ${formatDetectionCount(counts.skipped_budget, unknown)} · ` +
      `网络失败 ${formatDetectionCount(counts.network_failed, unknown)} · ` +
      `文件超限 ${formatDetectionCount(counts.file_too_large, unknown)}` +
      (unknown > 0 ? ` · 检测类型未知 ${unknown}` : "");
  } else {
    $("#auto-summary").textContent = "检测统计未知";
  }

  if (!items.length) {
    $("#auto-cards").innerHTML =
      '<div class="empty-list">暂无检测记录。</div>';
    return;
  }

  $("#auto-cards").innerHTML = items.map((item, index) => {
    const a = item.availability || {};
    const security = a.security || item.security || {};
    const status = a.status || "unknown";
    const risk = String(security.risk || "unknown").toLowerCase();
    const quarantined = status === "quarantined" ||
      ["high", "critical", "malicious"].includes(risk);

    const importUrl = !quarantined &&
      /^https:\/\//i.test(item.import_url || "")
        ? item.import_url : "";

    const upstreamUrl = /^https:\/\//i.test(item.upstream_url || "")
      ? item.upstream_url : "";

    const reasons = Array.isArray(a.failure_reason)
      ? a.failure_reason
      : (a.failure_reason ? [a.failure_reason] : []);

    const findings = Array.isArray(security.findings)
      ? security.findings : [];

    const findingTexts = findings.map(finding => {
      if (typeof finding === "string") return finding;
      if (!finding || typeof finding !== "object") return "";
      return ["message", "description", "reason", "title"]
        .map(key => finding[key])
        .find(value => typeof value === "string" && value.trim()) || "";
    });
    const detail = [...reasons, ...findingTexts]
      .map(sanitizeDetailText)
      .filter((text, index, entries) =>
        text && entries.findIndex(entry =>
          entry.toLocaleLowerCase() === text.toLocaleLowerCase()
        ) === index
      );

    const playback = a.playback_confirmed
      ? "已确认实际播放"
      : (a.playback_note || "尚未确认 Coda 实际播放");

    const badgeClass = quarantined ? "warn" :
      status === "available" ? "success" : "warn";
    const detectionLabel = ({
      complete: "已完成完整检测",
      partial: "已完成部分检测",
      skipped_budget: "因请求预算不足而跳过",
      network_failed: "网络请求失败",
      file_too_large: "文件超过检测上限"
    })[a.detection] || "本次检测状态未知";

    return `
      <article class="card auto-card">
        <div class="card-head">
          <div>
            <h3>${escapeHTML(item.name || item.source_id || "未命名音源")}</h3>
            <div class="meta">
              版本：${escapeHTML(item.version || "未知")}
              · 作者：${escapeHTML(item.author || "未知")}
              · ID：${escapeHTML(item.source_id || "未知")}
            </div>
          </div>
          <span class="pill ${badgeClass}">${escapeHTML(
            quarantined ? "安全隔离" : availabilityLabel(status)
          )}</span>
        </div>

        <div class="auto-details">
          <div><b>本次检测：</b>${escapeHTML(detectionLabel)}</div>
          <div><b>代理延迟：</b>${escapeHTML(
            Number.isFinite(a.latency_ms?.proxy)
              ? `${a.latency_ms.proxy} ms`
              : "未知"
          )}</div>
          <div><b>接口检查：</b>${escapeHTML(contractLabel(a.contract_type))}</div>
          <div><b>安全扫描：</b>${escapeHTML(risk)}（静态检查）</div>
          <div><b>实际播放：</b>${escapeHTML(playback)}</div>
          <div><b>检测时间：</b>${escapeHTML(formatBeijingTime(a.checked_at))}</div>
          ${detail.length
            ? `<div class="failure-reasons"><b>检测详情：</b><ul>${detail.map(reason => `<li>${escapeHTML(reason)}</li>`).join("")}</ul></div>`
            : ""}
        </div>

        <div class="actions">
          ${quarantined
            ? '<span class="empty">该音源已隔离，不提供导入入口。</span>'
            : importUrl
              ? `<a href="${escapeHTML(importUrl)}" target="_blank" rel="noopener noreferrer">打开导入链接</a>
                 <button type="button" data-copy="${escapeHTML(importUrl)}">复制导入链接</button>`
              : '<span class="empty">暂无有效 HTTPS 导入链接</span>'}
          ${upstreamUrl
            ? `<a href="${escapeHTML(upstreamUrl)}" target="_blank" rel="noopener noreferrer">查看上游文件</a>`
            : ""}
        </div>
      </article>
    `;
  }).join("");

  document.querySelectorAll("#auto-cards [data-copy]").forEach(button => {
    button.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(button.dataset.copy);
        button.textContent = "已复制";
      } catch {
        button.textContent = "复制失败，请手动打开链接";
      }
    });
  });

}

function renderIdentifiedSources(sources, availability) {
  $("#identified-count").textContent = sources.length;

  if (!sources.length) {
    $("#identified-cards").innerHTML =
      '<div class="empty-list">暂无已识别平台的音源。</div>';
    return;
  }

  $("#identified-cards").innerHTML = sources.map(item => {
    const url = /^https:\/\//i.test(item.import_url || "")
      ? item.import_url
      : "";

    const platforms = (item.platforms || [])
      .map(platform =>
        `<span class="platform">${escapeHTML(platform.name || platform.id || "未知平台")}</span>`
      ).join("");

    return `
      <article class="card">
        <div class="card-head">
          <div>
            <h3>${escapeHTML(item.name || item.id)}</h3>
            <div class="meta">
              ID：${escapeHTML(item.id || "未知")}
              · 版本：${escapeHTML(item.version || "未知")}
              · 作者：${escapeHTML(item.author || "未知")}
            </div>
          </div>
          <span class="pill">${escapeHTML(
            availability.items?.find(source => source.source_id === (item.id || item.source_id))?.availability?.latency_ms?.proxy == null
              ? "本次无延迟数据"
              : `${availability.items.find(source => source.source_id === (item.id || item.source_id)).availability.latency_ms.proxy} ms`
          )}</span>
        </div>
        <div class="platforms">
          ${platforms || '<span class="empty">已识别，但没有平台详情</span>'}
        </div>
        <div class="actions">
          ${url
            ? `<a href="${escapeHTML(url)}" target="_blank" rel="noopener">打开导入链接</a>
               <button type="button" data-copy="${escapeHTML(url)}">复制导入链接</button>`
            : '<span class="empty">没有有效 HTTPS 导入链接</span>'}
        </div>
      </article>
    `;
  }).join("");

  document.querySelectorAll("#identified-cards [data-copy]").forEach(button => {
    button.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(button.dataset.copy);
        button.textContent = "已复制";
      } catch {
        button.textContent = "复制失败，请手动打开链接";
      }
    });
  });

}

async function initHome() {
  let progressTimer = null;
  let progressElement = null;
  let latestProgress = null;
  let refreshStartedAt = null;
  try {
    const [catalogResponse, reviewResponse, candidatesResponse] =
      await Promise.all([
        fetch("./data/catalog.json", { cache: "no-store" }),
        fetch("./data/review_records.json", { cache: "no-store" }),
        fetch("./data/candidates.json", { cache: "no-store" })
      ]);

    if (!catalogResponse.ok || !reviewResponse.ok || !candidatesResponse.ok) {
      throw new Error("部分数据文件读取失败");
    }

    const [catalog, archive, candidates] = await Promise.all([
      catalogResponse.json(),
      reviewResponse.json(),
      candidatesResponse.json()
    ]);

    const scanTime = $("#scan-time");
    scanTime.textContent = "正在进行本次检测…";
    $("#auto-summary").textContent = "本次检测准备开始";
    $("#auto-cards").innerHTML = '<div class="loading">正在等待本次检测结果…</div>';
    const progress = $("#refresh-progress");
    progressElement = progress;
    initializeRefreshProgress(progress);
    progress.hidden = false;
    refreshStartedAt = performance.now();
    let currentProgress = null;
    progressTimer = setInterval(() => {
      const snapshot = progressSnapshot(
        currentProgress || {},
        null,
        performance.now() - refreshStartedAt
      );
      renderRefreshProgress(
        progress,
        snapshot,
        currentProgress ? "Worker 正在检测" : "云端准备中"
      );
    }, 1000);
    const refreshResponse = await fetch("/api/refresh", {
      method: "GET",
      cache: "no-store",
      headers: { Accept: "application/x-ndjson" }
    });
    if (!refreshResponse.ok || !refreshResponse.body) {
      throw new Error(`云端刷新失败（HTTP ${refreshResponse.status}）`);
    }
    const reader = refreshResponse.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let streamFinished = false;
    let streamError = null;
    let availability = null;
    const handleRefreshEvent = event => {
      if (event.type === "progress") {
        if (!event.progress || typeof event.progress !== "object") {
          throw new Error("Worker 返回了无效的 progress 事件");
        }
        currentProgress = event.progress;
        latestProgress = currentProgress;
        const snapshot = progressSnapshot(
          currentProgress,
          null,
          performance.now() - refreshStartedAt
        );
        renderRefreshProgress(progress, snapshot, "Worker 正在检测");
      } else if (event.type === "complete") {
        if (!event.data || typeof event.data !== "object") {
          throw new Error("Worker 返回了无效的 complete 事件");
        }
        availability = event.data;
      } else if (event.type === "error") {
        throw new Error(event.message || "云端刷新失败");
      } else {
        throw new Error(`Worker 返回了未知事件：${String(event.type || "未知")}`);
      }
    };
    try {
      while (true) {
        const { value, done } = await reader.read();
        buffer += decoder.decode(value || new Uint8Array(), { stream: !done });
        const lines = buffer.split("\n");
        buffer = lines.pop() || "";
        for (const line of lines) {
          if (line.trim()) handleRefreshEvent(JSON.parse(line));
        }
        if (done) break;
      }
      if (buffer.trim()) handleRefreshEvent(JSON.parse(buffer));
      streamFinished = true;
    } catch (error) {
      streamError = error;
      throw error;
    } finally {
      if (!streamFinished) {
        try {
          await reader.cancel(streamError);
        } catch (cancelError) {
          if (!streamError) throw cancelError;
        }
      }
      reader.releaseLock();
    }
    clearInterval(progressTimer);
    progressTimer = null;
    if (!availability) throw new Error("Worker 未返回本次检测结果");

    scanTime.textContent =
      `本次检测：${formatBeijingTime(availability.checked_at)} · ${availability.total ?? "未知"} 条`;
    const finalProgress = availability.progress || latestProgress || {};
    const finalElapsedMs = Number.isFinite(availability.duration_ms)
      ? availability.duration_ms
      : performance.now() - refreshStartedAt;
    const finalSnapshot = progressSnapshot(
      finalProgress,
      availability,
      finalElapsedMs
    );
    renderRefreshProgress(progress, finalSnapshot, "刷新已完成", true);
    const detectionStats = finalSnapshot.detectionStats;
    const detectionSummary = detectionStats
      ? `完整检测 ${formatDetectionCount(detectionStats.counts.complete, detectionStats.unknown)} · ` +
        `部分检测 ${formatDetectionCount(detectionStats.counts.partial, detectionStats.unknown)} · ` +
        `预算跳过 ${formatDetectionCount(detectionStats.counts.skipped_budget, detectionStats.unknown)} · ` +
        `网络失败 ${formatDetectionCount(detectionStats.counts.network_failed, detectionStats.unknown)} · ` +
        `文件超限 ${formatDetectionCount(detectionStats.counts.file_too_large, detectionStats.unknown)}` +
        (detectionStats.unknown > 0
          ? ` · 检测类型未知 ${detectionStats.unknown}`
          : "")
      : "检测类型统计未知";
    $("#auto-summary").textContent =
      `处理进度 ${formatPercent(finalSnapshot.processingRate)} · ` +
      `完整检测率 ${formatPercent(finalSnapshot.completionRate)} · ` +
      `已处理 ${finalSnapshot.processed ?? "未知"}/${finalSnapshot.total ?? "未知"} · ` +
      `完整检测 ${finalSnapshot.complete ?? "未知"} · ` +
      `未完整检测 ${finalSnapshot.incomplete ?? "未知"} · ` +
      `尚未处理 ${finalSnapshot.unprocessed ?? "未知"} · ` +
      `网络请求 ${finalSnapshot.requests ?? "未知"} · ` +
      `剩余预算 ${finalSnapshot.budget ?? "未知"} · ` +
      `用时 ${finalSnapshot.elapsedSeconds} 秒 · ${detectionSummary}`;
    renderAutomaticSources(availability);

    const records = Object.values(archive.records || {});

    const approved = (catalog.items || []).filter(item =>
      /^https:\/\//i.test(item.import_url || "") &&
      records.some(record =>
        allStagesPassed(record) && matchesSource(item, record)
      )
    );

    renderSources(approved);

    const identified = (catalog.items || []).filter(item =>
      item.platform_detection === "identified" &&
      /^https:\/\//i.test(item.import_url || "")
    );

    renderIdentifiedSources(identified, availability);

  } catch (error) {
    if (progressElement && refreshStartedAt !== null) {
      const snapshot = progressSnapshot(
        latestProgress || {},
        null,
        performance.now() - refreshStartedAt
      );
      renderRefreshProgress(progressElement, snapshot, "刷新失败");
    }
    $("#auto-count").textContent = "—";
    $("#auto-summary").textContent = "本次云端检测失败，未使用上次检测结果。";
    $("#auto-cards").innerHTML =
      `<div class="empty-list">云端刷新失败：${escapeHTML(error.message)}</div>`;
    $("#available-count").textContent = "—";
    $("#available-cards").innerHTML =
      `<div class="empty-list">首页数据加载失败：${escapeHTML(error.message)}</div>`;
    $("#scan-time").textContent = "本次检测失败";
  } finally {
    clearInterval(progressTimer);
  }
}

initHome();
