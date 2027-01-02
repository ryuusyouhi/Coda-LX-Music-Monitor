"""Public text only. Writes a local D1 SQLite file while Wrangler is stopped, or a disposable staging DB."""
import argparse, hashlib, json, re, sqlite3, socket
from datetime import datetime, timezone
from pathlib import Path
from html import unescape
from urllib.parse import urljoin, urlsplit
from movie_http import Client, Reply
import vpn_pipeline as pipeline
import vpn_jobs as jobs
import public_discovery as discovery
from public_report import safe
from vpn_discovery import public_link, signals, structured

ROOT = Path(__file__).resolve().parents[1]
CAT = json.loads((ROOT/'scripts/vpn_verified.json').read_text(encoding='utf8'))
FEEDS = {
    'https://github.com/topics/vpn': 'community',
    'https://protonvpn.com/blog/feed': 'rss',
    'https://mullvad.net/en/blog/feed/atom': 'rss',
    'https://www.justmysocks.net/members/announcements': 'announcement',
    'https://www.reddit.com/r/VPN/new.rss': 'community',
}
def now():
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')

def pack(x):
    return json.dumps(x,ensure_ascii=False,sort_keys=True)

def save(db, table, row, keys):
    columns = list(row)
    updates = ','.join(f'{c}=excluded.{c}' for c in columns if c not in keys and c!='first_seen')
    db.execute(f"INSERT INTO vpn_{table}({','.join(columns)}) VALUES({','.join('?'*len(columns))}) ON CONFLICT({','.join(keys)}) DO UPDATE SET {updates}",list(row.values()))

def snapshot(db, table, row):
    if db.execute('select 1 from vpn_'+table+' where id=? and checked_at>?',(row['id'],row['checked_at'])).fetchone():
        raise ValueError('stale snapshot')
    save(db,table,row,['id'])
    data = dict(db.execute('select * from vpn_'+table+' where id=?',(row['id'],)).fetchone())
    stamp=data.pop('checked_at')
    for key in ('fx_date','fx_source','cny'):
        data.pop(key,None)
    prev=db.execute('select snapshot from vpn_history where kind=? and entity=? order by seq desc limit 1',(table,row['id'])).fetchone()
    old=json.loads(prev[0]) if prev else {}
    for key in ('fx_date','fx_source','cny'):
        old.pop(key,None)
    if old!=data:
        db.execute('INSERT INTO vpn_history(service_id,kind,entity,snapshot,recorded_at) VALUES(?,?,?,?,?)',
                   (data['service_id'],table,row['id'],pack(data),stamp))

def plan(db,sid,p,stamp):
    fx=CAT['fx']
    rate=fx.get(p.get('currency'))
    row=dict(p,service_id=sid,checked_at=stamp,id=sid+':'+p['cycle']+':'+p['name'],
             cny=round(rate*p['amount'],2) if rate else None,fx_date=fx['date'] if rate else None,
             fx_source=fx['url'] if rate else None)
    live=pipeline.rate(db,p.get('currency'))
    if live:
        row.update(cny=round(live['cny']*p['amount'],2),fx_date=live['day'],fx_source=live['source'])
    elif p.get('currency')=='CNY':
        row.update(cny=p['amount'])
    snapshot(db,'plans',row)

def seed(db):
    pipeline.prepare(db)
    stamp=CAT['verified']
    for lead in CAT.get('leads',[]):
        db.execute("""insert or ignore into vpn_leads(url,origin,kind,first_seen,last_seen,signals)
                   values(?,?,?,?,?,?)""",(lead['url'],'public_search','community',stamp,stamp,pack(lead['signals'])))
    for s in CAT['services']:
        aliases=[s['home'],*s.get('domains',[])]
        existing=db.execute('select id,official_url from vpn_services').fetchall()
        sid=next((r[0] for r in existing if r[1].rstrip('/') in [v.rstrip('/') for v in aliases]),s['id'])
        old=db.execute('select modified from vpn_profiles where service_id=?',(sid,)).fetchone()
        if old and old[0]>=stamp:
            continue
        db.execute("""insert or ignore into vpn_services(id,name,service_type,official_url,status,confidence,
                   evidence_source,checked_at,longevity_evidence) values(?,?,?,?,?,?,?,?,?)""",
                   (sid,s['name'],s.get('type','vpn'),s['home'],'official','official',
                    next(iter(s['evidence'])),stamp,s.get('launch')))
        if old:
            db.execute("update vpn_services set checked_at=?,longevity_evidence=coalesce(longevity_evidence,?) where id=?",
                       (stamp,s.get('launch'),sid))
        save(db,'profiles',dict(service_id=sid,english_name=s.get('english_name',s['name']),
            domains=pack(aliases),started=s.get('started'),first_seen=stamp,modified=stamp,
            free_plan=1 if s.get('offers') else None,has_app=s.get('app'),app_url=s.get('app_url'),
            protocols=pack(s.get('protocols',[])),formats=pack(s.get('formats',[])),platforms=pack(s.get('platforms',[]))),['service_id'])
        for url,summary in s['evidence'].items():
            save(db,'evidence',dict(service_id=sid,url=url,kind='official',summary=summary,
                 confidence='official',checked_at=stamp),['service_id','url'])
        for client,mode,note,url in s.get('compat',[]):
            save(db,'compat',dict(service_id=sid,client=client,mode=mode,instructions=note,source=url,
                checked_at=stamp),['service_id','client'])
        for p in s['plans']:
            plan(db,sid,p,stamp)
        for x in s.get('offers',[]):
            snapshot(db,'benefits',dict(x,id=sid+':'+x['title'],service_id=sid,first_seen=stamp,
                checked_at=stamp,requires_payment=0,campaign_url=x['source'],status='active'))

def restore_review(db):
    """Replay only previously reviewed facts on cold start, never advance verification dates."""
    manifest=json.loads((ROOT/'scripts/vpn_reviewed.json').read_text())
    for rule in pipeline.RULES.values():
        stamp=manifest.get(hashlib.sha256(pack(rule).encode()).hexdigest())
        if not stamp or db.execute('select 1 from vpn_services where id=? and checked_at>?',
                                   (rule['id'],stamp)).fetchone():
            continue
        if not db.execute('select 1 from vpn_evidence where url=? and checked_at>=?',(rule['url'],stamp)).fetchone():
            pipeline.publish(db,rule,stamp,plan,snapshot,save)

def expire(db,stamp):
    for r in db.execute("SELECT * FROM vpn_benefits WHERE archived_at IS NULL AND julianday(expires_at)<=julianday(?)",(stamp,)).fetchall():
        snapshot(db,'benefits',dict(dict(r),status='expired',archived_at=stamp,checked_at=stamp))

def links(body,url,kind):
    if kind=='github':
        for repo,_,_ in discovery.repositories(url,body):
            yield repo
        return
    for link,title in discovery.links(url,body):
        if link==url:
            continue
        u=urlsplit(link)
        same=u.hostname==urlsplit(url).hostname
        if kind=='directory' and not same and u.path=='/':
            yield link
        elif u.hostname=='github.com':
            if re.fullmatch(r'/[\\w.-]+/[\\w.-]+/?',u.path) and discovery.VPN.search(title+' '+u.path):
                yield link
        elif same and (discovery.DEAL.search(u.path+' '+title) or
                        re.search(r'(?i)^/(?:[a-z]{2}/)?(?:downloads?|clients?|protocols?)/?$',u.path)):
            yield link
        elif not same and discovery.VPN.search(u.hostname+' '+title+' '+u.path):
            if u.path=='/' or discovery.DEAL.search(u.path+' '+title):
                yield link


def extract(db,sid,url,text,stamp):
    # Strict positive matches only. Changes without a supported template stay pending.
    changes=0
    for r in db.execute("SELECT * FROM vpn_plans WHERE service_id=? AND source=? AND cycle='month'",(sid,url)).fetchall():
        match=re.search(re.escape(r['name'])+r'\s*\$([\d.]{1,7})/mo\s*Order Now\s*([0-9]{1,5})(GB|TB)/mo',text,re.I)
        if match and r['currency']=='USD':
            amount=float(match[1])
            gb=int(match[2])*(1000 if match[3].upper()=='TB' else 1)
            if amount>0 and gb>0 and (amount,gb)!=(r['amount'],r['traffic_gb']):
                plan(db,sid,dict(dict(r),amount=amount,traffic_gb=gb,speed=None,devices=None),stamp)
                changes+=1
        rules = {
            ('mullvad','Mullvad VPN'): r'1 month\s*€\s*(\d{1,3}(?:\.\d{1,2})?)\s*per month',
            ('tunnelbear','Unlimited'): r'\$(\d{1,3}(?:\.\d{1,2})?) billed every month',
            ('windscribe','Pro'): r'Pro: \$(\d{1,3}(?:\.\d{1,2})?)/month',
        }
        rule=rules.get((sid,r['name']))
        values=set(re.findall(rule,text,re.I)) if rule else set()
        if len(values)==1:
            amount=float(values.pop())
            if amount>0 and amount!=r['amount']:
                plan(db,sid,dict(dict(r),amount=amount),stamp)
                changes+=1
    for row in db.execute('select * from vpn_benefits where source=? and service_id=? and archived_at is null',(url,sid)).fetchall():
        patterns={
            ('windscribe','邀请奖励'):r'Give (\d+) GB, get \1 GB for every friend who signs up',
            ('tunnelbear','长期免费套餐'):r'free TunnelBear accounts allow you to have access to (\d+)\s*GB of data per month'
        }
        pattern=patterns.get((sid,row['category']))
        found=re.search(pattern,text,re.I) if pattern else None
        if found and 0<int(found[1])<=1000:
            quota=found[1]+' GB'
            if quota!=row['quota']:
                snapshot(db,'benefits',dict(dict(row),quota=quota,checked_at=stamp))
                if sid=='tunnelbear':
                    for free in db.execute("select * from vpn_plans where service_id=? and cycle='free'",(sid,)).fetchall():
                        plan(db,sid,dict(dict(free),traffic_gb=int(found[1])),stamp)
                changes+=1
    if sid=='just-my-socks' and 'Clash-support-added' in url and re.search(
            r'import your service directly into Mihomo-based applications such as Clash Verge',text,re.I):
        db.execute("update vpn_compat set checked_at=? where service_id=? and source=? and mode='direct'",(stamp,sid,url))
    if changes:
        db.execute('update vpn_services set checked_at=? where id=?',(stamp,sid))
    return changes

def import_index(db,index_hits,stamp):
    report=dict(index_matches=0,duplicates=0)
    with db:
        for link,_ in discovery.indexed(index_hits,discovery.VPN):
            report['index_matches']+=1
            report['duplicates']+=int(bool(db.execute('select 1 from vpn_leads where url=?',(link,)).fetchone()))
            db.execute('''insert into vpn_leads(url,origin,kind,first_seen,last_seen) values(?,'public_index','community',?,?)
                on conflict(url) do update set last_seen=excluded.last_seen''',(link,stamp,stamp))
    return report


def scan(db,documents=None,restore_state=None,index_hits=(),client=None):
    tables=['services','plans','benefits','history','leads']
    def counts():
        return {t:db.execute('select count(*) from vpn_'+t).fetchone()[0] for t in tables}
    before=counts()
    stamp=now()
    report={'checked':0,'ok':0,'errors':{},'leads':0,'unchanged':0,'updates':0}
    report.update(published={},channels={},rejected={},mode='reviewed_text' if documents is not None else 'direct')
    initial=db.execute("select count(*) from vpn_leads").fetchone()[0]
    report.update(import_index(db,index_hits,stamp))
    spent=db.execute("""select coalesce(sum(json_extract(report,'$.requests')),0) from vpn_runs
        where substr(started,1,10)=? and json_valid(report)""",(stamp[:10],)).fetchone()[0]
    limit=max(0,80-spent)
    client=client or Client(budget=limit,timeout=6,cap=2*1024*1024,retries=1)
    client.budget=min(client.budget,limit)
    from discovery_budget import bind
    bind(client,'vpn',stamp[:10],spent)
    client.public_only=True
    sources={r[0]:(r[1],'website') for r in db.execute('select official_url,id from vpn_services where archived_at is null')}
    sources.update({r[0]:(r[1],'official') for r in db.execute('select url,service_id from vpn_evidence')})
    sources.update({url:(None,k) for url,k in FEEDS.items()})
    for u,entry in pipeline.queue(db,stamp).items():
        if entry[1]!='candidate' or u not in sources:
            sources[u]=entry
    if documents is not None:
        sources={u:sources.get(u,(None,'fx')) for u in documents if u in sources or u.startswith('https://www.ecb.europa.eu/stats/exchange/eurofxref/shared/pdf/')}
    def priority(url):
        if url in getattr(client,"audit_sources",()):
            return (-1,"",False)
        row=db.execute('select last_attempt from vpn_sources where url=?',(url,)).fetchone()
        return (0 if sources[url][1] in ('fx','homepage','github','directory') else 1,row[0] if row else '1970-01-01',
                sources[url][1] in ('candidate','related'))
    report['classes']=jobs.prepare(db)
    report['prior_pending']=db.execute("select count(*) from vpn_jobs join vpn_leads using(url) where vpn_jobs.status in ('waiting','retry','insufficient')").fetchone()[0]
    report['verification_reasons']=dict.fromkeys(sorted(pipeline.EVIDENCE_CODES | {'network_failure','access_restricted','processing_failure'}),0)
    report['field_gaps']={'missing_pricing':0,'missing_traffic':0}
    report.update(verified=0,attempted=0,insufficient=0,retried=0)
    with db:
        run=db.execute("insert into vpn_runs(started,report) values(?,?)",(stamp,'{}')).lastrowid
    original=client.one
    def counted(*args,**kwargs):
        before=client.used
        try:
            return original(*args,**kwargs)
        finally:
            if client.used>before:
                with db:
                    db.execute("update vpn_runs set report=? where id=?",(pack(dict(requests=client.used,interrupted=True)),run))
    client.one=counted
    ordered={u:sources[u] for u in sorted(sources,key=priority)}
    stream=ordered if documents is not None else jobs.schedule(db,ordered,stamp,client,report)
    report['automatic_services']=0
    report['automatic_benefits']=0
    for url in stream:
        sources=ordered
        sid,kind=sources[url]
        if documents is None and client.used>=client.budget:
            report['budget_exhausted']=True
            break
        prior=db.execute('select * from vpn_sources where url=?',(url,)).fetchone()
        if documents is None and prior and prior['last_attempt'][:10]==stamp[:10]:
            continue
        report['checked']+=1
        checking=kind in ('candidate','related')
        report['attempted']+=int(checking)
        report['retried']+=int(report.get('group')=='retry' and kind!='fx')
        error=None
        digest=prior['digest'] if prior else None
        info={}
        fetching=True
        rule=None
        try:
            job=db.execute('select * from vpn_jobs where url=?',(url,)).fetchone()
            client.conditional_url=url
            client.validators={'If-None-Match':job['etag'],'If-Modified-Since':job['modified']} if job else {}
            res=client.get(url) if documents is None else Reply(url,documents[url],{'imported':True})
            info=res.info
            fetching=False
            if info.get('http')==304 and digest and res.url==url and job and not job['reason']:
                report['unchanged']+=1
                info.update(etag=job['etag'],modified=job['modified'])
            elif checking and info.get('http')==200 and not res.body and not info.get('error'):
                report['rejected'][url]='insufficient_content'
            elif info.get('error') or (not info.get('imported') and info.get('http')!=200) or not res.body:
                error=info.get('error') or str(info.get('http') or 'empty')
            elif urlsplit(url).hostname!=urlsplit(res.url).hostname or (kind=='publisher' and urlsplit(url).path.rstrip('/')!=urlsplit(res.url).path.rstrip('/')):
                error='redirect_host_changed'
            else:
                with db:
                    clean=re.sub(r'(?is)<(script|style)\b.*?</\1>',' ',res.body)
                    text=re.sub(r'\s+',' ',unescape(re.sub('<[^>]*>',' ',clean)))
                    new=hashlib.sha256(res.body.encode()).hexdigest()
                    report['channels'][kind]=report['channels'].get(kind,0)+1
                    if kind=='fx':
                        report['fx']=pipeline.fx(db,url,res.body,stamp)
                    rule=pipeline.RULES.get(url)
                    if kind=='candidate' or (kind=='official' and sid and sid.startswith('web-')):
                        rule=pipeline.candidate(db,url,res.body)
                    if not rule and kind in ('official','candidate','related'):
                        rule=pipeline.official_offer(db,url,res.body)
                    if checking and not rule:
                        report['rejected'][url]=pipeline.diagnose(db,url,res.body,text)
                    if rule and url not in pipeline.RULES and urlsplit(res.url).path.rstrip('/')!=urlsplit(url).path.rstrip('/'):
                        raise ValueError('identity conflict')
                    if rule:
                        corroboration=rule.get('corroboration')
                        if corroboration:
                            ok=db.execute("select last_success from vpn_sources where url=?",(corroboration,)).fetchone()
                            if not ok or not ok[0] or ok[0][:10]!=stamp[:10]:
                                raise ValueError('homepage not verified')
                        if pipeline.validate(rule,text):
                            was=counts()
                            sid=pipeline.publish(db,rule,stamp,plan,snapshot,save)
                            if documents is None and url not in pipeline.RULES:
                                after=counts()
                                for metric in ('services','benefits'):
                                    report['automatic_'+metric]+=after[metric]-was[metric]
                                if after['services']>was['services']:
                                    db.execute('insert or ignore into vpn_auto values(?,?,?)',(sid,url,stamp))
                            report['published'][url]=sid
                        else:
                            report['rejected'][url]='rule_not_matched'
                    if kind=='homepage' and 'GLaDOS' not in text:
                        raise ValueError('brand mismatch')
                    if digest==new:
                        report['unchanged']+=1
                    else:
                        if kind in ('official','publisher') and sid and db.execute('select 1 from vpn_evidence where service_id=? and url=?',(sid,url)).fetchone():
                            report['updates']+=extract(db,sid,url,text,stamp)
                        extracted=signals(text)
                        targets={target:[] for target in links(clean,url,kind)}
                        if sid and extracted:
                            targets[url]=extracted
                        for target,offer in structured(res.body,url):
                            targets.setdefault(target,[]).append(offer)
                        if kind=='candidate' and re.fullmatch(r'https://github\.com/[\w.-]+/[\w.-]+',url):
                            for href in re.findall(r"""(?is)<a\b(?=[^>]*rel=["'][^"']*nofollow)[^>]*href=["']([^"']+)""",clean):
                                home=public_link(url,href)
                                if home and urlsplit(home).path in ('','/') and urlsplit(home).hostname!='github.com':
                                    targets.setdefault(home,[])
                        if kind=='github':
                            for repo,home,_ in discovery.repositories(url,res.body):
                                if home:
                                    targets.setdefault(home,[])
                                    pipeline.observe(db,home,repo,'github_home',stamp,'reciprocal evidence required')
                        for target,hints in targets.items():
                            if target==url and sid:
                                continue
                            channel='github_home' if kind=='github' and urlsplit(target).hostname!='github.com' else kind
                            if kind=='candidate' and re.fullmatch(r'https://github\.com/[\w.-]+/[\w.-]+',url) and urlsplit(target).hostname!='github.com':
                                channel='github_home'
                            report['duplicates']+=int(bool(db.execute('select 1 from vpn_leads where url=?',(target,)).fetchone()))
                            pipeline.observe(db,target,url,channel,stamp,'independent evidence required')
                            db.execute("""insert into vpn_leads(url,origin,kind,first_seen,last_seen,signals) values(?,?,?,?,?,?)
                                on conflict(url) do update set last_seen=excluded.last_seen,
                                signals=case when excluded.signals='[]' then vpn_leads.signals else excluded.signals end""",
                                (target,url,kind,stamp,stamp,pack(hints)))
                        report['new_targets']=bool(targets) and documents is None
                        digest=new
                    if kind=='github':
                        from urllib.parse import parse_qs
                        group='benefit_queries' if parse_qs(urlsplit(url).query)['q'][0] in pipeline.LIB['benefit_queries'] else 'queries'
                        pos=db.execute("select value from vpn_progress where key=?",(group,)).fetchone()
                        save(db,'progress',dict(key=group,value=str((int(pos[0]) if pos else 0)+1)),['key'])
                    report['ok']+=1
        except Exception as ex:
            if url in report['published']:
                report['published'].pop(url)
                if documents is None and url not in pipeline.RULES:
                    for metric in ('services','benefits'):
                        report['automatic_'+metric]-=after[metric]-was[metric]
            error=str(ex) if str(ex) in ('homepage not verified','brand mismatch','identity conflict') else type(ex).__name__
        reason=report['rejected'].get(url)
        if checking:
            if error in ('identity conflict','redirect_host_changed','brand mismatch'):
                reason='identity_mismatch'
                report['rejected'][url]=reason
            elif error:
                if error in ('robots','invalid or blocked','non-public DNS','policy'):
                    reason='access_restricted'
                elif fetching or info.get('error') or info.get('http')!=200:
                    reason='network_failure'
                else:
                    reason='processing_failure'
            if reason:
                report['verification_reasons'][reason]+=1
            elif url in report['published'] and not rule.get('offers'):
                plans=rule.get('plans',[])
                if not plans:
                    report['field_gaps']['missing_pricing']+=1
                elif any(x.get('traffic_gb') is None and not x.get('unlimited') for x in plans):
                    report['field_gaps']['missing_traffic']+=1
        else:
            reason=error or reason
        with db:
            if documents is None:
                jobs.record(db,url,stamp,reason,info,url in report['published'])
            if error or url in report['rejected']:
                pipeline.observe(db,url,url,kind,stamp,reason)
            if documents is None and kind=='website' and error not in ('non-public DNS','robots','invalid or blocked','budget'):
                db.execute('insert into vpn_checks(service_id,kind,region,checked_at,success,latency_ms,failure) values(?,?,?,?,?,?,?)',
                    (sid,kind,'unknown',stamp,int(not error),info.get('ms') if info.get('http') else None,error))
            save(db,'sources',dict(url=url,digest=digest,last_attempt=stamp if documents is None else (prior['last_attempt'] if prior else '1970-01-01'),
                last_success=(prior['last_success'] if prior else None) if error else stamp,error=error),['url'])
        if checking:
            report['verified']+=int(url in report['published'] and not error)
            report['insufficient']+=int(reason in pipeline.EVIDENCE_CODES)
        if error:
            report['errors'][url]=error
    report['delta']={t:n-before[t] for t,n in counts().items()}
    report['classes']=jobs.prepare(db)
    report['queue']=dict(db.execute('select vpn_jobs.status,count(*) from vpn_jobs join vpn_leads using(url) group by vpn_jobs.status'))
    report['pending']=sum(report['queue'].get(k,0) for k in ('waiting','retry','insufficient'))
    report['rates_as_of']=db.execute("select max(day) from vpn_rates").fetchone()[0]
    report['changes']=[dict(r) for r in db.execute('select kind,entity,service_id from vpn_history where seq>?',(before['history'],))]
    report['bodies']=sum(report['channels'].values())
    report['requests']=client.used
    report['day_requests']=spent+client.used
    report['failed']=len(report['errors'])
    report['failed_verifications']=report['attempted']-report['verified']-report['insufficient']
    report['restore']=restore_state or ('existing' if initial else 'empty')
    report['integrity']=db.execute('pragma integrity_check').fetchone()[0]=='ok' and not db.execute('pragma foreign_key_check').fetchone()
    if not report['integrity']:
        raise ValueError('invalid catalog')
    report['leads']=db.execute('select count(*) from vpn_leads').fetchone()[0]-initial
    with db:
        db.execute('update vpn_runs set report=? where id=?',(pack(safe(report)),run))
    return report

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--local',action='store_true')
    ap.add_argument('--offline',action='store_true')
    ap.add_argument('--reviewed-text',type=Path,help='Local evidence replay, never fetched from an arbitrary URL')
    ap.add_argument('--index',type=Path,help='Public search results, staging only')
    ap.add_argument('--queue-only',action='store_true',help='Stage index results without any network requests')
    args=ap.parse_args()
    if args.queue_only and (not args.index or args.local):
        ap.error('queue-only requires an index and isolated staging')
    if args.index and args.local:
        ap.error('index import requires isolated staging')
    if args.local:
        with socket.socket() as sock:
            if sock.connect_ex(('127.0.0.1',8788))==0:
                raise SystemExit('Stop Wrangler before local D1 writes')
        from local_catalog import catalog_path
        path=catalog_path(ROOT/'.wrangler/v22/v3/d1')
    else:
        path=ROOT/'.wrangler/vpn-stage.sqlite'
        path.parent.mkdir(exist_ok=True)
    db=sqlite3.connect(path)
    db.row_factory=sqlite3.Row
    if not args.local:
        db.executescript((ROOT/'migrations/0010_vpn_services.sql').read_text(encoding='utf8'))
    db.executescript((ROOT/'migrations/0011_vpn_catalog.sql').read_text(encoding='utf8'))
    with db:
        cold=not db.execute("select 1 from vpn_services limit 1").fetchone()
        seed(db)
        if cold:
            restore_review(db)
        expire(db,now())
    if args.queue_only:
        result=import_index(db,json.loads(args.index.read_text(encoding='utf8')),now())
        jobs.prepare(db)
        print(pack(dict(result,added=result['index_matches']-result['duplicates'],requests=0)))
    elif not args.offline:
        docs=json.loads(args.reviewed_text.read_text(encoding='utf-8-sig')) if args.reviewed_text else None
        marker=path.with_suffix('.base')
        state='local' if args.local else 'cold' if cold else 'resumed'
        if not args.local and marker.exists():
            state='private_restore' if marker.read_text() else 'private_bootstrap'
        report=safe(scan(db,docs,state,json.loads(args.index.read_text(encoding='utf8')) if args.index else ()))
        print(pack(report))
        for target in ['vpn-report.json','vpn-'+datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S-%f')+'.json']:
            (ROOT/'.wrangler'/target).write_text(pack(report),encoding='utf8')
    print({t:db.execute('select count(*) from vpn_'+t).fetchone()[0] for t in ['services','benefits','plans','history','evidence','compat','leads']})
    print(db.execute('pragma integrity_check').fetchone()[0])
    db.close()

if __name__=='__main__':
    main()
