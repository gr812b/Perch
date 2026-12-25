"""Private, fixed-camera diagnostics and optional optical controls."""
import os
import threading
from typing import Literal
from urllib.parse import quote

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from .observation_provider import base_url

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


@router.get("/debug/health")
def health(request: Request) -> CameraHealth:
    state = request.app.state
    state.auth.require(request, ("admin",))
    if not state.settings.frigate:
        raise HTTPException(503, "Recorder unavailable")
    try:
        response = state.upstream.client.get(state.settings.frigate + "/api/stats", timeout=5)
        response.raise_for_status()
        stats = response.json()["cameras"][state.settings.camera]
        response = state.upstream.client.get(state.settings.frigate + "/api/config", timeout=5)
        response.raise_for_status()
        detect = response.json()["cameras"][state.settings.camera]["detect"]
        return CameraHealth(
            camera_fps=stats.get("camera_fps", 0), process_fps=stats.get("process_fps", 0),
            detection_fps=stats.get("detection_fps", 0), width=detect["width"],
            height=detect["height"], connection_quality=stats.get("connection_quality", "unknown"),
            reconnects=stats.get("reconnects_last_hour", 0), stalls=stats.get("stalls_last_hour", 0),
        )
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        raise HTTPException(502, "Recorder diagnostics unavailable") from exc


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
