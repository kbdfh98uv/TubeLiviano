#!/usr/bin/env python3
"""Opt-in public-video extraction/CDN diagnostic; run on a modern host, not XP.

Example (from the portable directory, Python 3.8+ on the host):
  python source/scripts/diagnose-http.py --engine engines/modern/yt-dlp.exe --quickjs runtimes/qjs.exe --url PUBLIC_YOUTUBE_URL --out diagnostic.json

No raw URLs, header values, stderr, credentials or media are written. No
player modifications; this measures HTTP, not decoded first audio/video.
"""
import argparse
import json
import math
import re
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


def classify_error(stderr):
    """Return a bounded category, never the original extractor message."""
    err = stderr.lower()
    patterns = (
        ("rate_limit", (b"http error 429", b"too many requests")),
        ("access_denied", (b"http error 403", b"forbidden")),
        ("authentication_required", (b"sign in", b"log in", b"login required", b"not a bot", b"confirm your age")),
        ("content_unavailable", (b"video unavailable", b"video not available", b"video is unavailable", b"video is not available", b"private video", b"not available in your country", b"age-restricted")),
        ("invalid_option", (b"no such option", b"unrecognized arguments", b"invalid option", b"error: no such option", b"invalid format specification")),
        ("loader_error", (b"failed to load python dll", b"failed to execute script", b"modulenotfounderror", b"importerror", b"pyinstaller")),
        ("extractor_error", (b"unable to extract", b"please report this issue", b"unsupported url")),
        ("js_runtime", (b"javascript runtime", b"quickjs", b"challenge solving", b"signature extraction", b"nsig extraction")),
        ("format_unavailable", (b"requested format is not available", b"no video formats found", b"no suitable formats")),
        ("certificate_error", (b"certificate verify failed", b"certificate verification", b"ssl:")),
        ("network_timeout", (b"timed out", b"timeout")),
        ("network_error", (b"unable to download", b"connection refused", b"network is unreachable", b"getaddrinfo failed")),
    )
    for category, needles in patterns:
        if any(needle in err for needle in needles):
            return category
    return "unknown_extract_error"


def error_shape(stderr, stdout):
    """Fixed structural markers only; never return raw output, IDs or URLs."""
    lower = stderr.lower()
    codes = sorted({int(code) for code in re.findall(rb"\bhttp(?: error| status)?[ :]+([45][0-9]{2})\b", lower)})
    tags = []
    for marker, label in ((b"[youtube]", "youtube"), (b"[generic]", "generic"),
                          (b"[debug]", "debug"), (b"error:", "error"),
                          (b"warning:", "warning"), (b"traceback", "traceback")):
        if marker in lower:
            tags.append(label)
    out = stdout.strip()
    return {"http_codes": codes, "stderr_tags": tags,
            "stderr_lines": len(stderr.splitlines()),
            "stdout_kind": "empty" if not out else "null" if out == b"null" else "other"}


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
        category = classify_error(err)
        if category == "unknown_extract_error" and not err:
            category = "no_stderr"
        return {"resolve_ms": elapsed, "result": "extract_error",
                "exit_code": process.returncode, "http_429": b"http error 429" in err,
                "http_403": b"http error 403" in err,
                "error_category": category,
                "stderr_bytes": len(process.stderr), "stdout_bytes": len(process.stdout),
                **error_shape(process.stderr, process.stdout)}, []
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
        for raw, expected in (
            (b"HTTP Error 429", "rate_limit"),
            (b"HTTP Error 403: Forbidden", "access_denied"),
            (b"Sign in to confirm you're not a bot", "authentication_required"),
            (b"Private video", "content_unavailable"),
            (b"This video is unavailable", "content_unavailable"),
            (b"This video is not available", "content_unavailable"),
            (b"no such option: --example", "invalid_option"),
            (b"No supported JavaScript runtime", "js_runtime"),
            (b"Requested format is not available", "format_unavailable"),
            (b"CERTIFICATE_VERIFY_FAILED: certificate verify failed", "certificate_error"),
            (b"Connection timed out", "network_timeout"),
            (b"Unable to download webpage", "network_error"),
            (b"arbitrary signed URL or secret", "unknown_extract_error"),
        ):
            assert classify_error(raw) == expected
        shape = error_shape(b"ERROR: [youtube] SECRET_ID: HTTP Error 503\n", b"null\n")
        assert shape == {"http_codes": [503], "stderr_tags": ["youtube", "error"],
                         "stderr_lines": 1, "stdout_kind": "null"}
        assert "SECRET_ID" not in json.dumps(shape)
        print("Offline diagnostic self-test passed")
        return
    if not args.engine or not args.quickjs or not args.url or not public_host(
            args.url, ("youtube.com", "youtu.be")):
        parser.error("Supply the engine, QuickJS and a public HTTPS YouTube URL.")
    engine = str(Path(args.engine).resolve())
    quickjs = str(Path(args.quickjs).resolve())
    output = Path(args.out)
    result = {"scope": "host CLI; no VLC or decoded A/V",
              "height": args.height, "requested_runs": args.runs, "runs": []}
    preflight = {}
    for name, cmd in (
        ("version", [engine, "--ignore-config", "--version"]),
        ("help", [engine, "--ignore-config", "--help"]),
        ("quickjs", [quickjs, "-e", "print(6*7)"]),
    ):
        try:
            p = subprocess.run(cmd, capture_output=True, timeout=15)
            entry = {"exit": p.returncode, "stderr_bytes": len(p.stderr)}
            if name == "version":
                version = p.stdout.decode("ascii", errors="ignore").strip()
                if version and len(version) <= 40 and all(c in "0123456789.abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ-+_" for c in version):
                    result["engine_version"] = version
            elif name == "help":
                entry["missing_flags"] = [flag for flag in ("--js-runtimes", "--no-plugin-dirs", "--dump-single-json")
                                          if flag.encode() not in p.stdout]
            else:
                entry["expected_output"] = p.stdout.strip() == b"42"
        except (OSError, subprocess.SubprocessError) as error:
            entry = {"error": type(error).__name__}
        preflight[name] = entry
    result["preflight"] = preflight
    ready = (all(p.get("exit") == 0 for p in preflight.values())
             and "engine_version" in result and not preflight["help"].get("missing_flags")
             and preflight["quickjs"].get("expected_output") is True)
    result["preflight_ok"] = ready
    if not ready:
        result["resolve_success"] = summary([])
        temporary = output.with_name(output.name + ".tmp")
        temporary.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        temporary.replace(output)
        print("Extractor or JavaScript runtime preflight failed; see report.")
        return
    stop = False
    for i in range(args.runs):
        row, streams = extract(args)
        row.update(run=i + 1, probes=[])
        if row.get("error_category") in {
            "rate_limit", "access_denied", "authentication_required",
            "content_unavailable", "invalid_option", "certificate_error", "loader_error",
        }:
            stop = True
            result["stop_reason"] = row["error_category"]
        for url, headers, format_id in streams:
            modes = ("default", "extractor_headers") if i % 2 == 0 else ("extractor_headers", "default")
            for mode in modes:
                record = probe(url, headers if mode == "extractor_headers" else {}, 12)
                record.update(mode=mode, format_id=format_id,
                              available_header_names=sorted(headers))
                row["probes"].append(record)
                if record.get("status") in (403, 429):
                    stop = True
                    result["stop_reason"] = "media_http_" + str(record["status"])
                    break
            if stop:
                break
        result["runs"].append(row)
        result["resolve_success"] = summary([r["resolve_ms"] for r in result["runs"]
                                             if r["result"] == "ok"])
        result["error_categories"] = {}
        for entry in result["runs"]:
            category = entry.get("error_category")
            if category:
                result["error_categories"][category] = result["error_categories"].get(category, 0) + 1
        result["stopped_on_extractor_denial_or_rate_limit"] = result.get("stop_reason") in {
            "access_denied", "rate_limit", "authentication_required",
        }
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
        # Stop immediately on media denial; do not probe the other mode.
        if any(p.get("status") == 403 for p in row["probes"]):
            result["stopped_after_media_denial"] = True
            stop = True
        temporary = output.with_name(output.name + ".tmp")
        temporary.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        temporary.replace(output)
        print("Run %d: %s, %.1f ms" % (i + 1, row.get("error_category", row["result"]), row["resolve_ms"]))
        if row["result"] == "extract_error":
            print("  exit=%d stderr_bytes=%d stdout_bytes=%d" %
                  (row["exit_code"], row["stderr_bytes"], row["stdout_bytes"]))
            print("  http_codes=%s tags=%s stdout=%s" %
                  (row["http_codes"], row["stderr_tags"], row["stdout_kind"]))
        if stop:
            break
        if i + 1 < args.runs:
            time.sleep(3)
    print("Report saved; no signed stream URLs or header values included.")


if __name__ == "__main__":
    main()
