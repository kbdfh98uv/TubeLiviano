#!/usr/bin/env python3
"""Opt-in public-video extraction/CDN diagnostic; run on a modern host, not XP.

Example (from the portable directory, Python 3.8+ on the host):
  python scripts/diagnose-http.py --engine engines/modern/yt-dlp.exe --quickjs runtimes/qjs.exe --url PUBLIC_YOUTUBE_URL --out diagnostic.json

No raw URLs, header values, stderr, credentials or media are written. No
player modifications; this measures HTTP, not decoded first audio/video.
"""
import argparse
import json
import math
import statistics
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HEADER_NAMES = {"user-agent", "referer", "origin", "accept", "accept-language"}


def public_host(url, roots):
    try:
        p = urllib.parse.urlsplit(url)
        host = p.hostname or ""
        return (p.scheme == "https" and not p.username and not p.password
                and p.port in (None, 443)
                and any(host == root or host.endswith("." + root) for root in roots))
    except (ValueError, TypeError):
        return False


def selected_headers(info, item):
    result = {}
    for obj in (info, item):
        fields = obj.get("http_headers") or {}
        if not isinstance(fields, dict):
            continue
        for name, value in fields.items():
            if not isinstance(name, str):
                continue
            name = name.lower()
            if (name in HEADER_NAMES and isinstance(value, str) and len(value) <= 4096
                    and all(32 <= ord(c) < 127 for c in value)):
                result[name] = value
    return result


def ms(start):
    return round((time.monotonic() - start) * 1000, 1)


def probe(url, headers, timeout):
    if not public_host(url, ("googlevideo.com",)):
        return {"result": "unsupported_media_host"}
    # Do not follow redirects, replay credentials, or request an entire video.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None
    opener = urllib.request.build_opener(NoRedirect())
    request = urllib.request.Request(url, headers=dict(headers, Range="bytes=0-0"))
    start = time.monotonic()
    try:
        with opener.open(request, timeout=timeout) as response:
            header_ms = ms(start)
            first = response.read(1)
            return {"status": response.status, "header_ms": header_ms,
                    "first_byte_ms": ms(start) if first else None,
                    "bytes_read": len(first)}
    except urllib.error.HTTPError as error:
        error.close()
        return {"status": error.code, "header_ms": ms(start), "bytes_read": 0}
    except (OSError, ValueError):
        return {"result": "network_error", "elapsed_ms": ms(start)}


def extract(args):
    selector = (
        "best[height<=%d][fps<=30][vcodec^=avc1][acodec^=mp4a]/"
        "bestvideo[height<=%d][fps<=30][vcodec^=avc1]+bestaudio[acodec^=mp4a]"
    ) % (args.height, args.height)
    command = [str(Path(args.engine).resolve()), "--ignore-config", "--no-cache-dir",
               "--no-playlist", "--no-warnings", "--encoding", "utf-8",
               "--socket-timeout", "12", "--retries", "0", "--extractor-retries", "0",
               "--no-plugin-dirs", "--js-runtimes",
               "quickjs:" + str(Path(args.quickjs).resolve()),
               "--dump-single-json", "--skip-download", "--format", selector,
               "--", args.url]
    start = time.monotonic()
    try:
        process = subprocess.run(command, capture_output=True, timeout=args.timeout)
    except (OSError, subprocess.TimeoutExpired) as error:
        return {"resolve_ms": ms(start), "result": type(error).__name__}, []
    elapsed = ms(start)
    if process.returncode != 0:
        err = process.stderr.lower()
        return {"resolve_ms": elapsed, "result": "extract_error",
                "exit_code": process.returncode, "http_429": b"http error 429" in err,
                "http_403": b"http error 403" in err}, []
    try:
        info = json.loads(process.stdout)
        formats = info.get("requested_formats") or [info]
        if not 1 <= len(formats) <= 2:
            raise ValueError
        streams = []
        for item in formats:
            url = item.get("url")
            if not isinstance(url, str):
                raise ValueError
            headers = selected_headers(info, item)
            format_id = str(item.get("format_id", ""))
            if not format_id.isascii() or not format_id.isdecimal() or len(format_id) > 10:
                format_id = "other"
            streams.append((url, headers, format_id))
        return {"resolve_ms": elapsed, "result": "ok"}, streams
    except (ValueError, TypeError, AttributeError):
        return {"resolve_ms": elapsed, "result": "invalid_metadata"}, []


def summary(values):
    if not values:
        return {"n": 0}
    return {"n": len(values), "median_ms": statistics.median(values),
            "p95_ms": sorted(values)[math.ceil(.95 * len(values)) - 1]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine")
    parser.add_argument("--quickjs")
    parser.add_argument("--url")
    parser.add_argument("--out", default="diagnostic-http.json")
    parser.add_argument("--height", type=int, choices=(144, 240, 360), default=240)
    parser.add_argument("--runs", type=int, choices=range(1, 21), default=20)
    parser.add_argument("--timeout", type=int, choices=range(15, 121), default=90)
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        assert public_host("https://www.youtube.com/watch?v=x", ("youtube.com",))
        assert not public_host("https://youtube.com.evil.test/", ("youtube.com",))
        assert not public_host("https://user:pass@youtube.com/", ("youtube.com",))
        assert selected_headers({"http_headers": {"Cookie": "secret", "User-Agent": "test"}},
                                {"http_headers": {"Referer": "a\r\nb"}}) == {"user-agent": "test"}
        assert selected_headers({"http_headers": []}, {}) == {}
        assert summary([1, 2, 3]) == {"n": 3, "median_ms": 2, "p95_ms": 3}
        print("Offline diagnostic self-test passed")
        return
    if not args.engine or not args.quickjs or not args.url or not public_host(
            args.url, ("youtube.com", "youtu.be")):
        parser.error("Supply the engine, QuickJS and a public HTTPS YouTube URL.")
    try:
        engine = str(Path(args.engine).resolve())
        version = subprocess.run([engine, "--ignore-config", "--version"],
                                 capture_output=True, timeout=15, check=True).stdout.decode().strip()
    except (OSError, subprocess.SubprocessError, UnicodeError):
        parser.error("Cannot read extractor version.")
    if not Path(args.quickjs).is_file():
        parser.error("QuickJS executable not found.")
    result = {"scope": "host CLI; no VLC or decoded A/V", "engine_version": version,
              "height": args.height, "requested_runs": args.runs, "runs": []}
    output = Path(args.out)
    stop = False
    for i in range(args.runs):
        row, streams = extract(args)
        row.update(run=i + 1, probes=[])
        if row.get("http_429") or row.get("http_403"):
            stop = True
        for url, headers, format_id in streams:
            modes = ("default", "extractor_headers") if i % 2 == 0 else ("extractor_headers", "default")
            for mode in modes:
                record = probe(url, headers if mode == "extractor_headers" else {}, 12)
                record.update(mode=mode, format_id=format_id,
                              available_header_names=sorted(headers))
                row["probes"].append(record)
                if record.get("status") == 429:
                    stop = True
                    break
            if stop:
                break
        result["runs"].append(row)
        result["resolve_success"] = summary([r["resolve_ms"] for r in result["runs"]
                                             if r["result"] == "ok"])
        result["stopped_on_extractor_denial_or_rate_limit"] = stop
        result["media_by_mode"] = {}
        for mode in ("default", "extractor_headers"):
            probes = [p for r in result["runs"] for p in r["probes"] if p["mode"] == mode]
            result["media_by_mode"][mode] = {
                "attempts": len(probes),
                "status_403": sum(p.get("status") == 403 for p in probes),
                "status_429": sum(p.get("status") == 429 for p in probes),
                "successful_first_bytes": sum(p.get("bytes_read", 0) == 1 for p in probes),
                "first_byte_ms": summary([p["first_byte_ms"] for p in probes
                                          if p.get("first_byte_ms") is not None]),
            }
        # Two paired 403 responses already establish a denial on this host.
        # Do not repeatedly probe a blocked endpoint.
        if any(p.get("status") == 403 for p in row["probes"]):
            result["stopped_after_media_denial"] = True
            stop = True
        output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        print("Run %d: %s, %.1f ms" % (i + 1, row["result"], row["resolve_ms"]))
        if stop:
            break
        if i + 1 < args.runs:
            time.sleep(3)
    print("Report saved; no signed stream URLs or header values included.")


if __name__ == "__main__":
    main()
