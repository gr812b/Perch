"""Provider boundary: fixed upstreams, bounded polling, raw evidence, no DB coupling."""
import logging
import os
import re
import threading
import time
from collections import OrderedDict
from urllib.parse import quote, urlsplit

import httpx

from app.features.observation_store import Capture, iso, utc
from app.features.tracking import archive_track


def base_url(value):
    if not value:
        return None
    parsed = urlsplit(value)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in ("", "/"):
        raise ValueError("Provider URL must be an HTTP(S) origin, not an arbitrary path")
    return value.rstrip("/")


class Settings:
    def __init__(self):
        self.site = os.getenv("PERCH_SITE", "lab")
        cutoff = os.getenv("PERCH_IMPORT_FROM", "")
        self.import_from = utc(cutoff) if cutoff else None
        self.replay_profile = os.getenv("PERCH_REPLAY_PROFILE", "") or None
        self.camera = os.getenv("PERCH_CAMERA", "backyard")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", self.camera):
            raise ValueError("Camera must be a configured camera name")
        self.live_streams = {"original": self.camera}
        for quality in ("hd", "sd"):
            stream = os.getenv("PERCH_LIVE_" + quality.upper() + "_STREAM", "")
            if stream:
                if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", stream):
                    raise ValueError("Live stream must be a configured go2rtc name")
                self.live_streams[quality] = stream
        self.yawamf = base_url(os.getenv("PERCH_YAWAMF_URL"))
        self.frigate = base_url(os.getenv("PERCH_FRIGATE_URL"))
        self.go2rtc = base_url(os.getenv("PERCH_GO2RTC_URL"))
        self.key = os.getenv("PERCH_YAWAMF_API_KEY", "")
        self.interval = max(15, int(os.getenv("PERCH_SYNC_SECONDS", "45")))
        self.lookback = max(60, int(os.getenv("PERCH_INITIAL_LOOKBACK_SECONDS", "86400")))
        self.overlap = max(60, int(os.getenv("PERCH_SYNC_OVERLAP_SECONDS", "600")))
        self.frame_budget = max(0, int(os.getenv("PERCH_FRAME_BUDGET_MB", "512"))) * 1024**2
        self.clip_budget = max(0, int(os.getenv("PERCH_CLIP_BUDGET_MB", "1024"))) * 1024**2
        self.preserve_frames = os.getenv("PERCH_PRESERVE_FRAMES", "false").lower() == "true"
        self.password_hash = os.getenv("PERCH_OWNER_PASSWORD_HASH", "")
        self.admin_password_hash = os.getenv("PERCH_ADMIN_PASSWORD_HASH", "")
        self.guest_password_hash = os.getenv("PERCH_GUEST_PASSWORD_HASH", "")
        self.secure_cookie = os.getenv("PERCH_COOKIE_SECURE", "true").lower() == "true"
        self.yawamf_enabled = (os.getenv("PERCH_YAWAMF_ENABLED", "true").lower() != "false"
                               and bool(self.yawamf and self.frigate and self.key))
        self.enabled = bool(self.frigate)


class Upstream:
    def __init__(self, settings, client=None):
        self.settings = settings
        self.thumbnail_cache = OrderedDict()
        self.thumbnail_lock = threading.Lock()
        self.live_hls_lock = threading.Lock()
        self.live_hls_sessions = OrderedDict()
        self.client = client or httpx.Client(timeout=httpx.Timeout(30, connect=5),
                                             follow_redirects=False, trust_env=False,
                                             limits=httpx.Limits(max_connections=8, max_keepalive_connections=4))

    def events(self, start, end):
        offset = 0
        for _ in range(100):
            response = self.client.get(self.settings.yawamf + "/api/events",
                headers={"X-API-Key": self.settings.key},
                params={"start_time": iso(start), "end_time": iso(end),
                        "camera": self.settings.camera, "sort": "oldest",
                        "limit": 500, "offset": offset, "include_hidden": "true"})
            response.raise_for_status()
            rows = response.json()
            if not isinstance(rows, list):
                raise TypeError("Expected YA-WAMF event list")
            yield from rows
            next_offset = response.headers.get("X-Next-Offset")
            if next_offset is None:
                if len(rows) == 500:
                    # Full final page may omit the header; confirm via next page.
                    offset += 500
                    continue
                return
            next_offset = int(next_offset)
            if next_offset <= offset or not rows:
                raise ValueError("Invalid provider pagination")
            offset = next_offset
        raise RuntimeError("Provider page bound exceeded; reduce backfill window")

    def bird_events(self, start, end):
        response = self.client.get(self.settings.frigate + "/api/events", params={
            "cameras": self.settings.camera, "labels": "bird", "after": start,
            "before": end, "limit": 500, "include_thumbnails": 0,
        })
        response.raise_for_status()
        rows = response.json()
        if not isinstance(rows, list):
            raise TypeError("Expected Frigate event list")
        if len(rows) >= 500:
            if end - start < 1:
                raise ValueError("Frigate event density exceeds bounded polling")
            middle = (start + end) / 2
            yield from self.bird_events(start, middle)
            yield from self.bird_events(middle - .001, end)
        else:
            yield from rows

    def event(self, event_id):
        if not event_id:
            return None
        if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?-[A-Za-z0-9_-]{1,128}", event_id):
            raise ValueError("Unexpected Frigate event identifier")
        response = self.client.get(self.settings.frigate + "/api/events/" + quote(event_id, safe=""))
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()

    def frame(self, camera, at):
        url = self.settings.frigate + f"/api/{quote(camera, safe='')}/recordings/{at:.6f}/snapshot.jpg"
        with self.client.stream("GET", url) as response:
            response.raise_for_status()
            mime = response.headers.get("content-type", "").split(";")[0]
            if mime not in ("image/jpeg", "image/png"):
                raise ValueError("Unexpected recording snapshot type")
            data = bytearray()
            for chunk in response.iter_bytes():
                data.extend(chunk)
                if len(data) > 16 * 1024**2:
                    raise ValueError("Frame exceeds safety limit")
            if not data:
                raise ValueError("Empty recording snapshot")
            return mime, bytes(data)

    def recording_intervals(self, start, end):
        camera = quote(self.settings.camera, safe="")
        response = self.client.get(self.settings.frigate + f"/api/{camera}/recordings",
                                   params={"after": start, "before": end})
        response.raise_for_status()
        return response.json()

    def thumbnail(self, path, cacheable):
        # Private, process-local bounded cache; no files or public browser cache.
        now = time.monotonic()
        if cacheable:
            with self.thumbnail_lock:
                cached = self.thumbnail_cache.get(path)
                if cached and now - cached[0] < 120:
                    self.thumbnail_cache.move_to_end(path)
                    return cached[1]
                self.thumbnail_cache.pop(path, None)
        with self.client.stream("GET", self.settings.frigate + path) as response:
            response.raise_for_status()
            if response.headers.get("content-type", "").split(";")[0] != "image/jpeg":
                raise ValueError("Unexpected thumbnail format")
            data = bytearray()
            for chunk in response.iter_bytes():
                data.extend(chunk)
                if len(data) > 1024**2:
                    raise ValueError("Thumbnail too large")
        if not data:
            raise ValueError("Empty thumbnail")
        result = bytes(data)
        if cacheable and len(result) <= 256 * 1024:
            with self.thumbnail_lock:
                self.thumbnail_cache[path] = (now, result)
                self.thumbnail_cache.move_to_end(path)
                while len(self.thumbnail_cache) > 128:
                    self.thumbnail_cache.popitem(last=False)
        return result

    def media(self, path, range_header=None):
        headers = {"Accept-Encoding": "identity"}
        if range_header:
            headers["Range"] = range_header
        request = self.client.build_request("GET", self.settings.frigate + path, headers=headers)
        return self.client.send(request, stream=True)


def normalize(settings, raw, event):
    if raw.get("camera_name") != settings.camera or raw.get("id") is None:
        raise ValueError("Unexpected provider camera or missing ID")
    event_id = raw.get("frigate_event")
    if event and (event.get("camera") != settings.camera or event.get("id") != event_id):
        raise ValueError("Frigate event does not match provider record")
    name = raw.get("common_name") or raw.get("display_name")
    if not name or name.casefold().startswith("unknown"):
        name = None
    return Capture(
        site=settings.site, provider="yawamf", source_id=str(raw["id"]),
        camera=settings.camera, event_id=event_id, observed_at=utc(raw["detection_time"]),
        start=event.get("start_time") if event else None,
        end=event.get("end_time") if event else None,
        provider_species=name, species_score=raw.get("score"),
        detection_score=raw.get("frigate_score"), model=raw.get("model_id"),
        has_frame=bool(event_id and (raw.get("has_snapshot") or raw.get("has_clip"))),
        has_clip=bool(event_id and raw.get("has_clip")), hidden=bool(raw.get("is_hidden")),
    )


def frigate_capture(settings, raw):
    event_id = raw.get("id")
    if (raw.get("camera") != settings.camera or raw.get("label") != "bird"
            or raw.get("false_positive") or not isinstance(event_id, str)
            or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?-[A-Za-z0-9_-]{1,128}", event_id)):
        return None
    observed = float(raw["start_time"])
    if settings.import_from is not None and observed < settings.import_from:
        return None
    return Capture(site=settings.site, provider="frigate", source_id=event_id,
                   camera=settings.camera, event_id=event_id, observed_at=observed,
                   start=observed, end=raw.get("end_time"),
                   detection_score=(raw.get("data") or {}).get("top_score"),
                   has_frame=bool(raw.get("has_snapshot") or raw.get("has_clip")),
                   has_clip=bool(raw.get("has_clip")))


def coverage(intervals, start, end):
    spans = sorted((max(start, float(i["start_time"])), min(end, float(i["end_time"])))
                   for i in intervals)
    cursor, gaps = start, []
    for a, b in spans:
        if b <= max(cursor, a):
            continue
        if a > cursor:
            gaps.append([cursor, a])
        cursor = max(cursor, b)
    if cursor < end:
        gaps.append([cursor, end])
    return {"start": start, "end": end, "recorded_seconds": end-start-sum(b-a for a,b in gaps),
            "gaps": gaps}


class Sync:
    def __init__(self, store, settings, upstream):
        self.store, self.settings, self.upstream = store, settings, upstream
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.thread = None
        self.key = f"{settings.site}:yawamf:{settings.camera}"

    def state(self):
        return self.store.get_state(self.key + ":status", {"state": "not_started"})

    def run(self, start=None, end=None):
        if not self.settings.enabled:
            raise RuntimeError("Provider not configured")
        with self.lock:
            now = time.time()
            watermark = self.store.get_state(self.key + ":watermark")
            automatic = start is None
            if automatic:
                start = (watermark - self.settings.overlap if watermark is not None
                         else now - self.settings.lookback)
                # Advance in bounded one-hour windows if the service was down.
                if self.settings.import_from is not None:
                    start = max(start, self.settings.import_from)
                end = min(now - 5, start + 3600)
            if self.settings.import_from is not None and start < self.settings.import_from:
                raise ValueError("Sync range precedes configured source boundary")
            if end is None or not start < end or end-start > 86400:
                raise ValueError("Sync range must be positive and at most 24 hours")
            count, frames, frame_errors, candidates = 0, 0, 0, 0
            direct_error = None
            self.store.set_state(self.key + ":status", {"state": "running", "start": start, "end": end})
            try:
                # Independent cursor: the first upgrade catches missed detections
                # within the existing import boundary, even if YA-WAMF is behind.
                direct_key = self.key + ":frigate_watermark"
                direct_start, direct_end = start, end
                if automatic:
                    previous = self.store.get_state(direct_key)
                    direct_start = previous - self.settings.overlap if previous is not None else now - min(self.settings.lookback, 86400)
                    if self.settings.import_from is not None:
                        direct_start = max(direct_start, self.settings.import_from)
                    direct_end = min(now - 5, direct_start + 3600) if previous is not None else now - 5
                if direct_end > direct_start:
                    try:
                        for raw in self.upstream.bird_events(direct_start, direct_end):
                            if self.stop.is_set():
                                raise RuntimeError("Sync interrupted")
                            capture = frigate_capture(self.settings, raw)
                            if capture is not None:
                                oid = self.store.ingest(capture, {"frigate_event": raw,
                                                            "declared_replay_profile": self.settings.replay_profile})
                                candidates += 1
                                if (not self.settings.yawamf_enabled and self.settings.preserve_frames
                                        and capture.has_frame and not self.store.frame(oid)):
                                    try:
                                        mime, data = self.upstream.frame(capture.camera, capture.observed_at)
                                        self.store.preserve(oid, capture.observed_at, mime, data, self.settings.frame_budget)
                                        frames += 1
                                    except (httpx.HTTPError, ValueError):
                                        frame_errors += 1
                                if raw.get("end_time") and raw.get("has_clip"):
                                    try:
                                        archive_track(self.store, self.settings, self.upstream, raw)
                                    except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
                                        # Optional tracking enrichment must not block journal imports.
                                        pass
                        if automatic:
                            self.store.set_state(direct_key, direct_end)
                    except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
                        # Keep the existing classifier importer working if the
                        # recorder listing is temporarily unavailable.
                        direct_error = type(exc).__name__
                        logging.getLogger(__name__).warning("Frigate candidate sync failed: %s", direct_error)
                if direct_error and not self.settings.yawamf_enabled:
                    raise RuntimeError("Frigate candidate sync failed")
                for raw in (self.upstream.events(start, end) if self.settings.yawamf_enabled else ()):
                    if self.stop.is_set():
                        raise RuntimeError("Sync interrupted")
                    # Acoustic observations are not visual detections.
                    if raw.get("observation_source") != "frigate":
                        continue
                    event = self.upstream.event(raw.get("frigate_event"))
                    capture = normalize(self.settings, raw, event)
                    oid = self.store.ingest(capture, {"provider": raw, "frigate_event": event,
                                                      "declared_replay_profile": self.settings.replay_profile})
                    count += 1
                    if self.settings.preserve_frames and capture.has_frame and not capture.hidden and not self.store.frame(oid):
                        try:
                            mime, data = self.upstream.frame(capture.camera, capture.observed_at)
                            self.store.preserve(oid, capture.observed_at, mime, data, self.settings.frame_budget)
                            frames += 1
                        except (httpx.HTTPError, ValueError):
                            frame_errors += 1
                if automatic:
                    self.store.set_state(self.key + ":watermark", end)
                status = {"state": "ok", "start": start, "end": end, "processed": count,
                          "preserved_frames": frames, "frame_errors": frame_errors, "finished": time.time(),
                          "frigate_processed": candidates, "frigate_error": direct_error}
            except Exception as exc:
                # Avoid leaking URLs, credentials or raw provider data.
                status = {"state": "error", "error": type(exc).__name__, "processed": count,
                          "start": start, "end": end, "finished": time.time()}
                self.store.set_state(self.key + ":status", status)
                raise
            self.store.set_state(self.key + ":status", status)
            return status

    def start_worker(self):
        if not self.settings.enabled:
            return

        def loop():
            while not self.stop.is_set():
                try:
                    self.run()
                except Exception as exc:  # noqa: BLE001 - worker boundary; retry after unexpected failures
                    # Avoid leaking URLs or credentials from provider exceptions.
                    logging.getLogger(__name__).warning("Provider sync failed: %s", type(exc).__name__)
                watermark = self.store.get_state(self.key + ":watermark", 0)
                delay = 2 if watermark and time.time()-watermark > 3600 else self.settings.interval
                self.stop.wait(delay)

        self.thread = threading.Thread(target=loop, daemon=True, name="perch-provider-sync")
        self.thread.start()

    def close(self):
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=2)
        if not self.thread or not self.thread.is_alive():
            self.upstream.client.close()
