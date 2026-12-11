const $ = (s) => document.querySelector(s);
let items = [];
const names = {kw:"酷我音乐",kg:"酷狗音乐",tx:"QQ音乐",wy:"网易云音乐",mg:"咪咕音乐",local:"本地音乐",qs:"汽水音乐",bili:"哔哩哔哩",ytb:"YouTube",xm:"喜马拉雅"};
function esc(v=""){return String(v).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));}
function render(){
  const q=$("#search").value.trim().toLowerCase(), p=$("#platform").value, st=$("#status").value;
  const filtered=items.filter(x=>{
    const hay=[x.name,x.id,x.author,x.version,...(x.platforms||[]).map(y=>y.name)].join(" ").toLowerCase();
    return (!q||hay.includes(q))&&(!p||(x.platforms||[]).some(y=>y.id===p))&&(!st||x.platform_detection===st);
  });
  $("#cards").innerHTML=filtered.length?filtered.map(x=>{
    const ps=(x.platforms||[]).map(y=>`<span class="platform ${y.class==="extended"?"ext":""}">${esc(y.name)}${y.class==="extended"?" · 扩展标识":""}</span>`).join("");
    const importLink=x.import_url?`<a href="${esc(x.import_url)}" target="_blank" rel="noopener">打开导入链接</a>`:"";
    const copy=x.import_url?`<button data-copy="${esc(x.import_url)}">复制导入链接</button>`:"";
    return `<article class="card"><div class="card-head"><div><h3>${esc(x.name)}</h3><div class="meta">ID：${esc(x.id)} · 版本：${esc(x.version)} · 作者：${esc(x.author)}</div></div><span class="pill ${x.platform_detection==="identified"?"":"warn"}">${x.platform_detection==="identified"?"已识别平台":"待人工识别"}</span></div><div class="platforms">${ps||'<span class="empty">暂未从静态代码中识别平台（可能经过混淆或动态生成）</span>'}</div><div class="actions">${importLink}${copy}${x.upstream_url?`<a href="${esc(x.upstream_url)}" target="_blank" rel="noopener">上游原始文件</a>`:""}</div><div class="small">静态证据：${esc((x.platform_evidence||[]).join("、")||"无")}。尚未执行脚本，也未实测 Coda 导入或播放。</div></article>`;
  }).join(""):'<div class="empty-list">没有符合条件的音源。</div>';
  document.querySelectorAll("[data-copy]").forEach(b=>b.addEventListener("click",async()=>{try{await navigator.clipboard.writeText(b.dataset.copy);b.textContent="已复制";}catch{b.textContent="复制失败，请手动打开链接";}}));
}
async function init(){
  try{
    const r=await fetch("./data/catalog.json",{cache:"no-store"});
    if(!r.ok)throw new Error("目录文件不存在");
    const data=await r.json();items=data.items||[];
    $("#total").textContent=items.length;
    $("#identified").textContent=data.summary?.platform_identified??"—";
    $("#tested").textContent=data.summary?.tested??0;
    $("#updated").textContent="目录更新："+(data.generated_at_utc||"未知");
    const set=new Map();items.forEach(x=>(x.platforms||[]).forEach(p=>set.set(p.id,p.name)));
    [...set].sort((a,b)=>a[1].localeCompare(b[1],"zh-CN")).forEach(([id,name])=>$("#platform").insertAdjacentHTML("beforeend",`<option value="${esc(id)}">${esc(name)}</option>`));
    render();
  }catch(e){$("#cards").innerHTML=`<div class="empty-list">无法加载目录：${esc(e.message)}。请先运行 scripts/build_catalog.py 生成 web/data/catalog.json。</div>`;$("#updated").textContent="目录尚未生成";}
}
["search","platform","status"].forEach(id=>$("#"+id).addEventListener(id==="search"?"input":"change",render));
init();