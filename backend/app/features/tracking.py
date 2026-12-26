"""Timestamped Frigate trajectory evidence, separate from the video and its cover."""

import math
import time

from pydantic import BaseModel, Field


# Frigate 0.18 returns normalized x, y, width, height in timeline data.
# Path data is timestamped position, not a measured box. Keep estimates distinct.
class TrackSample(BaseModel):
    offset: float
    box: tuple[float, float, float, float]
    estimated: bool = False


class VideoTrack(BaseModel):
    duration: float | None = None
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
    if not measured:
        return VideoTrack(
            duration=end - start, reason="No timestamped detection boxes were retained."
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
    return VideoTrack(duration=end - start, samples=[result[t] for t in sorted(result)])


def archive_track(store, settings, upstream, event, *, force=False):
    """Persist bounded timing and samples once finalized, using existing state
    storage so journal upgrades don't require another migration."""
    from .observation_provider import coverage

    end = event.get("end_time")
    if not numeric(end) or not event.get("has_clip") or (not force and end > time.time() - 30):
        return VideoTrack(reason="Tracking is not finalized.")
    key = f"{settings.site}:{settings.camera}:video-track:{event['id']}"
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
        start = event["start_time"]
        if end - start > 86400:
            return VideoTrack(reason="Recording is too long to align tracking.")
        timing = coverage(upstream.recording_intervals(start, end), start, end)
        # Frigate VOD can collapse missing footage. Don't guess media offsets
        # across substantial gaps; the player also checks the actual duration.
        if (end - start) - timing["recorded_seconds"] > 0.25:
            return VideoTrack(
                duration=end - start, reason="Recording gaps prevent reliable box alignment."
            )
        store.set_state(key, track.model_dump(mode="json"))
    return track
