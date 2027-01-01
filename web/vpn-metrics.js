export const sorts = ["最低月付","稳定性优先","存续时间最长","套餐流量最大","性价比最高","综合评分","最近更新"];
export const limits = ["price","traffic","months"];
export function selectServices(items, params) {
  const q = (params.get("q") || "").trim().toLowerCase();
  const sort = sorts.indexOf(params.get("sort"));
  const key = ["price","stability","months","traffic","value","score","updated"][sort] || params.get("sort") || "price";
  function number(x,k) {
    switch(k) {
      case "price": return x.price_cny === undefined ? parseFloat(String(x.min_monthly_price).replace(/^[^0-9.]*/,"")) : x.price_cny;
      case "traffic": return x.unlimited ? Number.MAX_SAFE_INTEGER : x.traffic_gb;
      case "months": {
        if(x.age_months!=null) return x.age_months;
        const y=x.operating_age?.match(/(\d+)年/),m=x.operating_age?.match(/(\d+)个?月/);
        return y||m ? Number(y?.[1]||0)*12+Number(m?.[1]||0) : null;
      }
      case "stability": return parseFloat(x.stability);
      case "updated": return Date.parse(x.checked_at);
      case "value": return x.gb_per_yuan;
      case "score": return x.score;
    }
  }
  const rank = x => {
    const n=number(x,key);
    return Number.isFinite(n) ? (key==="price" ? n : -n) : Infinity;
  };
  return items.filter(x=>{
    if (q && ![x.name,x.english_name,x.service_type,x.direct,x.extra,x.protocols,x.import_methods,x.platforms,x.clients,x.plan_name,x.service_type==="airport"?"机场节点":"独立 VPN"].join(" ").toLowerCase().includes(q)) return false;
    if (params.get("type") && params.get("type")!==x.service_type) return false;
    if (params.get("free")==="1" && !(x.free_plan ?? number(x,"price")===0)) return false;
    if (params.get("app")==="1" && !x.dedicated_app) return false;
    const client=params.get("client");
    if (client && !(x.direct_clients || String(x.direct).match(/[\w.-]+/g) || []).includes(client)) return false;
    return limits.every(k=>{
      const n=number(x,k),lo=params.get("min_"+k),hi=params.get("max_"+k);
      return (!lo&&!hi) || (Number.isFinite(n) && (!lo||n>=Number(lo)) && (!hi||n<=Number(hi)));
    });
  }).sort((a,b)=>rank(a)-rank(b) || a.name.localeCompare(b.name,"zh"));
}
