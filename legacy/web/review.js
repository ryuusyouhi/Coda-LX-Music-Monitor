
"use strict";

const reviewStages = [
  {
    id: "interface",
    title: "第一阶段：接口验证",
    initial: "PENDING",
    options: ["PENDING", "PASS", "FAIL"]
  },
  {
    id: "security",
    title: "第二阶段：安全验证",
    initial: "PENDING",
    options: ["PENDING", "PASS", "FAIL"]
  },
  {
    id: "playback",
    title: "第三阶段：Coda 导入与播放",
    initial: "NOT_TESTED",
    options: ["NOT_TESTED", "PASS", "FAIL"]
  },
  {
    id: "mainland_china",
    title: "第四阶段：中国大陆普通网络",
    initial: "NOT_TESTED",
    options: ["NOT_TESTED", "PASS", "FAIL"]
  }
];

let reviewArchive = null;

const reviewLabels = {
  PENDING: "待复核",
  NOT_TESTED: "尚未测试",
  PASS: "通过",
  FAIL: "未通过",
  APPROVED: "全部通过",
  REJECTED: "已拒绝"
};

function reviewEscape(value = "") {
  return String(value).replace(/[&<>"']/g, char => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;"
  })[char]);
}

function reviewOverallStatus(record) {
  const statuses = reviewStages.map(stage =>
    record.review?.[stage.id]?.status || stage.initial
  );

  if (statuses.includes("FAIL")) return "REJECTED";
  if (statuses.every(status => status === "PASS")) return "APPROVED";
  return "PENDING";
}

function reviewCanEdit(record, stageIndex) {
  if (stageIndex === 0) return true;

  const previousStage = reviewStages[stageIndex - 1];
  return record.review?.[previousStage.id]?.status === "PASS";
}

function reviewTimestamp() {
  return new Date().toISOString();
}

async function loadReviewArchive() {
  const response = await fetch("./data/review_records.json", {
    cache: "no-store"
  });

  if (!response.ok) {
    throw new Error("无法读取 review_records.json");
  }

  const data = await response.json();

  if (!data.records || typeof data.records !== "object") {
    throw new Error("审核档案格式不正确");
  }

  reviewArchive = data;
}

function renderReviewStats() {
  const records = Object.values(reviewArchive.records);
  const counts = {
    PENDING: 0,
    APPROVED: 0,
    REJECTED: 0
  };

  records.forEach(record => {
    record.status = reviewOverallStatus(record);
    counts[record.status]++;
  });

  document.querySelector("#review-total").textContent = records.length;
  document.querySelector("#review-pending").textContent = counts.PENDING;
  document.querySelector("#review-approved").textContent = counts.APPROVED;
  document.querySelector("#review-rejected").textContent = counts.REJECTED;
}

function renderReviewCards() {
  const container = document.querySelector("#review-cards");
  const query = document.querySelector("#review-search").value
    .trim().toLowerCase();
  const filter = document.querySelector("#review-filter").value;

  const records = Object.values(reviewArchive.records)
    .map(record => {
      record.status = reviewOverallStatus(record);
      return record;
    })
    .filter(record => {
      const haystack = [
        record.source_id,
        record.source_name,
        record.repository,
        record.path
      ].join(" ").toLowerCase();

      return (!query || haystack.includes(query)) &&
        (!filter || record.status === filter);
    })
    .sort((a, b) => a.source_name.localeCompare(b.source_name, "zh-CN"));

  if (!records.length) {
    container.innerHTML =
      '<div class="review-empty">没有符合条件的审核记录。</div>';
    return;
  }

  container.innerHTML = records.map(record => {
    const status = record.status;
    const statusClass = status.toLowerCase();

    const stagesHtml = reviewStages.map((stage, index) => {
      const item = record.review[stage.id];
      const enabled = reviewCanEdit(record, index);
      const disabled = enabled ? "" : "disabled";
      const options = stage.options.map(option =>
        `<option value="${option}" ${
          item.status === option ? "selected" : ""
        }>${reviewLabels[option]}</option>`
      ).join("");

      return `
        <div class="review-stage">
          <h4>${stage.title}</h4>
          <label>审核结果</label>
          <select data-stage-status="${stage.id}"
            data-source-id="${reviewEscape(record.source_id)}"
            ${disabled}>
            ${options}
          </select>
          <label>审核人</label>
          <input data-stage-reviewer="${stage.id}"
            data-source-id="${reviewEscape(record.source_id)}"
            value="${reviewEscape(item.reviewer || "")}"
            placeholder="填写审核人"
            ${disabled}>
          <label>审核备注 / 证据</label>
          <textarea data-stage-notes="${stage.id}"
            data-source-id="${reviewEscape(record.source_id)}"
            placeholder="记录检查过程、测试结果或失败原因"
            ${disabled}>${reviewEscape(item.notes || "")}</textarea>
          <div class="small">
            审核时间：${reviewEscape(item.reviewed_at || "尚未审核")}
          </div>
        </div>
      `;
    }).join("");

    const sourceUrl = /^https:\/\/github\.com\//.test(record.repository)
      ? `https://github.com/${encodeURIComponent(record.repository)}`
      : "";

    return `
      <article class="review-card">
        <div class="review-card-head">
          <div>
            <h3>${reviewEscape(record.source_name)}</h3>
            <div class="review-meta">
              ID：${reviewEscape(record.source_id)}<br>
              版本：${reviewEscape(record.source_version || "未知")}<br>
              仓库：${reviewEscape(record.repository)}<br>
              路径：${reviewEscape(record.path)}
              ${sourceUrl ? `<br><a href="${sourceUrl}" target="_blank" rel="noopener">打开 GitHub 仓库</a>` : ""}
              <br><a href="${reviewEscape(record.source_url)}" target="_blank" rel="noopener">查看上游 JS 文件</a>
            </div>
          </div>
          <span class="review-status ${statusClass}">
            ${reviewLabels[status]}
          </span>
        </div>
        <div class="review-stages">${stagesHtml}</div>
        <div class="review-hash">
          SHA256：${reviewEscape(record.content_sha256 || "未知")}
        </div>
      </article>
    `;
  }).join("");
}

function renderReview() {
  renderReviewStats();
  renderReviewCards();
}

function resetLaterStages(record, changedIndex) {
  for (let i = changedIndex + 1; i < reviewStages.length; i++) {
    const stage = reviewStages[i];
    const item = record.review[stage.id];

    item.status = stage.initial;
    item.reviewer = null;
    item.reviewed_at = null;
    item.notes = "";
  }
}

function handleReviewChange(event) {
  const element = event.target;
  const sourceId = element.dataset.sourceId;

  if (!sourceId) return;

  const record = reviewArchive.records[sourceId];
  if (!record) return;

  const statusStage = element.dataset.stageStatus;
  const reviewerStage = element.dataset.stageReviewer;
  const notesStage = element.dataset.stageNotes;

  const stageId = statusStage || reviewerStage || notesStage;
  const stageIndex = reviewStages.findIndex(stage => stage.id === stageId);

  if (stageIndex < 0 || !reviewCanEdit(record, stageIndex)) return;

  const item = record.review[stageId];

  if (statusStage) {
    const stage = reviewStages[stageIndex];
    const newStatus = element.value;

    if (!stage.options.includes(newStatus)) return;

    item.status = newStatus;
    item.reviewed_at = reviewTimestamp();

    if (newStatus !== "PASS") {
      resetLaterStages(record, stageIndex);
    }
  }

  if (reviewerStage) {
    item.reviewer = element.value.trim() || null;
  }

  if (notesStage) {
    item.notes = element.value;
  }

  record.status = reviewOverallStatus(record);
  record.updated_at = reviewTimestamp();

  if (statusStage) renderReview();
}

function exportReviewArchive() {
  if (!reviewArchive) return;

  Object.values(reviewArchive.records).forEach(record => {
    record.status = reviewOverallStatus(record);
  });

  reviewArchive.updated_at = reviewTimestamp();

  const content = JSON.stringify(reviewArchive, null, 2);
  const blob = new Blob([content], {
    type: "application/json;charset=utf-8"
  });

  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");

  link.href = url;
  link.download = "review_records.json";
  document.body.appendChild(link);
  link.click();
  link.remove();

  setTimeout(() => URL.revokeObjectURL(url), 1000);

  document.querySelector("#review-message").textContent =
    "审核档案已导出。请将下载的 JSON 文件替换仓库中的 web/data/review_records.json，再提交到 GitHub。";
}

function initReviewEvents() {
  const container = document.querySelector("#review-cards");

  container.addEventListener("change", handleReviewChange);
  container.addEventListener("input", event => {
    if (
      event.target.matches("[data-stage-reviewer]") ||
      event.target.matches("[data-stage-notes]")
    ) {
      handleReviewChange(event);
    }
  });

  document.querySelector("#review-search")
    .addEventListener("input", renderReviewCards);

  document.querySelector("#review-filter")
    .addEventListener("change", renderReviewCards);

  document.querySelector("#export-review")
    .addEventListener("click", exportReviewArchive);
}

async function initReview() {
  try {
    await loadReviewArchive();
    initReviewEvents();
    renderReview();
  } catch (error) {
    document.querySelector("#review-cards").innerHTML =
      `<div class="review-empty">审核档案加载失败：${reviewEscape(error.message)}</div>`;
  }
}

initReview();
