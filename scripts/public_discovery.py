"""Shared, bounded public link discovery. No active content or authentication."""
import json
import re
from html.parser import HTMLParser
from urllib.parse import urlsplit, quote
from xml.etree import ElementTree as ET
from vpn_discovery import public_link

DEAL=re.compile(r'(?i)free|trial|promo|pricing|plans?|bonus|coupon|discount|referr?al|invite|reward|credits?|offers?|deals?|免费|赠送|试用|邀请|优惠|活动|月付|套餐|不限时|gratuit|gratis|無料|무료')
AI=re.compile(r'(?i)\bai\b|llm|inference|gpu|agent|speech|text.to.|diffusion|token|模型|智能体|算力|图像|语音|推理|生成')
VPN=re.compile(r'(?i)vpn|机场|clash|mihomo|shadowrocket|sing-box|节点|wireguard|流量')


def public(origin,link):
    if not isinstance(link,str) or not link.strip() or link.startswith('#'):
        return None
    url=public_link(origin,link)
    if url and not re.search(r'(?i)/(?:signup|register|signin|checkout|billing/account|dashboard|redeem|logout|admin|password|session|users?|r|go|aff|invite)(?:/|$)',urlsplit(url).path):
        return url


def github(term,page=1):
    return 'https://api.github.com/search/repositories?q='+quote(term)+'&per_page=100&page='+str(page)


class Anchors(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows=[]
        self.href=None

    def handle_starttag(self,tag,attrs):
        if tag=='a':
            self.href=dict(attrs).get('href')
            self.label=''

    def handle_data(self,data):
        if self.href:
            self.label=(self.label+data)[:180]

    def handle_endtag(self,tag):
        if tag=='a' and self.href:
            if len(self.rows)<1000:
                self.rows.append((self.href,self.label))
            self.href=None


def links(origin,body):
    if re.search(r'(?i)<(?:rss|feed|rdf:RDF)\b',body[:1024]):
        if re.search(r'(?i)<!DOCTYPE|<!ENTITY',body):
            return
        try:
            root=ET.fromstring(body)
        except ET.ParseError:
            return
        for entry in list(root.iter())[:5000]:
            if entry.tag.split('}')[-1] not in ('entry','item'):
                continue
            title=next((x.text or '' for x in entry if x.tag.endswith('title')),'')
            for x in entry:
                if x.tag.endswith('link') and x.get('rel','alternate')=='alternate':
                    url=public(origin,x.get('href') or x.text)
                    if url:
                        yield url,title[:180]
        return
    parser=Anchors()
    parser.feed(re.sub(r'(?is)<(script|style|template)\b.*?</\1>',' ',body))
    for href,label in parser.rows:
        url=public(origin,href)
        if url:
            yield url,label


def repositories(url,body):
    for item in json.loads(body).get('items',[])[:100]:
        if not isinstance(item,dict) or item.get('private') or item.get('archived'):
            continue
        repo=public(url,item.get('html_url'))
        home=public(url,item.get('homepage'))
        if repo and re.fullmatch(r'https://github\.com/[\w.-]+/[\w.-]+',repo):
            yield repo,home,str(item.get('description') or '')[:240]


def indexed(rows,topic):
    """Accept public search hits as leads only. Never store excerpts or raw queries."""
    for item in rows:
        if not isinstance(item,dict):
            continue
        url=public('https://example.invalid/',item.get('url'))
        title=str(item.get('title',''))[:300]
        if url and str(item['url']).startswith('https://') and topic.search(title) and DEAL.search(title):
            yield url,title
