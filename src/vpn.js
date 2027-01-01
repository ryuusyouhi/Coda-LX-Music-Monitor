import { selectServices } from "../web/vpn-metrics.js";

const clients = ["Clash","Mihomo","Clash Verge Rev","Clash Party","Shadowrocket","sing-box","Surge","Stash","Quantumult X","v2rayN","v2rayNG","NekoBox","WireGuard","OpenVPN","官方专用 App"];
const parse = value => { try { return JSON.parse(value); } catch { return []; } };
const round = n => Math.round(n*100)/100;
export function age(date, today=new Date()) {
  if(!date) return null;
  const [y,m,d]=date.split("-").map(Number);
  const months=(today.getUTCFullYear()-y)*12+today.getUTCMonth()+1-m-Number(!!d&&today.getUTCDate()<d);
  return months>=0 ? months : null;
}
export function summarize(checks,days,kind,time=Date.now()) {
  const rows=checks.filter(x=>x.kind===kind && Date.parse(x.checked_at)>=time-days*86400000 && Date.parse(x.checked_at)<=time &&
    (kind!=="connection" || x.authorization_ref) && !["non-public DNS","robots","budget","invalid or blocked"].includes(x.failure));
  const successes=rows.filter(x=>x.success).length;
  const lat=rows.filter(x=>x.success&&x.latency_ms!=null);
  const enough=rows.length>=10 && new Set(rows.map(x=>x.checked_at.slice(0,10))).size>=3;
  return {samples:rows.length,successes,failures:rows.length-successes,rate:enough?round(successes*100/rows.length):null,
    avg_ms:lat.length?round(lat.reduce((s,x)=>s+x.latency_ms,0)/lat.length):null};
}
export function enrich(x,plans,compat,checks) {
  const month=plans.filter(p=>p.cycle==="month"&&p.amount>0)
    .sort((a,b)=>(a.cny??Infinity)-(b.cny??Infinity)||a.amount-b.amount)[0];
  const months=age(x.started);
  const stats={};
  for(const k of ["website","api","connection"]) stats[k]={week:summarize(checks,7,k),month:summarize(checks,30,k)};
  const rate=stats.connection.month.rate;
  const cost=month?.cny??null,gb=month?.traffic_gb??null;
  const value=cost>0 && gb>0 && !month.unlimited ? gb/cost : null;
  const score=rate==null||months==null||!value?null:round(rate*.5+Math.min(1,months/60)*25+Math.min(1,value/10)*25);
  const matrix=compat.slice();
  if(x.has_app===1) matrix.push({client:"官方专用 App",mode:"unknown",instructions:"有官方应用，第三方订阅导入未证实"});
  for(const client of clients) if(!matrix.some(c=>c.client===client)) matrix.push({client,mode:"unknown"});
  const direct=matrix.filter(c=>c.mode==="direct").map(c=>c.client);
  const extra=matrix.filter(c=>["manual","convert"].includes(c.mode)&&c.client!=="官方专用 App").map(c=>c.client+(c.mode==="manual"?"（需配置）":"（需转换）"));
  return {...x,protocols:parse(x.protocols),platforms:parse(x.platforms),import_methods:parse(x.formats||x.import_methods),
    min_monthly_price:month?({USD:"$",EUR:"€",CNY:"¥"}[month.currency]||month.currency)+month.amount+"/月":"未知",
    min_price_value:month?.amount??null,price_currency:month?.currency??null,plan_name:month?.name,price_cny:cost,
    traffic_gb:gb,unlimited:month?.unlimited,min_traffic:month?.unlimited?"不限量":gb!=null?gb+" GB":"未知",
    age_months:months,age_basis:x.age_basis||"unknown",operating_age:months==null?"未知":(x.age_basis==="earliest"?"至少 ":"")+Math.floor(months/12)+"年"+months%12+"个月",
    stability:rate==null?"未知":rate+"%",stats,score,gb_per_yuan:value?round(value):null,cost_per_100gb:value?round(100/value):null,
    direct_clients:direct,direct:direct.length?"✓ "+direct.join(" · "):"未知",extra:extra.length?"△ "+extra.join(" · "):"未知",
    dedicated_app:x.has_app,compatibility:matrix,plans:plans.map(p=>({...p,monthly_equivalent:p.cycle==="year"?round(p.amount/12):null}))};
}
function offer(r) {
  const tags=[r.service_type==="airport"?"机场节点":"独立 VPN",r.region||"地区未说明"];
  if(r.requires_card!=null) tags.push(r.requires_card?"需绑卡":"无需绑卡");
  if(r.new_only) tags.push("仅新用户");
  if(r.requires_payment) tags.push("需付费");
  const condition={signup:"需注册",invite:"需邀请",code:"需推荐码",payment_method:"需支付方式",discount:"仅折扣",education:"需教育资格",free:"免费"}[r.access];
  if(condition) tags.push(condition);
  return {...r,en:r.english_name,type:tags[0],tags,description:r.conditions,active:r.status==="active",
    validity:r.expires_at?"截至 "+r.expires_at.slice(0,10):"未注明截止日",rules_url:r.source,official_url:r.home};
}
export async function vpnServices(request,env) {
  if(request.method!=="GET") return new Response(null,{status:405,headers:{Allow:"GET"}});
  const u=new URL(request.url), params=u.searchParams,id=params.get("id"),db=env.MOVIES_DB;
  const all=async(sql,...args)=>(await db.prepare(sql).bind(...args).all()).results;
  const send=data=>Response.json(data,{headers:{"Cache-Control":"no-store"}});
  const missing=()=>Response.json({error:"NOT_FOUND"},{status:404});
  try {
    const benefits=(await all(`SELECT b.*,s.name,s.service_type,s.official_url home,p.english_name,r.access
      FROM vpn_benefits b JOIN vpn_services s ON b.service_id=s.id LEFT JOIN vpn_profiles p ON p.service_id=s.id
      LEFT JOIN vpn_requirements r ON b.id=r.benefit_id
      WHERE s.archived_at IS NULL AND b.status='active' AND b.archived_at IS NULL
      AND (b.starts_at IS NULL OR julianday(b.starts_at)<=julianday('now'))
      AND (b.expires_at IS NULL OR julianday(b.expires_at)>julianday('now')) ORDER BY b.first_seen DESC,b.id`)).map(offer);
    if(u.pathname==="/api/vpn-benefits") {
      if(id) {const item=benefits.find(x=>x.id===id);return item?send({item}):missing();}
      const items=benefits.filter(x=>(!params.get("category")||x.category===params.get("category")) &&
        [x.name,x.category,x.title,x.conditions,x.type].join(" ").toLowerCase().includes((params.get("q")||"").toLowerCase()));
      return send({items,count:items.length});
    }
    const [services,plans,matrix,checks]=await Promise.all([
      all(`SELECT s.*,p.english_name,p.started,p.domains,p.first_seen,p.free_plan,p.has_app,p.app_url,p.formats,
        p.protocols profile_protocols,p.platforms profile_platforms,p.non_expiring_pack,d.basis age_basis FROM vpn_services s LEFT JOIN vpn_profiles p
        ON s.id=p.service_id LEFT JOIN vpn_origin_dates d ON d.service_id=s.id WHERE s.archived_at IS NULL`),
      all("SELECT p.*,r.cny fx_rate,r.fetched_at fx_updated FROM vpn_plans p LEFT JOIN vpn_rates r ON r.day=p.fx_date AND r.currency=p.currency WHERE p.archived_at IS NULL"),all("SELECT * FROM vpn_compat"),
      all("SELECT * FROM vpn_checks WHERE julianday(checked_at)>=julianday('now','-30 days') ORDER BY checked_at DESC")
    ]);
    const items=services.filter(x=>!id||x.id===id).map(x=>{
      const own=r=>r.service_id===x.id;
      const out=enrich({...x,protocols:x.profile_protocols||x.protocols,platforms:x.profile_platforms||x.platforms},plans.filter(own),matrix.filter(own),checks.filter(own));
      out.campaign_url=benefits.find(own)?.campaign_url||x.campaign_url;
      return out;
    });
    if(id) {
      const item=items[0];
      if(!item) return missing();
      item.evidence=await all("SELECT * FROM vpn_evidence WHERE service_id=?",id);
      item.history=(await all("SELECT * FROM vpn_history WHERE service_id=? ORDER BY seq DESC",id)).map(h=>({...h,snapshot:parse(h.snapshot)}));
      item.checks=checks.filter(r=>r.service_id===id).map(({authorization_ref,...r})=>r);
      return send({item});
    }
    const selected=selectServices(items,params);
    return send({items:selected,count:selected.length,benefits});
  } catch(e) {
    console.error("VPN query failed",e.name);
    return Response.json({error:"VPN_UNAVAILABLE"},{status:503});
  }
}
