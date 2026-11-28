"""Isolate the bridge's FFmpeg phase using the same local AVC/AAC inputs in both paths."""
import argparse
import csv
import importlib.util
import json
import math
import resource
import statistics
import subprocess
import time
from pathlib import Path

root = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("bridge", root / "bridge/server.py")
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--samples", type=int, default=20)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    a.out.mkdir(exist_ok=True, parents=True)
    rows = []
    for i in range(a.samples):
        for h in bridge.HEIGHTS:
            clip = str(root / f"build/portable/media/prueba-{h}.mp4")
            for copy in ((False, True) if i % 2 == 0 else (True, False)):
                cmd = bridge.ffmpeg_command("ffmpeg", [clip], h, copy=copy)
                before = resource.getrusage(resource.RUSAGE_CHILDREN)
                start = time.perf_counter()
                with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
                    block = proc.stdout.read(188)
                    first = (time.perf_counter()-start)*1000
                    assert len(block)==188 and block[0]==0x47
                    proc.terminate()
                    proc.communicate(timeout=4)
                after = resource.getrusage(resource.RUSAGE_CHILDREN)
                cpu = (after.ru_utime - before.ru_utime + after.ru_stime - before.ru_stime)*1000
                rows.append(dict(run=i+1,height=h,path="copy" if copy else "transcode",
                                 first_packet_ms=round(first,2), child_cpu_ms=round(cpu,2)))
    with (a.out/"bridge.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
    summary = {}
    for h in bridge.HEIGHTS:
        for path in ("copy","transcode"):
            values = sorted(r["first_packet_ms"] for r in rows if r["height"]==h and r["path"]==path)
            summary[f"{h}/{path}"] = [statistics.median(values), values[math.ceil(.95*len(values))-1]]
    (a.out/"bridge.json").write_text(json.dumps(summary, indent=2)+"\n")


if __name__ == "__main__":
    main()
