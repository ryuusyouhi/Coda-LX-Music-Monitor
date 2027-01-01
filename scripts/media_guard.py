"""Only the pinned HTTP client may access the network. Never feed manifests to libav."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from urllib.parse import urljoin

from movie_http import Client, canonical

MIB = 1024 * 1024
FORMATS = "mpegts,mov,matroska,webm,mp3,aac,flv,ogg,wav,flac,mpeg"
INPUT = ["-protocol_whitelist", "pipe", "-format_whitelist", FORMATS,
         "-threads", "1", "-i", "pipe:0"]


def digest(url):
    return hashlib.sha256(url.encode()).hexdigest()


def checked(url):
    return canonical(url, media=True)


def binary(name):
    win = os.name == "nt"
    filename = name + (".exe" if win else "")
    root = os.getenv("FFMPEG_BIN")
    if root:
        path = Path(root) / filename
        if path.is_absolute() and path.is_file():
            return str(path)
        raise FileNotFoundError(name)
    path = shutil.which(name)
    if path:
        return path
    if win and os.getenv("LOCALAPPDATA"):
        packages = Path(os.environ["LOCALAPPDATA"]) / "Microsoft/WinGet/Packages"
        for path in packages.glob("Gyan.FFmpeg*/**/bin/" + filename):
            if path.is_file():
                return str(path)
    raise FileNotFoundError(name)


def manifest(data):
    if not data.lstrip(b"\xef\xbb\xbf \r\n\t").startswith(b"#EXTM3U"):
        return None
    if len(data) >= 4*MIB:
        raise ValueError("manifest limit")
    return data.decode("utf-8-sig").strip()


class Reader:
    def __init__(self):
        self.client = Client(budget=24, cap=4*MIB, timeout=6, retries=0)
        self.client.deadline = time.monotonic() + 60
        self.remaining = 16*MIB

    def read(self, url, cap=8*MIB):
        self.client.cap = min(cap, self.remaining)
        if self.client.cap <= 0:
            raise ValueError("byte budget")
        reply = self.client.get(checked(url), "media")
        if reply.info.get("error") or reply.info.get("http") != 200 or not reply.body:
            raise ValueError(reply.info.get("error") or "HTTP request failed")
        if reply.info.get("mime") in ("text/html","application/json","application/javascript") or reply.body.lstrip().lower().startswith((b"<html",b"<!doctype",b"{")):
            raise ValueError("non-media response")
        self.remaining -= len(reply.body)
        return checked(reply.url), reply.body

    def media(self, url, depth=0):
        if depth > 3:
            raise ValueError("manifest depth")
        base, data = self.read(url)
        text = manifest(data)
        if text is None:
            return data
        if not re.search(r"(?m)^#EXT-X-(?:TARGETDURATION|STREAM-INF):", text):
            raise ValueError("channel list is not media")
        parts = []
        init = None
        for line in map(str.strip, text.splitlines()):
            if not line:
                continue
            if line.startswith("#"):
                if line.startswith(("#EXT-X-KEY:", "#EXT-X-SESSION-KEY:", "#EXT-X-BYTERANGE:")):
                    raise ValueError("unsupported protected or ranged stream")
                if "URI=" in line.upper():
                    if line.startswith("#EXT-X-MAP:"):
                        match = re.fullmatch(r'#EXT-X-MAP:URI="([^"]+)"', line)
                        if not match or init or parts:
                            raise ValueError("unsupported init")
                        init = checked(urljoin(base, match[1]))
                    else:
                        for ref in re.findall(r'URI="([^"]+)"', line, re.I):
                            checked(urljoin(base, ref))
                        # Alternate renditions are never passed to the decoder.
                continue
            parts.append(checked(urljoin(base, line)))
        if not parts:
            raise ValueError("empty playlist")
        if "#EXT-X-STREAM-INF:" in text:
            return self.media(parts[0], depth+1)
        output = bytearray()
        for part in ([init] if init else []) + parts[:8]:
            _, chunk = self.read(part)
            if manifest(chunk) is not None:
                raise ValueError("unexpected nested playlist")
            output.extend(chunk)
            if len(output) >= 8*MIB:
                break
        return bytes(output)


def decode(data, seconds):
    if not data or manifest(data) is not None:
        raise ValueError("not media")
    duration = max(1, min(seconds, 5))
    result = dict(probe_ok=False, decode_ok=False, audio_stream=False,
                  video_stream=False, resolution=None, first_frame_ms=None,
                  failure_reason="probe failed")
    def run(name, args):
        return subprocess.run([binary(name), "-v", "error", "-max_alloc", "67108864", *args],
                              input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=15, env={k:v for k,v in os.environ.items()
                                               if k.upper() in ("SYSTEMROOT","PATH","TEMP","TMP","WINDIR")})
    p = run("ffprobe", ["-of","json","-show_entries","stream=codec_type,width,height", *INPUT])
    if p.returncode:
        return result
    streams = json.loads(p.stdout).get("streams", [])
    video = next((s for s in streams if s.get("codec_type")=="video"), None)
    audio = any(s.get("codec_type")=="audio" for s in streams)
    if not video and not audio:
        return result
    result.update(probe_ok=True, audio_stream=audio, video_stream=bool(video))
    if video:
        result["resolution"] = f"{video.get('width')}x{video.get('height')}"
        start = time.monotonic()
        first = run("ffmpeg", [*INPUT,"-an","-frames:v","1","-f","framecrc","pipe:1"])
        if first.returncode or not re.search(rb"(?m)^0,",first.stdout):
            return dict(result, failure_reason="first frame failed")
        result["first_frame_ms"] = round(1000*(time.monotonic()-start))
    for kind, mapping in (("video","0:v:0"),("audio","0:a:0")):
        if not result[kind+"_stream"]:
            continue
        proc = run("ffmpeg", ["-xerror", *INPUT, "-map", mapping, "-t", str(duration),
                               "-progress","pipe:1","-f","null","-"])
        us = max(map(int,re.findall(rb"out_time_us=(\d+)", proc.stdout)),default=0)
        result[kind+"_decoded_ms"] = us//1000
        if proc.returncode or us < duration*1000000:
            return dict(result, failure_reason=kind+" decode incomplete")
    return dict(result,decode_ok=True,failure_reason=None)


def probe(item, seconds):
    start = time.monotonic()
    url = item["url"]
    name = item["name"]
    if not re.fullmatch(r"[\w \-+.()·]{1,60}",name) or re.search(r"[\w-]{28,}",name):
        name = "频道"
    result = dict(channel_name=name, media_url_sha256=digest(url), media_url=None,
                  media_accessible=False, probe_ok=False, decode_ok=False,
                  video_stream=False,audio_stream=False,resolution=None,first_frame_ms=None)
    try:
        data = Reader().media(url)
        result["media_accessible"] = True
        result.update(decode(data, seconds))
    except Exception as exc:
        result["failure_reason"] = type(exc).__name__
    result["elapsed_ms"] = round(1000*(time.monotonic()-start))
    return result
