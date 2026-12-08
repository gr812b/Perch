"""Real media orchestration with explicitly injected test predictions, not an ML test."""

import json
import shutil
import subprocess
from argparse import Namespace

import pytest

from app.features.analyze import analyze, associate, read_birdnet_csv
from app.features.ingest import capture


def test_track_assignment_one_to_one():
    active = [{"id": 1, "last_seconds": 0, "last_box": (0, 0, 10, 10)}]
    assert len(associate(active, [((0, 0, 10, 10), 1)] * 2, 1, 2, 0.2)) == 1
    assert associate(active, [((0, 0, 10, 10), 1)], 3, 2, 0.2) == {}


def test_birdnet_schema(tmp_path):
    path = tmp_path / "calls.csv"
    path.write_text(
        "Start (s),End (s),Scientific name,Common name,Confidence\n"
        "0,3,Poecile atricapillus,Black-capped Chickadee,0.8\n"
    )
    row = read_birdnet_csv(path)[0]
    assert row["location"] is None
    assert row["score"] == 0.8


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="FFmpeg")
def test_capture_to_analysis(tmp_path):
    pytest.importorskip("cv2")
    pytest.importorskip("PIL")
    source = tmp_path / "fixture.mkv"
    subprocess.run([
        "ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
        "color=c=green:s=128x96:r=10", "-t", "3", "-c:v", "ffv1", str(source),
    ], check=True, timeout=30)
    recording = capture(str(source), "file", tmp_path / "recordings", 3)
    args = Namespace(
        model="test-fixture-only", threads=1, imgsz=640, confidence=0.25,
        export_openvino=False, fps=2, tile=0, overlap=0.2, max_gap=2, track_iou=0.2,
        species=None, birdnet="not-called-without-audio", audio_confidence=0.25,
    )

    def fixture_detector(_):
        return lambda _image: [((20, 20, 60, 60), 0.9)], {"fixture": "not a real model"}

    output = analyze(recording, args, detector_factory=fixture_detector)
    report = json.loads((output / "observations.json").read_text())
    assert report["performance"]["sampled_frames"] == 6
    assert len(report["visual_tracks"]) == 1
    assert report["visual_tracks"][0]["detections"] == 6
    assert report["acoustic"]["status"] == "no_audio"
    assert (output / "annotated.mp4").stat().st_size > 0
    assert (output / "bird_crops/track-00001.jpg").is_file()
    assert (recording / "recording.mkv").is_file()
    assert len((output / "frames.jsonl").read_text().splitlines()) == 6
    with pytest.raises(FileExistsError):
        analyze(recording, args, detector_factory=fixture_detector)
