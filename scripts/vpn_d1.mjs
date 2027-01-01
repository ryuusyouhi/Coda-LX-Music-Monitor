// Internal runner only. Never expose batches or accept SQL from HTTP.
export async function syncCatalog(binding, batches, { enabled = false } = {}) {
  if (!enabled) return 0;
  if (!batches.length || !batches[0][0]?.sql.startsWith("insert into vpn_services(")) throw Error("Empty catalog");
  let changed = 0;
  for (const batch of batches) {
    const results = await binding.batch(batch.map(({sql, params}) => binding.prepare(sql).bind(...params)));
    if (results.some(r => !r.success)) throw Error("Batch failed, replay from checkpoint");
    changed += results.reduce((n,r) => n + r.meta.changes, 0);
  }
  return changed;
}
