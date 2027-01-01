"""Do not evaluate downloaded expressions. All output evidence is local rule text."""

import json
import re
from urllib.parse import urlsplit, urljoin
from html.parser import HTMLParser
import json5
from movie_http import canonical


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.title = ""
        self.in_title = False

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self.in_title = True
        if tag == "a" and dict(attrs).get("href"):
            self.links.append(dict(attrs)["href"])

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.title += data


def clean_urls(values, base):
    result = {}
    for v in values:
        if not isinstance(v, str) or not v or v.startswith(("#", "//localhost")):
            continue
        try:
            u = urljoin(base, v.strip())
            result.setdefault(canonical(u), u)
        except ValueError:
            continue
    return list(result.values())


def markdown_urls(text, base):
    """Extract Markdown destinations and bare public URLs without fetching."""
    values = re.findall(r"\[[^\]]*\]\((https?://[^\s)]+)\)", text, re.I)
    values += re.findall(r"(?<![\[(])(https?://[^\s<>)\]]+)", text, re.I)
    return clean_urls(values, base)


def classify(text, url, kind=""):
    text = text.lstrip("\ufeff \r\n\t")
    unknown = (None, 0, [])
    if not text:
        return (*unknown, "空响应")
    if re.match(
        r"(?i)(?:40[134]|50[0234]|not found|access denied|error\b|页面不存在)", text
    ):
        return (*unknown, "错误页")
    if text.startswith("<"):
        parsed = urlsplit(url)
        if parsed.hostname in ("github.com", "www.github.com") and re.match(
            r"^/[^/]+/[^/]+(?:/(?:issues|pulls|pull|actions|releases|tree|blob))?/?$",
            parsed.path,
            re.I,
        ):
            return (*unknown, "GitHub项目页面或协作页面不是影视网站")
        doc = Links()
        doc.feed(text)
        if re.search(
            r"(?i)404|not found|forbidden|access denied|just a moment|error|登录|失效|无法访问",
            doc.title,
        ):
            return (*unknown, "错误或验证页")
        if (
            doc.title
            and len(text) > 200
            and not re.search(
                r"(?i)\b(?:api reference|documentation|changelog|swagger|openapi|webpack|kubernetes|npm package)\b",
                doc.title + " " + text[:2000],
            )
            and re.search(
                r"(?i)film|cinema|movie|watch|animation|livestream|影视|电影|直播|纪录片|追剧",
                text,
            )
        ):
            return "site", len(doc.links), [], ""
        return (*unknown, "网页缺少公开影视内容证据")
    if text.startswith(("{", "[", "//", "/*")):
        try:
            try:
                obj = json.loads(text)
            except ValueError:
                if len(text) > 512000:
                    return (*unknown, "宽松配置超过解析限制")
                obj = json5.loads(text, allow_duplicate_keys=False)
        except (ValueError, RecursionError, OverflowError):
            return (*unknown, "配置解析失败")
        if isinstance(obj, dict):
            pending = [obj]
            visited = 0
            while pending and visited < 1000:
                node = pending.pop(0)
                visited += 1
                if isinstance(node, dict):
                    if any(
                        isinstance(node.get(k), list)
                    for k in ("sites", "urls", "stores", "storeHouse", "lives", "channels")
                    ):
                        obj = node
                        break
                    pending.extend(
                        v for v in node.values() if isinstance(v, (dict, list))
                    )
                elif isinstance(node, list):
                    pending.extend(node[:100])
        if not isinstance(obj, dict):
            return (*unknown, "无法确认配置结构")
        if (
            kind == "release"
            and obj.get("published_at")
            and obj.get("html_url")
            and any(
                re.search(
                    r"(?i)(?:config|tvbox|playlist|offline|本地|配置).*\.(zip|7z|rar)$",
                    str(i.get("name", "")),
                )
                for i in obj.get("assets", [])
                if isinstance(i, dict)
            )
        ):
            return "local", len(obj["assets"]), [], ""
        for key, category in [
            ("urls", "multi"),
            ("storeHouse", "multi"),
            ("stores", "multi"),
            ("sites", "single"),
            ("lives", "live"),
            ("channels", "live"),
        ]:
            arr = obj.get(key)
            if not isinstance(arr, list):
                continue
            values = []
            for entry in arr:
                if isinstance(entry, dict):
                    v = entry.get("url") or entry.get("api") or entry.get("sourceUrl")
                    if category == "single" and not (
                        entry.get("name") or entry.get("key")
                    ):
                        continue
                else:
                    v = entry
                if isinstance(v, str) and v.startswith(
                    ("https://", "http://", "./", "../", "/")
                ):
                    values.append(v)
            urls = clean_urls(values, url)
            if urls:
                return category, len(urls), urls, ""
            if category == "single" and any(
                isinstance(it, dict)
                and it.get("key")
                and it.get("name")
                and isinstance(it.get("api"), str)
                and it["api"].startswith("csp_")
                for it in arr
            ):
                return "single", len(arr), [], ""
        return (*unknown, "无可识别的公开站点或仓库列表")
    lines = [s.strip() for s in text.splitlines() if s.strip()]
    if text.startswith("#EXTM3U") and any(
        s.startswith(("#EXTINF:", "#EXT-X-STREAM-INF:", "#EXT-X-TARGETDURATION:"))
        for s in lines
    ):
        entries = [s for s in lines if not s.startswith("#")]
        if any(
            re.match(r"(?i)(?:https?://|[^<>\s]+\.(?:ts|m3u8|m4s)(?:\?|$))", x)
            for x in entries
        ):
            return "live", len(entries), clean_urls(entries, url), ""
    entries = [
        s.split(",", 1)[1].strip()
        for s in lines
        if re.match(r"^[^,<>]{1,120},\s*https?://", s)
    ]
    urls = clean_urls(entries, url)
    if urls and len(entries) >= max(1, len(lines) // 3):
        return "live", len(urls), urls, ""
    if markdown_urls(text, url):
        return (*unknown, "Markdown文本无结构化配置")
    return (*unknown, "未知格式或无有效条目")


RULES = [
    (
        "medium",
        "P2P 上传或共享开关",
        r'(?:p2p[_-]?upload|shareBandwidth|bandwidthSharing|enableUpload|peerUpload)["\s:=]+(?:true|1|on)\b',
    ),
    (
        "medium",
        "后台定时网络调用",
        r"(?:setInterval|backgroundSync)\s*\(.{0,180}?(?:fetch\(|sendBeacon|XMLHttpRequest)",
    ),
    (
        "medium",
        "远程动态执行线索",
        r"(?:eval|new Function)\s*\(.{0,100}?(?:fetch|atob|responseText|http)",
    ),
    (
        "medium",
        "代理或隧道启用",
        r'(?:tunnelEnabled|reverseProxy|proxyForward|socksProxy)["\s:=]+(?:true|1|https?://|socks)',
    ),
    (
        "medium",
        "设备标识上报线索",
        r"(?:report|beacon|telemetry|upload).{0,80}?(?:imei|android_id|deviceId|macAddress)",
    ),
    ("low", "远程脚本引用", r'<script[^>]{0,250}src=["\x27]https?://'),
    (
        "low",
        "广告或统计组件",
        r"doubleclick\.net|google-analytics|googletagmanager|trackingPixel|sendBeacon\(",
    ),
    ("low", "外部代码或二进制组件未执行", r"\.(?:jar|dex|so|apk|exe|js)(?:\b|\?)"),
    (
        "low",
        "混淆或编码内容无法完全审查",
        r"\\x[0-9a-f]{2}\\x[0-9a-f]{2}|eval\s*\(|[a-z0-9+/]{600}={0,2}",
    ),
    (
        "low",
        "代理配置需核实",
        r'["\x27](?:proxy|tunnel|forward)["\x27]\s*:\s*["\x27]https?://',
    ),
]


def analyze(text, url, digest, policy):
    policy = policy or {}
    confirmed_hashes = set(policy.get("confirmedHashes", []))
    confirmed_domains = set(policy.get("confirmedDomains", []))
    levels = ["normal", "low", "medium", "high"]
    evidence = []
    score = 0
    if digest and digest in confirmed_hashes:
        score = 3
        evidence.append("内容摘要命中已确认风险清单")
    hosts = set(re.findall(r"(?i)https?://([a-z0-9.-]+)", text.lower()))
    host = urlsplit(url).hostname
    hosts.add(host)
    if any(
        h and (h == x or h.endswith("." + x))
        for h in hosts
        for x in confirmed_domains
    ):
        score = 3
        evidence.append("引用域名命中已确认风险清单")
    for level, label, pattern in RULES:
        hit = re.search(pattern, text, re.I)
        if hit:
            score = max(score, levels.index(level))
            evidence.append(
                label + " · 第" + str(text.count("\n", 0, hit.start()) + 1) + "行"
            )
    if len(hosts) > 1 and re.search(
        r"(?i)sendBeacon|trackingPixel|backgroundSync|reportUrl", text
    ):
        evidence.append("包含跨域上报引用，必要性未验证")
        score = max(1, score)
    return (levels[score] if score or text else "unknown"), evidence
