import { metrics, label, stamp, compareMovies } from "./movies.js";
import { compareMusic, readJSON, snapshot, detect, musicRow } from "./music.js";

const $ = (s) => document.querySelector(s),
  body = document.body,
  labels = ["单元仓", "多元仓", "本地包", "影视网站", "直播源"];
const paths = [
  "M3 7l9-5 9 5v10l-9 5-9-5zM3 7l9 5 9-5M12 12v10",
  "M2 7l10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5",
  "M2 6h7l2 3h11v11H2z",
  "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M3 12h18M12 3q-8 9 0 18 8-9 0-18",
  "M5 5q-6 7 0 14M8 8q-3 4 0 8M19 5q6 7 0 14M16 8q3 4 0 8M14 12a2 2 0 1 1-4 0 2 2 0 1 1 4 0",
  "M9 18V5l12-3v13M9 9l12-3M9 18a3 2 0 1 1-6 0 3 2 0 1 1 6 0M21 15a3 2 0 1 1-6 0 3 2 0 1 1 6 0",
  "M2 4h20v16H2zM7 4v16M17 4v16M2 12h20M2 8h5m10 0h5M2 16h5m10 0h5",
  "M12 6l-6 6 6 6M19 6l-6 6 6 6",
  "M3 6h18M3 12h18M3 18h18",
  "M3 7h5m4 0h9M3 17h10m4 0h4M12 7a2 2 0 1 1-4 0 2 2 0 1 1 4 0M17 17a2 2 0 1 1-4 0 2 2 0 1 1 4 0",
  "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0M15 15l6 6",
  "M8 8h13v13H8zM16 5V3H3v13h2",
  "M6 6l12 12M18 6L6 18",
];
function icon(n) {
  return (
    '<svg aria-hidden="true" viewBox="0 0 24 24"><path d="' +
    paths[n] +
    '"/></svg>'
  );
}
document
  .querySelectorAll("[data-icon]")
  .forEach((b) => b.insertAdjacentHTML("afterbegin", icon(b.dataset.icon)));
const cv = $("canvas"),
  ctx = cv.getContext("2d"),
  settings = $("dialog"),
  defaults = {
    bg: "#081310",
    speed: matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 55,
  };
let opts = { ...defaults },
  tick = 0,
  frame = 0,
  last = 0,
  aim = 0,
  mouse = 0;
try {
  const saved = JSON.parse(localStorage.getItem("lumos-v2"));
  if (/^#[0-9a-f]{6}$/i.test(saved?.bg)) opts.bg = saved.bg;
  if (Number.isFinite(saved?.speed))
    opts.speed = Math.max(0, Math.min(100, saved.speed));
  opts.mini = saved?.mini === true;
} catch {}
function wave(now = 0) {
  if (opts.speed) frame = requestAnimationFrame(wave);
  if (now && now - last < 32) return;
  tick += Math.min(80, now - last) * opts.speed * 0.000012;
  last = now;
  const w = cv.clientWidth,
    h = cv.clientHeight,
    d = Math.min(2, devicePixelRatio);
  if (cv.width !== Math.round(w * d) || cv.height !== Math.round(h * d)) {
    cv.width = Math.round(w * d);
    cv.height = Math.round(h * d);
  }
  ctx.setTransform(d, 0, 0, d, 0, 0);
  ctx.clearRect(0, 0, w, h);
  mouse += (aim - mouse) * 0.06;
  for (let j = 0; j < 46; j++) {
    let k = j / 45;
    ctx.beginPath();
    for (let x = 0; x < w + 4; x += 4) {
      let u = x / w,
        y =
          h *
          (0.51 +
            0.19 * Math.sin(u * 8 + tick + k * 3) +
            0.14 * Math.cos(u * 14 - tick * 0.76 + k * 2) +
            0.22 * (k - 0.5) +
            mouse * u);
      ctx.lineTo(x, y);
    }
    ctx.strokeStyle =
      "rgba(" +
      (j % 7 ? "72,251,177," : "199,255,231,") +
      (0.12 + 0.48 * k * k) +
      ")";
    ctx.lineWidth = j % 7 ? 0.8 : 1.25;
    ctx.stroke();
  }
  for (let i = 0; i < 64; i++) {
    ctx.fillStyle = "#aaffd899";
    ctx.fillRect(
      (i * 71.7 + tick * 14) % w,
      (i * 31.8 + Math.sin(i + tick) * 9 + h) % h,
      1.6,
      1.6,
    );
  }
}
$("section").onpointermove = (e) => {
  if (opts.speed) aim = (e.offsetY / cv.clientHeight - 0.5) * 0.19;
};
$("section").onpointerleave = () => (aim = 0);
function refresh() {
  cancelAnimationFrame(frame);
  last = performance.now();
  wave(last + 33);
}
window.onresize = refresh;
new ResizeObserver(refresh).observe(cv);
function apply() {
  body.classList.toggle("mini", !!opts.mini);
  $("#fold").setAttribute("aria-expanded", String(!opts.mini));
  $("#fold").setAttribute("aria-label", opts.mini ? "展开导航" : "折叠导航");
  $("#bg").value = opts.bg;
  $("#speed").value = opts.speed;
  $("output").textContent = opts.speed + "%";
  let [r, g, b] = opts.bg
    .slice(1)
    .match(/../g)
    .map((x) => parseInt(x, 16));
  body.classList.toggle("light", r * 0.299 + g * 0.587 + b * 0.114 > 136);
  body.classList.toggle("still", !opts.speed);
  body.style.setProperty("--bg", opts.bg);
  document
    .querySelectorAll("#swatches button")
    .forEach((n) => n.classList.toggle("on", n.value === opts.bg));
  try {
    localStorage.setItem("lumos-v2", JSON.stringify(opts));
  } catch {
    $("#save").textContent = "当前浏览器限制存储，设置仅本次有效";
  }
  refresh();
}
for (const [name, color] of Object.entries({
  深林夜色: "#081310",
  极夜蓝: "#0c1526",
  薄荷晨雾: "#e2f4ec",
  云白: "#f5f7fa",
})) {
  const b = document.createElement("button");
  b.value = color;
  b.innerHTML = '<b style="background:' + color + '"></b>' + name;
  b.onclick = () => {
    opts.bg = color;
    apply();
  };
  $("#swatches").append(b);
}
$("#bg").oninput = (e) => {
  opts.bg = e.target.value;
  apply();
};
$("#speed").oninput = (e) => {
  opts.speed = +e.target.value;
  apply();
};
$("#reset").onclick = () => {
  opts = { ...defaults };
  apply();
};
$("#look").onclick = () => settings.showModal();
$("#done").onclick = $("#close").onclick = () => settings.close();
apply();
let audioMode = false, aiMode = false, vpnMode = false,
  index = 0;

function el(tag, parent, value) {
  let n = document.createElement(tag);
  parent.append(n);
  n.textContent = value || "";
  return n;
}
const categories = ["single", "multi", "local", "site", "live"];
const formats = [
  "JSON · 单元仓",
  "JSON · 多元仓",
  "本地包",
  "影视网站",
  "M3U · 直播源",
];
let songs = [],
  movies = [],
  musicInfo = "读取目录中",
  movieInfo = "正在读取影视资源";
let checking = false,
  firstCheck = true;

function card(r, i) {
  const a = el("article", $(r.warn ? "#risk" : "#grid"));
  a.dataset.resourceId = r.id;
  a.style.animationDelay = Math.min(i * 45, 250) + "ms";
  a.onpointermove = (e) => {
    if (!opts.speed) return;
    const rect = a.getBoundingClientRect();
    a.style.setProperty("--x", e.clientX - rect.left + "px");
    a.style.setProperty("--y", e.clientY - rect.top + "px");
  };
  const d = el("div", a);
  d.className = "row";
  el("i", d).innerHTML = icon(audioMode ? 5 : index);
  const name = el("div", d);
  el("h3", name, r.name);
  const mainland = { direct: "大陆直连", partial: "大陆部分可用", unverified: "大陆待验证", proxy: "代理可达", overseas: "仅境外检测", failed: "大陆直连失败" };
  const info = audioMode ? ["LX MUSIC"] : [formats[index], mainland[r.mainlandStatus] || "大陆待验证"];
  if (audioMode && r.ms != null) info.push(r.via + " " + r.ms + " ms");
  if (r.review) info.push("安全待复核");
  el("small", name, info.join(" · "));
  if (!audioMode && r.compatibility?.length) {
    const tags = el("small", name, ""); tags.className = "compat-tags";
    const labels = [...new Set(r.compatibility.map(x => x.client))];
    tags.textContent = labels.slice(0, 3).join(" · ") + (labels.length > 3 ? " +" + (labels.length - 3) : "");
    tags.title = r.compatibility.map(x => `${x.client} · ${x.platform} · ${x.status}`).join("\n");
  }
  const state = el("span", d, audioMode ? r.status : label(r));
  state.className =
    "state " +
    (r.warn ||
    r.review ||
    r.order === 4 ||
    r.status === "failed" ||
    r.status === "partial"
      ? "warn"
      : r.order > 0 || r.status === "unknown"
        ? "idle"
        : "");
  state.title = r.reason || "";
  if (audioMode && r.warn) {
    el("small", a, "静态检测发现高风险，已停用导入。");
    return;
  }
  if (!audioMode) metrics(a, r);
  if (!r.url) return;
  const configs = (r.lines || []).filter((x) => x.isConfig);
  if (configs.length) {
    const chooser = el("details", a);
    chooser.dataset.testid = "line-picker";
    const summary = el("summary", chooser, "线路（" + configs.length + "） · 当前：" + (configs.find(x => x.url === r.url)?.label || configs[0].label));
    const select = el("select", chooser);
    for (const line of configs) select.append(new Option(line.label, line.url));
    select.value = r.url;
    select.dataset.testid = "line-select";
    select.onchange = () => { r.url = select.value; summary.textContent = "线路（" + configs.length + "） · 当前：" + (configs.find(x => x.url === select.value)?.label || ""); if (input) input.value = select.value; };
  }
  const link = el("div", a);
  link.className = "link row";
  if (r.delivery === "upstream") {
    const anchor = el("a", link, "前往上游 ↗");
    anchor.href = r.url;
    anchor.target = "_blank";
    anchor.rel = "noopener noreferrer";
    return;
  }
  const input = el("input", link);
  input.readOnly = true;
  input.value = input.title = r.url;
  input.setAttribute("aria-label", r.name + " 链接");
  input.onclick = () => input.select();
  const button = el("button", link);
  button.className = "action";
  const reset = () => (button.innerHTML = icon(11) + "复制");
  reset();
  button.onclick = async () => {
    try {
      await navigator.clipboard.writeText(input.value);
      button.textContent = "✓ 已复制";
    } catch {
      input.focus();
      input.select();
      button.textContent = "请手动复制";
    }
    setTimeout(reset, 1600);
  };
}

function draw() {
  if (aiMode) return drawAi();
  if (vpnMode) return drawVpn();
  const query = $("#q").value.trim().toLowerCase();
  const pool = audioMode
    ? songs
    : movies.filter((r) => r.category === categories[index]);
  const filter = $("#movie-filter").value;
  const platform = $("#movie-platform").value;
  const client = $("#movie-client").value;
  const rows = pool.filter(
    (r) =>
      (audioMode || filter === "all" || r.status === filter) &&
      (audioMode || platform === "all" || (r.compatibility || []).some(x => x.platform === platform)) &&
      (audioMode || client === "all" || (r.compatibility || []).some(x => x.client === client)) &&
      (r.name.toLowerCase().includes(query) ||
        (!audioMode && r.source?.toLowerCase().includes(query))),
  );
  if (!audioMode) rows.sort(compareMovies($("#movie-sort").value));
  if (audioMode) rows.sort(compareMusic($("#sort").value));
  $("#grid").replaceChildren();
  $("#risk").replaceChildren();
  const count = rows.filter((r) => r.warn).length;
  $("main > div > details").hidden = !count;
  $("main > div > details > summary").textContent =
    "⚠　" +
    (audioMode ? "高风险音源" : "疑似异常流量资源") +
    "（" +
    count +
    "）";
  $(".title").textContent = audioMode ? "音源列表" : labels[index];
  el("small", $(".title"), String(rows.length - count));
  el("span", $(".title"), audioMode ? musicInfo : movieInfo);
  $("#desc").textContent = audioMode
    ? songs.length + " 个音源　/　LX Music"
    : "5 个分类　/　" + movies.length + " 个资源";
  if (!audioMode)
    document.querySelectorAll("#tabs button").forEach((b, i) => {
      const num = movies.filter((r) => r.category === categories[i]).length;
      let tag = b.querySelector(".total");
      if (!tag) {
        tag = el("small", b);
        tag.className = "total";
      }
      tag.textContent = num;
    });
  if (rows.length === count) {
    const empty = el("div", $("#grid"));
    const filtering = query || (!audioMode && filter !== "all");
    empty.className = "empty";
    el("i", empty).innerHTML = icon(audioMode ? 5 : index);
    el(
      "strong",
      empty,
      count
        ? "匹配项在下方风险分组中"
        : filtering
          ? "没有匹配的资源"
          : audioMode
            ? musicInfo
            : (movieInfo.startsWith("更新") ? "" : movieInfo) ||
              "暂无" + labels[index] + "资源",
    );
    if (filtering)
      el("button", empty, "清除搜索").onclick = () => {
        $("#q").value = "";
        $("#movie-filter").value = "all";
        draw();
      };
    else if (!audioMode && movieInfo.includes("失败"))
      el("button", empty, "重试").onclick = loadMovies;
    else if (
      !count &&
      !audioMode &&
      (!movieInfo || movieInfo.startsWith("更新"))
    )
      el("small", empty, "收录后将在这里显示");
  }
  rows.forEach(card);
}
import { drawVpn, loadVpn } from "./vpn-panel.js";
let aiItems = [];
async function drawAi() {
  const q = $("#ai-q").value.trim().toLowerCase(), c = $("#ai-cat").value, s = $("#ai-status").value, rgn = $("#ai-region").value;
  const rows = aiItems.filter(x => (!c || x.category === c) && (!s || x.status === s) && (!rgn || x.region_scope === rgn) && (!window.aiKind || x.category === window.aiKind || x.benefit_type === window.aiKind) && Object.values(x).join(" ").toLowerCase().includes(q));
  $("#ai-cards").replaceChildren();
  rows.forEach(x => {
    const a = el("article", $("#ai-cards"));
    const fav = JSON.parse(localStorage.getItem("lumos-ai-favorites") || "[]"), claimed = JSON.parse(localStorage.getItem("lumos-ai-claimed") || "[]");
    const cm={cloud:"云服务赠金",coding:"AI编程",api:"免费API",agent:"AI智能体",gpu:"免费GPU",image_video:"图片视频"}, sm={official_confirmed:"官方确认",official_free_plan:"官方免费计划",community_lead:"社区线索",pending_review:"待核实",paid_required:"需要付费",invite_required:"邀请奖励",region_limited:"地区受限",expired:"已结束"};
    const row = el("div", a);
    row.className = "row";
    el("strong", row, x.display_name);
    el("span", row, sm[x.status] || x.status).className = "state";
    el("small", a, [x.english_name || "", cm[x.category] || x.category, x.benefit_type].join(" · "));
    el("h3", a, x.quota_value || "额度以官方页面为准");
    el("p", a, x.description);
    el("small", a, "地区：" + x.region_scope + "　核验：" + x.checked_at);
    const links = el("div", a);
    links.className = "link row";
    for (const [url,label] of [[x.official_url,"官方入口 ↗"],[x.rules_url,"规则 ↗"]]) {
      if (!url || !URL.canParse(url)) continue;
      const u = new URL(url);
      if (u.protocol !== "https:" || u.username || u.password) continue;
      Object.assign(el("a", links, label), {href:u.href,target:"_blank",rel:"noopener noreferrer"});
    }
    el("button",links,fav.includes(x.id) ? "★ 已收藏" : "☆ 收藏").dataset.aiFav=x.id;
    el("button",links,claimed.includes(x.id) ? "✓ 已领取" : "标记已领取").dataset.aiClaimed=x.id;
  });
  $(".title").textContent = "AI 福利中心";
  $("#desc").textContent = rows.length + " 条福利记录　/　全球公开资料";
}
async function loadAi() {
  try {
    if (!document.querySelector(".ai-banner")) {
      const panel=$("#ai-panel"), banner=document.createElement("div"); banner.className="ai-banner"; banner.innerHTML="<span>✦ LUMOS AI BENEFITS</span><h2>全球 AI 福利中心</h2><p>公开可核验的注册赠送、免费额度、开发工具与算力福利。</p>"; panel.prepend(banner);
      const nav=document.createElement("nav"); nav.id="ai-nav"; ["全部福利","注册赠送","邀请奖励","免费API","免费GPU","AI编程","AI智能体","图片视频","云服务赠金"].forEach(x=>{const b=document.createElement("button");b.textContent=x;nav.append(b)}); banner.after(nav);
      nav.onclick=e=>{if(e.target.tagName==="BUTTON"){const m={"全部福利":"","注册赠送":"signup","邀请奖励":"invite","免费API":"api","免费GPU":"gpu","AI编程":"coding","AI智能体":"agent","图片视频":"image_video","云服务赠金":"cloud"};window.aiKind=m[e.target.textContent];drawAi();}};
    }
    const d = await (await fetch("/api/ai-benefits?limit=50")).json();
    aiItems = d.items || [];
    for(const key of ["#ai-cat","#ai-status"]) $(key).length=1;
    for (const x of new Set(aiItems.map(x => x.category))) $("#ai-cat").append(new Option(x, x));
    for (const x of new Set(aiItems.map(x => x.status))) $("#ai-status").append(new Option(x, x));
    drawAi();
  } catch { $("#ai-cards").textContent = "AI 福利数据暂时不可用"; }
}

async function loadMovies() {
  movieInfo = "正在读取影视资源";
  if (!audioMode) draw();
  try {
    const data = await readJSON("/api/movies");
    movies = data.items;
    movieInfo = data.updated
      ? "更新 " + stamp(data.updated) + " · 北京时间"
      : "";
  } catch {
    movieInfo = "影视资源读取失败";
  }
  if (!audioMode) draw();
}

async function checkMusic() {
  if (checking) return;
  checking = $("#check").disabled = true;
  musicInfo = "正在检测";
  if (audioMode) draw();
  try {
    const data = await detect((p) => {
      musicInfo = "检测中 " + p.processed_sources + "/" + p.total_sources;
      if (audioMode) $(".title span").textContent = musicInfo;
    });
    songs = data.items.map((item) => musicRow(item, item.availability));
    musicInfo =
      "最近检测 " + new Date(data.checked_at).toLocaleTimeString("zh-CN");
  } catch (e) {
    musicInfo = e.message.includes("冷却")
      ? e.message
      : "检测失败，保留上次结果";
  } finally {
    checking = $("#check").disabled = false;
    if (audioMode) draw();
  }
}

async function startMusic() {
  try {
    songs = await snapshot();
    musicInfo = "目录快照";
  } catch {
    musicInfo = "目录读取失败";
  }
  await checkMusic();
}

function show(m, k = 0) {
  body.classList.remove("vpn-mode");
  $(".title").hidden=false;$("#desc").hidden=false;$("#q").hidden=false;$("#tabs").hidden=false;$("footer").hidden=false;
  vpnMode=false; $("#vpn")?.classList.remove("on"); $("#vpn-panel")?.remove(); if($("#ai-panel")) $("#ai-panel").hidden=true;
  aiMode = false;
  $("#ai").className = "";
  $("#ai-panel").hidden = true;
  $("#grid").hidden = false;
  audioMode = m;
  index = k;
  body.classList.remove("open");
  $("#q").value = "";
  $("main > div > details").open = false;
  $("#music").setAttribute("aria-pressed", String(m));
  $("#film").setAttribute("aria-pressed", String(!m));
  $("#music").className = m ? "on" : "";
  $("#film").className = m ? "" : "on";
  $("h1").textContent = m ? "音乐中心" : "影视中心";
  $("#crumb").textContent = "/　" + $("h1").textContent;
  $(".eyebrow").textContent = m ? "MUSIC LIBRARY" : "MEDIA LIBRARY";
  $("footer").textContent = m
    ? "检测仅验证链接、脚本结构与静态风险，不代表实际播放能力。"
    : "仅作静态分析，未验证实际播放。下载类资源请前往上游获取。";
  $("#tools").hidden = !m;
  $("#movie-tools").hidden = m;
  $("#movie-filter").value = "all";
  $("#tabs").replaceChildren();
  (m ? ["全部音源"] : labels).forEach((l, i) => {
    const b = el("button", $("#tabs"));
    b.innerHTML = icon(m ? 5 : i) + l;
    b.className = m || i === k ? "on" : "";
    b.setAttribute("aria-pressed", !!b.className);
    b.onclick = () => show(m, i);
    if (b.className)
      $("#tabs").scrollLeft = b.offsetLeft - $("#tabs").offsetLeft - 80;
  });
  draw();
  if (m && firstCheck) {
    firstCheck = false;
    $("#check").disabled = true;
    startMusic();
  }
}
$("#sort").onchange = draw;
$("#movie-filter").onchange = $("#movie-sort").onchange = $("#movie-platform").onchange = draw;
$("#movie-client").onchange = draw;
$("#movie-platform").addEventListener("change", () => {
  const p = $("#movie-platform").value;
  const clients = [...new Map(movies.flatMap(r => r.compatibility || []).filter(x => p === "all" || x.platform === p).map(x => [x.client, x])).values()];
  $("#movie-client").replaceChildren(new Option("全部播放器", "all"), ...clients.map(x => new Option(x.client, x.client)));
  localStorage.setItem("lumos-movie-platform", p); draw();
});
$("#check").onclick = checkMusic;

$("#music").onclick = () => show(true);
$("#film").onclick = () => show(false);
$("#ai").onclick = () => {
  body.classList.remove("open");
  body.classList.remove("vpn-mode");
  vpnMode = false;
  $("#vpn").classList.remove("on");
  $("#vpn-panel")?.remove();
  aiMode = true; audioMode = false;
  $("#ai").className = "on"; $("#music").className = ""; $("#film").className = "";
  $("#tabs").replaceChildren(); $("#tools").hidden = true; $("#movie-tools").hidden = true;
  $("#grid").hidden = true; $("#ai-panel").hidden = false;
  $("h1").textContent = "AI 福利中心"; $("#crumb").textContent = "/　AI 福利中心";
  $(".eyebrow").textContent = "AI BENEFITS";
  loadAi();
};
$("#vpn").onclick=()=>{body.classList.remove("open"); body.classList.add("vpn-mode");
  $("#ai-panel").hidden=true;
  $("#desc").textContent="发现免费权益，也可以比较长期使用的 VPN 与机场服务";
  vpnMode=true;aiMode=false;audioMode=false;$("#vpn").className="on";$("#ai").className="";$("#music").className="";$("#film").className="";$("#tabs").replaceChildren();$("#tools").hidden=true;$("#movie-tools").hidden=true;$("#grid").hidden=true;$("h1").textContent="VPN 与机场中心";$("#crumb").textContent="/　VPN 与机场中心";$(".eyebrow").textContent="LUMOS NETWORK CENTER";loadVpn();};
for (const id of ["ai-q", "ai-cat", "ai-status", "ai-region"]) {
  $("#" + id).oninput = drawAi;
  $("#" + id).onchange = drawAi;
}
$("#ai-clear").onclick = () => { window.aiKind=""; ["ai-q","ai-cat","ai-status","ai-region"].forEach(id => $("#" + id).value = ""); drawAi(); };
$("#ai-cards").onclick = e => { const b=e.target, id=b.dataset.aiFav || b.dataset.aiClaimed; if(!id) return; const key=b.dataset.aiFav ? "lumos-ai-favorites" : "lumos-ai-claimed"; const a=JSON.parse(localStorage.getItem(key)||"[]"); const i=a.indexOf(id); i<0?a.push(id):a.splice(i,1); localStorage.setItem(key,JSON.stringify(a)); drawAi(); };
$("#q").oninput = draw;
$("#fold").onclick = () => {
  opts.mini = body.classList.toggle("mini");
  apply();
};
$("#menu").onclick = () => body.classList.add("open");
$("#shade").onclick = () => body.classList.remove("open");
window.onkeydown = (e) => {
  if (e.key === "Escape") $("#shade").click();
  if (e.key === "/" && !settings.open && e.target !== $("#q")) {
    e.preventDefault();
    $("#q").focus();
  }
};
show(false);

loadMovies();
