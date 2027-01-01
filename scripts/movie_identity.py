"""Auditable public identity knowledge base lookup."""
import hashlib, json, re
from urllib.parse import urlsplit

NAV_SOURCE = "https://yinghezhinan.com/tvbox-jsonlist/"
PUBLIC_NAMES = {
    "9763.kstore.vip/aowu.json": ("嗷呜", "用户确认的公开频道公告", "high"),
    "9280.kstore.vip/newwex.json": ("王二小", "公开导航页面地址对应", "high"),
}

def canonical(url):
    p=urlsplit(url); return (p.hostname or "").lower()+p.path.rstrip("/")

def lookup(url):
    key=canonical(url)
    for suffix, value in PUBLIC_NAMES.items():
        if key == suffix and not urlsplit(url).query:
            return {"name":value[0],"source":"https://t.me/aowudanmu" if suffix=="9763.kstore.vip/aowu.json" else NAV_SOURCE,"evidence":value[1],"confidence":value[2],"alias":[]}
    return None

def identity_id(url):
    return hashlib.sha256(canonical(url).encode()).hexdigest()[:32]
