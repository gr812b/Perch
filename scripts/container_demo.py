"""Run an attributed demo through the Compose RTSP server, without opening a host port."""

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from app.features.analyze import analyze
from app.features.ingest import capture
from argparse import Namespace

ROOT = Path("/data")


def main():
    demo = ROOT / "demo"
    if not (demo / "sources.json").is_file():
        if demo.exists():
            raise RuntimeError("Incomplete demo directory: move it aside and retry")
        with tempfile.TemporaryDirectory(dir=ROOT) as staging:
            downloaded = Path(staging) / "demo"
            subprocess.run(
                [sys.executable, "/opt/perch/scripts/fetch_demo_media.py", str(downloaded)],
                check=True,
            )
            downloaded.rename(demo)
    url = os.environ.get("PERCH_SIM_URL", "rtsp://simulator:8554/camera")
    model = os.environ.get("PERCH_MODEL", "yolov8n.pt")
    threads = int(os.environ.get("PERCH_THREADS", "2"))
    seconds = int(os.environ.get("PERCH_DEMO_SECONDS", "15"))
    fps = float(os.environ.get("PERCH_FPS", "2"))
    if not 1 <= threads <= 6 or not 5 <= seconds <= 60 or not 0.1 <= fps <= 10:
        raise ValueError("Invalid demo settings")
    source = demo / "cardinal.webm"
    species = ROOT / "species.txt"
    if not species.exists():
        species.write_text(
            "Northern Cardinal\nBlue Jay\nBlack-capped Chickadee\n"
            "American Robin\nHouse Sparrow\nAmerican Crow\n"
        )
    # Publisher is owned by this process. Stop it before expensive analysis.
    publisher = None
    try:
        for _ in range(20):
            publisher = subprocess.Popen([
                "ffmpeg", "-nostdin", "-v", "error", "-re", "-stream_loop", "-1",
                "-i", str(source), "-map", "0:v:0", "-map", "0:a:0?",
                "-c:v", "libx264", "-threads", "1", "-preset", "ultrafast",
                "-pix_fmt", "yuv420p", "-g", "30", "-c:a", "aac",
                "-f", "rtsp", "-rtsp_transport", "tcp", url,
            ])
            time.sleep(2)
            if publisher.poll() is None:
                break
        else:
            raise RuntimeError("Could not start simulator publisher")
        for _ in range(5):
            if publisher.poll() is not None:
                raise RuntimeError("Simulator publisher exited")
            try:
                probe = subprocess.run([
                    "ffprobe", "-v", "error", "-rtsp_transport", "tcp",
                    "-select_streams", "v:0", "-show_entries", "stream=codec_name",
                    "-of", "csv=p=0", url,
                ], capture_output=True, text=True, timeout=8)
                if probe.returncode == 0 and "h264" in probe.stdout:
                    break
            except subprocess.TimeoutExpired:
                pass
            time.sleep(1)
        else:
            raise RuntimeError("Simulated camera is not readable")
        recording = capture(url, "rtsp", ROOT / "recordings", seconds)
    finally:
        if publisher is not None and publisher.poll() is None:
            publisher.terminate()
            try:
                publisher.wait(timeout=5)
            except subprocess.TimeoutExpired:
                publisher.kill()
                publisher.wait()
    print(f"Capture preserved: {recording}", flush=True)
    (recording / "demo_provenance.json").write_text(
        (demo / "sources.json").read_text()
    )
    output = analyze(recording, Namespace(
        model=model, threads=threads, imgsz=640, confidence=0.25,
        export_openvino=False, fps=fps, tile=0, overlap=0.2, max_gap=2,
        track_iou=0.2, species=species, birdnet="/opt/audio/bin/birdnet-analyze",
        audio_confidence=0.25,
    ))
    report = json.loads((output / "observations.json").read_text())
    print(json.dumps({
        "results": str(output), "tracks": len(report["visual_tracks"]),
        "classification": report["classification"]["status"],
        "acoustic": report["acoustic"]["status"],
        "performance": report["performance"],
    }, indent=2))


if __name__ == "__main__":
    main()
