"""AI discovery queue. Only verified issuer pages can publish into ai_benefits."""
import hashlib
import json
import re
from collections import Counter
from datetime import date, timedelta
from html import unescape
from urllib.parse import urlsplit
from public_discovery import AI, DEAL, public, links, repositories, github, indexed

CHANNELS={
    'https://openai.com/news/rss.xml':'announcement',
    'https://huggingface.co/blog/feed.xml':'announcement',
    'https://blog.google/technology/ai/rss/':'announcement',
    'https://dev.to/feed/tag/ai':'community',
    'https://www.reddit.com/r/LocalLLaMA/new.rss':'community',
    'https://www.futuretools.io/':'directory',
    'https://www.toolify.ai/':'directory',
    'https://github.com/topics/free-ai-api':'directory',
    'https://github.com/topics/awesome-ai-tools':'directory',
}
QUERIES=('free LLM inference API','AI coding free tier','AI agent credits','免费 GPU 算力',
         'AI 图片 视频 免费','speech generation free credits','AI cloud trial','AI 注册赠送 邀请奖励',
         'AI API 無料','AI tokens gratis','AI promo code','IA offre gratuite')
TYPES={'invite':'referral|invite|邀请','trial':'trial|试用|essai','coupon':'coupon|promo code|优惠码',
       'signup':'sign.?up|注册|welcome bonus','limited':'limited time|限时','tokens':'tokens?|赠送额度',
       'free_plan':'free plan|free tier|免费套餐|免费计划|無料プラン|plan gratis|forfait gratuit'}
CATEGORIES={'gpu':'gpu|算力','coding':'coding|code assistant|编程','image_video':'image|video|图片|视频',
            'audio':'speech|voice|audio|语音|音频','agent':'agent|智能体','cloud':'cloud|云计算','api':'api|llm|模型|推理'}
SCHEMA="""
create table if not exists ai_queue(url text primary key,channel text,category text,kind text,
    state text,first_seen text,last_seen text,attempted text,misses integer default 0,etag text,modified text);
create table if not exists ai_provenance(url text,origin text,channel text,seen text,primary key(url,origin,channel));
create index if not exists ai_due on ai_queue(attempted,state);
create table if not exists ai_issuers(home text primary key, name text not null, checked text not null);
create table if not exists ai_retry(url text primary key, failures integer, due text, reason text);
create table if not exists ai_budget(day text primary key,used integer not null);
"""


def match(rules,text):
    return next((key for key,pattern in rules.items() if re.search(pattern,text,re.I)),None)


def visible(html):
    return ' '.join(unescape(re.sub(r'(?is)<(script|style|template)\b.*?</\1>|<[^>]+>',' ',html)).split())


class Discovery:
    def __init__(self,db,client,now,seeds):
        self.db,self.client,self.now=db,client,now
        self.day=now[:10]
        db.executescript(SCHEMA)
        self.issuers=set()
        self.stats=Counter(new=0,duplicates=0,bodies=0,verified=0,published=0)
        self.types=Counter()
        self.failures=Counter()
        self.reserved={r[6].rstrip('/') for r in seeds}
        self.seeds={urlsplit(r[6]).hostname:r for r in seeds if r[7].startswith('official')}
        db.execute("update ai_queue set state='expired' where url in (select source_url from ai_benefits where status='expired' and id like 'auto-offer-%')")
        self.seen=set()
        self.source_counts=Counter()
        self.before=client.used
        spent=db.execute('select used from ai_budget where day=?',(self.day,)).fetchone()
        client.budget=min(client.budget,max(0,60-(spent[0] if spent else 0)))
        from discovery_budget import bind
        bind(client,'ai',self.day,spent[0] if spent else 0)
        client.public_only=True

    def settle(self):
        used=self.client.used-self.before
        self.db.execute("""insert into ai_budget values(?,?) on conflict(day) do update set used=used+excluded.used""",(self.day,used))
        self.before=self.client.used
        self.db.commit()

    def add(self,url,origin,channel,label):
        if url.rstrip('/') in self.reserved or public(url,url)!=url:
            return
        category=match(CATEGORIES,label)
        kind=match(TYPES,label)
        added=self.db.execute("""insert or ignore into ai_queue(url,channel,category,kind,state,first_seen,last_seen)
             values(?,?,?,?,'community_lead',?,?)""",(url,channel,category,kind,self.now,self.now)).rowcount
        if added:
            self.stats['new']+=1
            self.types[kind or 'unknown']+=1
        else:
            self.stats['duplicates']+=1
            self.db.execute("update ai_queue set last_seen=?,category=coalesce(category,?),kind=coalesce(kind,?) where url=?",
                            (self.now,category,kind,url))
        self.db.execute('insert or replace into ai_provenance values(?,?,?,?)',(url,origin,channel,self.now))

    def extract(self,url,body,channel):
        if channel=='github':
            for repo,home,title in repositories(url,body):
                if home and AI.search(title+' '+repo):
                    self.add(home,repo,'github_home',title)
            return
        for target,title in links(url,body):
            if target==url:
                continue
            path=urlsplit(target).path
            same=urlsplit(target).netloc==urlsplit(url).netloc
            if channel=='candidate' and not same and not re.fullmatch(r'https://github\.com/[\w.-]+/[\w.-]+/?',url):
                continue
            if DEAL.search(title+' '+path) and (channel in ('announcement','directory','candidate','seed') or AI.search(title+' '+path)):
                self.add(target,url,channel,title+' '+path)
            elif channel=='directory' and AI.search(title+' '+path) and (not same or re.fullmatch(r'https://github\.com/[\w.-]+/[\w.-]+',target)):
                self.add(target,url,channel,title)

    def issuer(self,url,body):
        host=urlsplit(url).hostname
        if host in self.seeds and host not in ('github.com','huggingface.co'):
            return self.seeds[host][1]
        if host in ('github.com','dev.to','www.reddit.com','huggingface.co'):
            return
        refs={r[0] for r in self.db.execute("""select origin from ai_provenance
            where channel='github_home' and (url=? or url=?)""",(url,'https://'+host+'/'))}
        home='https://'+host+'/'
        if not refs.intersection(t.rstrip('/') for t,_ in links(url,body)):
            # Require both a recent verified root and a direct, same-origin link.
            previous=self.db.execute('''select i.name from ai_issuers i join ai_provenance p on p.origin=i.home
                where i.home=? and p.url=? and p.channel='candidate' and p.seen>=i.checked
                and julianday(?)-julianday(i.checked) between 0 and 14''',(home,url,self.now)).fetchone()
            return previous[0] if previous else None
        for block in re.findall(r"""(?is)<script\b[^>]*type=["']application/ld\+json["'][^>]*>(.*?)</script>""",body)[:12]:
            try:
                obj=json.loads(block)
            except (ValueError,RecursionError):
                continue
            if isinstance(obj,dict) and obj.get('@type')=='Organization' and obj.get('url') in ('https://'+host,'https://'+host+'/'):
                name=obj.get('name')
                if isinstance(name,str) and re.fullmatch(r'[\w .-]{2,55}',name):
                    return name

    def campaign(self,url,body,text,name):
        """Only a first-party dated zero-price offer with matching visible terms."""
        if re.search(r'(?i)paid users|after purchase|auto.renew|subscription required|仅限付费|购买后|自动续费|已结束|已下线',text):
            return 'pending_review'
        if not re.search(r'(?i)no credit card required|无需绑卡',text):
            return 'pending_review'
        offers=[]
        for block in re.findall(r"""(?is)<script\b[^>]*type=["']application/ld\+json["'][^>]*>(.*?)</script>""",body)[:12]:
            try:
                obj=json.loads(block)
            except (ValueError,RecursionError):
                continue
            if isinstance(obj,dict) and obj.get('@type')=='Offer' and obj.get('url')==url:
                offers.append(obj)
        if len(offers)!=1:
            return 'pending_review'
        obj=offers[0]
        title=obj.get('name')
        end=obj.get('validThrough')
        if not isinstance(title,str) or not re.fullmatch(r'[\w .-]{4,90}',title) or title not in text:
            return 'pending_review'
        if not isinstance(end,str) or not re.fullmatch(r'\d{4}-\d\d-\d\d',end) or end not in text:
            return 'pending_review'
        if obj.get('validFrom') is not None and not isinstance(obj['validFrom'],str):
            return 'pending_review'
        if not re.fullmatch(r'0(?:\.0{1,2})?',str(obj.get('price'))) or (obj.get('validFrom') or '')>self.day:
            return 'pending_review'
        expires=(date.fromisoformat(end)+timedelta(days=1)).isoformat()+'T00:00:00Z'
        if expires[:10]<=self.day:
            old=self.db.execute("select * from ai_benefits where id like 'auto-offer-%' and source_url=? and archived_at is null",(url,)).fetchone()
            if old and old['description']==title and old['expires_at']<=expires:
                self.history(old)
                self.db.execute("update ai_benefits set status='expired',archived_at=? where id=?",(self.now,old['id']))
            return 'expired'
        kind=match(TYPES,title)
        category=match(CATEGORIES,text)
        if kind not in ('signup','trial','invite','limited','tokens') or not category or not AI.search(text):
            return 'pending_review'
        if not re.search(r'(?i)\bfree\b|免费',title):
            return 'pending_review'
        ident='auto-offer-'+hashlib.sha256(url.encode()).hexdigest()[:24]
        previous=self.db.execute('select * from ai_benefits where id=?',(ident,)).fetchone()
        if previous and (previous['platform_name']!=name or (previous['archived_at'] and previous['status']!='paused')):
            return 'pending_review'
        if self.db.execute('select 1 from ai_benefits where id<>? and (campaign_url=? or rules_url=?)',(ident,url,url)).fetchone():
            return 'pending_review'
        if previous and (previous['archived_at'] or (previous['expires_at'],previous['description'],previous['category'])!=(expires,title,category)):
            self.history(previous)
        self.db.execute("""insert into ai_benefits(id,platform_name,display_name,english_name,category,benefit_type,
          region_scope,requires_invite,official_url,campaign_url,rules_url,description,status,confidence,
          source_url,source_type,checked_at,expires_at)
          values(?,?,?,?,?,?,'unknown',?,?,?,?,?,'official_confirmed','high',?,'official',?,?)
          on conflict(id) do update set archived_at=null,status=excluded.status,category=excluded.category,benefit_type=excluded.benefit_type,
          description=excluded.description,requires_invite=excluded.requires_invite,checked_at=excluded.checked_at,
          expires_at=excluded.expires_at""",(ident,name,name,name,category,kind,int(kind=='invite'),
            'https://'+urlsplit(url).netloc+'/',url,url,title,url,self.now,expires))
        self.stats['verified']+=1
        self.stats['published']+=int(not previous)
        return 'official_confirmed'

    def verify(self,url,body):
        text=visible(body)
        name=self.issuer(url,body)
        if not name:
            return 'community_lead'
        if not re.search(r'(?i)<title[^>]*>[^<]*'+re.escape(name),body):
            return 'pending_review'
        host=urlsplit(url).hostname
        if host not in self.seeds:
            self.issuers.add(host)
            if url=='https://'+host+'/':
                self.db.execute('insert or replace into ai_issuers values(?,?,?)',(url,name,self.now))
        if re.fullmatch(r'/(?:[a-z]{2}/)?(?:promotions?|campaigns?|offers?|trials?|credits|events?)(?:/[\w-]+)?/?',urlsplit(url).path):
            return self.campaign(url,body,text,name)
        if not re.fullmatch(r'/(?:[a-z]{2}/)?(?:pricing|plans|free|free-tier)?/?',urlsplit(url).path):
            return 'pending_review'
        ident='auto-'+hashlib.sha256(urlsplit(url).netloc.encode()).hexdigest()[:24]
        previous=self.db.execute('select * from ai_benefits where id=?',(ident,)).fetchone()
        if re.search(r'(?i)free (?:tier|plan) (?:has ended|discontinued|no longer available)|免费套餐已下线',text):
            if previous and previous['source_url']==url and not previous['archived_at']:
                self.history(previous)
                self.db.execute("update ai_benefits set archived_at=?,status='paused' where id=?",(self.now,ident))
            return 'invalid'
        category=match(CATEGORIES,text)
        if re.search(r'(?i)no free|not free|discontinued|paid users only|仅限付费|暂无免费|不提供免费',text):
            return 'pending_review'
        if not category or not AI.search(text) or not re.search(TYPES['free_plan'],text,re.I):
            return 'pending_review'
        if not re.search(r'(?i)no credit card required|无需绑卡',text) or re.search(r'(?i)free trial|auto.renew|limited time|not available|付费后|限时|已结束',text):
            return 'pending_review'
        self.stats['verified']+=1
        if urlsplit(url).hostname in self.seeds:
            return 'official_free_plan'
        if previous and previous['source_url']!=url:
            return 'official_free_plan'
        if self.db.execute("select 1 from ai_benefits where id<>? and (lower(english_name)=lower(?) or official_url=?)",
                           (ident,name,'https://'+urlsplit(url).netloc+'/')).fetchone():
            return 'official_free_plan'
        if previous and ((previous['archived_at'] and previous['status']!='paused') or previous['display_name']!=name):
            return 'pending_review'
        amounts=set(re.findall(r'(?i)\bfree (?:tier|plan)\s*[:–-]?\s*(\d{1,10})\s+(tokens?|credits?|requests?)\s+(?:per|/)\s*(day|month)\b',text))
        quota,unit,period=next(iter(amounts)) if len(amounts)==1 else (None,None,None)
        if previous and (previous['archived_at'] or previous['category']!=category or (quota and (previous['quota_value'],previous['quota_unit'],previous['refresh_period'])!=(quota,unit,period))):
            self.history(previous)
        self.db.execute("""insert into ai_benefits(id,platform_name,display_name,english_name,category,benefit_type,
            region_scope,official_url,rules_url,description,status,confidence,source_url,source_type,checked_at)
            values(?,?,?,?,?,'free_plan','unknown',?,?,'官方免费计划，额度和资格以当前规则为准。',
            'official_free_plan','high',?,'official',?)
            on conflict(id) do update set archived_at=null,status=excluded.status,checked_at=excluded.checked_at,category=excluded.category""",
            (ident,name,name,name,category,'https://'+urlsplit(url).netloc+'/',url,url,self.now))
        if quota:
            self.db.execute("update ai_benefits set quota_value=?,quota_unit=?,refresh_period=? where id=?",(quota,unit,period,ident))
        self.stats['published']+=int(not previous)
        return 'official_free_plan'

    def history(self,row):
        self.db.execute('insert into ai_history values(?,?,?)',(row['id'],self.now,json.dumps(dict(row))))

    def get(self,url):
        try:
            return self.client.get(url)
        finally:
            self.settle()

    def failed(self,url,error):
        reason=str(error)
        self.failures[reason]+=1
        old=self.db.execute('select failures from ai_retry where url=?',(url,)).fetchone()
        n=min(5,old[0]+1 if old else 1)
        due=(date.fromisoformat(self.day)+timedelta(days=2**(n-1))).isoformat()
        self.db.execute('insert or replace into ai_retry values(?,?,?,?)',(url,n,due,reason))

    def run(self,hits):
        for url,title in indexed(hits,AI):
            self.stats['index_matches']+=1
            self.add(url,url,'index',title)
        for row in self.db.execute('select url from ai_leads where url not in (select url from ai_queue)'):
            self.add(row[0],row[0],'legacy','')
        day=date.fromisoformat(self.day).toordinal()
        sources=list(CHANNELS.items())
        pos=day%len(sources)
        sources=sources[pos:]+sources[:pos]
        sources.insert(0,(github(QUERIES[day%len(QUERIES)]),'github'))
        sources.insert(4,(github(QUERIES[(day+5)%len(QUERIES)]),'github'))
        limit=self.client.budget
        audit=getattr(self.client,'audit_sources',False)
        self.client.budget=min(limit,44 if audit else 30)
        for i in range(60):
            if self.client.used>=self.client.budget:
                break
            row=self.db.execute("""select * from ai_queue where (attempted is null or attempted<?)
                and not exists(select 1 from ai_retry r where r.url=ai_queue.url and r.due>?)
                order by case when attempted is not null and julianday(?)-julianday(attempted)>=7 then 0
                when exists(select 1 from ai_provenance p join ai_issuers i on i.home=p.origin where p.url=ai_queue.url) then 1
                when channel='github_home' then 2
                when url like '%/pricing%' or url like '%/free%' then 3 else 4 end,attempted,first_seen limit 1""",(self.day,self.day,self.day)).fetchone()
            if sources and (audit or not row or i%2==0):
                url,channel=sources.pop(0)
                row=None
                if self.db.execute("select 1 from ai_retry where url=? and due>?",(url,self.day)).fetchone():
                    continue
                if self.db.execute("select 1 from ai_audit where id=? and day=?",(url,self.day)).fetchone():
                    continue
            elif row:
                url,channel=row['url'],'candidate'
            else:
                break
            with self.db:
                if row:
                    self.db.execute('update ai_queue set attempted=? where url=?',(self.day,url))
                else:
                    self.db.execute('insert into ai_audit values(?,?,?)',(url,self.day,'attempted'))
                if url in self.seen:
                    continue
                self.seen.add(url)
                self.client.conditional_url=url
                self.client.validators={'If-None-Match':row['etag'],'If-Modified-Since':row['modified']} if row else {}
                try:
                    reply=self.get(url)
                except (ValueError,OSError) as exc:
                    self.failed(url,type(exc).__name__)
                    continue
                code=reply.info.get('http')
                if code==304 and row and not reply.info.get('error'):
                    self.db.execute('delete from ai_retry where url=?',(url,))
                    self.db.execute('update ai_queue set misses=0 where url=?',(url,))
                    self.stats['unchanged']+=1
                    continue
                if code!=200 or reply.info.get('error') or not reply.body or reply.url.rstrip('/')!=url.rstrip('/'):
                    self.failed(url,reply.info.get('error') or code or 'empty')
                    if row and code in (404,410):
                        self.db.execute("""update ai_queue set misses=misses+1,state=case when misses>=2 then 'invalid'
                            else state end where url=?""",(url,))
                        if self.db.execute("select misses from ai_queue where url=?",(url,)).fetchone()[0]>=3:
                            old=self.db.execute("select * from ai_benefits where id like 'auto-%' and source_url=? and archived_at is null",(url,)).fetchone()
                            if old:
                                self.history(old)
                                self.db.execute("update ai_benefits set status='paused',archived_at=? where id=?",(self.now,old['id']))
                    continue
                self.db.execute('delete from ai_retry where url=?',(url,))
                self.stats['bodies']+=1
                self.source_counts[channel]+=1
                try:
                    self.extract(url,reply.body,channel)
                    if row:
                        self.stats['candidate_bodies']+=1
                        state=self.verify(url,reply.body)
                        self.stats['outcome_'+state]+=1
                        self.db.execute('update ai_queue set state=?,misses=0,etag=?,modified=? where url=?',
                                        (state,reply.info.get('etag'),reply.info.get('modified'),url))
                except (ValueError,TypeError,RecursionError):
                    self.failures['format']+=1
        self.client.budget=limit
        self.settle()
