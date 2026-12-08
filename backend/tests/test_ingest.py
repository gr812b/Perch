"""Exercise the actual media boundary with a synthetic video and audio fixture."""

import json
import shutil
import subprocess

import pytest

from app.features.ingest import CaptureError, capture


@pytest.mark.skipif(
    not shutil.which("ffmpeg") or not shutil.which("ffprobe"),
    reason="requires FFmpeg and FFprobe",
)
def test_capture_preserves_video_and_audio_and_rejects_invalid_media(tmp_path):
    source = tmp_path / "source.mkv"
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=green:s=64x64:r=10",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=1000:sample_rate=48000",
            "-t",
            "2",
            "-c:v",
            "ffv1",
            "-c:a",
            "pcm_s16le",
            str(source),
        ],
        check=True,
        timeout=30,
    )
    output = tmp_path / "recordings"
    result = capture(str(source), "file", output, 1)
    metadata = json.loads((result / "metadata.json").read_text())
    assert metadata["has_audio"] is True
    assert metadata["shorter_than_requested"] is False
    assert 0.8 <= metadata["media_duration_seconds"] <= 1.2
    assert {s["codec_name"] for s in metadata["streams"]} == {"ffv1", "pcm_s16le"}
    assert (result / "recording.mkv").stat().st_size > 0
    assert str(source) not in json.dumps(metadata)

    broken = tmp_path / "broken.mkv"
    broken.write_text("not a media file")
    with pytest.raises(CaptureError):
        capture(str(broken), "file", output, 1)
    assert list(output.iterdir()) == [result]

    short = capture(str(source), "file", output, 5)
    assert json.loads((short / "metadata.json").read_text())["shorter_than_requested"] is True
