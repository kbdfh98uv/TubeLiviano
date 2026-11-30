#!/usr/bin/env python3
"""Summarize opt-in native timing events. No media URLs or process IDs in output."""
import argparse
import json
from pathlib import Path

EVENTS = frozenset("""
winmain window_shown search_click play_click search_cache_hit stream_cache_hit
yt_dlp_create yt_dlp_ready resolve_send search_send stream_urls_ready search_reply
resolve_ok resolve_failed search_ok search_failed format_retry access_denied
vlc_core_begin vlc_core_end vlc_dll_begin vlc_dll_end stream_open_begin
stream_play_queued stream_bytes_observed decoded_video_observed
displayed_picture_observed played_audio_buffer_observed buffering_observed playing_observed
""".split())
MASK = (1 << 32) - 1


def read_events(lines):
    rows = []
    for line in lines:
        parts = line.rstrip("\r\n").split("\t")
        if len(parts) != 3 or parts[2] not in EVENTS:
            raise ValueError("Unexpected trace row (no input content echoed)")
        tick, pid = map(int, parts[:2])
        if not 0 <= tick <= MASK or not 1 <= pid <= MASK:
            raise ValueError("Invalid native tick or process ID")
        rows.append((tick, pid, parts[2]))
    return rows


def summarize(rows):
    reports = []
    for pid in dict.fromkeys(row[1] for row in rows):
        local = [(tick, event) for tick, owner, event in rows if owner == pid]
        # TickCount wraps every 49.7 days. Concurrent trace writers can append
        # slightly out of order; order by elapsed time, not file position.
        origin = local[0][0]
        elapsed = sorted((((tick-origin) & MASK, event) for tick, event in local), key=lambda row: row[0])
        # Use a half-range bound; do not interpret very old / ambiguous traces.
        if elapsed[-1][0] >= 1 << 31:
            raise ValueError("Ambiguous timing or out-of-order first event")
        sessions = []
        current = None
        for stamp, event in elapsed:
            if event in ("play_click", "search_click"):
                current = {"kind": event, "origin_ms": stamp, "events_ms": {}}
                sessions.append(current)
            elif event == "stream_open_begin" and current is None:
                current = {"kind": "local_or_untracked", "origin_ms": stamp, "events_ms": {}}
                sessions.append(current)
            if current is not None:
                current["events_ms"].setdefault(event, []).append(stamp-current["origin_ms"])
        for session in sessions:
            events = session["events_ms"]
            picture = events.get("displayed_picture_observed", [])
            audio = events.get("played_audio_buffer_observed", [])
            session["first_picture_ms"] = picture[0] if picture else None
            session["first_audio_ms"] = audio[0] if audio else None
            session["first_av_ms"] = max(picture[0], audio[0]) if picture and audio else None
            session["access_denied"] = "access_denied" in events
            session["format_retries"] = len(events.get("format_retry", []))
        reports.append({"sessions": sessions, "event_count": len(local)})
    return {"scope": "Native observed events; not physical display or speaker latency; local_or_untracked origin is stream_open_begin.",
            "processes": reports}


def self_test():
    rows = read_events(["4294967290\t12\tplay_click\n", "4\t12\tresolve_ok\n",
                        "24\t12\tdisplayed_picture_observed\n",
                        "34\t12\tplayed_audio_buffer_observed\n",
                        "40\t12\tsearch_click\n", "42\t12\tsearch_failed\n"])
    sessions = summarize(rows)["processes"][0]["sessions"]
    assert sessions[0]["first_av_ms"] == 40
    assert sessions[1]["first_av_ms"] is None
    same_tick = read_events(["10\t1\tplay_click\n", "10\t1\tdisplayed_picture_observed\n", "10\t1\tplayed_audio_buffer_observed\n"])
    assert summarize(same_tick)["processes"][0]["sessions"][0]["first_av_ms"] == 0
    try:
        read_events(["1\t12\thttps://secret.example\n"])
    except ValueError:
        pass
    else:
        raise AssertionError("Unexpected events must not enter reports")
    print("Native trace summary self-test passed")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("trace", type=Path, nargs="?")
    p.add_argument("--out", type=Path)
    p.add_argument("--require-av", action="store_true")
    p.add_argument("--self-test", action="store_true")
    args = p.parse_args()
    if args.self_test:
        self_test()
        return
    if not args.trace:
        p.error("Supply a trace.tsv file")
    if args.trace.stat().st_size > 4 * 1024 * 1024:
        p.error("Trace exceeds 4 MiB; use a shorter session")
    result = summarize(read_events(args.trace.read_text(encoding="ascii").splitlines()))
    encoded = json.dumps(result, indent=2) + "\n"
    if args.out:
        args.out.write_text(encoded, encoding="utf-8")
    else:
        print(encoded, end="")
    if args.require_av and not any(s["first_av_ms"] is not None for p in result["processes"] for s in p["sessions"]):
        raise SystemExit("No native audio/video timing proof")


if __name__ == "__main__":
    main()
