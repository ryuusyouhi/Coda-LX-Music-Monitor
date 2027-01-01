const allowed = new Set(['official_confirmed','official_free_plan','community_lead','pending_review','paid_required','invite_required','region_limited','expired','paused']);
export async function aiBenefits(request, env) {
  if (request.method !== 'GET') return new Response(null,{status:405,headers:{Allow:'GET'}});
  const q = new URL(request.url).searchParams;
  const category=q.get('category'), status=q.get('status'), region=q.get('region'), search=q.get('q');
  const page=Math.max(1,Number(q.get('page')||1)), limit=Math.min(50,Math.max(1,Number(q.get('limit')||50)));
  if (status && !allowed.has(status)) return Response.json({error:'INVALID_STATUS'},{status:400});
  try {
    if (!Number.isSafeInteger(page) || !Number.isSafeInteger(limit)) return Response.json({error:'INVALID_PAGE'},{status:400});
    let sql='SELECT * FROM ai_benefits WHERE 1=1'; const args=[];
    if(q.get('include_expired')!=='1') sql+=" AND archived_at IS NULL AND status!='expired' AND (expires_at IS NULL OR julianday(expires_at)>=julianday('now'))";
    if(category){sql+=' AND category=?';args.push(category)} if(status){sql+=' AND status=?';args.push(status)} if(region){sql+=' AND region_scope=?';args.push(region)}
    if(search){sql+=' AND (platform_name LIKE ? OR display_name LIKE ? OR english_name LIKE ? OR description LIKE ?)'; const x='%'+search+'%';args.push(x,x,x,x)}
    sql+=' ORDER BY checked_at DESC, expires_at IS NULL, expires_at, platform_name LIMIT ? OFFSET ?'; args.push(limit,(page-1)*limit);
    const {results}=await env.MOVIES_DB.prepare(sql).bind(...args).all();
    return Response.json({items:results,page,limit,updated:new Date().toISOString()},{headers:{'Cache-Control':'public, max-age=60'}});
  } catch { return Response.json({error:'AI_BENEFITS_UNAVAILABLE'},{status:503}); }
}
