"""Sample public channel lists without passing remote URLs to media tools."""
import argparse, json, sqlite3, uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin
from media_guard import Reader, checked, digest, manifest, probe, MIB


def samples(text, base, limit, offset=0):
    if not text.startswith("#EXTM3U"):
        return []
    if "#EXT-X-STREAM-INF:" in text or "#EXT-X-TARGETDURATION:" in text:
        return [{"name": "HLS", "url": checked(base)}]
    channels = {}
    pending = None
    for line in map(str.strip, text.splitlines()):
        if line.startswith("#EXTINF:"):
            pending = line.partition(",")[2].strip() or "未命名频道"
        elif pending and line and not line.startswith("#"):
            try:
                channels.setdefault(checked(urljoin(base, line)), pending)
            except ValueError:
                pass
            pending = None
    items = [{"name": name, "url": url} for url,name in channels.items()]
    if not items:
        return []
    start = offset % len(items)
    return (items[start:] + items[:start])[:max(1,min(5,limit))]


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("playlist_url"); ap.add_argument("--limit", type=int, default=2); ap.add_argument("--seconds", type=int, default=5); ap.add_argument("--day-offset", type=int, default=None, help="rotation offset; defaults to UTC day"); ap.add_argument("--output", default=".wrangler/movie-diagnostics/playlist-samples.json"); ap.add_argument("--db", help="optional local SQLite D1 path; writes only playback samples"); ap.add_argument("--source-id"); a = ap.parse_args()
    report = {"purpose": "公开测试媒体验证/直播源播放抽样", "playlist_sha256": digest(a.playlist_url), "checked_at": datetime.now(timezone.utc).isoformat(), "playlist": {}, "samples": [], "classification": {"configuration_accessible": False, "playlist_accessible": False, "actual_decode_success": False}}
    try:
        base, data = Reader().read(a.playlist_url, 4*MIB)
        text = manifest(data)
        if not text: raise ValueError("not a playlist")
        offset = a.day_offset if a.day_offset is not None else int(datetime.now(timezone.utc).strftime('%j'))
        items = samples(text, base, max(1, min(a.limit, 5)), offset)
        report["playlist"] = {"http_status": 200, "format": "M3U", "entry_count_sampled": len(items), "rotation_offset": offset}; report["classification"]["playlist_accessible"] = bool(items)
        report["samples"] = [probe(x, a.seconds) for x in items]
        report["classification"].update(
            decoded_samples=sum(s["decode_ok"] for s in report["samples"]),
            total_samples=len(items), actual_decode_success=None, scope="samples_only")
    except Exception as e: report["playlist"]["failure_reason"] = type(e).__name__
    Path(a.output).parent.mkdir(exist_ok=True, parents=True)
    if a.db and report["samples"]:
        con = sqlite3.connect(a.db)
        try:
            con.execute("""CREATE TABLE IF NOT EXISTS movie_playback_samples (
              sample_id TEXT PRIMARY KEY, source_id TEXT, playlist_url TEXT NOT NULL,
              playlist_accessible INTEGER NOT NULL DEFAULT 0, channel_name TEXT,
              media_url_hash TEXT NOT NULL, media_accessible INTEGER NOT NULL DEFAULT 0,
              decode_status TEXT NOT NULL DEFAULT 'unverified', first_frame_ms INTEGER,
              audio_stream INTEGER, video_stream INTEGER, resolution TEXT,
              failure_reason TEXT, checked_at TEXT NOT NULL, diagnostics TEXT NOT NULL DEFAULT '{}')""")
            checked = report["checked_at"]; playlist_ok = int(report["classification"]["playlist_accessible"])
            for s in report["samples"]:
                status = "passed" if s["decode_ok"] else ("failed" if s["probe_ok"] else "unverified")
                con.execute("""INSERT INTO movie_playback_samples
                  (sample_id,source_id,playlist_url,playlist_accessible,channel_name,media_url_hash,
                   media_accessible,decode_status,first_frame_ms,audio_stream,video_stream,resolution,
                   failure_reason,checked_at,diagnostics) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (str(uuid.uuid4()), a.source_id or None, digest(a.playlist_url), playlist_ok, s["channel_name"],
                   s["media_url_sha256"], int(s["media_accessible"]), status, s["first_frame_ms"],
                   int(s["audio_stream"]), int(s["video_stream"]), s["resolution"],
                   s["failure_reason"], checked, json.dumps(s, ensure_ascii=False)))
            con.commit(); report["database_inserted"] = len(report["samples"])
        finally: con.close()
    Path(a.output).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
if __name__ == "__main__": main()
