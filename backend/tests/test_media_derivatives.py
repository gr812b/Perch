"""Small real-media tests for the playback derivative boundary."""
import json
import subprocess
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from fastapi.testclient import TestClient

from app.features.observation_store import Capture
from app.features.owner_auth import password_hash
from app.main import app


def test_filmstrip_and_rendition_use_private_cached_derivatives(tmp_path, monkeypatch):
    clip = tmp_path / "original.mp4"
    subprocess.run([
        "ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
        "testsrc2=size=1280x720:rate=10", "-t", "2", "-an", "-c:v", "libx264",
        "-threads", "2", "-preset", "ultrafast", "-g", "10", str(clip),
    ], check=True)
    original = clip.read_bytes()
    event = "1000.0-test"
    vod = tmp_path / "vod" / "event" / event
    vod.mkdir(parents=True)
    subprocess.run([
        "ffmpeg", "-v", "error", "-y", "-i", str(clip), "-c", "copy",
        "-hls_time", "1", "-hls_playlist_type", "vod", "-hls_segment_type", "fmp4",
        str(vod / "index.m3u8"),
    ], check=True)
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(tmp_path))
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        monkeypatch.setenv("PERCH_STATE_PATH", str(tmp_path / "journal.sqlite3"))
        monkeypatch.setenv("PERCH_OWNER_PASSWORD_HASH", password_hash("owner-only"))
        monkeypatch.setenv("PERCH_COOKIE_SECURE", "false")
        monkeypatch.setenv("PERCH_YAWAMF_API_KEY", "")
        monkeypatch.setenv("PERCH_GO2RTC_URL", "")
        monkeypatch.setenv("PERCH_SITE", "lab")
        monkeypatch.setenv("PERCH_CAMERA", "backyard")
        monkeypatch.setenv("PERCH_FRIGATE_URL", f"http://127.0.0.1:{server.server_port}")
        with TestClient(app) as client:
            oid = app.state.store.ingest(Capture(
                site="lab", provider="test", source_id="1", camera="backyard",
                event_id=event, observed_at=1000, start=1000, end=1002, has_clip=True,
            ), {})
            app.state.store.preserve_clip(oid, original, 64 * 1024**2)
            base = f"/api/journal/{oid}"
            assert client.get(base + "/filmstrip").status_code == 401
            assert client.get(base + "/rendition?quality=sd").status_code == 401
            assert client.post("/api/session", headers={"X-Perch-Request": "1"},
                               json={"password": "owner-only"}).status_code == 200
            for preserved in ("true", "false"):
                path = base + "/filmstrip?preserved=" + preserved
                first = client.get(path)
                assert first.status_code == 200, first.text
                assert len(first.json()["previews"]) == 8
                assert all(p.startswith("data:image/jpeg;base64,") for p in first.json()["previews"])
                assert first.json()["cadence"] == 0.1
                assert first.json()["duration"] == 2
                assert client.get(path).json() == first.json()
            variant = client.get(base + "/rendition?quality=sd&preserved=false")
            assert variant.status_code == 200, variant.text
            output = tmp_path / "sd.mp4"
            output.write_bytes(variant.content)
            metadata = json.loads(subprocess.check_output([
                "ffprobe", "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=width,height:format=duration", "-of", "json",
                str(output),
            ]))
            assert metadata["streams"][0]["height"] == 480
            assert float(metadata["format"]["duration"]) == 2
            part = client.get(base + "/rendition?quality=sd&preserved=false",
                              headers={"Range": "bytes=0-99"})
            assert part.status_code == 206 and part.content == variant.content[:100]
            assert client.get(base + "/clip").content == original
            assert client.get(base + "/rendition?quality=arbitrary").status_code == 422
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
