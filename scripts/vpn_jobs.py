"""Private job queue. Classification predicts priority, never validates a claim."""
from datetime import datetime, timedelta
import re
from urllib.parse import urlsplit
from vpn_discovery import public_link
from vpn_pipeline import DIRECTORY, EVIDENCE_CODES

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


def priority(url,known,linked):
    """Scheduling hints only. Publication still requires the normal evidence gates."""
    u=urlsplit(url)
    path=u.path.strip('/').lower()
    if not path and u.hostname in known:
        return 0,'official_home'
    if not path and url in linked:
        return 1,'corroboration_lead'
    if u.hostname in known:
        kind=classify(url,known)
        if kind in ('free_plan','paid_plan','offer'):
            return 2,kind
        if kind=='announcement':
            return 4,kind
    if path in ('pricing','plans','free','free-vpn','offers','promotions') and ('https://'+u.netloc+'/') in linked:
        return 2,'issuer_terms'
    if not path or (path=='pricing' and url in linked):
        return 3,'possible_issuer'
    if u.hostname=='github.com' and len(path.split('/'))==2:
        return 5,'repository'
    return 6,'other'


def schedule(db,sources,stamp,client,report):
    limit=client.budget
    usage=report['allocation']=dict.fromkeys(WEIGHTS,0)
    targets=report['targets']={k:limit*w//100 for k,w in WEIGHTS.items()}
    targets['verify']+=limit-sum(targets.values())
    buckets={k:{} for k in WEIGHTS}
    seen=set()
    ranks=report['priority_checked']={}
    processed=0
    known={}
    linked=set()
    def refresh():
        known.update((urlsplit(u).hostname,t) for u,t in db.execute(
            'select official_url,service_type from vpn_services where archived_at is null'))
        linked.update(r[0] for r in db.execute(
            "select url from vpn_observations where origin=? or channel='github_home'",(DIRECTORY,)))
    refresh()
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
        buckets[group][url]=priority(url,known,linked) if group in ('verify','update') else (0,'other')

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
        queue=buckets[group]
        # Every sixth candidate uses queue order to avoid starving old leads.
        if group=='verify' and processed%6==5:
            url=next(iter(queue))
        else:
            url=min(queue,key=lambda u:queue[u][0])
        _,label=queue.pop(url)
        host=urlsplit(url).hostname
        if host in down:
            continue
        if group=='verify':
            processed+=1
            ranks[label]=ranks.get(label,0)+1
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
            refresh()
            for queued in buckets['verify']:
                buckets['verify'][queued]=priority(queued,known,linked)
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
