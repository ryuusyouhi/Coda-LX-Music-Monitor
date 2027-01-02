"""Pinned public HTTP. Binary media is opt-in and never receives credentials."""

import hashlib
import http.client
import ipaddress
import os
import re
import socket
import ssl
import time
import zlib
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit, unquote
from urllib.robotparser import RobotFileParser

AGENT = "LumosHubBot"
CAP = 1024 * 1024
DAILY = 180
TIMEOUT = 7
REDIRECTS = 3
BLOCK = re.compile(
    r"(?i)(?:^|[?&;/])(?:access_token|auth|jwt|api[_-]?key|key|token|passwd|password|signature|sign|cookie|session|secret|x-amz-[^=]+|x-goog-[^=]+)=|/(?:private|subscribe|subscription|sub|user|login|oauth|auth|account)(?:[/?.]|$)|[a-z0-9_-]{48,}"
)
BINARY = re.compile(
    r"(?i)\.(?:js|mjs|jar|dex|so|apk|exe|dll|wasm|zip|rar|7z|gz|mp4|avi|webm|ts|m4s|mkv|flv|mp3|aac|mov|m4a|pdf|png|jpg|svg)(?:$|/)"
)


def canonical(url, *, media=False):
    if (
        not isinstance(url, str)
        or len(url) > 1500
        or re.search(r"[\s\\\x00-\x1f\x7f]", url)
    ):
        raise ValueError("invalid")
    p = urlsplit(url)
    decoded = unquote(unquote(url))
    binary = BINARY.search(urlsplit(decoded).path)
    if (
        p.scheme not in ("http", "https")
        or p.username is not None
        or not p.hostname
        or p.port not in (None, 443 if p.scheme == "https" else 80)
        or BLOCK.search(decoded)
        or (media and (p.query or '%' in url or p.fragment))
        or (binary and not (
            media and re.fullmatch(r"(?i)\.(?:mp4|m4s|ts|webm|mkv|mp3|aac|mov|m4a|flv)",
                                   binary.group())))
    ):
        raise ValueError("policy")
    host = p.hostname.lower().rstrip(".")
    if (
        not re.fullmatch(r"[a-z0-9.-]+", host)
        or "." not in host
        or host.endswith(
            (".local", ".internal", ".localhost", ".lan", ".home", ".arpa")
        )
        or "metadata" in host
    ):
        raise ValueError("host")
    if re.match(r"^[\d.]+$", host):
        raise ValueError("IP literal")
    if re.search(
        r"(?i)(?:^|[?&/])(?:pwd|apikey|auth_key|accesskey|pass|sid|uuid|api_token|credential)=|[a-f0-9]{32,}|[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}",
        decoded,
    ):
        raise ValueError("policy")
    # Preserve query order and escapes. The separate original field is never reconstructed.
    return p._replace(netloc=host, path=p.path or "/", fragment="").geturl()


def public_ip(raw):
    a = ipaddress.ip_address(raw)
    if (
        getattr(a, "is_site_local", False)
        or not a.is_global
        or a.is_multicast
        or a.is_reserved
        or a.is_loopback
        or a.is_link_local
        or a.is_unspecified
    ):
        return False
    if a.version == 6 and (
        a.ipv4_mapped
        or a.sixtofour
        or a.teredo
        or a in ipaddress.ip_network("64:ff9b::/96")
        or a in ipaddress.ip_network("64:ff9b:1::/48")
    ):
        return False
    return raw not in ("168.63.129.16", "100.100.100.200")


def resolve(host, port):
    answers = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    if not answers or not all(public_ip(a[4][0]) for a in answers):
        raise ValueError("non-public DNS")
    return sorted(answers, key=lambda a: a[0] != socket.AF_INET)


@dataclass
class Reply:
    url: str
    body: str | bytes = ""
    info: dict = field(default_factory=dict)


class Client:
    def __init__(self, used=0, budget=DAILY, timeout=TIMEOUT, cap=CAP, retries=1):
        self.budget, self.timeout, self.cap, self.retries = (
            budget,
            timeout,
            cap,
            retries,
        )
        self.used = used
        self.rules = {}
        self.failures = {}
        self.next_at = {}
        self.ctx = ssl.create_default_context()
        self.deadline = time.monotonic() + 1800

    def one(self, url, mode, info):
        p = urlsplit(canonical(url, media=mode=="media"))
        host = p.hostname
        if getattr(self,"public_only",False) and any(host==suffix or host.endswith("."+suffix) for suffix in
                ("cloudflare.com","cloudflarestorage.com","r2.dev","workers.dev","pages.dev")):
            raise ValueError("policy")
        tls = p.scheme == "https"
        port = 443 if tls else 80
        if self.used >= self.budget or time.monotonic() > self.deadline:
            raise ValueError("budget")
        wait = self.next_at.get(host, 0) - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        debit = getattr(self, "before_request", None)
        if debit is not None:
            debit()
        self.used += 1
        self.next_at[host] = time.monotonic() + 1
        start = time.monotonic()
        answers = resolve(host, port)
        info["dns"] = list(dict.fromkeys(a[4][0] for a in answers))[:6]
        family, kind, proto, _, addr = answers[0]
        # Dial the checked numeric address; TLS still verifies the original hostname.
        sock = socket.socket(family, kind, proto)
        conn = http.client.HTTPConnection(host, port, timeout=self.timeout)
        try:
            sock.settimeout(self.timeout)
            if not public_ip(addr[0]):
                raise ValueError("address")
            sock.connect(addr)
            if sock.getpeername()[0] != addr[0]:
                raise ValueError("peer")
            if tls:
                sock = self.ctx.wrap_socket(sock, server_hostname=host)
            info["https"] = tls
            conn.sock = sock
            conn.auto_open = 0
            path = p.path + ("?" + p.query if p.query else "")
            req_headers = {
                "Host": host,
                "User-Agent": AGENT + "/2.2",
                "Accept": "application/json, text/plain, */*",
                "Accept-Encoding": "gzip, deflate",
                "Connection": "close",
            }
            if mode=="text" and getattr(self,"conditional_url",None)==url:
                for key,value in self.validators.items():
                    if value and len(value)<256 and value.isprintable() and value.isascii():
                        req_headers[key]=value
            if mode == "sample_get":
                req_headers["Range"] = "bytes=0-0"
            if host == "api.github.com" and mode not in ("media","robots") and not getattr(self,"public_only",False):
                token = (os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN") or "").strip()
                if token:
                    req_headers["Authorization"] = f"Bearer {token}"
            conn.request(
                "HEAD" if mode == "sample" else "GET",
                path,
                headers=req_headers,
            )
            r = conn.getresponse()
            if mode=="text" and getattr(self,"conditional_url",None)==url:
                info.update(etag=r.getheader("ETag"),modified=r.getheader("Last-Modified"))
            info["rate_remaining"] = r.getheader("X-RateLimit-Remaining")
            info["rate_reset"] = r.getheader("X-RateLimit-Reset")
            info["retry_after"] = r.getheader("Retry-After")
            mime = r.getheader("Content-Type", "").split(";")[0].lower()
            info.update(
                http=r.status, mime=mime, ms=round((time.monotonic() - start) * 1000)
            )
            if r.status in (301, 302, 303, 307, 308):
                return "", r.getheader("Location") or ""
            if mode == "sample":
                return "", None
            if mode == "sample_get":
                if r.status in (200, 206):
                    r.read(1)
                return "", None
            if r.status != 200:
                return "", None
            if mode == "media":
                if r.getheader("Content-Encoding","identity").lower() != "identity":
                    raise ValueError("encoded")
                chunks = bytearray()
                while len(chunks) < self.cap:
                    if time.monotonic()-start > self.timeout*2:
                        raise ValueError("timeout")
                    block = r.read1(min(32768, self.cap-len(chunks)))
                    if not block:
                        break
                    chunks.extend(block)
                info["bytes"] = len(chunks)
                return bytes(chunks), None
            if (
                not (
                    mime.startswith("text/")
                    or re.search(r"json|mpegurl|x-mpegurl|xhtml|xml", mime)
                )
                or "javascript" in mime
            ):
                raise ValueError("non-text")
            encoding = (r.getheader("Content-Encoding", "identity") or "identity").lower().strip()
            if encoding not in ("identity", "gzip", "deflate"):
                raise ValueError("encoded")
            limit = 65536 if mode == "robots" else self.cap
            if encoding == "identity" and r.length and r.length > limit:
                raise ValueError("size")
            chunks = bytearray()
            while len(chunks) <= limit:
                if time.monotonic() - start > self.timeout * 2:
                    raise ValueError("timeout")
                chunk = r.read(min(32768, limit + 1 - len(chunks)))
                if not chunk:
                    break
                chunks.extend(chunk)
            info.update(received=len(chunks), remaining_length=r.length)
            if len(chunks) > limit or r.length:
                raise ValueError("size or incomplete")
            if encoding in ("gzip", "deflate"):
                wbits = 16 + zlib.MAX_WBITS if encoding == "gzip" else zlib.MAX_WBITS
                try:
                    decomp = zlib.decompressobj(wbits)
                    raw_bytes = decomp.decompress(bytes(chunks), limit + 1)
                    if len(raw_bytes) > limit or not decomp.eof:
                        raise ValueError("size or incomplete")
                    chunks = bytearray(raw_bytes)
                except zlib.error:
                    raise ValueError("encoded")
            if b"\0" in chunks:
                raise ValueError("size or incomplete")
            info["bytes"] = len(chunks)
            info["sha256"] = hashlib.sha256(chunks).hexdigest()
            try:
                return chunks.decode("utf-8-sig"), None
            except UnicodeError:
                return chunks.decode("gb18030"), None
        finally:
            conn.close()
            sock.close()

    def allowed(self, url):
        p = urlsplit(url)
        origin = p.scheme + "://" + p.netloc
        if origin not in self.rules:
            robot = RobotFileParser()
            info = {}
            data, redirect = self.one(origin + "/robots.txt", "robots", info)
            if info["http"] in (404, 410):
                robot.parse([])
            elif info["http"] == 200 and redirect is None:
                robot.parse(data.splitlines())
            else:
                return False
            self.rules[origin] = robot
        rule = self.rules[origin]
        rate = rule.request_rate(AGENT)
        delay = max(
            rule.crawl_delay(AGENT) or 1,
            rate.seconds / max(1, rate.requests) if rate else 1,
        )
        if delay > 15 or not rule.can_fetch(AGENT, url):
            return False
        self.next_at[p.hostname] = max(
            self.next_at.get(p.hostname, 0),
            time.monotonic() + max(0, delay - 1),
        )
        return True

    def get(self, url, mode="text"):
        info = {"redirects": [], "playback": "untested"}
        for attempt in range(self.retries + 1):
            if attempt:
                time.sleep(min(8, 2 ** (attempt - 1)))
            try:
                current = canonical(url, media=mode=="media")
                info = {"redirects": [], "playback": "untested"}
                for hop in range(REDIRECTS + 1):
                    if not self.allowed(current):
                        raise ValueError("robots")
                    for field in ("ms", "dns", "https", "http", "mime"):
                        info.pop(field, None)
                    data, redirect = self.one(current, mode, info)
                    if redirect is None:
                        if (
                            info["http"] in (500, 502, 503, 504)
                            and attempt < self.retries
                        ):
                            break
                        return Reply(current, data, info)
                    if not redirect or hop == REDIRECTS:
                        raise ValueError("redirect")
                    target = canonical(urljoin(current, redirect), media=mode=="media")
                    if current.startswith("https:") and not target.startswith("https:"):
                        raise ValueError("downgrade")
                    info["redirects"].append([info["http"], urlsplit(target).hostname])
                    current = target
            except (OSError, http.client.HTTPException) as e:
                info["error"] = type(e).__name__
                info["exception"] = {
                    "type": type(e).__name__,
                    "errno": getattr(e, "errno", None),
                    "winerror": getattr(e, "winerror", None),
                    "strerror": os.strerror(e.errno) if isinstance(getattr(e,"errno",None),int) and 0<e.errno<256 else None,
                    "message": type(e).__name__,
                    "stage": "socket/http",
                    "host": urlsplit(current).hostname,
                    "connection": "direct-public-ip",
                }
                endpoint = urlsplit(current)
                origin = endpoint.scheme + "://" + endpoint.netloc
                self.failures[origin] = self.failures.get(origin, 0) + 1
                if attempt >= self.retries or isinstance(e, ssl.SSLError):
                    break
            except (ValueError, UnicodeError) as e:
                info["error"] = (
                    str(e)
                    if str(e)
                    in (
                        "origin unavailable",
                        "robots",
                        "budget",
                        "non-public DNS",
                        "size",
                        "size or incomplete",
                        "encoded",
                        "non-text",
                        "timeout",
                        "redirect",
                        "downgrade",
                    )
                    else "invalid or blocked"
                )
                break
        return Reply(url, "", info)
