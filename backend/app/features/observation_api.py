"""Authenticated observation API. Only known camera/record identifiers reach media upstreams."""
import base64
import binascii
import io
import json
import math
import re
import zipfile
from contextlib import closing
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Literal
from urllib.parse import quote, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, model_validator
from starlette.background import BackgroundTask

from app.features.media_derivatives import Filmstrip
from app.features.observation_provider import coverage
from app.features.observation_store import Observation
from app.features.recording_window import clip_path, context_window, vod_prefix
from app.features.tracking import VideoTrack, archive_track, map_track

router = APIRouter(prefix="/api", tags=["observatory"])


def auth(request: Request):
    request.app.state.auth.require(request)


def personal(request: Request):
    return request.app.state.auth.require(request, ('owner', 'admin'))


def role(request: Request):
    return request.app.state.auth.require(request)


def mutation(request: Request):
    personal(request)
    request.app.state.auth.csrf(request)


class Login(BaseModel):
    username: str | None = Field(default=None, min_length=1, max_length=64)
    role: Literal["owner", "admin", "guest"] | None = None
    password: str = Field(min_length=1, max_length=1024)


class Session(BaseModel):
    authenticated: bool
    configured: bool
    sharing_allowed: bool = False
    role: Literal["owner", "admin", "guest"] | None = None
    accounts: list[Literal["owner", "admin", "guest"]] = Field(default_factory=list)


def session_response(request):
    a = request.app.state.auth
    account = a.role(request)
    return Session(authenticated=account is not None, configured=bool(a.versions),
                   role=account, accounts=list(a.versions),
                   sharing_allowed=account in ("owner", "admin") and not request.app.state.settings.replay_profile)


@router.get("/session")
def session(request: Request) -> Session:
    return session_response(request)


@router.post("/session")
def login(body: Login, request: Request, response: Response) -> Session:
    a = request.app.state.auth
    # The username selects credentials, never privileges. The role returned
    # comes only from a successful server-side password verification.
    account = body.role or "owner"
    if body.username is not None:
        account = {"dad": "owner", "owner": "owner", "admin": "admin", "guest": "guest"}.get(
            body.username.strip().lower()
        )
        if account is None:
            a.csrf(request)
            raise HTTPException(401, "Invalid username or password")
    a.login(request, response, body.password, account)
    return Session(authenticated=True, configured=bool(a.versions), role=account,
                   accounts=list(a.versions),
                   sharing_allowed=account != "guest" and not request.app.state.settings.replay_profile)


@router.delete("/session")
def logout(request: Request, response: Response) -> Session:
    a = request.app.state.auth
    a.logout(request, response)
    return Session(authenticated=False, configured=bool(a.versions), accounts=list(a.versions))


class JournalPage(BaseModel):
    items: list[Observation]
    next_before: int | None


class JournalDay(BaseModel):
    day: str
    captures: int


@router.get("/journal-days", dependencies=[Depends(auth)])
def journal_days(request: Request, timezone: Annotated[str, Query(max_length=100)],
                 species: str | None = None, favorite: bool = False, unknown: bool = False) -> list[JournalDay]:
    if species and unknown:
        raise HTTPException(400, "Choose species or unknown, not both")
    try:
        zone = ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise HTTPException(400, "Invalid time zone") from exc
    state = request.app.state
    return state.store.journal_days(state.settings.site, zone, species, favorite, unknown, account=role(request))


class Edit(BaseModel):
    species: str | None = Field(default=None, max_length=160)
    reset_species: bool = False
    review_status: Literal["confirmed", "corrected", "needs_review", "not_a_bird"] | None = None
    favorite: bool | None = None
    note: str | None = Field(default=None, max_length=4000)
    title: str | None = Field(default=None, max_length=160)

    @model_validator(mode="after")
    def validate_edit(self):
        if self.reset_species and "species" in self.model_fields_set:
            raise ValueError("Choose correction or reset, not both")
        if "review_status" in self.model_fields_set:
            if self.review_status is None or self.reset_species:
                raise ValueError("Invalid review status")
            if self.review_status in ("confirmed", "corrected") and not self.species:
                raise ValueError("Reviewed species is required")
            if self.review_status in ("needs_review", "not_a_bird") and ("species" not in self.model_fields_set or self.species is not None):
                raise ValueError("Needs review requires unknown species")
        if self.species is not None and not self.species.strip():
            raise ValueError("Use null for unknown")
        if "favorite" in self.model_fields_set and self.favorite is None:
            raise ValueError("Favorite cannot be null")
        if "note" in self.model_fields_set and self.note is None:
            raise ValueError("Note cannot be null")
        return self


class Count(BaseModel):
    species: str | None
    captures: int


class HomeSummary(BaseModel):
    captures: int
    favorites: int
    species: int
    activity: list[int]
    recent: list[Observation]
    saved: list[Observation]


class TimelineEvent(BaseModel):
    id: int
    title: str | None
    species: str | None
    observed_at: float
    start: float | None
    end: float | None


class ActivityDay(BaseModel):
    day: str
    counts: list[int]


class DailyProfile(BaseModel):
    species: str | None
    counts: list[int]


class Statistics(BaseModel):
    start: float
    end: float
    timeline: list[TimelineEvent]
    truncated: bool
    days: list[ActivityDay]
    profiles: list[DailyProfile]


class ChosenPhoto(BaseModel):
    source: str | None = Field(default=None, pattern="^(clip|vod|context)$")
    clip_offset: float = Field(ge=0, le=86400, allow_inf_nan=False)
    jpeg: str = Field(min_length=4, max_length=5600000)
    thumbnail: str = Field(min_length=4, max_length=100000)


class GalleryPhoto(BaseModel):
    id: int
    observation_id: int
    digest: str
    source_key: str
    clip_offset: float | None
    saved_at: float
    media_type: str
    bytes: int
    observed_at: float
    title: str | None
    species: str | None


class GalleryPage(BaseModel):
    items: list[GalleryPhoto]
    next_before: int | None


class GallerySave(BaseModel):
    source: str = Field(pattern="^(clip|vod|context|chosen|original|snapshot)$")
    clip_offset: float | None = Field(default=None, ge=0, le=86400, allow_inf_nan=False)
    jpeg: str | None = Field(default=None, max_length=5600000)
    thumbnail: str = Field(min_length=4, max_length=100000)
    version: str | None = Field(default=None, pattern="^[a-f0-9]{64}$")


class GalleryExport(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=20)


class Coverage(BaseModel):
    start: float
    end: float
    recorded_seconds: float
    gaps: list[list[float]]


class Status(BaseModel):
    site: str
    camera: str
    provider_configured: bool
    sync: dict
    preserve_frames: bool
    frame_budget_bytes: int
    clip_budget_bytes: int


def get_observation(request, oid):
    state = request.app.state
    item = state.store.get(state.settings.site, oid, account=role(request))
    if item is None:
        raise HTTPException(404, "Observation not found")
    return item


def configured(request):
    state = request.app.state
    if not state.settings.frigate:
        raise HTTPException(503, "Recorder is not configured")
    return state


@router.get("/journal", dependencies=[Depends(auth)])
def journal(request: Request, limit: Annotated[int, Query(ge=1, le=100)] = 30,
            before: int | None = None, species: str | None = None,
            favorite: bool = False, unknown: bool = False,
            start: float | None = None, end: float | None = None) -> JournalPage:
    state = request.app.state
    if species and unknown:
        raise HTTPException(400, "Choose species or unknown, not both")
    if any(t is not None and (not math.isfinite(t) or t < 0) for t in (start, end)) or (start is not None and end is not None and end <= start):
        raise HTTPException(400, "Invalid journal date range")
    try:
        rows = state.store.list(state.settings.site, limit+1, before, species, favorite, unknown, start, end, account=role(request))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return JournalPage(items=rows[:limit], next_before=rows[limit-1].id if len(rows)>limit else None)


@router.get("/journal/{oid}", dependencies=[Depends(auth)])
def detail(oid: int, request: Request) -> Observation:
    return get_observation(request, oid)


@router.patch("/journal/{oid}", dependencies=[Depends(mutation)])
def edit(oid: int, body: Edit, request: Request) -> Observation:
    state = request.app.state
    changes = body.model_dump(exclude_unset=True)
    if isinstance(changes.get("species"), str):
        changes["species"] = changes["species"].strip()
    if isinstance(changes.get("title"), str):
        changes["title"] = changes["title"].strip() or None
    result = state.store.edit(state.settings.site, oid, changes, account=role(request))
    if result is None:
        raise HTTPException(404, "Observation not found")
    if body.review_status and not state.store.review_frame(oid) and result.event_id:
        try:
            path = event_media_path(result, "snapshot.jpg") + "?bbox=0&crop=0&timestamp=0&quality=95"
            with state.upstream.client.stream("GET", state.settings.frigate + path) as upstream:
                upstream.raise_for_status()
                data = bytearray()
                for chunk in upstream.iter_bytes():
                    data.extend(chunk)
                    if len(data) > 16 * 1024**2:
                        raise ValueError("Review snapshot exceeds limit")
                if upstream.headers.get("content-type", "").split(";")[0] != "image/jpeg" or not data.startswith(b"\xff\xd8"):
                    raise ValueError("Invalid snapshot")
                state.store.preserve_review_frame(oid, bytes(data), state.settings.frame_budget)
        except (HTTPException, ValueError, httpx.HTTPError, TypeError):
            pass
    if body.review_status and not result.preserved_frame:
        try:
            mime, data = frame_data(request, result)
            state.store.preserve(oid, result.observed_at, mime, data, state.settings.frame_budget)
            result = get_observation(request, oid)
        except (HTTPException, ValueError, httpx.HTTPError):
            # The human label survives even if the recorder has expired or the
            # bounded archive is full. The UI reports whether a frame was kept.
            pass
    return result


@router.get("/journal/{oid}/review-export", dependencies=[Depends(personal)], response_class=Response)
def review_export(oid: int, request: Request):
    item = get_observation(request, oid)
    if item.review_status not in ("confirmed", "corrected", "not_a_bird"):
        raise HTTPException(409, "Review the observation before exporting a labelled example")
    state = request.app.state
    frame = state.store.review_frame(oid)
    if not frame:
        raise HTTPException(404, "Matching detector snapshot not archived")
    evidence = state.store.evidence(state.settings.site, oid)
    metadata = {
        "observation": item.model_dump(), "evidence": evidence,
        "snapshot": {"digest": frame["digest"], "captured_at": frame["captured_at"]},
        "label": item.species, "candidate_label": True,
        "encounter_group": item.event_id,
        "day_group": datetime.fromtimestamp(item.observed_at, UTC).date().isoformat(),
    }
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("snapshot.jpg", frame["data"])
        archive.writestr("review.json", json.dumps(metadata, indent=2))
    return Response(output.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="perch-review-{oid}.zip"'})


@router.get("/journal/{oid}/evidence", dependencies=[Depends(personal)])
def evidence(oid: int, request: Request) -> dict:
    get_observation(request, oid)
    result = request.app.state.store.evidence(request.app.state.settings.site, oid)
    if role(request) != "owner":
        result["annotations"] = []
    return result


@router.get("/counts", dependencies=[Depends(auth)])
def counts(request: Request) -> list[Count]:
    return request.app.state.store.stats(request.app.state.settings.site)


@router.get("/status", dependencies=[Depends(personal)])
def status(request: Request) -> Status:
    state = request.app.state
    return Status(site=state.settings.site, camera=state.settings.camera,
                  provider_configured=state.settings.enabled, sync=state.sync.state(),
                  preserve_frames=state.settings.preserve_frames,
                  frame_budget_bytes=state.settings.frame_budget, clip_budget_bytes=state.settings.clip_budget)


def check_interval(start, end, limit=86400):
    if not all(math.isfinite(t) for t in (start, end)) or start < 0 or not start < end or end-start > limit:
        raise HTTPException(400, "Invalid time interval")


@router.get("/home", dependencies=[Depends(auth)])
def home(request: Request, start: float, end: float,
         buckets: Annotated[int, Query(ge=1, le=48)] = 24) -> HomeSummary:
    check_interval(start, end, 8 * 86400)
    state = request.app.state
    return HomeSummary.model_validate(
        state.store.home_summary(state.settings.site, start, end, buckets, account=role(request))
    )


@router.get("/statistics", dependencies=[Depends(auth)])
def statistics(request: Request, day: date, timezone: Annotated[str, Query(max_length=100)],
               days: Annotated[int, Query(ge=1, le=30)] = 7) -> Statistics:
    try:
        zone = ZoneInfo(timezone)
        first = day - timedelta(days=days - 1)
        start = datetime.combine(day, time.min, zone).timestamp()
        end = datetime.combine(day + timedelta(days=1), time.min, zone).timestamp()
        history = datetime.combine(first, time.min, zone).timestamp()
    except (ZoneInfoNotFoundError, ValueError, OverflowError, OSError) as exc:
        raise HTTPException(400, "Invalid date or time zone") from exc
    state = request.app.state
    site = state.settings.site
    grid = {(first + timedelta(days=i)).isoformat(): [0] * 24 for i in range(days)}
    profiles = {}
    for row in state.store.activity_rows(site, history, end):
        local = datetime.fromtimestamp(row["observed_at"], zone)
        grid[local.date().isoformat()][local.hour] += row["captures"]
        profiles.setdefault(row["species"], [0] * 24)[local.hour] += row["captures"]
    timeline = state.store.timeline(site, start, end, account=role(request))
    return Statistics(start=start, end=end, timeline=timeline[:5000], truncated=len(timeline)>5000,
                      days=[ActivityDay(day=d, counts=counts) for d, counts in grid.items()],
                      profiles=[DailyProfile(species=name, counts=counts) for name, counts in profiles.items()])


@router.get("/coverage", dependencies=[Depends(auth)])
def get_coverage(request: Request, start: float, end: float) -> Coverage:
    check_interval(start, end)
    state = configured(request)
    try:
        return Coverage.model_validate(coverage(state.upstream.recording_intervals(start, end), start, end))
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        raise HTTPException(502, "Recording coverage unavailable") from exc


class Backfill(BaseModel):
    start: float
    end: float


@router.post("/sync", dependencies=[Depends(mutation)])
def sync(body: Backfill, request: Request) -> dict:
    check_interval(body.start, body.end, 3600)
    state = request.app.state
    if not state.settings.enabled:
        raise HTTPException(503, "Provider is not configured")
    try:
        return state.sync.run(body.start, body.end)
    except Exception as exc:
        raise HTTPException(502, "Provider sync failed; see status") from exc


def frame_data(request, item):
    state = configured(request)
    if item.camera != state.settings.camera:
        raise HTTPException(404, "Camera unavailable")
    try:
        return state.upstream.frame(item.camera, item.observed_at)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            raise HTTPException(404, "Original recording frame unavailable or expired") from exc
        raise HTTPException(502, "Recorder frame request failed") from exc
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(502, "Recorder frame request failed") from exc


@router.get("/journal/{oid}/frame", dependencies=[Depends(auth)], response_class=Response)
def frame(oid: int, request: Request):
    item = get_observation(request, oid)
    cached = request.app.state.store.frame(oid)
    if cached:
        return Response(cached["data"], media_type=cached["media_type"],
                        headers={"X-Perch-Frame-Source": "preserved-recording"})
    mime, data = frame_data(request, item)
    return Response(data, media_type=mime, headers={"X-Perch-Frame-Source": "recording"})


@router.get("/journal/{oid}/photo", dependencies=[Depends(personal)], response_class=Response)
def chosen_photo(oid: int, request: Request, thumbnail: bool = False):
    get_observation(request, oid)
    data = request.app.state.store.chosen_photo(oid, thumbnail, account=role(request))
    if data is None:
        raise HTTPException(404, "No chosen photograph")
    return Response(data, media_type="image/jpeg")


@router.post("/journal/{oid}/photo", dependencies=[Depends(mutation)])
def choose_photo(oid: int, body: ChosenPhoto, request: Request) -> Observation:
    item = get_observation(request, oid)
    if not (item.has_clip or item.preserved_clip):
        raise HTTPException(409, "No linked video clip")
    try:
        data = base64.b64decode(body.jpeg, validate=True)
        thumbnail = base64.b64decode(body.thumbnail, validate=True)
        for value, cap in ((data, 4 * 1024**2), (thumbnail, 70000)):
            if len(value) > cap or not value.startswith(b"\xff\xd8\xff") or not value.endswith(b"\xff\xd9"):
                raise ValueError("Invalid JPEG")
    except (ValueError, binascii.Error) as exc:
        raise HTTPException(400, "Invalid or oversized JPEG photograph") from exc
    state = request.app.state
    try:
        state.store.choose_photo(state.settings.site, oid, body.clip_offset, data, thumbnail,
                                 state.settings.frame_budget, body.source, account=role(request))
    except ValueError as exc:
        raise HTTPException(507, str(exc)) from exc
    return get_observation(request, oid)


@router.post("/journal/{oid}/preserve-frame", dependencies=[Depends(mutation)])
def preserve_frame(oid: int, request: Request) -> Observation:
    item = get_observation(request, oid)
    state = request.app.state
    if not item.preserved_frame:
        mime, data = frame_data(request, item)
        try:
            state.store.preserve(oid, item.observed_at, mime, data, state.settings.frame_budget)
        except ValueError as exc:
            raise HTTPException(507, str(exc)) from exc
    return get_observation(request, oid)


def relay(request, path, allowed, allow_range=False):
    state = configured(request)
    range_header = request.headers.get("range") if allow_range else None
    if range_header and not re.fullmatch(r"bytes=(?:\d+-\d*|-\d+)", range_header):
        raise HTTPException(416, "Single byte range required")
    try:
        upstream = state.upstream.media(path, range_header)
    except httpx.HTTPError as exc:
        raise HTTPException(502, "Recorder unreachable") from exc
    if upstream.status_code not in (200, 206):
        code = upstream.status_code
        upstream.close()
        raise HTTPException(code if code in (404, 416) else 502, "Recording unavailable")
    mime = upstream.headers.get("content-type", "").split(";")[0]
    if mime not in allowed:
        upstream.close()
        raise HTTPException(502, "Unexpected recorder media type")
    headers = {k: upstream.headers[k] for k in ("content-length", "content-range", "accept-ranges")
               if k in upstream.headers}
    return StreamingResponse(upstream.iter_raw(), status_code=upstream.status_code,
                             media_type=mime, headers=headers, background=BackgroundTask(upstream.close))


def event_media_path(item, filename):
    if not item.event_id or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?-[A-Za-z0-9_-]{1,128}", item.event_id):
        raise HTTPException(404, "No linked recorder event")
    return "/api/events/" + quote(item.event_id, safe="") + "/" + filename


def event_clip_path(item):
    return event_media_path(item, "clip.mp4")


def recorded_track(state, item, preserved=False):
    if item.camera != state.settings.camera or not item.event_id or not item.end:
        return VideoTrack(reason="No finalized recording tracking data.")
    if preserved:
        saved = state.store.get_state(f"clip-context:{item.id}")
        if saved is not None:
            return VideoTrack.model_validate(saved)
    # Raw event evidence has its own origin, independent of either playback range.
    key = f"{state.settings.site}:{item.camera}:video-track"
    cached = state.store.get_state(f"{key}-v2:{item.event_id}")
    legacy = state.store.get_state(f"{key}:{item.event_id}")
    track = VideoTrack.model_validate(cached) if cached else None
    if track is None:
        event = state.upstream.event(item.event_id) if state.settings.frigate else None
        if event and event.get("camera") == item.camera and event.get("id") == item.event_id:
            track = archive_track(state.store, state.settings, state.upstream, event, force=True)
        elif legacy and item.start is not None:
            old = VideoTrack.model_validate(legacy)
            if abs((item.end - item.start) - (old.duration or 0)) <= .05:
                track = old.model_copy(update={"origin": item.start})
        if track is None:
            return VideoTrack(reason="Original recorder tracking is no longer available.")
    if not track.samples:
        return track
    if preserved:
        # Older saved MP4s predate the new context window. Do not silently shift them.
        if item.start is not None and track.origin is not None and abs(item.start - track.origin) <= .05:
            return track
        return VideoTrack(reason="The saved clip has an older timeline.")
    window = context_window(item)
    if not window:
        return track
    if window[1] - window[0] > 86400:
        return VideoTrack(reason="Recording is too long to align tracking.")
    prefix = vod_prefix(item)
    response = state.upstream.client.get(state.settings.frigate + "/api" + prefix.rstrip("/"), timeout=5)
    response.raise_for_status()
    return map_track(track, state.upstream.recording_intervals(*window), response.json(), item.camera)


@router.get("/journal/{oid}/video-track", dependencies=[Depends(auth)])
def video_track(oid: int, request: Request, preserved: bool | None = None) -> VideoTrack:
    item = get_observation(request, oid)
    state = request.app.state
    try:
        return recorded_track(state, item, item.preserved_clip if preserved is None else preserved)
    except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError) as exc:
        raise HTTPException(502, "Recorder tracking unavailable") from exc


@router.get("/journal/{oid}/snapshot", dependencies=[Depends(auth)], response_class=StreamingResponse)
def snapshot(oid: int, request: Request,
             height: Annotated[int, Query(ge=144, le=1080)] = 720,
             bbox: bool = True, native: bool = False):
    item = get_observation(request, oid)
    if item.camera != request.app.state.settings.camera:
        raise HTTPException(404, "Camera unavailable")
    # Frigate draws the tracked object's box on its own matching snapshot.
    # Never transfer that box onto a different, time-seeked recording frame.
    path = event_media_path(item, "snapshot.jpg")
    path += f"?bbox={int(bbox)}&crop=0&timestamp=0"
    path += "&quality=95" if native else f"&height={height}&quality=85"
    if not native and not bbox and height <= 360:
        state = configured(request)
        try:
            return Response(state.upstream.thumbnail(path, item.end is not None), media_type="image/jpeg")
        except httpx.HTTPStatusError as exc:
            raise HTTPException(404 if exc.response.status_code == 404 else 502, "Thumbnail unavailable") from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(502, "Thumbnail unavailable") from exc
    return relay(request, path, {"image/jpeg"})


def jpeg_bytes(value, cap):
    try:
        data = base64.b64decode(value, validate=True)
        if len(data) > cap or not data.startswith(b"\xff\xd8\xff") or not data.endswith(b"\xff\xd9"):
            raise ValueError("Invalid JPEG")
        return data
    except (TypeError, ValueError, binascii.Error) as exc:
        raise HTTPException(400, "Invalid or oversized JPEG") from exc


@router.get("/gallery", dependencies=[Depends(personal)])
def gallery(request: Request, limit: Annotated[int, Query(ge=1, le=100)] = 48,
            before: int | None = None, observation_id: int | None = None,
            species: str | None = None) -> GalleryPage:
    state = request.app.state
    rows = state.store.gallery_list(state.settings.site, limit+1, before, observation_id, species, account=role(request))
    return GalleryPage(items=rows[:limit], next_before=rows[limit-1]["id"] if len(rows)>limit else None)


@router.post("/journal/{oid}/gallery", dependencies=[Depends(mutation)])
def gallery_save(oid: int, body: GallerySave, request: Request) -> GalleryPhoto:
    item = get_observation(request, oid)
    state = request.app.state
    thumbnail = jpeg_bytes(body.thumbnail, 70000)
    offset = None
    if body.source in ("clip", "vod", "context"):
        if body.clip_offset is None or not (item.has_clip or item.preserved_clip):
            raise HTTPException(409, "No linked clip frame")
        offset = body.clip_offset
        data = jpeg_bytes(body.jpeg, 4 * 1024**2)
        mime = "image/jpeg"
        source_key = f"{body.source}:{round(offset * 1000)}"
    elif body.source == "chosen":
        if not item.photo_version or body.version != item.photo_version:
            raise HTTPException(409, "Chosen photograph changed")
        data = state.store.chosen_photo(oid, account=role(request))
        if data is None:
            raise HTTPException(404, "Photograph unavailable")
        mime = "image/jpeg"
        source_key = "chosen:" + item.photo_version
    elif body.source == "original":
        cached = state.store.frame(oid)
        mime, data = (cached["media_type"], cached["data"]) if cached else frame_data(request, item)
        source_key = "original"
    else:
        # Keep a clean recorder snapshot at its available native resolution.
        # Do not save the detection overlay.
        if item.camera != state.settings.camera:
            raise HTTPException(404, "Camera unavailable")
        configured(request)
        path = event_media_path(item, "snapshot.jpg") + "?bbox=0&crop=0&timestamp=0&quality=95"
        try:
            with closing(state.upstream.media(path)) as response:
                response.raise_for_status()
                mime = response.headers.get("content-type", "").split(";")[0]
                if mime != "image/jpeg":
                    raise ValueError("Unexpected image format")
                buffer = bytearray()
                for chunk in response.iter_bytes():
                    buffer.extend(chunk)
                    if len(buffer) > 16 * 1024**2:
                        raise ValueError("Snapshot too large")
                data = bytes(buffer)
                if not data:
                    raise ValueError("Empty snapshot")
        except httpx.HTTPStatusError as exc:
            raise HTTPException(404 if exc.response.status_code == 404 else 502, "Photo unavailable") from exc
        except (ValueError, httpx.HTTPError) as exc:
            raise HTTPException(502, "Photo unavailable") from exc
        source_key = "snapshot"
    try:
        return GalleryPhoto.model_validate(state.store.gallery_save(
            state.settings.site, oid, source_key, offset, mime, data, thumbnail, state.settings.frame_budget, account=role(request)))
    except LookupError as exc:
        raise HTTPException(404, "Observation unavailable") from exc
    except ValueError as exc:
        raise HTTPException(507, str(exc)) from exc


@router.get("/gallery/{pid}/image", dependencies=[Depends(personal)], response_class=Response)
def gallery_image(pid: int, request: Request, thumbnail: bool = False):
    state = request.app.state
    photo = state.store.gallery_media(state.settings.site, pid, thumbnail, account=role(request))
    if photo is None:
        raise HTTPException(404, "Photograph not found")
    return Response(photo["data"], media_type="image/jpeg" if thumbnail else photo["media_type"])


@router.delete("/gallery/{pid}", dependencies=[Depends(mutation)], status_code=204)
def gallery_remove(pid: int, request: Request):
    state = request.app.state
    if not state.store.gallery_remove(state.settings.site, pid, account=role(request)):
        raise HTTPException(404, "Photograph not found")
    return Response(status_code=204)


@router.post("/gallery/export", dependencies=[Depends(mutation)], response_class=Response)
def gallery_export(body: GalleryExport, request: Request):
    state = request.app.state
    ids = list(dict.fromkeys(body.ids))
    output = io.BytesIO()
    total = 0
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_STORED) as archive:
        for pid in ids:
            photo = state.store.gallery_media(state.settings.site, pid, account=role(request))
            if photo is None:
                raise HTTPException(404, "Photograph not found")
            total += len(photo["data"])
            if total > 64 * 1024**2:
                raise HTTPException(413, "Select fewer photographs (64 MiB per export)")
            extension = "png" if photo["media_type"] == "image/png" else "jpg"
            archive.writestr(f"Perch-{pid}.{extension}", photo["data"])
    stamp = datetime.now(UTC).date().isoformat()
    return Response(output.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="Perch-{stamp}.zip"'})


def vod_filename(value):
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,180}\.(?:m3u8|m4s|mp4|ts|aac|vtt)", value))


def rewrite_vod_playlist(text, prefix):
    def local_uri(value):
        parsed = urlsplit(value)
        path = parsed.path
        if parsed.query or parsed.fragment:
            raise ValueError("Unexpected HLS URI parameters")
        if path.startswith(prefix):
            path = path[len(prefix):]
        elif parsed.netloc or parsed.scheme or "/" in path:
            raise ValueError("Unexpected HLS URI")
        if not vod_filename(path):
            raise ValueError("Unexpected HLS filename")
        return path

    lines = text.splitlines()
    if not lines or lines[0].strip() != "#EXTM3U":
        raise ValueError("Invalid HLS playlist")
    result = []
    for line in lines:
        if line.startswith("#"):
            # Rewrite initialization segment and rendition URIs too.
            result.append(re.sub(r'URI="([^"]+)"', lambda m: 'URI="' + local_uri(m[1]) + '"', line))
        elif line.strip():
            result.append(local_uri(line.strip()))
        else:
            result.append(line)
    return "\n".join(result) + "\n"


@router.get("/journal/{oid}/vod/{filename}", dependencies=[Depends(auth)], response_class=StreamingResponse)
def journal_vod(oid: int, filename: str, request: Request):
    item = get_observation(request, oid)
    state = configured(request)
    if item.camera != state.settings.camera or not item.has_clip or not vod_filename(filename):
        raise HTTPException(404, "Recording unavailable")
    # Validate the linked identifier, and use only this observation's fixed VOD origin.
    event_media_path(item, "clip.mp4")
    prefix = vod_prefix(item)
    path = prefix + filename
    if not filename.endswith(".m3u8"):
        return relay(request, path, {"video/mp4", "video/iso.segment", "video/mp2t",
                                     "audio/mp4", "audio/aac", "application/octet-stream", "text/vtt"}, True)
    try:
        with closing(state.upstream.media(path)) as upstream:
            upstream.raise_for_status()
            data = bytearray()
            for chunk in upstream.iter_bytes():
                data.extend(chunk)
                if len(data) > 1024**2:
                    raise ValueError("Playlist exceeds limit")
            playlist = rewrite_vod_playlist(data.decode("utf-8"), prefix)
    except httpx.HTTPStatusError as exc:
        raise HTTPException(404 if exc.response.status_code == 404 else 502, "Recording unavailable") from exc
    except (ValueError, httpx.HTTPError) as exc:
        raise HTTPException(502, "Invalid recording playlist") from exc
    return Response(playlist, media_type="application/vnd.apple.mpegurl")


def byte_range(value, size):
    if not value:
        return 0, size, 200
    match = re.fullmatch(r"bytes=(\d{0,20})-(\d{0,20})", value)
    if not match or not any(match.groups()):
        raise HTTPException(416, "Single valid byte range required", headers={"Content-Range": f"bytes */{size}"})
    first, last = match.groups()
    if not first:
        start, end = max(0, size-int(last)), size
    else:
        start, end = int(first), min(size, int(last)+1) if last else size
    if start >= end or start >= size:
        raise HTTPException(416, "Unsatisfiable range", headers={"Content-Range": f"bytes */{size}"})
    return start, end, 206


@router.get("/journal/{oid}/clip", dependencies=[Depends(auth)], response_class=StreamingResponse)
def clip(oid: int, request: Request):
    item = get_observation(request, oid)
    store = request.app.state.store
    cached = store.clip_info(oid)
    if cached:
        size = cached["bytes"]
        start, end, code = byte_range(request.headers.get("range"), size)
        headers = {"Content-Length": str(end-start), "Accept-Ranges": "bytes"}
        if code == 206:
            headers["Content-Range"] = f"bytes {start}-{end-1}/{size}"
        return StreamingResponse(store.clip_chunks(oid, start, end-start), status_code=code,
                                 media_type="video/mp4", headers=headers)
    event_clip_path(item)  # validate the linked event identifier
    if item.camera != request.app.state.settings.camera:
        raise HTTPException(404, "Camera unavailable")
    return relay(request, clip_path(item), {"video/mp4", "application/octet-stream"}, True)


def derivative_source(request, oid, preserved):
    item = get_observation(request, oid)
    if item.camera != request.app.state.settings.camera:
        raise HTTPException(404, "Camera unavailable")
    if not preserved:
        event_media_path(item, "clip.mp4")
    return item


@router.get("/journal/{oid}/filmstrip", dependencies=[Depends(auth)])
def filmstrip(oid: int, request: Request, preserved: bool = False) -> Filmstrip:
    item = derivative_source(request, oid, preserved)
    data = request.app.state.derivatives.get(request.app.state, item, preserved)
    return Filmstrip.model_validate_json(data)


@router.get("/journal/{oid}/rendition", dependencies=[Depends(auth)], response_class=Response)
def rendition(oid: int, request: Request, quality: Literal["hd", "sd"], preserved: bool = False):
    item = derivative_source(request, oid, preserved)
    data = request.app.state.derivatives.get(request.app.state, item, preserved, quality)
    start, end, code = byte_range(request.headers.get("range"), len(data))
    headers = {"Accept-Ranges": "bytes"}
    if code == 206:
        headers["Content-Range"] = f"bytes {start}-{end-1}/{len(data)}"
    return Response(data[start:end], status_code=code, media_type="video/mp4", headers=headers)


@router.post("/journal/{oid}/preserve-clip", dependencies=[Depends(mutation)])
def preserve_clip(oid: int, request: Request) -> Observation:
    item = get_observation(request, oid)
    state = configured(request)
    if item.preserved_clip:
        return item
    if item.end is None:
        raise HTTPException(409, "Wait for the tracked event to finish before keeping its clip")
    cap = min(64 * 1024**2, state.settings.clip_budget)
    event_clip_path(item)
    if item.camera != state.settings.camera:
        raise HTTPException(404, "Camera unavailable")
    try:
        if context_window(item):
            # Remux the same HLS source the viewer uses, avoiding the different
            # keyframe/inpoint rounding of Frigate's MP4 download endpoint.
            data = state.derivatives.remux(state.settings.frigate + vod_prefix(item) + "index.m3u8", cap)
            try:
                track = recorded_track(state, item)
            except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
                track = VideoTrack(reason="Tracking unavailable when the clip was saved.")
            state.store.preserve_clip(oid, data, state.settings.clip_budget, context_track=track.model_dump(mode="json"))
        else:
            with closing(state.upstream.media(event_clip_path(item))) as source:
                source.raise_for_status()
                if source.headers.get("content-type", "").split(";")[0] not in ("video/mp4", "application/octet-stream"):
                    raise ValueError("Unexpected clip format")
                data = bytearray()
                for chunk in source.iter_bytes():
                    data.extend(chunk)
                    if len(data) > cap:
                        raise HTTPException(413, "Clip exceeds the per-item storage limit")
                if len(data) < 12 or data[4:8] != b"ftyp":
                    raise ValueError("Source was not an MP4 clip")
            state.store.preserve_clip(oid, bytes(data), state.settings.clip_budget)
    except httpx.HTTPStatusError as exc:
        raise HTTPException(404 if exc.response.status_code == 404 else 502, "Recorder clip unavailable") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(502, "Recorder clip unavailable") from exc
    except ValueError as exc:
        raise HTTPException(507 if "budget" in str(exc) else 502, str(exc)) from exc
    return get_observation(request, oid)


@router.get("/recording", dependencies=[Depends(personal)], response_class=StreamingResponse)
def recording(request: Request, start: float, end: float):
    check_interval(start, end, 600)
    camera = quote(request.app.state.settings.camera, safe="")
    return relay(request, f"/api/{camera}/start/{start:.6f}/end/{end:.6f}/clip.mp4",
                 {"video/mp4", "application/octet-stream"}, True)


@router.get("/preview", dependencies=[Depends(auth)], response_class=StreamingResponse)
def preview(request: Request):
    camera = quote(request.app.state.settings.camera, safe="")
    return relay(request, f"/api/{camera}/latest.jpg", {"image/jpeg"})
