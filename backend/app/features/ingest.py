"""Bounded, lossless-remux capture experiment; not a continuous recording service."""

import argparse
import json
import os
import shutil
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4


class CaptureError(RuntimeError):
    """Safe-to-display capture failure (no camera credentials)."""


def capture(source: str, kind: str, output: Path, seconds: int) -> Path:
    if kind not in {"file", "rtsp"} or not 1 <= seconds <= 3600:
        raise CaptureError("Invalid source kind or recording duration (1-3600 seconds)")
    if kind == "file":
        path = Path(source).resolve()
        if not path.is_file():
            raise CaptureError("Input file does not exist")
        source = str(path)
    elif not source.startswith(("rtsp://", "rtsps://")):
        raise CaptureError("PERCH_RTSP_URL must be an RTSP URL")
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise CaptureError("Install FFmpeg and FFprobe before capturing")

    output.mkdir(parents=True, exist_ok=True)
    capture_id = uuid4().hex
    started = datetime.now(UTC)
    with tempfile.TemporaryDirectory(prefix=".capture-", dir=output) as temporary:
        staging = Path(temporary)
        media = staging / "recording.mkv"
        command = ["ffmpeg", "-nostdin", "-v", "error", "-xerror"]
        if kind == "rtsp":
            command += ["-rtsp_transport", "tcp"]
        command += [
            "-i",
            source,
            "-t",
            str(seconds),
            "-map",
            "0:v:0",
            "-map",
            "0:a:0?",
            "-map_metadata",
            "-1",
            "-map_chapters",
            "-1",
            "-c",
            "copy",
            str(media),
        ]
        try:
            subprocess.run(
                command,
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=seconds + 60,
            )
            ended = datetime.now(UTC)
            result = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration:stream=codec_type,codec_name,width,height,sample_rate",
                    "-of",
                    "json",
                    str(media),
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=30,
            )
            info = json.loads(result.stdout)
            streams = info.get("streams", [])
            duration = float(info.get("format", {}).get("duration", 0))
            has_video = any(s.get("codec_type") == "video" for s in streams)
            if not has_video or not 0 < duration < float("inf"):
                raise CaptureError("Recording has no usable video or duration")
            if kind == "rtsp" and duration + 0.5 < seconds:
                raise CaptureError("Live stream ended before the requested duration")
        except (subprocess.SubprocessError, ValueError, OSError) as exc:
            raise CaptureError(
                "Capture or media probe failed; check source and connection"
            ) from exc

        metadata = {
            "schema_version": 1,
            "capture_id": capture_id,
            "source_kind": kind,
            "process_started_at": started.isoformat(),
            "process_ended_at": ended.isoformat(),
            "requested_seconds": seconds,
            "media_duration_seconds": duration,
            "shorter_than_requested": duration + 0.5 < seconds,
            "has_audio": any(s.get("codec_type") == "audio" for s in streams),
            "streams": streams,
            "media_file": media.name,
        }
        (staging / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
        destination = output / capture_id
        staging.rename(destination)
    return destination


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sources = parser.add_mutually_exclusive_group(required=True)
    sources.add_argument("--file", type=Path)
    sources.add_argument("--rtsp", action="store_true", help="Read PERCH_RTSP_URL from environment")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seconds", type=int, default=60)
    args = parser.parse_args()
    source = str(args.file) if args.file else os.environ.get("PERCH_RTSP_URL", "")
    try:
        destination = capture(source, "rtsp" if args.rtsp else "file", args.output, args.seconds)
    except CaptureError as exc:
        parser.exit(1, f"Capture failed: {exc}\n")
    except OSError:
        parser.exit(1, "Capture failed: could not write recording\n")
    print(destination)


if __name__ == "__main__":
    main()
