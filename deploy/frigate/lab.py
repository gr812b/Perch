"""Check actual RTSP/recording evidence.

Uses the already published analysis image for FFmpeg + stdlib, no ML imports.
All paths are local to /data; no camera credentials or private media in reports.
"""
import argparse
import json
import math
import shutil
import subprocess
import time
from pathlib import Path
from urllib.request import urlopen

ROOT = Path("/data")
API = "http://frigate:5000/api"
SOURCE = "rtsp://simulator:8554/camera"
RESTREAM = "rtsp://frigate:8554/backyard"


def run(args, timeout=180):
    return subprocess.run(args, check=True, timeout=timeout, capture_output=True, text=True).stdout


def probe(path):
    return json.loads(run([
        "ffprobe", "-v", "error", "-count_packets",
        "-show_entries", "stream=codec_type,codec_name,nb_read_packets,width,height,duration:format=duration",
        "-of", "json", str(path)
    ]))


def duration(info):
    return float(info["format"]["duration"])


def validate_media(path, minimum=2):
    info = probe(path)
    for kind, codec in [("video", "h264"), ("audio", "aac")]:
        matches = [s for s in info["streams"] if s["codec_type"] == kind]
        if not matches or matches[0]["codec_name"] != codec:
            raise RuntimeError(f"{path.name}: missing {kind}/{codec}")
        if int(matches[0].get("nb_read_packets", "0")) <= 0:
            raise RuntimeError(f"{path.name}: no actual {kind} packets")
    # For files with explicit stream durations, reject gross A/V length mismatch.
    lengths = [float(s["duration"]) for s in info["streams"]
               if s["codec_type"] in ("video", "audio") and s.get("duration") not in (None, "N/A")]
    if len(lengths) >= 2 and max(lengths) - min(lengths) > 1.0:
        raise RuntimeError(f"{path.name}: A/V duration mismatch: {lengths}")
    if duration(info) < minimum:
        raise RuntimeError(f"{path.name}: only {duration(info):.2f}s, expected >= {minimum}s")
    # Decode both streams, not merely container headers.
    run(["ffmpeg", "-v", "error", "-xerror", "-threads", "2", "-i", str(path),
         "-map", "0:v:0", "-map", "0:a:0", "-f", "null", "-"])
    return info


def capture(url, output, wait=90):
    deadline = time.monotonic() + wait
    last = None
    while time.monotonic() < deadline:
        try:
            run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-rtsp_transport", "tcp",
                 "-i", url, "-t", "8", "-map", "0:v:0", "-map", "0:a:0",
                 "-c", "copy", "-copyinkf:a", str(output)], timeout=25)
            return validate_media(output, minimum=5)
        except (RuntimeError, subprocess.SubprocessError, ValueError) as e:
            last = e
            time.sleep(2)
    raise RuntimeError(f"RTSP capture failed: {url}: {last}")


def api_json(path):
    with urlopen(API + path, timeout=10) as response:
        return json.load(response)


def recording_intervals(start, end):
    data = api_json(f"/backyard/recordings?after={start}&before={end}")
    if not isinstance(data, list):
        raise RuntimeError("Unexpected recordings API response")
    return sorted((float(x["start_time"]), float(x["end_time"])) for x in data)


def coverage(intervals, start, end):
    cursor = start
    gaps = []
    for a, b in intervals:
        a, b = max(start, a), min(end, b)
        if b <= a or b <= cursor:
            continue
        if a > cursor:
            gaps.append([cursor, a])
        cursor = max(cursor, b)
    if cursor < end:
        gaps.append([cursor, end])
    return {"seconds": end - start - sum(b - a for a, b in gaps), "gaps": gaps}


def verify(real=False):
    out = ROOT / "replay" / "checks" / (time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + f"-{time.time_ns() % 1000000}")
    out.mkdir(parents=True)
    report = {"status": "failed", "mode": "real" if real else "replay", "checks": {}}
    try:
        if not real:
            print("Checking simulated camera packets...", flush=True)
            report["checks"]["source"] = capture(SOURCE, out / "source.mkv")
        print("Checking Frigate go2rtc restream packets...", flush=True)
        report["checks"]["restream"] = capture(RESTREAM, out / "restream.mkv")
        start = math.ceil(time.time())
        end = start + 25
        print("Checking a fresh 25-second recording interval (wait for disk indexing)...", flush=True)
        deadline = time.monotonic() + 120
        last = None
        while time.monotonic() < deadline:
            try:
                intervals = recording_intervals(start, end)
                covered = coverage(intervals, start, end)
                if time.time() >= end and covered["seconds"] >= 24:
                    with urlopen(API + f"/backyard/start/{start}/end/{end}/clip.mp4", timeout=30) as response:
                        with (out / "historical.mp4").open("wb") as f:
                            shutil.copyfileobj(response, f)
                    report["checks"]["historical"] = validate_media(out / "historical.mp4", minimum=23)
                    report["checks"]["coverage"] = covered
                    break
                last = covered
            except (OSError, RuntimeError, subprocess.SubprocessError, ValueError, KeyError) as e:
                last = str(e)
            time.sleep(5)
        else:
            raise RuntimeError(f"Fresh continuous recording check failed: {last}")
        report["interval_utc_epoch"] = [start, end]
        report["status"] = "passed"
    finally:
        (out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report, indent=2), flush=True)
        print("Evidence:", out, flush=True)


def audit(start, end):
    if end <= start or end - start > 3600:
        raise ValueError("Audit a positive interval of at most one hour")
    intervals = recording_intervals(start, end)
    print(json.dumps({"start": start, "end": end, "intervals": intervals,
                      "coverage": coverage(intervals, start, end)}, indent=2))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("verify")
    v.add_argument("--real", action="store_true", help="Skip simulated source check; real source must be H264/AAC")
    q = sub.add_parser("audit")
    q.add_argument("start", type=float)
    q.add_argument("end", type=float)
    args = p.parse_args()
    if args.cmd == "verify":
        verify(args.real)
    else:
        audit(args.start, args.end)


if __name__ == "__main__":
    main()
