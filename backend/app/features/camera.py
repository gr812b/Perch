"""Private, fixed-camera diagnostics and optional optical controls."""
import math
import os
import threading
import time
from typing import Literal
from urllib.parse import quote

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from .observation_provider import base_url, coverage

router = APIRouter(prefix="/api/camera", tags=["camera"])
control_lock = threading.Lock()


class CameraHealth(BaseModel):
    camera_fps: float
    process_fps: float
    detection_fps: float
    width: int
    height: int
    connection_quality: str
    reconnects: int
    stalls: int
    expected_fps: float | None = None
    skipped_fps: float | None = None
    detection_enabled: bool | None = None
    ffmpeg_cpu: float | None = None
    capture_cpu: float | None = None
    detect_cpu: float | None = None
    detector_inference_ms: dict[str, float] = Field(default_factory=dict)


def number(value):
    try:
        n = float(value)
        return n if math.isfinite(n) else None
    except (ValueError, TypeError):
        return None


@router.get("/debug/health")
def health(request: Request) -> CameraHealth:
    state = request.app.state
    state.auth.require(request, ("admin",))
    if not state.settings.frigate:
        raise HTTPException(503, "Recorder unavailable")
    try:
        response = state.upstream.client.get(state.settings.frigate + "/api/stats", timeout=5)
        response.raise_for_status()
        full_stats = response.json()
        stats = full_stats["cameras"][state.settings.camera]
        response = state.upstream.client.get(state.settings.frigate + "/api/config", timeout=5)
        response.raise_for_status()
        detect = response.json()["cameras"][state.settings.camera]["detect"]
        return CameraHealth(
            camera_fps=stats.get("camera_fps", 0), process_fps=stats.get("process_fps", 0),
            detection_fps=stats.get("detection_fps", 0), width=detect["width"],
            height=detect["height"], connection_quality=stats.get("connection_quality", "unknown"),
            reconnects=stats.get("reconnects_last_hour", 0), stalls=stats.get("stalls_last_hour", 0),
            expected_fps=number(stats.get("expected_fps")), skipped_fps=number(stats.get("skipped_fps")),
            detection_enabled=stats.get("detection_enabled"), ffmpeg_cpu=number(stats.get("ffmpeg_cpu")),
            capture_cpu=number(stats.get("capture_cpu")), detect_cpu=number(stats.get("detect_cpu")),
            detector_inference_ms={name: speed for name, detector in full_stats.get("detectors", {}).items()
                                   if (speed := number(detector.get("inference_speed"))) is not None},
        )
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        raise HTTPException(502, "Recorder diagnostics unavailable") from exc


class DebugEvent(BaseModel):
    event_id: str
    observed_at: float
    score: float | None = None
    observation_id: int | None = None
    species: str | None = None
    provider: str | None = None
    species_score: float | None = None


class DebugReport(BaseModel):
    start: float
    end: float
    recorded_seconds: float | None = None
    gaps: list[list[float]] | None = None
    event_count: int | None = None
    recent_events: list[DebugEvent] | None = None
    visual_state: str
    visual_finished: float | None = None
    visual_error: str | None = None
    acoustic_configured: bool
    acoustic_last_sync: float | None = None
    acoustic_error: str | None = None


@router.get("/debug/report")
def debug_report(request: Request) -> DebugReport:
    state = request.app.state
    state.auth.require(request, ("admin",))
    now = time.time()
    end = now - 30
    start = end - 3600
    visual = state.sync.state()
    acoustic = state.sounds.public_status("admin")
    report = DebugReport(start=start, end=end, visual_state=visual.get("state", "unknown"),
                         visual_finished=visual.get("finished"),
                         visual_error=visual.get("error") or visual.get("frigate_error"),
                         acoustic_configured=acoustic["configured"],
                         acoustic_last_sync=acoustic["last_sync"], acoustic_error=acoustic["sync_error"])
    if not state.settings.frigate:
        return report
    try:
        result = coverage(state.upstream.recording_intervals(start, end), start, end)
        report.recorded_seconds = result["recorded_seconds"]
        report.gaps = result["gaps"]
    except (httpx.HTTPError, ValueError, TypeError, KeyError):
        pass  # null means unavailable, never zero coverage
    try:
        unique = {r["id"]: r for r in state.upstream.bird_events(start, end)
                  if r.get("camera") == state.settings.camera and r.get("label") == "bird"
                  and not r.get("false_positive")}
        report.event_count = len(unique)
        observations = {o.event_id: o for o in state.store.list(state.settings.site, limit=1000,
                        start=start, end=end, account="admin")}
        recent = sorted(unique.values(), key=lambda r: r["start_time"], reverse=True)[:15]
        report.recent_events = []
        for raw in recent:
            obs = observations.get(raw["id"])
            report.recent_events.append(DebugEvent(
                event_id=raw["id"], observed_at=raw["start_time"],
                score=number((raw.get("data") or {}).get("top_score")),
                observation_id=obs.id if obs else None, species=obs.species if obs else None,
                provider=obs.provider if obs else None, species_score=obs.species_score if obs else None))
    except (httpx.HTTPError, ValueError, TypeError, KeyError):
        report.event_count = None
        report.recent_events = None
    return report


@router.get("/debug/frame", response_class=Response)
def debug_frame(request: Request, bbox: bool = True, motion: bool = False, regions: bool = False):
    state = request.app.state
    state.auth.require(request, ("admin",))
    if not state.settings.frigate:
        raise HTTPException(503, "Recorder unavailable")
    camera = quote(state.settings.camera, safe="")
    try:
        with state.upstream.client.stream(
            "GET", state.settings.frigate + f"/api/{camera}/latest.jpg",
            params={"height": 720, "bbox": int(bbox), "motion": int(motion), "regions": int(regions)},
            timeout=5,
        ) as upstream:
            upstream.raise_for_status()
            if upstream.headers.get("content-type", "").split(";")[0] != "image/jpeg":
                raise ValueError("Unexpected image")
            data = bytearray()
            for chunk in upstream.iter_bytes():
                data.extend(chunk)
                if len(data) > 2 * 1024**2:
                    raise ValueError("Oversized debug frame")
            return Response(bytes(data), media_type="image/jpeg")
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(502, "Recorder frame unavailable") from exc


class LensPosition(BaseModel):
    position: int
    minimum: int
    maximum: int


class LensState(BaseModel):
    configured: bool
    zoom: LensPosition | None = None
    focus: LensPosition | None = None
    autofocus: bool | None = None


class LensChange(BaseModel):
    control: Literal["zoom", "focus", "autofocus"]
    position: int | None = Field(default=None, ge=0, le=100000)
    enabled: bool | None = None


class Lens:
    def __init__(self, client, origin, username, password):
        self.client, self.origin, self.username, self.password = client, origin, username, password
        self.token = None

    def command(self, cmd, param, action=0):
        response = self.client.post(
            self.origin + "/cgi-bin/api.cgi",
            params={"cmd": cmd, **({"token": self.token} if self.token else {})},
            json=[{"cmd": cmd, "action": action, "param": param}],
        )
        response.raise_for_status()
        result = response.json()[0]
        if result.get("code") != 0 or result.get("cmd") != cmd:
            raise ValueError("Camera rejected command")
        return result

    def login(self):
        self.token = self.command("Login", {"User": {
            "userName": self.username, "password": self.password,
        }})["value"]["Token"]["name"]

    def state(self):
        response = self.command("GetZoomFocus", {"channel": 0}, action=1)
        values = response["value"]["ZoomFocus"]
        bounds = response.get("range", {}).get("ZoomFocus", {})

        def axis(name):
            pos = values.get(name, {}).get("pos")
            limits = bounds.get(name, {}).get("pos", bounds.get(name, {}))
            lo, hi = limits.get("min"), limits.get("max")
            if all(type(v) is int for v in (pos, lo, hi)) and 0 <= lo <= pos <= hi <= 100000 and lo < hi:
                return LensPosition(position=pos, minimum=lo, maximum=hi)
            return None

        autofocus = None
        try:
            disabled = self.command("GetAutoFocus", {"channel": 0})["value"]["AutoFocus"]["disable"]
            if disabled in (0, 1):
                autofocus = not bool(disabled)
        except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError):
            pass
        return LensState(configured=True, zoom=axis("zoom"), focus=axis("focus"), autofocus=autofocus)

    def apply(self, change):
        current = self.state()
        if change.control == "autofocus":
            if current.autofocus is None or change.enabled is None or change.position is not None:
                raise HTTPException(400, "Autofocus unavailable or invalid")
            self.command("SetAutoFocus", {"AutoFocus": {"channel": 0, "disable": int(not change.enabled)}})
        else:
            axis = current.zoom if change.control == "zoom" else current.focus
            if (axis is None or change.position is None or change.enabled is not None
                    or not axis.minimum <= change.position <= axis.maximum):
                raise HTTPException(400, "Position outside camera-reported range")
            if change.control == "focus" and current.autofocus is not False:
                raise HTTPException(400, "Disable autofocus before manual focus")
            self.command("StartZoomFocus", {"ZoomFocus": {"channel": 0,
                         "op": "ZoomPos" if change.control == "zoom" else "FocusPos", "pos": change.position}})
        return self.state()


def operate(request, change=None):
    auth = request.app.state.auth
    auth.require(request, ("owner", "admin"))
    if change is not None:
        auth.csrf(request)
    origin = os.getenv("PERCH_CAMERA_CONTROL_URL")
    username = os.getenv("PERCH_CAMERA_CONTROL_USERNAME")
    password = os.getenv("PERCH_CAMERA_CONTROL_PASSWORD")
    if not all((origin, username, password)):
        if change is not None:
            raise HTTPException(503, "Optical controls not configured")
        return LensState(configured=False)
    try:
        origin = base_url(origin)
        # TLS verification is enabled by default. Self-signed cameras require
        # explicit opt-in on the private gateway network.
        verify = os.getenv("PERCH_CAMERA_CONTROL_VERIFY_TLS", "true").lower() != "false"
        with control_lock, httpx.Client(timeout=5, verify=verify, trust_env=False, follow_redirects=False) as client:
            lens = Lens(client, origin, username, password)
            lens.login()
            try:
                return lens.apply(change) if change is not None else lens.state()
            finally:
                try:
                    lens.command("Logout", {})
                except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError):
                    pass
    except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError) as exc:
        raise HTTPException(502, "Optical controls unavailable") from exc


@router.get("/lens")
def lens_state(request: Request) -> LensState:
    return operate(request)


@router.post("/lens")
def lens_change(change: LensChange, request: Request) -> LensState:
    return operate(request, change)
