"""Optional real-browser media acceptance test using only generated footage.

Run after the frontend build, with backend dev dependencies, ffmpeg, Playwright
and Chrome installed: python frontend/tests/browser_media.py
"""
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import uvicorn
from fastapi.staticfiles import StaticFiles
from playwright.sync_api import expect, sync_playwright

from app.features.observation_store import Capture, Store
from app.features.owner_auth import password_hash
from app.main import app


ROOT = Path(__file__).resolve().parents[2]
EVENT = "1796880251.224623-browser"
PREFIX = "/vod/event/" + EVENT + "/"


def main():
    with tempfile.TemporaryDirectory(prefix="perch-browser-") as directory:
        fixture = Path(directory)
        subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=10",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
            "-t", "80", "-c:v", "libx264", "-preset", "ultrafast", "-threads", "2",
            "-pix_fmt", "yuv420p", "-g", "20", "-sc_threshold", "0",
            "-c:a", "aac", "-b:a", "64k", "-f", "hls", "-hls_time", "2",
            "-hls_segment_type", "fmp4", "-hls_playlist_type", "vod",
            "-start_number", "1", "-hls_fmp4_init_filename", "init-v1-a1.mp4",
            "-hls_segment_filename", str(fixture / "seg-%d-v1-a1.m4s"),
            str(fixture / "index.m3u8"),
        ], check=True)
        subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=10",
            "-frames:v", "1", "-threads", "1", str(fixture / "poster.jpg"),
        ], check=True)
        subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "sine=frequency=1200:sample_rate=48000",
            "-t", "12", "-c:a", "flac", str(fixture / "sound.flac"),
        ], check=True)
        subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(fixture / "sound.flac"), "-lavfi", "showspectrumpic=s=800x240:legend=0",
            "-frames:v", "1", "-threads", "1", str(fixture / "sound.png"),
        ], check=True)
        at = time.time() - 30
        def iso(t):
            return datetime.fromtimestamp(t, UTC).isoformat()

        detection = {
            "id": 68, "source": {"id": "fixture-audio", "displayName": "Fixture"},
            "timestamp": iso(at), "beginTime": iso(at-4), "endTime": iso(at+8),
            "commonName": "Great Spotted Woodpecker", "scientificName": "Dendrocopos major",
            "confidence": 0.92, "clipName": "sound.flac",
            "modelContributions": [{"modelName": "BirdNET", "modelVersion": "3.0"}],
        }
        audio_offline = threading.Event()
        far_requested = threading.Event()
        allow_far = threading.Event()
        paths = []

        class Recorder(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_GET(self):
                path = urlsplit(self.path).path
                paths.append(path)
                if path.startswith("/api/v2/"):
                    if audio_offline.is_set():
                        self.send_error(503)
                        return
                    if path in ("/api/v2/detections", "/api/v2/detections/68"):
                        payload = {"data": [detection], "total": 1} if path.endswith("/detections") else detection
                        data = json.dumps(payload).encode()
                        self.send_response(200)
                        self.send_header("Content-Type", "application/json")
                        self.send_header("Content-Length", str(len(data)))
                        self.end_headers()
                        self.wfile.write(data)
                        return
                    if path == "/api/v2/media/audio":
                        name = "sound.flac"
                    elif path == "/api/v2/spectrogram/68":
                        name = "sound.png"
                    else:
                        self.send_error(404)
                        return
                elif path.startswith(PREFIX):
                    name = path[len(PREFIX):]
                    if not re.fullmatch(r"(?:index\.m3u8|init-v1-a1\.mp4|seg-\d+-v1-a1\.m4s)", name):
                        self.send_error(404)
                        return
                    match = re.fullmatch(r"seg-(\d+)-v1-a1\.m4s", name)
                    if match and int(match[1]) >= 30:
                        far_requested.set()
                        if not allow_far.wait(25):
                            self.send_error(503)
                            return
                elif path.endswith("/snapshot.jpg") or path.endswith("/latest.jpg"):
                    name = "poster.jpg"
                else:
                    self.send_error(404)
                    return
                file = fixture / name
                if not file.is_file():
                    self.send_error(404)
                    return
                data = file.read_bytes()
                mime = {".jpg": "image/jpeg", ".mp4": "video/mp4",
                        ".flac": "audio/flac", ".png": "image/png", ".m4s": "video/iso.segment", ".m3u8": "application/vnd.apple.mpegurl"}[file.suffix]
                self.send_response(200)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                try:
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        recorder = ThreadingHTTPServer(("127.0.0.1", 0), Recorder)
        recorder.daemon_threads = True
        threading.Thread(target=recorder.serve_forever, daemon=True).start()
        os.environ.update({
            "PERCH_STATE_PATH": str(fixture / "journal.sqlite3"),
            "PERCH_OWNER_PASSWORD_HASH": password_hash("browser-test-only"),
            "PERCH_COOKIE_SECURE": "false",
            "PERCH_SITE": "browser-test",
            "PERCH_CAMERA": "backyard",
            "PERCH_FRIGATE_URL": f"http://127.0.0.1:{recorder.server_port}",
            "PERCH_YAWAMF_URL": "",
            "PERCH_YAWAMF_API_KEY": "",
            "PERCH_GO2RTC_URL": "",
            "PERCH_REPLAY_PROFILE": "",
            "PERCH_BIRDNET_URL": f"http://127.0.0.1:{recorder.server_port}",
            "PERCH_BIRDNET_SOURCE": "fixture-audio",
            "PERCH_BIRDNET_IMPORT_FROM": iso(at-60),
        })
        store = Store(fixture / "journal.sqlite3")
        now = time.time()
        oid = store.ingest(Capture(
            site="browser-test", provider="test", source_id="1", camera="backyard",
            event_id=EVENT, observed_at=now-60, start=now-80, end=now,
            provider_species="Jay", has_frame=True, has_clip=True,
        ), {"source": "generated test footage"})
        app.mount("/", StaticFiles(directory=ROOT / "frontend" / "dist", html=True))
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        worker = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        worker.start()
        try:
            deadline = time.monotonic() + 15
            while not server.started and time.monotonic() < deadline:
                time.sleep(0.05)
            assert server.started, "API failed to start"
            with sync_playwright() as playwright:
                chrome = shutil.which("google-chrome") or shutil.which("chromium")
                browser = playwright.chromium.launch(
                    executable_path=chrome, headless=True, args=["--autoplay-policy=no-user-gesture-required"]
                )
                page = browser.new_page(viewport={"width": 1440, "height": 900})
                page.set_default_timeout(20000)
                page.on("pageerror", lambda error: print("Browser error:", error, flush=True))
                try:
                    page.goto(f"http://127.0.0.1:{port}/")
                    page.get_by_label("Owner password").fill("browser-test-only")
                    page.get_by_role("button", name="Sign in").click()
                    page.locator(".perch-sidebar").get_by_text("Observations", exact=True).click()
                    page.locator(".observation-row").first.click()
                    video = page.get_by_label("Observation video")
                    expect(video).to_be_visible()
                    assert video.get_attribute("poster"), "Missing initial poster"
                    save = page.locator(".save-frame-button")
                    expect(save).to_be_enabled(timeout=20000)
                    assert video.evaluate("(v) => v.readyState >= 2 && v.duration > 70")
                    assert not far_requested.is_set(), "Playback waited for distant segments"
                    assert video.evaluate("(v) => v.buffered.length && v.buffered.end(v.buffered.length-1) < 65")
                    assert page.get_by_label("Observation video").count() == 1
                    expect(page.get_by_role("button", name="Save cover")).to_have_count(0)
                    save.click()
                    expect(save).to_have_text("Saved to Gallery")
                    first, = store.gallery_list("browser-test", oid=oid)
                    first_image = store.gallery_media("browser-test", first["id"])["data"]
                    assert first_image.startswith(b"\xff\xd8\xff")
                    print("Initial decoded frame saved before distant segments were requested", flush=True)

                    # Seek well outside the initial HLS buffer while the recorder
                    # intentionally withholds that segment. The same video and
                    # save control must survive until the frame actually decodes.
                    video.evaluate("(v) => { v.currentTime = 68; }")
                    assert far_requested.wait(15), "Seeking did not request distant HLS media"
                    expect(save).to_be_disabled()
                    expect(video).to_be_visible()
                    allow_far.set()
                    page.wait_for_function("""() => {
                      const v=document.querySelector('video[aria-label="Observation video"]');
                      return v && !v.seeking && v.readyState >= 2 && Math.abs(v.currentTime-68)<0.2;
                    }""")
                    expect(save).to_be_enabled()
                    save.click()
                    expect(save).to_have_text("Saved to Gallery")
                    latest, previous = store.gallery_list("browser-test", oid=oid)
                    assert latest["id"] != previous["id"] and latest["source_key"].startswith("vod:")
                    assert abs(latest["clip_offset"] - 68) < 0.2
                    latest_image = store.gallery_media("browser-test", latest["id"])["data"]
                    assert hashlib.sha256(latest_image).digest() != hashlib.sha256(first_image).digest()
                    print("Unbuffered seek completed; different decoded frame saved", flush=True)
                    expect(page.get_by_text("2 saved photos", exact=True)).to_be_visible()
                    expect(page.locator(".frame-marker")).to_have_count(2)
                    expect(page.locator(".saved-frame-tile")).to_have_count(2)
                    expect(page.locator(".frame-track-cell img")).to_have_count(8, timeout=45000)
                    old_time = video.evaluate("(v) => v.currentTime")
                    page.get_by_role("button", name="Next frame", exact=True).click()
                    page.wait_for_function("""() => {
                      const v=document.querySelector('video[aria-label="Observation video"]');
                      return v && !v.seeking && v.readyState >= 2;
                    }""")
                    expect(save).to_be_enabled()
                    new_time = video.evaluate("(v) => v.currentTime")
                    assert 0.08 < new_time - old_time < 0.12, (old_time, new_time)
                    expect(page.locator(".frame-marker")).to_have_count(2)
                    expect(page.get_by_text("2 saved photos", exact=True)).to_be_visible()
                    page.get_by_role("button", name="Previous frame", exact=True).click()
                    expect(save).to_be_enabled()
                    assert abs(video.evaluate("(v) => v.currentTime") - old_time) < 0.025
                    print("Independent filmstrip and measured 10fps frame stepping passed", flush=True)
                    page.get_by_role("button", name="Change cover").click()
                    page.get_by_role("button", name="Save cover").click()
                    expect(page.get_by_text("Cover photo updated")).to_be_visible()
                    assert store.get("browser-test", oid).photo_version
                    page.get_by_role("button", name="Close observation").click()

                    page.locator(".perch-sidebar").get_by_text("Gallery", exact=True).click()
                    page.locator(".gallery-photo-button").first.click()
                    full = page.locator(".gallery-lightbox-image.is-loaded")
                    expect(full).to_be_visible()
                    first_src = full.get_attribute("src")
                    stage = page.locator(".gallery-lightbox-stage").bounding_box()
                    assert stage["width"] >= 1350 and stage["height"] >= 700, stage
                    page.get_by_role("button", name="Next photograph").click()
                    expect(full).to_be_visible()
                    assert full.get_attribute("src") != first_src
                    page.keyboard.press("ArrowLeft")
                    expect(full).to_be_visible()
                    assert full.get_attribute("src") == first_src
                    page.keyboard.press("Escape")
                    expect(page.locator(".gallery-lightbox")).to_have_count(0)
                    assert not any(path.endswith("/clip.mp4") for path in paths)
                    print("Full-size gallery, side arrows, keyboard navigation and close passed", flush=True)
                    page.locator(".perch-sidebar").get_by_text("Sounds", exact=True).click()
                    listen = page.get_by_role("button", name="Listen to Great Spotted Woodpecker")
                    expect(listen).to_be_visible()
                    listen.click()
                    player = page.get_by_label("Sound audio player")
                    expect(player).to_be_visible()
                    page.wait_for_function("() => {const a=document.querySelector('audio[aria-label=\"Sound audio player\"]');return a && a.readyState>=2 && a.duration>11;}")
                    player.evaluate("(a) => a.pause()")
                    spectrum = page.get_by_role("button", name="Seek through spectrogram")
                    expect(spectrum.locator("img")).to_be_visible()
                    page.wait_for_function("() => {const i=document.querySelector('img[alt=\"Frequency spectrogram of the recorded sound\"]');return i && i.complete && i.naturalWidth>0;}")
                    rect = spectrum.bounding_box()
                    spectrum.click(position={"x": rect["width"]*0.75, "y": rect["height"]/2})
                    page.wait_for_function("() => {const a=document.querySelector('audio[aria-label=\"Sound audio player\"]');return a && !a.seeking && Math.abs(a.currentTime-9)<0.2;}")
                    page.get_by_role("button", name="Save to favorites").click()
                    expect(page.get_by_text("Audio preserved", exact=True)).to_be_visible()
                    page.keyboard.press("Escape")
                    audio_offline.set()
                    page.get_by_role("checkbox", name="Favorites").check()
                    expect(listen).to_be_visible()
                    listen.click()
                    page.wait_for_function("() => {const a=document.querySelector('audio[aria-label=\"Sound audio player\"]');return a && a.readyState>=2 && a.duration>11;}")
                    print("Real FLAC playback, spectrogram seeking and saved audio with provider offline passed", flush=True)
                except Exception:
                    page.screenshot(path="/tmp/perch-browser-failure.png", full_page=True)
                    raise
                finally:
                    browser.close()
        finally:
            allow_far.set()
            server.should_exit = True
            worker.join(timeout=5)
            recorder.shutdown()
            recorder.server_close()


if __name__ == "__main__":
    main()
