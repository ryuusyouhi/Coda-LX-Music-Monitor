"""Budgeted staging audit. Only fixed labels and counters leave the runner."""
import argparse
import os
import discovery_budget as budget
from collections import Counter
from contextlib import closing
import json
import sqlite3
from urllib.parse import urlsplit

import ai_discovery
import update_ai_benefits as ai
import update_vpn as vpn
from movie_http import Client, resolve
from public_discovery import AI, VPN, DEAL

OUT = vpn.ROOT / '.wrangler' / 'discovery-acceptance'


class Audit(Client):
    def __init__(self, roots, prefix, limit, meter):
        super().__init__(budget=limit, timeout=6, retries=1, cap=2*1024*1024)
        self.meter = meter
        self.audit_sources = {}
        self.bodies = set()
        self.errors = Counter()
        self.topic = AI if prefix == 'A' else VPN
        for i, url in enumerate(roots, 1):
            budget.require(meter.day == budget.today())
            try:
                resolve(urlsplit(url).hostname, 443)
                dns = 'public'
            except ValueError:
                dns = 'non_public'
            except OSError:
                dns = 'resolution_error'
            self.audit_sources[url] = dict(entry=prefix+str(i), resolution=dns,
                http=None, fetched=False, relevant=None, candidates=0, new_issuers=0,
                result='deferred' if dns == 'public' else dns)

    def get(self, url, mode='text'):
        reply = super().get(url, mode)
        code = reply.info.get('http')
        error = reply.info.get('error')
        ok = bool(code == 200 and not error and reply.body)
        if ok:
            self.bodies.add(url)
            result = 'body'
        elif error in ('robots','budget','non-public DNS','redirect','TimeoutError','gaierror'):
            result = error
        elif code and code != 200:
            result = 'http_'+str(int(code))
        else:
            result = 'empty_or_transport'
        if not ok:
            self.errors[result] += 1
        if url in self.audit_sources:
            text = ai_discovery.visible(reply.body) if ok else ''
            self.audit_sources[url].update(http=code, fetched=ok, result=result,
                relevant=bool(self.topic.search(text) and DEAL.search(text)) if ok else None)
        return reply


def values(db, sql):
    return {r[0] for r in db.execute(sql)}


def audit(kind, limit, meter):
    is_ai = kind == 'ai'
    roots = ai_discovery.CHANNELS if is_ai else list(vpn.pipeline.LIB['channels'])[:8]
    if not limit:
        return dict(skipped='zero_budget', requests=0, limit=0, entries=[])
    client = Audit(roots, 'A' if is_ai else 'V', limit, meter)
    # Never retry a denied preflight through an alternative network path.
    if not any(e['resolution']=='public' for e in client.audit_sources.values()):
        client.budget = 0
    path = OUT / (kind+'.sqlite')
    with closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        if is_ai:
            ai.refresh(path, Client(budget=0))
            queue, origins = 'ai_queue', 'ai_provenance'
            issuer = 'select home from ai_issuers'
        else:
            for name in ('0010_vpn_services','0011_vpn_catalog'):
                db.executescript((vpn.ROOT/'migrations'/(name+'.sql')).read_text('utf8'))
            with db:
                cold = not db.execute('select 1 from vpn_services limit 1').fetchone()
                vpn.seed(db)
                if cold:
                    vpn.restore_review(db)
                vpn.expire(db,vpn.now())
            queue, origins = 'vpn_leads', 'vpn_observations'
            vpn.jobs.prepare(db)
            db.commit()
            issuer = 'select official_url from vpn_services join vpn_auto using(id)'
        prior = values(db,'select url from '+queue)
        known = values(db,issuer)
        clock = 'seen' if is_ai else 'last_seen'
        def observations():
            return {(origin, target): stamp for origin, target, stamp in
                    db.execute('select origin,url,'+clock+' from '+origins+' where url<>origin')
                    if origin in client.audit_sources}
        earlier = observations()
        report = ai.refresh(path,client) if is_ai else vpn.scan(db,client=client)
        stats = report['discovery'] if is_ai else report
        current = values(db,'select url from '+queue)
        added = values(db,issuer)-known
        hosts = {urlsplit(x).hostname for x in added}
        if is_ai:
            hosts.difference_update(urlsplit(u).hostname for seed in ai.SEED for u in seed[5:7])
        observed = {pair for pair, stamp in observations().items() if earlier.get(pair) != stamp}
        for url, row in client.audit_sources.items():
            if row['fetched']:
                links = {target for origin, target in observed if origin == url} & current
                row.update(candidates=len(links), new_issuers=len(hosts & {urlsplit(x).hostname for x in links}))
        if db.execute('pragma integrity_check').fetchone()[0]!='ok' or db.execute('pragma foreign_key_check').fetchone():
            raise ValueError('staging integrity')
        result = dict(preflight=dict(Counter(x['resolution'] for x in client.audit_sources.values())),
            raw_matches=len(current-prior)+stats.get('duplicates',0), limit=limit, requests=client.used, prior=len(prior), unique_new=len(current-prior),
            duplicates=stats.get('duplicates',0), bodies=len(client.bodies),
            candidate_bodies=len(current & client.bodies), new_issuers=len(hosts),
            verified=stats.get('verified',0), benefits=stats.get('published' if is_ai else 'automatic_benefits',0),
            errors=dict(client.errors), integrity=True, entries=list(client.audit_sources.values()))
        if is_ai:
            result.update(candidate_types=report['types'], verified_host_count=len(hosts), outcomes={k:v for k,v in stats.items() if k.startswith('outcome_')})
        else:
            result.update(attempted=report['attempted'], insufficient=report['insufficient'], services=report['automatic_services'], reasons=report['verification_reasons'],
                          allocation=report['allocation'])
        return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--authorized-push', action='store_true')
    parser.add_argument('--ai-budget',type=int,default=0)
    parser.add_argument('--vpn-budget',type=int,default=0)
    args = parser.parse_args()
    limits = dict(ai=args.ai_budget, vpn=args.vpn_budget)
    budget.amounts(limits, budget.CAP)
    grant = None
    day = budget.today()
    if args.authorized_push:
        budget.require(not any(limits.values()) and not OUT.exists())
        grant = budget.authorize(os.environ)
        limits = grant['reserve']
    else:
        budget.require(not os.getenv('GITHUB_ACTIONS'))
        if any(limits.values()):
            budget.preflight(day, limits)
    meter = budget.Meter(day, grant)
    OUT.mkdir(parents=True,exist_ok=True)
    results = {}
    for kind, amount in limits.items():
        results[kind] = audit(kind, amount, meter)
        budget.require(results[kind]['requests'] == meter.counts[kind] <= amount)
    if grant:
        results['authorization'] = grant
    data = json.dumps(results,indent=2)
    (OUT/'summary.json').write_text(data,encoding='utf8')
    print(data)


if __name__ == '__main__':
    try:
        main()
    except Exception:
        raise SystemExit('Discovery audit failed; reservation retained') from None
