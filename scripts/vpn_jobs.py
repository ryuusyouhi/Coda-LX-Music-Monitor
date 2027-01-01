"""VPN-only staging queue. Store URLs locally, export aggregate metrics only."""
import re,json
from collections import Counter
from datetime import datetime,timedelta
from urllib.parse import urlsplit
from vpn_discovery import public_link

def classify(url,known):
    if not public_link(url,url):
        return 'blocked'
    p=urlsplit(url)
    if p.hostname in known:
        return 'existing' if not p.path.strip('/') else 'offer'
    if p.hostname=='github.com':
        parts=p.path.strip('/').split('/')
        if parts[0] in ('topics','search','collections','marketplace','orgs') or len(parts)<2:
            return 'navigation'
        if len(parts)>2:
            return 'subpage'
        for pattern,kind in [('crack|key-collector|freev2ray|freefq|v2ray.*config','blocked'),
                             ('install|setup|tutorial','tutorial'),('client|flclash|manager|billing|hooks','software'),
                             ('note|tuijian','directory_lead'),('trial|promo','offer')]:
            if re.search(pattern,p.path,re.I):
                return kind
        return 'repository'
    return 'candidate'

def prepare(db):
    db.execute("""create table if not exists vpn_jobs(url text primary key,kind text,status text,
    attempts integer default 0,due text,reason text,etag text,modified text)""")
    db.execute("create table if not exists vpn_auto(id text primary key,origin text,created text)")
    known={urlsplit(r[0]).hostname for r in db.execute('select official_url from vpn_services')}
    for url,status in db.execute('select url,status from vpn_leads'):
        kind=classify(url,known)
        state='confirmed' if status=='confirmed' else 'excluded' if kind in ('navigation','subpage','blocked','tutorial','software','existing') else 'waiting'
        db.execute("""insert into vpn_jobs(url,kind,status) values(?,?,?) on conflict(url) do update set
        kind=excluded.kind,status=case when excluded.status!='waiting' then excluded.status else vpn_jobs.status end""",(url,kind,state))
    db.commit()
    return dict(db.execute('select kind,count(*) from vpn_jobs group by kind'))

def schedule(db,sources,stamp,client,report):
    buckets={k:[] for k in ('verify','discover','update','retry')}
    for url,kind,due,status in db.execute('select url,kind,due,status from vpn_jobs order by due,attempts,url'):
        if status in ('waiting','retry') and (not due or due<=stamp):
            sources.setdefault(url,(None,'candidate'))
    for url,(sid,kind) in sources.items():
        job=db.execute('select * from vpn_jobs where url=?',(url,)).fetchone()
        if job and (job['due'] or '')>stamp:
            continue
        if kind in ('candidate','related') and job and job['status'] not in ('waiting','retry'):
            continue
        group='retry' if kind=='fx' or (job and job['attempts']) else 'verify' if kind in ('candidate','related') else 'update' if sid or kind=='homepage' else 'discover'
        buckets[group].append(url)
    weights=dict(verify=4,discover=3,update=2,retry=1)
    usage=report['allocation']=dict.fromkeys(weights,0)
    down=set()
    while any(buckets.values()) and client.used<client.budget:
        group=min((k for k in weights if buckets[k]),key=lambda k:usage[k]/weights[k])
        url=buckets[group].pop(0)
        host=urlsplit(url).hostname
        if host in down:
            continue
        before=client.used
        yield url
        usage[group]+=client.used-before
        row=db.execute('select error from vpn_sources where url=?',(url,)).fetchone()
        if row and row[0] in ('TimeoutError','SSLCertVerificationError','gaierror','non-public DNS','429'):
            down.add(host)
    report['budget_exhausted']=client.used>=client.budget
    report['deferred_hosts']=len(down)

def record(db,url,stamp,error,info,confirmed):
    db.execute("insert or ignore into vpn_jobs(url,kind,status) values(?,'source','tracked')",(url,))
    old=db.execute('select * from vpn_jobs where url=?',(url,)).fetchone()
    n=min(6,old['attempts']+1) if error else 0
    delay=2**(n-1) if n else 1
    due=(datetime.fromisoformat(stamp.replace('Z','+00:00'))+timedelta(days=delay)).strftime('%Y-%m-%dT00:00:00Z')
    state='confirmed' if confirmed else 'retry' if error else old['status']
    db.execute('update vpn_jobs set status=?,attempts=?,due=?,reason=?,etag=?,modified=? where url=?',
      (state,n,due,error,info.get('etag') if not error else None,info.get('modified') if not error else None,url))
