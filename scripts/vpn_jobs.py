"""Private job queue. Classification predicts priority, never validates a claim."""
from datetime import datetime, timedelta
import re
from urllib.parse import urlsplit
from vpn_discovery import public_link
from vpn_pipeline import EVIDENCE_CODES

WEIGHTS = dict(verify=40, discover=30, update=20, retry=10)
ACTIVE = ('waiting','insufficient','retry')
IGNORE = ('navigation','blocked','software','tutorial','vpn','airport','existing')


def classify(url, known):
    if public_link(url,url)!=url:
        return 'blocked'
    u=urlsplit(url)
    path=u.path.strip('/').lower()
    if u.hostname=='github.com':
        parts=path.split('/')
        if parts[0] in ('topics','search','collections','marketplace','orgs') or len(parts)<2:
            return 'navigation'
        for pattern,kind in [('crack|key-collector|freev2ray|freefq|v2ray.*config','blocked'),
                             ('install|setup|tutorial','tutorial'),('client|flclash|manager|billing|hooks','software'),
                             ('note|tuijian|awesome-','directory_lead')]:
            if re.search(pattern,path):
                return kind
        return 'repository' if len(parts)==2 else 'subpage'
    for pattern,kind in [('guide|tutorial|how-to|setup','tutorial'),('download|client|apps','software'),
                         ('directory|links|listing','navigation')]:
        if re.search(r'(^|/)('+pattern+r')(/|$)',path):
            return kind
    if u.hostname not in known:
        return 'candidate' if not path or path=='pricing' else 'subpage'
    if not path:
        return known.get(u.hostname,'existing') if isinstance(known,dict) else 'existing'
    for pattern,kind in [('blog|news|announcements?','announcement'),('free|free-vpn|free-plan','free_plan'),
                         ('plans|pricing|subscriptions','paid_plan'),('offers?|promotions?|trial|coupons?|rewards?|referrals?','offer')]:
        if re.search(r'(^|/)('+pattern+r')(/|$)',path):
            return kind
    return 'subpage'


def prepare(db):
    db.execute("""create table if not exists vpn_jobs(url text primary key,kind text,status text,
    attempts integer default 0,due text,reason text,etag text,modified text)""")
    db.execute("create table if not exists vpn_auto(id text primary key,origin text,created text)")
    known={urlsplit(r[0]).hostname:r[1] for r in db.execute('select official_url,service_type from vpn_services')}
    for url,status in db.execute('select url,status from vpn_leads'):
        kind=classify(url,known)
        state='excluded' if kind in IGNORE else 'waiting'
        if status=='confirmed' and kind!='blocked':
            state='confirmed'
        db.execute("""insert into vpn_jobs(url,kind,status) values(?,?,?) on conflict(url) do update set
        kind=excluded.kind,status=case when excluded.status!='waiting' then excluded.status
        when vpn_jobs.status in ('tracked','excluded') then 'waiting' else vpn_jobs.status end
        where vpn_jobs.kind!=excluded.kind or (excluded.status!='waiting' and vpn_jobs.status!=excluded.status)""",(url,kind,state))
    db.commit()
    return dict(db.execute('select kind,count(*) from vpn_jobs group by kind'))


def schedule(db,sources,stamp,client,report):
    limit=client.budget
    usage=report['allocation']=dict.fromkeys(WEIGHTS,0)
    targets=report['targets']={k:limit*w//100 for k,w in WEIGHTS.items()}
    targets['verify']+=limit-sum(targets.values())
    buckets={k:{} for k in WEIGHTS}
    seen=set()
    down={urlsplit(r[0]).hostname for r in db.execute("""select url from vpn_sources
        where substr(last_attempt,1,10)=? and error in ('TimeoutError','SSLCertVerificationError','gaierror','non-public DNS','429')""",(stamp[:10],))}
    def add(url,job=None):
        if url in seen:
            return
        seen.add(url)
        sid,kind=sources.setdefault(url,(None,'candidate'))
        if job is None:
            job=db.execute('select * from vpn_jobs where url=?',(url,)).fetchone()
        if job and (job['due'] or '')>stamp:
            return
        candidate=kind in ('candidate','related')
        if candidate and job and job['status'] not in ACTIVE:
            return
        group='retry' if kind=='fx' or (job and job['status']=='retry') else 'verify' if candidate else 'update' if sid or kind=='homepage' else 'discover'
        high=job and job['kind'] in ('offer','free_plan','paid_plan','candidate','repository')
        fresh=group=='verify' and db.execute("select 1 from vpn_leads where url=? and first_seen=?",(url,stamp)).fetchone()
        buckets[group][url]=-1 if high and fresh and usage['verify']<12 else 0 if high else 2 if candidate else 1

    for url in list(sources):
        add(url)
    def refill():
        for job in db.execute("""select j.* from vpn_jobs j join vpn_leads l using(url)
                where j.status in ('waiting','retry','insufficient')
                order by j.attempts,l.first_seen,j.url"""):
            add(job['url'],job)
    refill()
    while client.used<limit and any(buckets.values()):
        active=[k for k in WEIGHTS if buckets[k]]
        group=min(active,key=lambda k:usage[k]/WEIGHTS[k])
        if group=='verify' and usage[group]>=12:
            for key,priority in buckets[group].items():
                if priority<0:
                    buckets[group][key]=0
        url=min(buckets[group],key=buckets[group].get)
        del buckets[group][url]
        host=urlsplit(url).hostname
        if host in down:
            continue
        before=client.used
        # Unused shares transfer only after competing queues have drained.
        reserved=sum(max(0,targets[k]-usage[k]) for k in active if k!=group)
        client.budget=min(limit,max(before+1,limit-reserved))
        report['group']=group
        try:
            yield url
        finally:
            client.budget=limit
            usage[group]+=client.used-before
        if report.pop('new_targets',False):
            prepare(db)
            refill()
        row=db.execute('select error from vpn_sources where url=?',(url,)).fetchone()
        if row and row[0] in ('TimeoutError','SSLCertVerificationError','gaierror','non-public DNS','429'):
            down.add(host)
    report.pop('group',None)
    report.pop('new_targets',None)
    report['budget_exhausted']=client.used>=limit
    report['deferred_hosts']=len(down)


def record(db,url,stamp,error,info,confirmed):
    db.execute("insert or ignore into vpn_jobs(url,kind,status) values(?,'source','tracked')",(url,))
    old=db.execute('select * from vpn_jobs where url=?',(url,)).fetchone()
    insufficient=error in EVIDENCE_CODES or error in ('insufficient first-party evidence','required evidence missing')
    n=min(6,old['attempts']+1) if error else 0
    delay=2**(n-1) if n else 1
    due=(datetime.fromisoformat(stamp.replace('Z','+00:00'))+timedelta(days=delay)).strftime('%Y-%m-%dT00:00:00Z')
    state='confirmed' if confirmed else 'insufficient' if insufficient else 'retry' if error else old['status']
    if not error and not confirmed and state=='retry':
        state='tracked'
    db.execute('update vpn_jobs set status=?,attempts=?,due=?,reason=?,etag=?,modified=? where url=?',
      (state,n,due,error,info.get('etag') if not error else None,info.get('modified') if not error else None,url))
