"""Shared offline/online evidence gate. Only reviewed URLs or trusted directory + issuer metadata."""
import json, re, math
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit
from public_discovery import github
from xml.etree import ElementTree
from vpn_discovery import public_link, structured, signals

LIB=json.loads(Path(__file__).with_name("vpn_sources.json").read_text(encoding="utf8"))
ECB="https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
DIRECTORY="https://www.privacyguides.org/en/vpn/"
RULES={s['url']:s for s in LIB['rules']}

def prepare(db):
    db.executescript((Path(__file__).resolve().parents[1]/'migrations/0012_vpn_pipeline.sql').read_text(encoding='utf8'))
    db.execute("""insert or ignore into vpn_origin_dates select p.service_id,p.started,'launch',s.longevity_evidence
       from vpn_profiles p join vpn_services s on p.service_id=s.id where p.started is not null and s.longevity_evidence is not null""")
    db.execute("""insert or ignore into vpn_requirements select id,case when category='邀请奖励' then 'invite'
       when category in ('长期免费套餐','免费流量活动') then 'signup' else 'unknown' end,source from vpn_benefits""")

def rate(db,code):
    r=db.execute('select * from vpn_rates where currency=? order by day desc limit 1',(code,)).fetchone()
    return dict(r) if r else None

def fx(db,url,body,stamp):
    if url==ECB:
        if '<!DOCTYPE' in body.upper() or '<!ENTITY' in body.upper():
            raise ValueError('unsafe XML')
        root=ElementTree.fromstring(body)
        cube=next(c for c in root.iter() if c.get('time'))
        day=cube.get('time')
        rates={c.get('currency'):float(c.get('rate')) for c in cube}
    else:
        if not re.fullmatch(r'https://www.ecb.europa.eu/stats/exchange/eurofxref/shared/pdf/\d{4}/\d{2}/\d{8}.pdf',url):
            raise ValueError('unknown rate source')
        day=datetime.strptime(url[-12:-4],'%Y%m%d').date().isoformat()
        if datetime.fromisoformat(day).strftime('%d %B %Y') not in body:
            raise ValueError('rate date')
        rates={c:float(v) for c,v in re.findall(r'(USD|CNY) (?:US dollar|Chinese yuan renminbi) (\d+\.\d+)',body)}
    if date.fromisoformat(day)>date.fromisoformat(stamp[:10]) or not (0.1<rates['USD']<10 and 1<rates['CNY']<30):
        raise ValueError('unexpected rates')
    for code,value in [('EUR',rates['CNY']),('USD',rates['CNY']/rates['USD']),('CNY',1)]:
        if not math.isfinite(value):
            raise ValueError('invalid FX')
        db.execute('insert or ignore into vpn_rates values(?,?,?,?,?)',(day,code,value,url,stamp))
        db.execute("""update vpn_plans set cny=round(amount*?,2),fx_date=?,fx_source=?
            where currency=? and (fx_date is null or fx_date<?) and archived_at is null""",(value,day,url,code,day))
    return day

def observe(db,url,origin,kind,stamp,error=None,sid=None):
    grade='official' if sid and not error else 'lead'
    retry=(datetime.fromisoformat(stamp.replace('Z','+00:00'))+timedelta(hours=24)).strftime('%Y-%m-%dT%H:%M:%SZ')
    db.execute("""insert into vpn_observations values(?,?,?,?,?,?,?,?,?)
      on conflict(url,origin) do update set grade=excluded.grade,reason=excluded.reason,
      service_id=coalesce(excluded.service_id,service_id),last_seen=excluded.last_seen,retry_at=excluded.retry_at""",
      (url,origin,kind,grade,sid,stamp,stamp,error,retry))

def queue(db,stamp):
    channels=list(LIB['channels'].items())
    offset=date.fromisoformat(stamp[:10]).toordinal()%len(channels)
    # Keep the independent directory and both rotating searches ahead of lower yield pages.
    sources={DIRECTORY:(None,'directory')}
    sources[ECB]=(None,'fx')
    for url,s in RULES.items():
        if s.get('corroboration'):
            sources[s['corroboration']]=(None,'homepage')
        sources[url]=(s['id'],'publisher')
    current=db.execute("select value from vpn_progress where key='search'").fetchone()
    pos=int(current[0]) if current else 0
    for group in ('queries','benefit_queries'):
        row=db.execute('select value from vpn_progress where key=?',(group,)).fetchone()
        i=int(row[0]) if row else pos or date.fromisoformat(stamp[:10]).toordinal()%len(LIB[group])
        term=LIB[group][i%len(LIB[group])]
        page=1+(i//len(LIB[group]))%10
        sources[github(term,page)]=(None,'github')
    for url,kind in channels[offset:]+channels[:offset]:
        sources.setdefault(url,(None,kind))
    for r in db.execute("""select distinct o.url from vpn_observations o left join vpn_sources s on s.url=o.url
      where o.channel in ('directory','github_home','related','github_navigation','rss','telegram','deals','announcement','publisher','website','official','community')
      and o.url<>o.origin and (s.last_attempt is null or (s.last_attempt<? and not exists
      (select 1 from vpn_observations f where f.url=o.url and f.origin=f.url and f.reason is not null and f.retry_at>?)))
      order by s.last_attempt,o.first_seen limit 16""",(stamp[:10],stamp)):
        if public_link(r[0],r[0])==r[0]:
            sources.setdefault(r[0],(None,'candidate'))
    return sources

def validate(s,text):
    text=re.sub(r'[\s|*#]+',' ',text)
    if not all(re.search(pattern,text,re.I) for pattern in s.get('checks',[])):
        return False
    return True

def publish(db,s,stamp,plan,snapshot,save):
    home=s['home']
    url=s['url']
    # Exact canonical website, never merge by display name.
    existing=db.execute("select id from vpn_services where rtrim(official_url,'/')=?",(home.rstrip('/'),)).fetchone()
    sid=existing[0] if existing else s['id']
    if db.execute('select 1 from vpn_evidence where service_id=? and url=? and checked_at>?',(sid,url,stamp)).fetchone():
        raise ValueError('stale evidence')
    if not existing and db.execute("select 1 from vpn_services where id=?",(sid,)).fetchone():
        raise ValueError('identity conflict')
    db.execute("""insert or ignore into vpn_services(id,name,service_type,official_url,status,confidence,
      evidence_source,checked_at) values(?,?,?,?,'official','official',?,?)""",(sid,s['name'],s.get('type','vpn'),home,url,stamp))
    db.execute('update vpn_services set checked_at=max(checked_at,?) where id=?',(stamp,sid))
    db.execute("""insert or ignore into vpn_profiles(service_id,english_name,domains,first_seen,modified,platforms,
      protocols,formats,has_app) values(?,?,?,?,?,?,'[]','[]',?)""",(sid,s['name'],json.dumps([home]),stamp,stamp,
      json.dumps(s.get('platforms',[])),s.get('app')))
    for client,mode in s.get('import_modes',{}).items():
        if db.execute('select 1 from vpn_compat where service_id=? and client=? and checked_at>?',(sid,client,stamp)).fetchone():
            continue
        save(db,'compat',dict(service_id=sid,client=client,mode=mode,instructions='官方明确说明',source=url,checked_at=stamp),['service_id','client'])
    if s.get('protocol_set'):
        previous=json.loads(db.execute('select protocols from vpn_profiles where service_id=?',(sid,)).fetchone()[0])
        db.execute('update vpn_profiles set protocols=? where service_id=?',(json.dumps(sorted(set(previous+s['protocol_set']))),sid))
    if 'free' in s:
        db.execute('update vpn_profiles set free_plan=? where service_id=?',(s['free'],sid))
    if 'since' in s:
        save(db,'origin_dates',dict(service_id=sid,since=s['since'],basis=s['basis'],source=url),['service_id'])
        db.execute('update vpn_services set longevity_evidence=? where id=?',(url,sid))
        db.execute('update vpn_profiles set started=? where service_id=?',(s['since'],sid))
    save(db,'evidence',dict(service_id=sid,url=url,kind='official',summary=s['summary'],confidence='official',checked_at=stamp),['service_id','url'])
    if s.get('unlimitedPlan'):
        r=db.execute("select * from vpn_plans where service_id=? and name=? and cycle='month'",(sid,s['unlimitedPlan'])).fetchone()
        if r:
            plan(db,sid,dict(dict(r),unlimited=1),stamp)
    for p in s.get('plans',[]):
        if p['cycle']=='month' and p['amount']<=0:
            raise ValueError('bad monthly amount')
        plan(db,sid,dict(p,source=url),stamp)
    for x in s.get('offers',[]):
        obj=dict(x)
        access=obj.pop('access')
        ident=sid+':'+x['title']
        paid=obj.pop('requires_payment',int(access in ('discount','paid')))
        status='expired' if x.get('expires_at','9999')<=stamp else 'active'
        snapshot(db,'benefits',dict(obj,id=ident,service_id=sid,source=url,first_seen=stamp,checked_at=stamp,
             requires_payment=int(paid),campaign_url=url,status=status,archived_at=stamp if status=='expired' else None))
        save(db,'requirements',dict(benefit_id=ident,access=access,evidence=url),['benefit_id'])
    observe(db,url,url,'publisher',stamp,None,sid)
    db.execute("update vpn_leads set status='confirmed' where url=?",(url,))
    return sid

EVIDENCE_CODES = frozenset("""
missing_official_identity missing_independent_evidence identity_mismatch
missing_pricing missing_billing_cycle missing_traffic missing_offer_conditions
expired_offer javascript_required insufficient_content unsupported_page_type
ambiguous_pricing rule_not_matched
""".split())


def diagnose(db,url,html,text):
    """Explain a rejected page. Never admit a record through this path."""
    if re.search(r'(?i)enable javascript|javascript (?:is )?required|请开启\s*javascript',text) or (
            len(text)<60 and re.search(r'(?i)<noscript[^>]*>[^<]*javascript',html)):
        return 'javascript_required'
    if len(text.strip())<8 and 'application/ld+json' not in html.lower():
        return 'insufficient_content'
    u=urlsplit(url)
    path=u.path.rstrip('/')
    if u.hostname=='github.com' or (path and not OFFER_PATH.fullmatch(u.path)):
        return 'unsupported_page_type'
    service=db.execute("select name from vpn_services where rtrim(official_url,'/')=? and archived_at is null",
                       ('https://'+u.netloc,)).fetchone()
    plans=list(structured(html,url,diagnostic=True))
    if len(plans)==1 and plans[0][0]!=url:
        return 'identity_mismatch'
    if service and re.search(r'(?i)<title[^>]*>',html) and not re.search(
            r'(?i)<title[^>]*>[^<]*'+re.escape(service[0]),html):
        return 'identity_mismatch'
    if path and (path not in ('/pricing','/plans') or any(o.get('amount')==0 for _,o in plans)):
        if not service:
            return 'missing_official_identity'
        if re.search(r'(?i)\bexpired\b|活动已?结束',text):
            return 'expired_offer'
        if len(plans)==1 and plans[0][1].get('end'):
            try:
                if date.fromisoformat(plans[0][1]['end'])<datetime.now(timezone.utc).date():
                    return 'expired_offer'
            except ValueError:
                pass
        return 'missing_offer_conditions'
    if not service and not corroboration(db,url,html):
        return 'missing_independent_evidence'
    if len(plans)>1:
        return 'ambiguous_pricing'
    if not plans:
        return 'missing_pricing' if service or path else 'missing_official_identity'
    off=plans[0][1]
    if not service and not re.search(r'(?i)<title[^>]*>[^<]*'+re.escape(off['name']),html):
        return 'identity_mismatch'
    if not off.get('amount'):
        return 'missing_pricing'
    if off.get('cycle')!='month' or not re.search(r'(?i)recurring monthly|billed monthly|按月付费|按月扣款',text):
        return 'missing_billing_cycle'
    return 'rule_not_matched'


OFFER_PATH=re.compile(r'/(?:[a-z]{2}/)?(?:free|free-vpn|pricing|plans|offers|promotions)(?:/[\w-]{1,32})?/?')


def corroboration(db,url,html):
    directory, reciprocal = identity_sources(db,url,html)
    return bool(directory or reciprocal)


def identity_sources(db,url,html):
    """Community referrals alone cannot authorize publication. Require independent editorial listing
    and matching first-party Product, canonical brand URL, service identity and billing period."""
    directory=db.execute('select 1 from vpn_observations where url=? and origin=?',(url,DIRECTORY)).fetchone()
    u=urlsplit(url)
    if not directory and u.path.rstrip('/') in ('/pricing','/plans'):
        home='https://'+u.netloc+'/'
        directory=db.execute('''select 1 from vpn_observations a join vpn_observations b on b.origin=a.url
            where a.origin=? and a.url=? and b.url=? and b.channel in ('candidate','official','website')''',
            (DIRECTORY,home,url)).fetchone()
    repos={r[0] for r in db.execute("select origin from vpn_observations where url=? and channel='github_home'",(url,))
           if re.fullmatch(r'https://github\.com/[\w.-]+/[\w.-]+',r[0])}
    # A repo lists the homepage. Require a direct pricing link and a backlink
    # on the same host's pricing page before accepting that repo as evidence.
    if u.path.rstrip('/') in ('/pricing','/plans'):
        repos.update(r[0] for r in db.execute("""select a.origin from vpn_observations a
            join vpn_observations b on b.origin=a.url
            where a.channel='github_home' and a.url=? and b.url=? and b.channel in ('candidate','official','website')""",
            ('https://'+u.netloc+'/',url)) if re.fullmatch(r'https://github[.]com/[\w.-]+/[\w.-]+',r[0]))
    backlinks=set(re.findall(r"""(?i)<a\s+[^>]*?href=["'](https://github\.com/[\w.-]+/[\w.-]+)/?["']""",html))
    reciprocal=sorted(repos & backlinks)
    return directory, reciprocal


def candidate(db,url,html):
    directory,reciprocal=identity_sources(db,url,html)
    if public_link(url,url)!=url or (not directory and not reciprocal):
        return
    host=urlsplit(url).hostname
    if urlsplit(url).path not in ('','/','/pricing','/pricing/','/plans','/plans/'):
        return
    plans=list(structured(html,url))
    # An independently listed issuer can establish identity without publishing a price.
    if directory and not plans and urlsplit(url).path in ('','/'):
        for block in re.findall(r"""(?is)<script\b[^>]*type=["']application/ld\+json["'][^>]*>(.*?)</script>""",html)[:12]:
            try:
                org=json.loads(block)
            except (ValueError,RecursionError):
                continue
            if not isinstance(org,dict) or org.get('@type')!='Organization' or org.get('url')!=url:
                continue
            name=org.get('name')
            if not isinstance(name,str) or not re.fullmatch(r'[\w .-]{2,32}VPN',name,re.I):
                continue
            if re.search(r'(?i)<title[^>]*>\s*'+re.escape(name)+r'\b',html) and re.search(r'(?i)VPN service|VPN provider',re.sub(r'(?is)<script.*?</script>','',html)):
                return dict(home=url,name=name,id='web-'+host,url=url,summary='独立目录与官网组织声明、标题一致。未确认最低月付。')
    if len(plans)!=1:
        return
    for link,off in plans:
        name=off['name']
        airport=bool(re.fullmatch(r'[\w .-]{2,32}机场',name) and re.search(r'订阅格式|节点流量|订阅导入',html))
        if not airport and not re.fullmatch(r'[a-zA-Z0-9 .-]{2,32}VPN',name,re.I):
            continue
        if link!=url or urlsplit(link).hostname!=host or not re.search(r'(?i)<title[^>]*>[^<]*'+re.escape(name),html):
            continue
        if off.get('cycle')!='month' or not off.get('amount') or off.get('end') or off['signals']:
            continue
        visible=re.sub(r'(?is)<(script|style).*?</\1>|<[^>]+>',' ',html)
        if not re.search(r'(?i)recurring monthly|billed monthly|按月付费|按月扣款',visible):
            continue
        if not directory and not re.search(r'(?i)official website|官方网站',visible):
            continue
        details=attributes(visible)
        traffic=re.findall(r'(?i)(?:monthly traffic|每月流量)[:：] *([1-9][0-9]{0,5}) *GB\b',visible)
        plan=dict(name=name,cycle='month',amount=off['amount'],currency=off['currency'])
        if len(traffic)==1:
            plan.update(traffic_gb=int(traffic[0]),reset_period='month')
        basis='公开目录' if directory else '项目与官网双向引用 '+reciprocal[0]
        return dict(home='https://'+host+'/',name=name,id='web-'+host,url=url,
            type='airport' if airport else 'vpn',summary=basis+'，官网同名月付声明，最低档待复核。',
            plans=[plan],**details)

def official_offer(db,url,html):
    """Only explicit zero-cost terms on a confirmed issuer page, never community text."""
    u=urlsplit(url)
    if not OFFER_PATH.fullmatch(u.path):
        return
    if u.query or u.scheme!='https':
        return
    service=db.execute("select * from vpn_services where rtrim(official_url,'/')=? and archived_at is null",
                       ('https://'+u.netloc,)).fetchone()
    if not service or not re.search(r'(?i)<title[^>]*>[^<]*'+re.escape(service['name']),html):
        return
    visible=re.sub(r'\s+',' ',re.sub(r'(?is)<(script|style)\b.*?</\1>|<[^>]+>',' ',html))
    if re.search(r'(?i)auto.renew|requires payment|after purchase|paid plan|续费|付费后|购买后|付费用户|limited to|not available|expired|活动结束',visible):
        return
    if re.search(r'(?i)after purchase|requires payment|paid subscription|requires a paid|auto.renew|付费后|购买后|付费用户|仅限付费|首充|充值后',html):
        return
    entries=list(structured(html,url))
    if len(entries)!=1:
        return
    link,off=entries[0]
    if link!=url or len(off['signals'])!=1 or off.get('amount')!=0:
        return
    name=off['name']
    category=off['signals'][0]
    if name.casefold() not in visible.casefold():
        return
    card_free=bool(re.search(r'(?i)no credit card required|无需绑卡',visible))
    needs_card=bool(re.search(r'(?i)(?<!no )credit card required|必须绑卡',visible))
    if card_free==needs_card:
        return
    access={'注册赠送':'signup','邀请奖励':'invite','推荐码优惠':'code','免费试用':'free',
            '长期免费套餐':'free','限时免费':'free','免费流量活动':'free'}.get(category)
    if not access or category not in signals(name):
        return
    if re.search(r'(?i)promo code|coupon|referral|优惠码|邀请',visible) and access not in ('code','invite'):
        return
    if re.search(r'(?i)discount|% off|折扣|折优惠',visible):
        return
    trial=re.search(r'(?i)\b([1-9]\d?)[ -]day free trial\b',name)
    traffic=re.search(r'(?i)\b([1-9]\d{0,4})\s*GB\b',name)
    if (category=='免费试用' and not trial) or (category!='免费试用' and not traffic):
        return
    offer=dict(title=name,category=category,quota=trial[1]+' 天' if trial else traffic[1]+' GB',
               unit='试用' if trial else '流量',requires_card=int(needs_card),access=access,
               conditions=('需要绑卡' if needs_card else '无需绑卡')+'，'+category+'，其他资格以官方规则为准。')
    if category=='长期免费套餐':
        if off.get('end') or off.get('cycle')!='month' or not traffic or not re.search(r'(?i)per month|monthly|每月',visible):
            return
    else:
        if not off.get('end'):
            return
        try:
            end=date.fromisoformat(off['end'])
        except ValueError:
            return
        if end<datetime.now(timezone.utc).date():
            return
        offer['expires_at']=(end+timedelta(days=1)).isoformat()+'T00:00:00Z'
    return dict(home=service['official_url'],name=service['name'],id=service['id'],url=url,
                summary='官方页面与结构化零价声明匹配，截止日按 UTC 计算。',offers=[offer],
                **({'free':1} if category=='长期免费套餐' else {}))


def attributes(text):
    """Only explicit, delimited client statements count. Protocols never imply import."""
    from vpn_discovery import CLIENTS, PROTOCOLS
    modes={}
    for label,mode in [('direct import','direct'),('manual setup','manual'),('直接导入','direct'),
                       ('需转换','convert'),('手动配置','manual'),('不支持','unsupported')]:
        for client in CLIENTS:
            if re.search(r'(?i)(?:^|[.;。；])\s*'+label+r'[:：]\s*'+re.escape(client)+r'(?=\s*(?:[.;。；]|$))',text):
                if client in modes:
                    return {}
                modes[client]=mode
    protocols=[]
    for proto in PROTOCOLS:
        if re.search(r'(?i)(?:^|[.;。；])\s*(?:supported protocol|支持协议)[:：]\s*'+re.escape(proto)+r'(?=\s*(?:[.;。；]|$))',text):
            protocols.append(proto)
    return dict(import_modes=modes,protocol_set=protocols)
