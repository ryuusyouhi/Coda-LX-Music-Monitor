const categories = ["single", "multi", "local", "site", "live"];
function publicLink(value) {
  if (!URL.canParse(value)) return null;
  const u = new URL(value);
  if (
    !["https:", "http:"].includes(u.protocol) ||
    u.username ||
    !u.hostname.includes(".") ||
    /(^[0-9.]+$|\.local$|\.internal$|localhost$)/i.test(u.hostname) ||
    /\/(?:subscribe|private|sub|login)(?:\/|$)/i.test(u.pathname) ||
    [...u.searchParams.keys()].some((k) =>
      /^(?:api_token|session|sid|sign|cookie|pwd|jwt|auth_key|token|key|secret|api[_-]?key|access_token)$/i.test(
        k,
      ),
    ) ||
    u.password ||
    /(?:^|[?&;])(?:auth|access_token|token|key|api[_-]?key|password|signature|secret)=/i.test(
      u.search,
    ) ||
    /\.(?:exe|apk|jar|zip|rar|7z|dex|so)$/i.test(u.pathname)
  )
    return null;
  return value;
}

export function publicMovie(row) {
  const upstream = row.delivery === "upstream";
  if (
    !categories.includes(row.category) ||
    !["import", "upstream"].includes(row.delivery)
  )
    return null;
  if (!upstream && ["local", "site"].includes(row.category)) return null;
  const url = publicLink(upstream ? row.upstream_url : row.import_url);
  if (!url) return null;
  const diag = JSON.parse(row.diagnostics || "{}");
  const lines = JSON.parse(row.lines || "[]");
  const preferred = lines.find((x) => x.isConfig && x.role === "main") || lines.find((x) => x.isConfig);
  const history = JSON.parse(row.history || "[]");
  const known = history.filter((h) => h.status !== "unknown");
  return {
    id: row.id,
    name: row.display_name || row.name,
    originalName: row.original_name || row.name,
    nameSource: row.name_source || "来源名称",
    mainlandStatus: row.mainland_status || "unverified",
    mainlandLatency: row.mainland_latency_ms ?? null,
    probeTransport: row.probe_transport || "unknown",
    compatibility: JSON.parse(row.compatibility || "[]"),
    lines,
    category: row.category,
    delivery: row.delivery,
    url: publicLink(preferred?.url) || url,
    warn: Boolean(row.suspicious) || ["high", "medium"].includes(row.risk),
    status: row.status || "unknown",
    risk: row.risk || "unknown",
    evidence: JSON.parse(row.evidence || "[]"),
    checked: row.checked_at,
    ms: row.latency_ms,
    count: row.resource_count,
    http: diag.http,
    accessible: diag.accessible,
    valid: diag.valid,
    reachable: diag.samples?.[0]?.error ? null : diag.reachable,
    sampleCode: diag.samples?.[0]?.http,
    sampleBlocked: !!diag.samples?.[0]?.error,
    playback: "untested",
    origin: publicLink(
      row.origin === url && new URL(url).hostname === "iptv-org.github.io"
        ? "https://github.com/iptv-org/iptv"
        : row.origin,
    ),
    source: row.source_name,
    history,
    rate: known.length
      ? Math.round(
          (1000 * known.filter((h) => h.status === "passed").length) /
            known.length,
        ) / 10
      : null,
    alternatives: upstream
      ? []
      : JSON.parse(row.mirrors || "[]").filter(
          (v) => v !== url && publicLink(v),
        ),
  };
}

export async function movies(request, env) {
  if (request.method !== "GET")
    return new Response(null, { status: 405, headers: { Allow: "GET" } });
  const category = new URL(request.url).searchParams.get("category");
  if (category !== null && !categories.includes(category))
    return Response.json({ error: "INVALID_CATEGORY" }, { status: 400 });
  try {
    const sql =
      `SELECT s.*,m.*,
      (SELECT max(finished) FROM movie_runs WHERE state IN ('complete','degraded')) updated,
      (SELECT source_name FROM movie_origins WHERE source_id=s.id ORDER BY last_seen DESC, origin=original, origin LIMIT 1) source_name,
      (SELECT origin FROM movie_origins WHERE source_id=s.id ORDER BY last_seen DESC, origin=original, origin LIMIT 1) origin,
      (SELECT json_group_array(DISTINCT original) FROM movie_origins WHERE source_id=s.id AND digest=m.digest) mirrors,
      (SELECT json_group_array(json_object('day',day,'status',status,'ms',latency_ms))
       FROM (SELECT day,status,latency_ms FROM movie_checks WHERE source_id=s.id
       AND day>=date('now','+8 hours','-29 days') ORDER BY day)) history
      FROM movie_sources s LEFT JOIN movie_monitor m ON s.id=m.source_id
      WHERE coalesce(m.lifecycle,'visible')='visible'` +
      (category ? " AND category=?" : "") +
      ` ORDER BY CASE m.status WHEN 'passed' THEN 0 WHEN 'partial' THEN 1 WHEN 'failed' THEN 3 ELSE 2 END,
      CASE m.risk WHEN 'normal' THEN 0 WHEN 'low' THEN 1 WHEN 'medium' THEN 3 WHEN 'high' THEN 4 ELSE 2 END,
      m.latency_ms IS NULL,m.latency_ms,s.name,s.id`;
    const statement = env.MOVIES_DB.prepare(sql);
    const { results } = await (
      category ? statement.bind(category) : statement
    ).all();
    const seenIdentity = new Set();
    const visibleResults = [];
    for (const row of results) {
      if (row.identity_id && seenIdentity.has(row.identity_id)) continue;
      if (row.identity_id) seenIdentity.add(row.identity_id);
      try {
        const c = await env.MOVIES_DB.prepare("SELECT client_id client,platform,status,evidence FROM movie_compatibility WHERE source_id=?").bind(row.id).all();
        row.compatibility = JSON.stringify(c.results || []);
      } catch { row.compatibility = "[]"; }
      try {
        const l = await env.MOVIES_DB.prepare("SELECT label,role,url,is_config isConfig,status,latency_ms latency,mainland_status mainland,compatibility FROM movie_identity_lines WHERE identity_id=?").bind(row.identity_id).all();
        row.lines = JSON.stringify(l.results || []);
      } catch { row.lines = "[]"; }
      visibleResults.push(row);
    }
    return Response.json(
      {
        items: visibleResults.map(publicMovie).filter(Boolean),
        updated: visibleResults[0]?.updated || undefined,
      },
      { headers: { "Cache-Control": "public, max-age=60" } },
    );
  } catch {
    return Response.json({ error: "MOVIES_UNAVAILABLE" }, { status: 503 });
  }
}
