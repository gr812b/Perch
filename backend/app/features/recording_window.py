"""The observation's playback range is not the object's detection interval."""
import math
from urllib.parse import quote

PRE_ROLL = 5
POST_ROLL = 3


def context_window(item):
    if item.start is None or item.end is None or not (
        math.isfinite(item.start) and math.isfinite(item.end) and item.end > item.start
    ):
        return None
    return max(0, item.start - PRE_ROLL), item.end + POST_ROLL


def vod_prefix(item):
    window = context_window(item)
    if window:
        start, end = window
        return f"/vod/{quote(item.camera, safe='')}/start/{start:.6f}/end/{end:.6f}/"
    return f"/vod/event/{quote(item.event_id, safe='')}/"


def clip_path(item):
    window = context_window(item)
    if window:
        start, end = window
        return f"/api/{quote(item.camera, safe='')}/start/{start:.6f}/end/{end:.6f}/clip.mp4"
    return f"/api/events/{quote(item.event_id, safe='')}/clip.mp4"
