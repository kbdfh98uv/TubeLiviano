"""Measure real extraction and first readable media bytes. No URLs or tokens in reports."""
import argparse
import contextlib
import json
import socket
import ssl
import subprocess
import time
from pathlib import Path
from unittest.mock import patch

import yt_dlp
from yt_dlp.networking import Request


def ms(start):
    return round((time.perf_counter() - start) * 1000, 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qjs", type=Path, required=True)
    parser.add_argument("--url", required=True)
    parser.add_argument("--height", type=int, choices=(144, 240, 360), required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    events = []
    def measured(fn, label):
        def call(*args, **kwargs):
            started = time.perf_counter()
            try:
                return fn(*args, **kwargs)
            finally:
                events.append([label, ms(started)])
        return call
    class Quiet:
        def debug(self, message): pass
        def warning(self, message): pass
        def error(self, message): pass
    prefix = f"[height<={args.height}][fps<=30][vcodec^=avc1]"
    opts = dict(quiet=True, logger=Quiet(), cachedir=False, noplaylist=True, skip_download=True,
                socket_timeout=12, retries=0, extractor_retries=0, check_formats=False,
                js_runtimes={"quickjs":{"path":str(args.qjs.resolve())}},
                format=f"best{prefix}[acodec^=mp4a]/bestvideo{prefix}+bestaudio[acodec^=mp4a]")
    row = dict(height=args.height, events=events, scope="Host Python, real YouTube, public test video")
    try:
        with contextlib.ExitStack() as stack:
            for obj, name, label in [(socket, "getaddrinfo", "dns"), (socket.socket,"connect","connect"),
                    (ssl.SSLSocket,"do_handshake","tls_handshake"),
                    (yt_dlp.YoutubeDL,"urlopen","request_until_headers"),
                    (yt_dlp.YoutubeDL,"build_format_selector","compile_selector")]:
                stack.enter_context(patch.object(obj,name,measured(getattr(obj,name),label)))
            t = time.perf_counter()
            with yt_dlp.YoutubeDL(opts) as ydl:
                row["init_ms"] = ms(t)
                t = time.perf_counter()
                info = ydl.extract_info(args.url, download=False)
                row["resolve_ms"] = ms(t)
                formats = info.get("requested_formats") or [info]
                row["formats"] = [f.get("format_id") for f in formats]
                for f in formats:
                    t = time.perf_counter()
                    try:
                        headers = dict(f.get("http_headers") or info.get("http_headers") or {})
                        headers["Range"] = "bytes=0-1023"
                        with ydl.urlopen(Request(f["url"], headers=headers)) as response:
                            count = len(response.read(1024))
                            row.setdefault("media", []).append(dict(bytes=count, status=response.status, first_block_ms=ms(t)))
                    except Exception as exc:
                        row.setdefault("media", []).append(dict(error=type(exc).__name__, status=getattr(exc,"status",None),
                                                               wait_ms=ms(t)))
    except Exception as exc:
        row.update(error=type(exc).__name__, wait_ms=ms(t))
    args.out.write_text(json.dumps(row, indent=2)+"\n")


if __name__ == "__main__":
    main()
