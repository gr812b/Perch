"""Prepare immutable replay profiles and publish them as a real-time RTSP camera."""
import argparse
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
from fractions import Fraction
from pathlib import Path

ROOT = Path("/data")
REPLAY = ROOT / "replay"
DATASETS = {
    "cornell": "https://doi.org/10.7298/f18v-s618",
    "chirp": "https://doi.org/10.17617/3.GVO4LG",
    "kagu": "https://doi.org/10.5061/dryad.kh18932bb",
    "local": None,
}
ANNOTATIONS = {"cornell": "https://doi.org/10.7298/fxqt-zw38"}


def run(args):
    return subprocess.run(args, check=True, text=True, stdout=subprocess.PIPE).stdout


def profile(name):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", name):
        raise ValueError("Use a simple profile name: letters, numbers, underscore or hyphen")
    return REPLAY / name


def source(name):
    p = (ROOT / name).resolve()
    if not p.is_relative_to(ROOT.resolve()) or not p.is_file():
        raise ValueError(f"Not a file inside /data: {name}")
    return p


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def probe(path):
    return json.loads(run(["ffprobe", "-v", "error", "-show_streams",
                           "-show_format", "-of", "json", str(path)]))


def seconds(info):
    n = float(info["format"]["duration"])
    if not math.isfinite(n) or n <= 0:
        raise ValueError("Invalid media duration")
    return n


def stream(info, kind):
    return next((s for s in info["streams"] if s["codec_type"] == kind), None)


def validate(path):
    info = probe(path)
    for kind, codec in (("video", "h264"), ("audio", "aac")):
        s = stream(info, kind)
        if not s or s["codec_name"] != codec:
            raise ValueError(f"{path}: expected {kind}/{codec}")
    seconds(info)
    return info


def native_compatible(info, args):
    """Only bypass normalization for a single complete, compatible MP4."""
    video, audio = stream(info, "video"), stream(info, "audio")
    if not video or not audio or args.start or args.duration is not None or len(args.video) != 1:
        return False
    try:
        return (
            "mp4" in info["format"]["format_name"].split(",")
            and video["codec_name"] == "h264" and audio["codec_name"] == "aac"
            and video["width"] == args.width and video["height"] == args.height
            and video["pix_fmt"] == "yuv420p"
            and video["sample_aspect_ratio"] == "1:1"
            and Fraction(video["avg_frame_rate"]) == Fraction(args.fps)
            and Fraction(video["r_frame_rate"]) == Fraction(args.fps)
            and video.get("field_order") == "progressive"
            and not any(x.get("rotation", 0) for x in video.get("side_data_list", []))
            and float(video["start_time"]) == float(audio["start_time"]) == 0
            and abs(float(video["duration"]) - float(audio["duration"])) <= 0.1
            and len(info["streams"]) == 2
        )
    except (KeyError, ValueError, TypeError, ZeroDivisionError):
        return False


def prepare(args):
    dest = profile(args.name)
    if dest.exists():
        raise ValueError(f"Profile already exists: {dest}. Choose a new name.")
    if args.start < 0 or not math.isfinite(args.start):
        raise ValueError("Start must be finite and nonnegative")
    if args.duration is not None and (not math.isfinite(args.duration) or args.duration <= 0):
        raise ValueError("Duration must be positive and finite")
    if len(args.video) != 1 and (args.start or args.duration is not None):
        raise ValueError("Trimming is supported only for a single input")
    if min(args.width, args.height, args.fps) <= 0 or args.width % 2 or args.height % 2:
        raise ValueError("Use positive, even width/height and positive FPS")
    if not args.license.strip():
        raise ValueError("Record source reuse terms before preparing media")
    videos = [source(v) for v in args.video]
    annotations = [source(v) for v in args.annotation]
    REPLAY.mkdir(parents=True, exist_ok=True)
    manifest = {
        "version": 1, "dataset": args.dataset, "source_url": DATASETS[args.dataset],
        "annotation_url": ANNOTATIONS.get(args.dataset), "license": args.license,
        "notes": args.notes, "timeline": [], "annotations": [],
        "width": args.width, "height": args.height, "fps": args.fps,
        "limitations": "Annotations remain in source coordinates/time. Concatenation is not proof of continuous observation. Loop boundaries are artificial.",
    }
    for p in annotations:
        manifest["annotations"].append({"path": str(p.relative_to(ROOT)), "sha256": sha(p)})
    with tempfile.TemporaryDirectory(dir=REPLAY) as temp:
        stage = Path(temp)
        position = 0.0
        segments = []
        for i, p in enumerate(videos):
            info = probe(p)
            if not stream(info, "video"):
                raise ValueError(f"No video stream: {p}")
            length = seconds(info)
            if args.start >= length:
                raise ValueError("Trim starts beyond end of video")
            requested = min(length - args.start, args.duration or length)
            real_audio = stream(info, "audio") is not None
            if not real_audio and not args.allow_silence:
                raise ValueError(f"No audio in {p}; use --allow-silence for explicit synthetic silence")
            out = stage / f"segment-{i:05d}.mp4"
            cmd = ["ffmpeg", "-nostdin", "-v", "error", "-xerror",
                   "-ss", str(args.start), "-i", str(p)]
            if not real_audio:
                cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono"]
            vf = (f"scale={args.width}:{args.height}:force_original_aspect_ratio=decrease,"
                  f"pad={args.width}:{args.height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={args.fps}")
            cmd += ["-map", "0:v:0", "-map", "0:a:0" if real_audio else "1:a:0",
                    "-vf", vf, "-c:v", "libx264", "-preset", "fast", "-threads", "2",
                    "-pix_fmt", "yuv420p", "-g", str(args.fps * 2),
                    "-sc_threshold", "0", "-c:a", "aac", "-ar", "48000", "-ac", "1",
                    "-b:a", "96k", "-af", "apad", "-shortest", "-t", str(requested),
                    "-movflags", "+faststart", str(out)]
            native = native_compatible(info, args)
            if native:
                print(f"Copying compatible original {p.name} without re-encoding", flush=True)
                shutil.copyfile(p, out)
            else:
                print(f"Transcoding {p.name} ({requested:.1f}s); progress below", flush=True)
                cmd[cmd.index("error")] = "warning"
                cmd.insert(1, "-stats")
                run(cmd)
            output = validate(out)
            d = seconds(output)
            manifest["timeline"].append({
                "source": str(p.relative_to(ROOT)), "sha256": sha(p),
                "source_start": args.start, "source_requested_duration": requested,
                "replay_start": position, "replay_end": position + d,
                "video_processing": "original_file_copy" if native else "transcoded",
                "audio": "original_unchanged" if native else ("source_normalized_and_padded" if real_audio else "synthetic_silence"),
                "source_video": {k: stream(info, "video").get(k) for k in
                                 ("width", "height", "avg_frame_rate", "start_time", "time_base")},
            })
            position += d
            segments.append(out)
        ready = stage / "ready"
        ready.mkdir()
        playlist = stage / "concat.txt"
        playlist.write_text("".join(f"file '{p.name}'\n" for p in segments))
        loop = ready / "loop.mp4"
        if len(segments) == 1:
            segments[0].rename(loop)
        else:
            run(["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-f", "concat",
                 "-safe", "1", "-i", str(playlist), "-map", "0:v:0", "-map", "0:a:0",
                 "-c", "copy", "-movflags", "+faststart", str(loop)])
        manifest["duration"] = seconds(validate(loop))
        manifest["sha256"] = sha(loop)
        if len(segments) == 1 and manifest["timeline"][0]["video_processing"] == "original_file_copy":
            if manifest["sha256"] != manifest["timeline"][0]["sha256"]:
                raise ValueError("Native replay copy differs from source")
        (ready / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        if dest.exists():
            raise ValueError(f"Profile appeared during preparation: {dest}")
        ready.rename(dest)
    print(f"Prepared {dest}: {manifest['duration']:.2f}s")


def publish(name):
    directory = profile(name)
    loop = directory / "loop.mp4"
    manifest = json.loads((directory / "manifest.json").read_text())
    validate(loop)
    # Preparation records the content hash; explicit verify rechecks it.
    if not manifest.get("sha256"):
        raise ValueError("Missing replay checksum")
    print(f"Publishing {name} at normal speed, duration={seconds(probe(loop)):.2f}s", flush=True)
    os.execvp("ffmpeg", ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "warning",
                        "-re", "-stream_loop", "-1", "-i", str(loop),
                        "-map", "0:v:0", "-map", "0:a:0", "-c", "copy",
                        "-f", "rtsp", "-rtsp_transport", "tcp", "rtsp://simulator:8554/camera"])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    sub.add_parser("list")
    for action in ("publish", "verify"):
        q = sub.add_parser(action)
        q.add_argument("name")
    q = sub.add_parser("import")
    q.add_argument("name")
    q.add_argument("--dataset", choices=DATASETS, required=True)
    q.add_argument("--video", nargs="+", required=True, help="Ordered paths relative to /data")
    q.add_argument("--annotation", nargs="*", default=[])
    q.add_argument("--license", required=True)
    q.add_argument("--notes", default="")
    q.add_argument("--allow-silence", action="store_true")
    q.add_argument("--start", type=float, default=0)
    q.add_argument("--duration", type=float)
    q.add_argument("--width", type=int, default=1280)
    q.add_argument("--height", type=int, default=720)
    q.add_argument("--fps", type=int, default=25)
    args = p.parse_args()
    if args.action == "import":
        prepare(args)
    elif args.action == "publish":
        publish(args.name)
    elif args.action == "verify":
        d = profile(args.name)
        m = json.loads((d / "manifest.json").read_text())
        loop = d / "loop.mp4"
        if sha(loop) != m["sha256"]:
            raise ValueError("Replay checksum mismatch")
        info = validate(loop)
        # Decode a bounded sample at the beginning and end rather than the whole archive.
        for start in (0, max(0, seconds(info) - 10)):
            run(["ffmpeg", "-v", "error", "-xerror", "-ss", str(start), "-i", str(loop),
                 "-t", "10", "-map", "0:v:0", "-map", "0:a:0", "-f", "null", "-"])
        print(json.dumps(m, indent=2))
    else:
        for d in sorted(REPLAY.glob("*/manifest.json")):
            m = json.loads(d.read_text())
            print(f"{d.parent.name}\t{m.get('dataset', 'demo')}\t{m.get('duration')} seconds")


if __name__ == "__main__":
    main()
