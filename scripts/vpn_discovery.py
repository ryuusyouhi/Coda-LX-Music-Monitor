"""Only public declarative metadata is parsed. Unconfirmed offers stay in the lead queue."""
import json
import re
from html import unescape
from urllib.parse import urlsplit, urljoin
from movie_http import canonical

CATEGORIES = {
    '邀请奖励':r'refer a friend|referral reward|邀请奖励',
    '注册赠送':r'sign.up bonus|welcome bonus|注册赠送',
    '推荐码优惠':r'promo code|coupon code|推荐码优惠',
    '免费试用':r'free trial|免费试用',
    '限时免费':r'free for a limited time|限时免费',
    '免费流量活动':r'free (?:data|traffic)|免费流量',
    '长期免费套餐':r'free plan|free tier|免费套餐',
}
CLIENTS = ('Clash Verge Rev','Clash Party','Clash','Mihomo','Shadowrocket','sing-box','Surge','Stash',
           'Quantumult X','v2rayN','v2rayNG','NekoBox','WireGuard','OpenVPN')
PROTOCOLS = ('ShadowsocksR','Shadowsocks','Trojan','VLESS','VMess','Hysteria2','TUIC','AnyTLS','WireGuard','OpenVPN','IKEv2')

def signals(text):
    found=[label for label,pattern in CATEGORIES.items() if re.search(pattern,text,re.I)]
    found.extend(v for v in PROTOCOLS if re.search(r'\b'+re.escape(v)+r'\b',text,re.I))
    for match in re.finditer(r'(直接导入|需转换|手动配置|不支持|direct import|manual setup|not supported)[:： ]{0,3}('+
                             '|'.join(map(re.escape,CLIENTS))+r')(?![a-zA-Z])', text,re.I):
        found.append(match.group(1)+' '+match.group(2))
    return list(dict.fromkeys(found))[:40]

def public_link(origin,href):
    try:
        if not isinstance(href,str):
            return None
        u=urlsplit(urljoin(origin,unescape(href)))
        if u.scheme!='https' or u.query or u.username or u.password or '%' in u.path or re.search(
            r'(?i)invite|referral/|token|/joinchat|/private|/api/|/sub/|/auth/|/reset/|/secret/|/[a-z0-9_-]{28,}',u.path):
            return None
        if re.search(r'(?i)(?:^|/)(?:clash|sub|subscribe|subscription|config|profiles?|client|api)/[^/]+|[0-9a-f]{16,}|/[^/]*\.(?:yaml|yml|conf|json|txt)$',u.path):
            return None
        return canonical(u._replace(fragment='').geturl())
    except (TypeError,ValueError):
        return None

def structured(body,origin,*,diagnostic=False):
    for raw in re.findall(r"""(?is)<script\b[^>]*type=["']application/ld\+json["'][^>]*>(.*?)</script>""",body)[:16]:
        if len(raw)>150000:
            continue
        try:
            data=json.loads(raw)
        except (ValueError,RecursionError):
            continue
        nodes=data if isinstance(data,list) else [data]
        for obj in nodes[:100]:
            if not isinstance(obj,dict):
                continue
            graph=obj.get('@graph')
            for item in [obj,*(graph[:50] if isinstance(graph,list) else [])]:
                if not isinstance(item,dict) or item.get('@type') not in ('Offer','Service','Product','SoftwareApplication'):
                    continue
                offers=item.get('offers',[item])
                for off in (offers if isinstance(offers,list) else [offers])[:30]:
                    if not isinstance(off,dict):
                        continue
                    label=off.get('name') or item.get('name')
                    if not isinstance(label,str) or not re.fullmatch(r'[\w +().\-·]{2,75}',label):
                        continue
                    link=public_link(origin,off.get('url') or item.get('url') or origin)
                    if not link:
                        continue
                    spec=off.get('priceSpecification') or {}
                    if not isinstance(spec,dict):
                        continue
                    value=str(off.get('price',spec.get('price','')))
                    currency=off.get('priceCurrency',spec.get('priceCurrency'))
                    cycle={'P1M':'month','P3M':'quarter','P1Y':'year','P12M':'year'}.get(str(spec.get('billingDuration')))
                    end=off.get('validThrough') or off.get('priceValidUntil')
                    hints=signals(label+' '+str(off.get('description',''))[:512])
                    out={'name':label,'signals':hints}
                    if re.fullmatch(r'\d{1,6}(?:\.\d{1,2})?',value) and currency in ('USD','EUR','CNY'):
                        out.update(amount=float(value),currency=currency,cycle=cycle)
                    if isinstance(end,str) and re.fullmatch(r'\d{4}-\d\d-\d\d',end):
                        out['end']=end
                    if hints or cycle or (diagnostic and 'amount' in out):
                        yield link,out
