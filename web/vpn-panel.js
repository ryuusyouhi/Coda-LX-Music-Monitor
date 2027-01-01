import {selectServices,limits} from "./vpn-metrics.js";
const shell = `<div class="mainnav">
<button class="on" data-vpn-page="benefits">
<strong>VPN 福利中心</strong>
<span>限时免费 · 注册赠送 · 邀请奖励 · 推荐码优惠</span>
</button>
<button data-vpn-page="evaluate">
<strong>VPN / 机场服务评估</strong>
<span>价格 · 流量 · 稳定性 · 兼容性 · 存续时间</span>
</button>
</div>
<div id="vpn-benefits">
<div class="toolbar">
<input id="vpn-benefit-q" placeholder="搜索 VPN、机场、邀请码、试用…">
</div>
<div class="chips">
<button class="on">全部活动</button>
<button>注册赠送</button>
<button>邀请奖励</button>
<button>免费试用</button>
<button>推荐码优惠</button>
<button>限时免费</button>
<button>长期免费套餐</button>
<button>免费流量活动</button>
<button>教育福利</button>
</div>
<div class="meta">
<span>VPN 福利中心</span>
<span>以官方活动页面为准</span>
</div>
<div id="vpn-benefit-list" class="cards">
</div>
</div>
<div id="vpn-evaluate" hidden>
<div class="toolbar">
<input id="vpn-eval-q" placeholder="搜索 VPN、机场名称、协议、客户端…">
<button>最低月付</button>
<button>稳定性优先</button>
<button>存续时间最长</button>
<select aria-label="更多排序" id="vpn-sort"><option value="">更多排序</option><option value="traffic">套餐流量最大</option><option value="value">性价比最高</option><option value="score">综合评分</option><option value="updated">最近更新</option></select>
</div>
<div class="chips">
<button class="on">全部服务</button>
<button>VPN</button>
<button>机场节点</button>
<button>免费 VPN</button>
<button>Clash 可导入</button>
<button>Mihomo 可导入</button>
<button>Shadowrocket 可导入</button>
<button>有专用 App</button>
</div>
<details id="vpn-limits"><summary>价格、流量与运营区间 · 排序依据</summary>
<div class="toolbar"></div>
<p>按已核实的付费月价折算人民币，免费档、年付、一次性包不参与月价比较。有限流量按 GB/元排序，不限量不参与性价比排名，缺失值排末尾。</p>
<p>综合分 = 近 30 天授权连接成功率 × 50 分 + 运营月数 ÷ 60 × 25 分 + 每元 GB ÷ 10 × 25 分，后两项各封顶 25 分。至少 10 次、跨 3 个检测日，缺项不评分。</p>
</details>
<div class="meta">
<span>VPN / 机场服务评估</span>
<span>点击服务名称进入详情页</span>
</div>
<div id="vpn-list" class="rows">
</div>
</div>`;
const $ = selector => document.querySelector("#vpn-panel " + selector);
let services = [], offers = [];

function put(parent, tag, text = "", cls = "") {
  const node = document.createElement(tag);
  node.textContent = text ?? "—";
  node.className = cls;
  parent.append(node);
  return node;
}
function link(parent, label, url) {
  if (!/^https?:\/\//i.test(url)) return;
  const a = put(parent, "a", label);
  a.href = url;
  a.target = "_blank";
  a.rel = "noopener noreferrer";
}
function labels(value) {
  if (Array.isArray(value)) return value.join(" · ") || "—";
  try { return JSON.parse(value).join(" · ") || "—"; }
  catch { return value || "—"; }
}
function benefit(x, list) {
  const card = put(list,"div","","card");
  const top = put(card,"div","","top");
  put(top,"span",x.type+" · "+x.category);
  put(top,"span",x.validity,x.active ? "green" : "orange");
  put(card,"h2",x.name);
  put(card,"span",x.title || x.en,"en");
  put(put(card,"div",x.quota+" ","quota"),"small",x.unit);
  put(card,"p",x.description,"desc");
  const tags = put(card,"div","","tags");
  for (const t of x.tags) put(tags,"span",t,"tag");
  const links = put(card,"div","","links");
  link(links,x.entry || "官方入口 ↗",x.campaign_url || x.official_url);
  link(links,x.rules || "活动规则 ↗",x.rules_url);
}
const direct = x => x.direct ?? (x.requires_conversion === 0 ? labels(x.clients) : "—");
const type = x => /机场|airport|node/i.test(x.service_type) ? "机场节点" : "独立 VPN";
function service(x,list) {
  const row = put(list,"div","","vpn-row");
  const name = put(row,"div","","name");
  const button = put(name,"button",x.name+" ↗","vpn-name");
  button.dataset.vpnId = x.id;
  button.onclick = () => detail(x,button);
  put(name,"small",[x.english_name===x.name ? null : x.english_name,type(x)].filter(Boolean).join(" · "));
  if(x.free_plan) put(name,"small","含免费版");
  for (const [key,value] of [["最低月付",x.min_monthly_price],["对应流量",x.min_traffic],
    ["稳定性 / 存续",[x.stability,x.operating_age].map(v=>v??"—").join(" · ")]]) {
    const cell = put(row,"div","","cell");
    put(cell,"small",key);
    put(cell,"b",value);
    if(key==="最低月付" && x.price_cny!=null) put(cell,"small","约 ¥"+x.price_cny);
    if(key==="对应流量" && x.gb_per_yuan!=null) put(cell,"small",x.gb_per_yuan+" GB/元");
    if(key==="稳定性 / 存续" && $("#vpn-sort").value==="score") put(cell,"small",x.score==null?"暂无评分":x.score+" 分");
  }
  for (const [key,value,cls] of [
    ["协议 / 订阅格式",[labels(x.protocols),labels(x.import_methods)].filter(v=>v!=="—").join("\n") || "—",""],
    ["可直接导入",direct(x),"direct"],
    ["其他兼容",x.extra ?? (x.requires_conversion ? labels(x.clients)+"（需转换）" : "—"),"convert"]
  ]) {
    const block = put(row,"div","","compat");
    put(block,"strong",key);
    put(block,"span",value,value==="未知"?"":cls);
    if(cls==="convert") {
      put(block,"span","专用 App","app-label");
      put(block,"span",x.dedicated_app == null ? "—" : x.dedicated_app ? "有" : "无","app-value");
    }
  }
}
async function detail(item,button) {
  const page = $("#vpn-detail");
  const view = document.createElement("div");
  page.replaceChildren(view);
  $("#vpn-evaluate").hidden = true;
  page.hidden = false;
  const back = put(view,"button","← 返回服务列表");
  back.onclick = () => {
    page.hidden = true;
    $("#vpn-evaluate").hidden = false;
    button.focus();
  };
  put(view,"h2",item.name);
  page.scrollIntoView({block:"nearest"});
  try {
    const {item:x} = await (await fetch("/api/vpn-services?id="+encodeURIComponent(item.id))).json();
    if (!x) throw Error();
    service(x,view);
    const title = view.querySelector(".vpn-name");
    title.disabled = true;
    title.textContent = x.name;
    const links = put(view,"div","","links");
    link(links,"官方网站 ↗",x.official_url);
    link(links,"活动入口 ↗",x.campaign_url);
    if(x.evidence) {
      const line=(k,v)=>put(view,"p",k+"　"+(v??"未知"));
      line("资料核验",x.checked_at+" · 官方公开资料");
      line(x.age_basis==="earliest"?"最早公开记录（非开业日期）":"官方上线日期",x.started);
      if(x.longevity_evidence) link(view,"运营依据 ↗",x.longevity_evidence);
      line("支持平台",labels(x.platforms));
      line("综合评分",x.score??"暂无评分");
      if(x.cost_per_100gb!=null) line("每 100 GB 成本","约 ¥"+x.cost_per_100gb);
      put(view,"h2","已核实套餐");
      const describe=p=>[p.name,({month:"月付",year:"年付",quarter:"季付",one_time:"一次性",free:"免费",trial:"试用"})[p.cycle],
        p.amount?p.currency+" "+p.amount:"免费",p.unlimited?"不限量":p.traffic_gb!=null?p.traffic_gb+" GB":"流量未知",
        p.reset_period,p.speed,p.devices&&"设备数 "+p.devices,p.monthly_equivalent&&"折算每月 "+p.currency+" "+p.monthly_equivalent].filter(Boolean).join(" · ");
      for(const p of x.plans) line("套餐",describe(p));
      const fx=x.plans.find(p=>p.fx_source);
      if(fx) link(view,"参考汇率 "+fx.fx_date+"（非实时）↗",fx.fx_source);
      put(view,"h2","客户端与导入");
      for(const c of x.compatibility.filter(c=>c.mode!=="unknown")) line(c.client,({direct:"可直接导入",manual:"需配置",convert:"需转换",unsupported:"不支持"})[c.mode]+" · "+c.instructions);
      line("导入方式未知",x.compatibility.filter(c=>c.mode==="unknown").map(c=>c.client).join(" · "));
      put(view,"h2","可达性与连接稳定性");
      for(const [k,label] of Object.entries({website:"官网",api:"公开接口",connection:"授权连接"})){
        line(label,["week","month"].map(t=>{
          const y=x.stats[k][t];
          return (t==="week"?"7 天":"30 天")+" "+y.samples+" 次，成功 "+y.successes+"，失败 "+y.failures+"，"+(y.rate==null?"样本不足":y.rate+"%")+(y.avg_ms==null?"":"，均值 "+y.avg_ms+" ms");
        }).join(" / "));
      }
      line("提示","官网可达不代表节点可用。未授权连接不计分，访问策略拦截不计为服务故障。");
      const latest=x.checks[0];
      if(latest) line("最近尝试",latest.checked_at+" · "+({website:"官网",api:"公开接口",connection:"授权连接"})[latest.kind]+" · "+(latest.failure==="non-public DNS"?"解析结果非公网地址，已拦截":latest.failure || (latest.success?"成功":"未成功")));
      put(view,"h2","价格与套餐历史");
      for(const h of x.history.filter(h=>h.kind==="plans")) line(h.recorded_at.slice(0,10),describe(h.snapshot));
      put(view,"h2","证据来源");
      for(const e of x.evidence) link(put(view,"p"),e.summary+" ↗",e.url);
      return;
    }
    for(const [label,v] of [["支持平台",labels(x.platforms)],["核验状态",x.status],["证据来源",x.evidence_source],
      ["最近核验",x.checked_at],["价格历史",labels(x.price_history)],["套餐历史",labels(x.plan_history)],["存续依据",x.longevity_evidence]]) {
      put(view,"p",label+"　"+(v || "—"));
    }
  } catch { put(view,"p","详情读取失败"); }
}
function search(input) {
  const q = $(input).value.trim().toLowerCase();
  return x => JSON.stringify(Object.values(x)).toLowerCase().includes(q);
}
export function drawVpn() {
  const list = $("#vpn-list");
  if (!list) return;
  const cards = $("#vpn-benefit-list");
  cards.replaceChildren();
  const cat = $("#vpn-benefits .chips .on").textContent;
  for(const x of offers.filter(search("#vpn-benefit-q"))) {
    if(cat==="全部活动" || x.category===cat) benefit(x,cards);
  }
  if(!cards.children.length) put(cards,"p",offers.length?"没有匹配的活动。":"暂无公开福利记录，等待来源核实后再展示。");
  const filter = $("#vpn-evaluate .chips .on").textContent;
  const params=new URLSearchParams({q:$("#vpn-eval-q").value,
    sort:$("#vpn-sort").value || $("#vpn-evaluate .toolbar .on")?.textContent || "price"});
  if(filter==="VPN"||filter==="免费 VPN") params.set("type","vpn");
  if(filter==="机场节点") params.set("type","airport");
  if(filter==="免费 VPN") params.set("free","1");
  if(filter==="有专用 App") params.set("app","1");
  if(filter.endsWith(" 可导入")) params.set("client",filter.split(" ")[0]);
  for (const input of document.querySelectorAll("#vpn-limits input")) if(input.value) params.set(input.name,input.value);
  const rows=selectServices(services,params);
  list.replaceChildren();
  const head = put(list,"div","","vpn-row-header");
  head.id = "vpn-columns";
  for(const label of ["服务名称","最低月付","对应流量","稳定性 / 存续","协议 / 订阅格式","可直接导入","其他兼容 / 专用 App"]) put(head,"span",label);
  for(const x of rows) service(x,list);
  if (!rows.length) put(list,"p",services.length?"没有匹配的服务。":"暂无公开服务记录，等待来源核实后再展示。");
}
export async function loadVpn() {
  if (document.querySelector("#vpn-panel")) return;
  const panel = document.createElement("div");
  panel.id="vpn-panel";
  panel.innerHTML=shell;
  document.querySelector("#grid").before(panel);
  const page = put(panel,"div");
  page.id="vpn-detail";
  page.hidden=true;
  $("#vpn-evaluate .toolbar button").classList.add("on");
  limits.forEach((key,i)=>{
    const label=["参考价 ¥","月流量 GB","存续月数"][i];
    for (const bound of ["min","max"]) {
      const input=put($("#vpn-limits .toolbar"),"input");
      input.type="number"; input.min="0"; input.name=bound+"_"+key;
      input.placeholder=label+(bound==="min"?" 下限":" 上限");
      input.setAttribute("aria-label",input.placeholder);
    }
  });
  panel.oninput = () => {
    if($("#vpn-sort").value) $("#vpn-evaluate .toolbar button.on")?.classList.remove("on");
    drawVpn();
  };
  panel.onclick = event => {
    const b = event.target.closest(".mainnav button,.chips button,.toolbar button");
    if(!b) return;
    if(b.closest(".toolbar")) $("#vpn-sort").value="";
    b.parentElement.querySelector(".on")?.classList.remove("on");
    b.classList.add("on");
    if(b.dataset.vpnPage) {
      page.hidden=true;
      $("#vpn-benefits").hidden=b.dataset.vpnPage!=="benefits";
      $("#vpn-evaluate").hidden=b.dataset.vpnPage!=="evaluate";
    }
    drawVpn();
  };
  try {
    const response = await fetch("/api/vpn-services");
    if(!response.ok) throw Error();
    const data = await response.json();
    if(!panel.isConnected) return;
    services=data.items || [];
    offers=data.benefits || [];
    drawVpn();
  } catch {
    put(panel,"p","服务数据暂时无法读取。");
  }
}
