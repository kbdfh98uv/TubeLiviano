"""Opt-in host profiler: per-request timings, never raw URLs, headers or credentials.

Requires a modern Python installation and the desired version of yt-dlp.
This is not a measurement of the bundled Windows executable or decoded playback.
"""
import argparse
import contextlib
import importlib.util
import json
import socket
import ssl
import threading
import time
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

spec = importlib.util.spec_from_file_location("tl_http", Path(__file__).with_name("diagnose-http.py"))
http = importlib.util.module_from_spec(spec)
spec.loader.exec_module(http)


def ms(start):
    return round((time.perf_counter() - start) * 1000, 1)


def purpose(url):
    """Classify only; do not retain the path, query, hostname or video ID."""
    try:
        p = urlsplit(url)
        host, path = p.hostname or "", p.path.lower()
    except (TypeError, ValueError):
        return "other"
    if host == "googlevideo.com" or host.endswith(".googlevideo.com"):
        return "manifest" if "/manifest/" in path else "media"
    if host == "youtube.com" or host.endswith(".youtube.com") or host == "youtu.be":
        if "/youtubei/" in path:
            return "player_api" if path.endswith("/player") else "youtube_api"
        if "/s/player/" in path and path.endswith(".js"):
            return "player_javascript"
        return "page"
    if host == "youtubei.googleapis.com":
        return "player_api" if path.endswith("/player") else "youtube_api"
    return "other"


def header_length(response):
    try:
        value = int(response.headers.get("Content-Length", ""))
        return value if value >= 0 else None
    except (AttributeError, TypeError, ValueError):
        return None


class Measurements:
    def __init__(self):
        self.local = threading.local()
        self.rows = []

    def phase(self, fn, label):
        def call(*args, **kwargs):
            started = time.perf_counter()
            try:
                return fn(*args, **kwargs)
            finally:
                current = getattr(self.local, "current", None)
                if current is not None:
                    current[label].append(ms(started))
        return call

    def request(self, fn):
        def call(ydl, request, *args, **kwargs):
            row = dict(purpose=purpose(getattr(request, "url", request)),
                       dns_ms=[], connect_ms=[], tls_ms=[])
            previous = getattr(self.local, "current", None)
            self.local.current = row
            self.rows.append(row)
            started = time.perf_counter()
            try:
                response = fn(ydl, request, *args, **kwargs)
                row["http_status"] = getattr(response, "status", None)
                row["content_length"] = header_length(response)
                return response
            except Exception as error:
                row["error_type"] = type(error).__name__
                row["http_status"] = getattr(error, "status", None)
                raise
            finally:
                row["until_headers_ms"] = ms(started)
                self.local.current = previous
        return call


def self_test():
    assert purpose("https://www.youtube.com/watch?v=private") == "page"
    assert purpose("https://www.youtube.com/youtubei/v1/player?secret=1") == "player_api"
    assert purpose("https://www.youtube.com/s/player/secret/base.js") == "player_javascript"
    assert purpose("https://r1.googlevideo.com/videoplayback?secret=1") == "media"
    assert purpose("https://r1.googlevideo.com/manifest/dash/secret") == "manifest"
    assert purpose("https://youtube.com.evil.example/youtubei/v1/player") == "other"
    m = Measurements()
    class Response:
        status = 200
        headers = {"Content-Length": "42"}
    def fake(ydl, request):
        m.phase(lambda: None, "dns_ms")()
        return Response()
    m.request(fake)(None, "https://www.youtube.com/watch?v=secret")
    assert m.rows[0]["http_status"] == 200 and m.rows[0]["content_length"] == 42
    assert len(m.rows[0]["dns_ms"]) == 1 and "secret" not in json.dumps(m.rows)
    print("Host network profiler self-test passed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qjs", type=Path)
    parser.add_argument("--url")
    parser.add_argument("--height", type=int, choices=(144, 240, 360), default=240)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return
    if not args.out or not args.qjs or not args.qjs.is_file() or not http.public_host(
            args.url, ("youtube.com", "youtu.be")):
        parser.error("Supply a public HTTPS YouTube URL, existing QuickJS, and output path.")
    import yt_dlp
    from yt_dlp.version import __version__
    m = Measurements()
    errors = []
    class Quiet:
        def debug(self, message): pass
        def warning(self, message): pass
        def error(self, message): errors.append(http.classify_error(str(message).encode()))
    prefix = f"[height<={args.height}][fps<=30][vcodec^=avc1]"
    opts = dict(quiet=True, logger=Quiet(), cachedir=False, noplaylist=True, skip_download=True,
                socket_timeout=12, retries=0, extractor_retries=0, check_formats=False,
                js_runtimes={"quickjs":{"path":str(args.qjs.resolve())}},
                format=f"best{prefix}[acodec^=mp4a]/bestvideo{prefix}+bestaudio[acodec^=mp4a]")
    row = dict(height=args.height, requests=m.rows, yt_dlp_version=__version__,
               scope="Host Python, public YouTube; no decoded playback. Socket timings may be absent for other backends. Content-Length is declared, not measured body size.",
               error_categories=errors)
    started = time.perf_counter()
    try:
        with contextlib.ExitStack() as stack:
            for obj, name, label in [(socket, "getaddrinfo", "dns_ms"),
                                     (socket.socket, "connect", "connect_ms"),
                                     (ssl.SSLSocket, "do_handshake", "tls_ms")]:
                stack.enter_context(patch.object(obj, name, m.phase(getattr(obj, name), label)))
            stack.enter_context(patch.object(yt_dlp.YoutubeDL, "urlopen", m.request(yt_dlp.YoutubeDL.urlopen)))
            with yt_dlp.YoutubeDL(opts) as ydl:
                row["init_ms"] = ms(started)
                t = time.perf_counter()
                info = ydl.extract_info(args.url, download=False)
                row["resolve_ms"] = ms(t)
                formats = info.get("requested_formats") or [info]
                if not 1 <= len(formats) <= 2:
                    raise ValueError("unexpected format count")
                row["media"] = []
                for item in formats:
                    headers = http.selected_headers(info, item)
                    record = http.probe(item["url"], headers, 12)
                    record["header_names"] = sorted(headers)
                    row["media"].append(record)
                    if record.get("status") in (403, 429):
                        row["stop_reason"] = "media_http_" + str(record["status"])
                        break
    except Exception as exc:
        row.update(error_type=type(exc).__name__,
                   error_category=http.classify_error(str(exc).encode()))
    row["total_ms"] = ms(started)
    tmp = args.out.with_name(args.out.name + ".tmp")
    tmp.write_text(json.dumps(row, indent=2) + "\n", encoding="utf-8")
    tmp.replace(args.out)
    print("Host profiling report saved; no raw URLs or credentials.")


if __name__ == "__main__":
    main()
