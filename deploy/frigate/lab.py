"""Prepare attributed replay media and check actual RTSP/recording evidence.

Uses the already published analysis image for FFmpeg + stdlib, no ML imports.
All paths are local to /data; no camera credentials or private media in reports.
"""
import argparse
import hashlib
import json
import math
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import urlopen

ROOT = Path("/data")
REPLAY = ROOT / "replay"
API = "http://frigate:5000/api"
SOURCE = "rtsp://simulator:8554/camera"
RESTREAM = "rtsp://frigate:8554/backyard"


def run(args, timeout=180):
    return subprocess.run(args, check=True, timeout=timeout, capture_output=True, text=True).stdout


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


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


def prepare():
    demo = ROOT / "demo"
    if not (demo / "sources.json").is_file():
        if demo.exists():
            raise RuntimeError("Incomplete existing demo directory; inspect it before retrying.")
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            target = Path(tmp) / "demo"
            subprocess.run([sys.executable, "/opt/perch/scripts/fetch_demo_media.py", str(target)], check=True)
            target.rename(demo)
    sources = json.loads((demo / "sources.json").read_text())
    REPLAY.mkdir(exist_ok=True)
    current = REPLAY / "current"
    if current.exists():
        manifest = json.loads((current / "manifest.json").read_text())
        if digest(current / "loop.mp4") != manifest["sha256"]:
            raise RuntimeError("Existing replay checksum mismatch; do not overwrite it.")
        validate_media(current / "loop.mp4")
        print("Reusing verified replay:", current)
        return
    with tempfile.TemporaryDirectory(dir=REPLAY) as tmp:
        stage = Path(tmp) / "current"
        stage.mkdir()
        clips = []
        timeline = []
        position = 0.0
        # Synthetic gray gaps are transport/continuity fixtures, not ecological negatives.
        for index, source in enumerate(sources):
            original = demo / source["file"]
            if digest(original) != source["sha256"]:
                raise RuntimeError(f"Source checksum mismatch: {original.name}")
            blank = stage / f"{index:02d}-gap.mp4"
            enc = ["-c:v", "libx264", "-preset", "fast", "-threads", "2", "-pix_fmt", "yuv420p",
                   "-g", "50", "-keyint_min", "50", "-sc_threshold", "0",
                   "-c:a", "aac", "-ar", "48000", "-ac", "1", "-b:a", "96k"]
            prefix = ["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-y"]
            run(prefix + ["-f", "lavfi", "-i", "color=c=gray:s=1280x720:r=25",
                          "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono",
                          "-t", "8", "-map", "0:v:0", "-map", "1:a:0"] + enc + [str(blank)])
            d = duration(validate_media(blank))
            timeline.append({"start": position, "end": position + d, "kind": "synthetic_gray_silence"})
            position += d
            clips.append(blank)
            normalized = stage / f"{index:02d}-bird.mp4"
            src_info = probe(original)
            has_audio = any(s["codec_type"] == "audio" and int(s.get("nb_read_packets", "0")) > 0
                            for s in src_info["streams"])
            if source["file"] == "cardinal.webm" and not has_audio:
                raise RuntimeError("Cardinal source must have real audio")
            # Normalize video first: -shortest alone can leave audio extending
            # seconds beyond video with irregular source timestamps/encoder buffering.
            video = stage / f"{index:02d}-video.mp4"
            run(prefix + ["-i", str(original), "-map", "0:v:0", "-an",
                          "-vf", "scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=25"]
                + enc[:enc.index("-c:a")] + [str(video)])
            video_seconds = duration(probe(video))
            args = prefix + ["-i", str(video)]
            if has_audio:
                args += ["-i", str(original)]
            else:
                args += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono"]
            args += ["-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
                     "-af", "apad", "-t", str(video_seconds),
                     "-c:a", "aac", "-ar", "48000", "-ac", "1", "-b:a", "96k"]
            run(args + [str(normalized)])
            video.unlink()
            d = duration(validate_media(normalized))
            timeline.append({"start": position, "end": position + d, "kind": "licensed_source",
                             "source": source["file"], "expected_visual_species": source["expected_visual_species"],
                             "audio": "original normalized" if has_audio else "synthetic silence"})
            position += d
            clips.append(normalized)
        playlist = stage / "concat.txt"
        playlist.write_text("".join(f"file '{p.name}'\n" for p in clips))
        loop = stage / "loop.mp4"
        # The concatenated fixture is encoded once, then published at real time by stream copy.
        run(prefix + ["-f", "concat", "-safe", "1", "-i", str(playlist),
                      "-map", "0:v:0", "-map", "0:a:0", "-c", "copy", "-movflags", "+faststart", str(loop)])
        info = validate_media(loop)
        manifest = {"sha256": digest(loop), "duration": duration(info), "sources": sources,
                    "timeline": timeline, "changes": "scale/pad 720p, 25fps, H264/AAC, synthetic gray gaps",
                    "limitations": "Clip-level expected species only; approximate edit boundaries, not frame/visit truth. Not representative accuracy data."}
        (stage / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        # Keep only the immutable playback file and provenance.
        for p in clips + [playlist]:
            p.unlink()
        stage.rename(current)
    print(json.dumps(manifest, indent=2))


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
    sub.add_parser("prepare")
    v = sub.add_parser("verify")
    v.add_argument("--real", action="store_true", help="Skip simulated source check; real source must be H264/AAC")
    q = sub.add_parser("audit")
    q.add_argument("start", type=float)
    q.add_argument("end", type=float)
    args = p.parse_args()
    if args.cmd == "prepare":
        prepare()
    elif args.cmd == "verify":
        verify(args.real)
    else:
        audit(args.start, args.end)


if __name__ == "__main__":
    main()
