"""Measure packaged PE32 programs on Windows; no accounts or cookies needed."""
import argparse
import csv
import ctypes
import json
import math
import platform
import statistics
import subprocess
import tempfile
import time
from collections import defaultdict
from pathlib import Path
from ctypes import wintypes

import psutil


def sample(cmd, cwd, directory, timeout=18):
    started = time.perf_counter()
    ready = visible = None
    user = ctypes.windll.user32
    user.GetDC.argtypes = [wintypes.HWND]
    user.GetDC.restype = wintypes.HDC
    user.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user.FindWindowW.restype = wintypes.HWND
    user.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
    user.FindWindowExW.restype = wintypes.HWND
    user.WaitForInputIdle.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    user.WaitForInputIdle.restype = wintypes.DWORD
    user.IsWindowVisible.argtypes = [wintypes.HWND]
    user.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    ctypes.windll.gdi32.GetPixel.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    ctypes.windll.gdi32.GetPixel.restype = wintypes.DWORD
    user.GetDlgItem.restype = wintypes.HWND
    user.GetDlgItem.argtypes = [wintypes.HWND, ctypes.c_int]
    user.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    screen = user.GetDC(0) if directory is not None else None
    peak = defaultdict(int)
    last_cpu = {}
    max_cpu = 0
    previous = started, 0
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        child = subprocess.Popen(cmd, cwd=cwd, stdout=out, stderr=err)
        root = psutil.Process(child.pid)
        while child.poll() is None:
            now = time.perf_counter()
            if now - started > timeout:
                for p in root.children(recursive=True):
                    try:
                        p.kill()
                    except psutil.NoSuchProcess:
                        pass
                child.kill()
                child.wait()
                raise TimeoutError(cmd[0])
            if ready is None and directory is not None and ctypes.windll.user32.WaitForInputIdle(int(child._handle), 0) == 0:
                ready = round((now - started) * 1000)
            if screen and visible is None:
                top = user.FindWindowW("TubeLiviano05", None)
                viewport = 0
                # The native video target is a child named TLVideo or a black STATIC.
                if top:
                    view = user.FindWindowExW(top, 0, "Static", None)
                    while view:
                        if user.GetWindowLongW(view, -16) & 31 == 4 and user.IsWindowVisible(view):
                            viewport = view
                            break
                        view = user.FindWindowExW(top, view, "Static", None)
                if viewport:
                    rect = wintypes.RECT()
                    user.GetWindowRect(viewport, ctypes.byref(rect))
                    colors = 0
                    for x in (1,2,3):
                        for y in (2,3):
                            col = ctypes.windll.gdi32.GetPixel(screen, rect.left+(rect.right-rect.left)*x//4,
                                                              rect.top+(rect.bottom-rect.top)*y//5)
                            rgb = [(col >> shift) & 255 for shift in (0,8,16)]
                            colors += col != 0xffffffff and max(rgb) >= 150 and max(rgb)-min(rgb) >= 100
                    if colors >= 3:
                        visible = round((time.perf_counter()-started)*1000)
            measures = defaultdict(int)
            try:
                processes = [root, *root.children(recursive=True)]
            except psutil.NoSuchProcess:
                processes = []
            for proc in processes:
                try:
                    with proc.oneshot():
                        mem = proc.memory_info()
                        measures["rss_bytes"] += mem.rss
                        measures["private_bytes"] += mem.private
                        measures["page_faults"] += mem.num_page_faults
                        io = proc.io_counters()
                        measures["io_read_bytes"] += io.read_bytes
                        measures["io_write_bytes"] += io.write_bytes
                        measures["threads"] += proc.num_threads()
                        measures["processes"] += 1
                        cpu = proc.cpu_times()
                        last_cpu[proc.pid] = cpu.user + cpu.system
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    continue
            for k, v in measures.items():
                peak[k] = max(peak[k], v)
            elapsed = now - previous[0]
            if elapsed >= .1:
                max_cpu = max(max_cpu, (sum(last_cpu.values()) - previous[1]) * 100 / elapsed)
                previous = now, sum(last_cpu.values())
            time.sleep(.02)
        duration = time.perf_counter() - started
        row = dict(exit=child.returncode, wall_ms=round(duration*1000), **peak,
                   cpu_avg_one_core_pct=round(sum(last_cpu.values())*100/duration, 2),
                   cpu_peak_one_core_pct=round(max_cpu, 2))
        if screen:
            user.ReleaseDC(0,screen)
        if visible is not None:
            row["process_to_color_ms"] = visible
        if ready is not None:
            row["gui_idle_ms"] = ready
        return row


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--baseline", type=Path, required=True)
    p.add_argument("--candidate", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--samples", type=int, default=20)
    p.add_argument("--baseline-label", default="0.5.4")
    p.add_argument("--candidate-label", default="0.6.0")
    p.add_argument("--engines-only", action="store_true")
    a = p.parse_args()
    assert a.samples >= 1
    a.out.mkdir(parents=True, exist_ok=True)
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp, "media.json")
        for i in range(a.samples):
            for case in ["extractor", "quickjs"] + ([] if a.engines_only else [144, 240, 360]):
                stages = [(a.baseline_label, a.baseline.resolve()), (a.candidate_label, a.candidate.resolve())]
                if i % 2:
                    stages.reverse()
                for label, stage in stages:
                    report.unlink(missing_ok=True)
                    if case == "extractor":
                        cmd = [stage/"engines/modern/yt-dlp.exe", "--ignore-config", "--version"]
                    elif case == "quickjs":
                        cmd = [stage/"runtimes/qjs.exe", "-e", "1+1"]
                    else:
                        cmd = [stage/"TubeLiviano.exe", "--self-test-media", stage/f"media/prueba-{case}.mp4",
                               "--report", report, "--test-ms", "2200"]
                    try:
                        row = sample(cmd, stage, None if isinstance(case,str) else stage)
                    except TimeoutError:
                        row = {"exit": -1, "error": "timeout"}
                    if report.exists():
                        try:
                            row.update(json.loads(report.read_text()))
                        except (ValueError, OSError):
                            row["error"] = "invalid media report"
                    if isinstance(case, int):
                        row["passed"] = (row.get("passed") is True and row.get("complete") is True
                                         and row.get("first_frame_stats_ms", -1) >= 0
                                         and row.get("first_audio_stats_ms", -1) >= 0)
                        if row["passed"]:
                            row["first_av_stats_ms"] = max(row["first_frame_stats_ms"], row["first_audio_stats_ms"])
                    rows.append(dict(group=label, case=str(case), run=i+1, **row))
                    if row["exit"] or (isinstance(case,int) and not row.get("passed")):
                        print("Playback or executable failure", label, case, row, flush=True)
    with (a.out/"samples.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, sorted(set().union(*(row.keys() for row in rows))))
        writer.writeheader()
        writer.writerows(rows)
    groups = {}
    for label, case in sorted({(r["group"],r["case"]) for r in rows}):
        selected = [r for r in rows if r["group"] == label and r["case"] == case and not r["exit"] and r.get("passed", True)]
        group = {"successes":len(selected), "attempts":a.samples}
        for field in ("wall_ms", "gui_idle_ms", "process_to_color_ms", "first_frame_stats_ms", "first_audio_stats_ms", "first_av_stats_ms", "rss_bytes",
                      "private_bytes", "page_faults", "io_read_bytes", "io_write_bytes", "cpu_avg_one_core_pct",
                      "cpu_peak_one_core_pct", "lost_pictures"):
            values = sorted(r[field] for r in selected if r.get(field, -1) >= 0)
            if values:
                group[field] = [statistics.median(values), values[math.ceil(.95*len(values))-1]]
        groups[label+"/"+case] = group
    summary = dict(host=platform.platform(), processor=platform.processor(), RAM=psutil.virtual_memory().total,
                   scope="Fresh process, OS cache uncontrolled, offline clips, dummy audio. Time pair: median/p95.",
                   groups=groups)
    (a.out/"summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary), flush=True)
    return int(any(r["exit"] or r.get("passed") is False for r in rows))


if __name__ == "__main__":
    raise SystemExit(main())
