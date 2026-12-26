"""Private, disposable derivatives; originals stay in the recorder."""
import base64
import hashlib
import json
import math
import os
import subprocess
import tempfile
import threading
from fractions import Fraction
from pathlib import Path

from fastapi import HTTPException
from pydantic import BaseModel

from app.features.recording_window import vod_prefix


class Filmstrip(BaseModel):
    previews: list[str]
    cadence: float
    duration: float


class Derivatives:
    def __init__(self, root):
        self.root = Path(root) / "media-cache-v1"
        self.root.mkdir(parents=True, exist_ok=True)
        self.worker = threading.Lock()
        self.cache_lock = threading.Lock()

    @staticmethod
    def run(args, timeout):
        try:
            return subprocess.run(args, capture_output=True, check=True, timeout=timeout).stdout
        except (OSError, subprocess.SubprocessError) as exc:
            raise HTTPException(502, "Recording derivative unavailable") from exc

    @staticmethod
    def input_options(source):
        if source.startswith(("http://", "https://")):
            return ["-protocol_whitelist", "http,https,tcp,tls,crypto",
                    "-allowed_extensions", "ALL", "-rw_timeout", "10000000"]
        return []

    def probe(self, source, max_duration=120):
        raw = self.run(["ffprobe", "-v", "error", *self.input_options(source),
                        "-select_streams", "v:0", "-show_entries",
                        "stream=codec_name,avg_frame_rate,r_frame_rate:format=duration",
                        "-of", "json", source], 15)
        try:
            data = json.loads(raw)
            duration = float(data["format"]["duration"])
        except (KeyError, ValueError, TypeError) as exc:
            raise HTTPException(422, "Recording metadata unavailable") from exc
        if not math.isfinite(duration) or duration <= 0 or (max_duration is not None and duration > max_duration):
            raise HTTPException(422, "Derivative requires a recording of at most two minutes")
        cadence = 0.0
        codec = None
        try:
            stream = data["streams"][0]
            codec = stream.get("codec_name")
            avg = float(Fraction(stream["avg_frame_rate"]))
            nominal = float(Fraction(stream["r_frame_rate"]))
            if 1 <= avg <= 120 and abs(avg - nominal) < .01:
                cadence = 1 / avg
        except (KeyError, IndexError, ValueError, ZeroDivisionError, TypeError):
            pass
        return duration, cadence, codec

    def read(self, path):
        with self.cache_lock:
            if path.exists():
                os.utime(path, None)
                return path.read_bytes()
        return None

    def publish(self, path, data, budget):
        with self.cache_lock:
            if len(data) > budget:
                raise HTTPException(413, "Derivative exceeds cache limit")
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(data)
            tmp.replace(path)
            entries = sorted(self.root.glob("*" + path.suffix), key=lambda p: p.stat().st_mtime)
            total = sum(p.stat().st_size for p in entries)
            for old in entries:
                if total <= budget:
                    break
                if old != path:
                    total -= old.stat().st_size
                    old.unlink(missing_ok=True)

    def remux(self, source, cap):
        if not self.worker.acquire(blocking=False):
            raise HTTPException(503, "Media preparation busy")
        try:
            with tempfile.TemporaryDirectory(dir=self.root) as temp:
                output = Path(temp) / "clip.mp4"
                expected, _, codec = self.probe(source, max_duration=None)
                self.run(["ffmpeg", "-nostdin", "-v", "error", *self.input_options(source),
                          "-i", source, "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy",
                          *(["-tag:v", "hvc1"] if codec == "hevc" else []),
                          "-movflags", "+faststart", "-fs", str(cap + 1), str(output)], 120)
                data = output.read_bytes()
                # -fs may truncate the requested clip; don't preserve a partial result.
                if len(data) > cap:
                    raise HTTPException(413, "Clip exceeds the per-item storage limit")
                if len(data) < 12 or data[4:8] != b"ftyp":
                    raise HTTPException(502, "Recording copy unavailable")
                actual, _, _ = self.probe(str(output), max_duration=None)
                if abs(actual - expected) > .5:
                    raise HTTPException(502, "Recording copy is incomplete")
                return data
        finally:
            self.worker.release()

    def get(self, state, item, preserved, quality="filmstrip"):
        if item.end is None:
            raise HTTPException(409, "Wait for the observation to finish")
        info = state.store.clip_info(item.id) if preserved else None
        if preserved and not info:
            raise HTTPException(404, "Preserved recording unavailable")
        if not preserved and not (item.has_clip and state.settings.frigate and item.event_id):
            raise HTTPException(404, "Recording unavailable")
        identity = json.dumps([item.site, item.id, item.event_id, item.start, item.end,
                               info["digest"] if info else "vod-context-v1", quality])
        key = hashlib.sha256(identity.encode()).hexdigest()
        path = self.root / (key + (".json" if quality == "filmstrip" else ".mp4"))
        found = self.read(path)
        if found is not None:
            return found
        if not self.worker.acquire(blocking=False):
            raise HTTPException(503, "Media preparation busy", headers={"Retry-After": "2"})
        try:
            found = self.read(path)
            if found is not None:
                return found
            with tempfile.TemporaryDirectory(dir=self.root) as temp:
                folder = Path(temp)
                if info:
                    local = folder / "source.mp4"
                    with local.open("wb") as output:
                        for chunk in state.store.clip_chunks(item.id, 0, info["bytes"]):
                            output.write(chunk)
                    source = str(local)
                else:
                    # event_id is validated by the authenticated API before entry.
                    source = state.settings.frigate + vod_prefix(item) + "index.m3u8"
                duration, cadence, _ = self.probe(source)
                command = ["ffmpeg", "-nostdin", "-v", "error", "-threads", "2",
                           *self.input_options(source), "-i", source, "-filter_threads", "1",
                           "-map", "0:v:0"]
                if quality == "filmstrip":
                    self.run([*command, "-an", "-vf",
                              f"fps=8/{duration:.6f},scale=192:192:force_original_aspect_ratio=decrease",
                              "-frames:v", "8", "-q:v", "5", "-threads", "1",
                              str(folder / "%02d.jpg")], 45)
                    previews = ["data:image/jpeg;base64," + base64.b64encode(p.read_bytes()).decode()
                                for p in sorted(folder.glob("*.jpg"))]
                    if not previews or len(previews) > 8:
                        raise HTTPException(502, "Filmstrip unavailable")
                    data = Filmstrip(previews=previews, cadence=cadence,
                                     duration=duration).model_dump_json().encode()
                    self.publish(path, data, 64 * 1024**2)
                else:
                    width, height, rate = (1280, 720, "1800k") if quality == "hd" else (854, 480, "700k")
                    local = folder / "output.mp4"
                    scale = (f"scale=w='min({width},iw)':h='min({height},ih)':"
                             "force_original_aspect_ratio=decrease:force_divisible_by=2")
                    self.run([*command, "-map", "0:a:0?", "-vf", scale, "-c:v", "libx264",
                              "-preset", "veryfast", "-threads", "2", "-crf", "24",
                              "-maxrate", rate, "-bufsize", rate, "-c:a", "aac", "-b:a", "96k",
                              "-movflags", "+faststart", "-t", str(duration), "-fs",
                              str(48 * 1024**2), str(local)], 60)
                    data = local.read_bytes()
                    if not data or len(data) >= 48 * 1024**2:
                        raise HTTPException(502, "Quality variant exceeds limit")
                    self.publish(path, data, 256 * 1024**2)
                return data
        finally:
            self.worker.release()
