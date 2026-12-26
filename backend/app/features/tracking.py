"""Timestamped Frigate trajectory evidence, separate from the video and its cover."""

import math
import time
from datetime import UTC, datetime

from pydantic import BaseModel, Field


# Frigate 0.18 returns normalized x, y, width, height in timeline data.
# Path data is timestamped position, not a measured box. Keep estimates distinct.
class TrackSample(BaseModel):
    offset: float
    box: tuple[float, float, float, float]
    estimated: bool = False
    segment: int = 0


class VideoTrack(BaseModel):
    duration: float | None = None
    origin: float | None = None
    samples: list[TrackSample] = Field(default_factory=list)
    reason: str | None = None


def numeric(value):
    return type(value) in (float, int) and math.isfinite(value)


def valid_box(box):
    return (
        isinstance(box, (list, tuple))
        and len(box) == 4
        and all(numeric(v) for v in box)
        and 0 <= box[0] < 1
        and 0 <= box[1] < 1
        and 0 < box[2] <= 1
        and 0 < box[3] <= 1
        and box[0] + box[2] <= 1.001
        and box[1] + box[3] <= 1.001
    )


def normalize_track(event, timeline):
    start, end = event.get("start_time"), event.get("end_time")
    if not numeric(start) or not numeric(end) or not start < end:
        return VideoTrack(reason="Tracking is not finalized.")
    measured = {}
    for row in timeline:
        if (
            row.get("source_id") != event["id"]
            or row.get("camera") != event["camera"]
            or row.get("source") != "tracked_object"
            or row.get("class_type") == "gone"
        ):
            continue
        data = row.get("data") or {}
        at, box = row.get("timestamp"), data.get("box")
        if data.get("label") == "bird" and numeric(at) and start <= at <= end and valid_box(box):
            measured[at] = TrackSample(offset=at - start, box=box)
    # Frigate records the best snapshot box with its own exact frame time.
    data = event.get("data") or {}
    at, box = data.get("snapshot_frame_time"), data.get("box")
    if event.get("label") == "bird" and numeric(at) and start <= at <= end and valid_box(box):
        measured.setdefault(at, TrackSample(offset=at - start, box=box))
    if not measured:
        return VideoTrack(
            duration=end - start, origin=start, reason="No saved bird position data for this observation."
        )
    points = []
    for point in (event.get("data") or {}).get("path_data") or []:
        if not isinstance(point, list) or len(point) != 2:
            continue
        xy, at = point
        if (
            numeric(at)
            and start <= at <= end
            and isinstance(xy, list)
            and len(xy) == 2
            and all(numeric(v) and 0 <= v <= 1 for v in xy)
        ):
            points.append((at, xy))
    points.sort(key=lambda p: p[0])
    # Translate a measured box using nearby observed path displacement, never
    # reuse the best snapshot's size/position indefinitely. These are estimates.
    result = dict(measured)
    anchors = []
    for at, sample in measured.items():
        if points:
            pt = min(points, key=lambda p: abs(p[0] - at))
            if abs(pt[0] - at) <= 0.5:
                anchors.append((at, sample, pt[1]))
    if anchors:
        for at, xy in points:
            if at in result:
                continue
            anchor_at, sample, anchor_xy = min(anchors, key=lambda p: abs(p[0] - at))
            if abs(at - anchor_at) > 2:
                continue
            x, y, w, h = sample.box
            shifted = (x + xy[0] - anchor_xy[0], y + xy[1] - anchor_xy[1], w, h)
            if valid_box(shifted):
                result[at] = TrackSample(offset=at - start, box=shifted, estimated=True)
    return VideoTrack(duration=end - start, origin=start, samples=[result[t] for t in sorted(result)])


def archive_track(store, settings, upstream, event, *, force=False):
    """Persist bounded timing and samples once finalized, using existing state
    storage so journal upgrades don't require another migration."""
    end = event.get("end_time")
    if not numeric(end) or (not force and (not event.get("has_clip") or end > time.time() - 30)):
        return VideoTrack(reason="Tracking is not finalized.")
    key = f"{settings.site}:{settings.camera}:video-track-v2:{event['id']}"
    cached = store.get_state(key)
    if cached:
        return VideoTrack.model_validate(cached)
    response = upstream.client.get(
        settings.frigate + "/api/timeline",
        params={
            "camera": settings.camera,
            "source_id": event["id"],
            "limit": 1000,
        },
        timeout=5,
    )
    response.raise_for_status()
    rows = response.json()
    if not isinstance(rows, list):
        raise TypeError("Unexpected tracking response")
    track = normalize_track(event, rows[:1000])
    if track.samples:
        store.set_state(key, track.model_dump(mode="json"))
    return track


def map_track(track, recordings, manifest, camera):
    """Translate absolute event evidence through the recorder's actual VOD
    clips. Missing footage is skipped, not interpolated or stretched."""
    if track.origin is None or not track.samples:
        return track
    durations = manifest.get("durations", [])
    sequences = manifest.get("sequences", [])
    clips = sequences[0].get("clips", []) if len(sequences) == 1 else []
    if not clips or len(clips) != len(durations):
        return VideoTrack(reason="Recording timeline is unavailable.")
    # Frigate 0.18.4 omits paths from /api/<camera>/recordings. Its recorder
    # names each file with its UTC start timestamp (to the second); the VOD
    # mapping includes that path. Match by the full relative path, not by order,
    # because the VOD mapper may skip very short or invalid segments.
    def recording_key(row):
        at = datetime.fromtimestamp(float(row["start_time"]), UTC)
        return at.strftime("%Y-%m-%d/%H/") + camera + at.strftime("/%M.%S.mp4")

    def path_key(path):
        return "/".join(path.split("/")[-4:])

    by_path = {}
    for row in recordings:
        key = path_key(row["path"]) if row.get("path") else recording_key(row)
        # Refuse ambiguous collisions instead of assigning a random segment.
        by_path[key] = None if key in by_path else row
    spans = []
    cursor = 0.
    for clip, duration in zip(clips, durations):
        row = by_path.get(path_key(clip.get("path", "")))
        trim = clip.get("clipFrom", 0)
        if not row or not numeric(trim) or not numeric(duration) or duration <= 0 or trim < 0:
            return VideoTrack(reason="Recording segments could not be aligned.")
        start = float(row["start_time"]) + trim / 1000
        length = duration / 1000
        if start + length > float(row["end_time"]) + .5:
            return VideoTrack(reason="Recording segments could not be aligned.")
        spans.append((start, start + length, cursor))
        cursor += length
    samples = []
    for sample in track.samples:
        at = track.origin + sample.offset
        for segment, (start, end, offset) in enumerate(spans):
            if start <= at < end:
                samples.append(sample.model_copy(update={"offset": offset + at - start, "segment": segment}))
                break
    return VideoTrack(duration=cursor, samples=sorted(samples, key=lambda s: s.offset),
                      reason=None if samples else "No detection boxes in the available footage.")
