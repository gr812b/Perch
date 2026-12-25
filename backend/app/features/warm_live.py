"""One warm go2rtc fMP4 consumer, with a bounded random-access startup buffer.

The go2rtc muxer emits an initialization movie followed by moof/mdat pairs.
Its single-sample fragments specify track ID and sample flags in tfhd.
No media is decoded, encoded, persisted, or served outside the owner relay.
"""
import asyncio
import json
import logging
import time
from collections import deque
from urllib.parse import quote

from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

log = logging.getLogger("uvicorn.error.perch.live")
CACHE_BYTES = 16 * 1024**2
CACHE_SECONDS = 15
CACHE_PACKETS = 2048
MAX_PACKET = 8 * 1024**2
QUEUE_BYTES = 8 * 1024**2


def uint(data, offset, size=4):
    if offset + size > len(data):
        raise ValueError("Truncated MP4 field")
    return int.from_bytes(data[offset:offset + size], "big")


def boxes(data):
    """Yield complete ISO BMFF boxes (including their original byte ranges)."""
    offset = 0
    while offset < len(data):
        size = uint(data, offset)
        kind = bytes(data[offset + 4:offset + 8])
        header = 8
        if size == 1:
            size = uint(data, offset + 8, 8)
            header = 16
        if size < header or offset + size > len(data):
            raise ValueError("Invalid MP4 box size")
        yield kind, data[offset + header:offset + size], offset, offset + size
        offset += size


def child(data, kind):
    return next((payload for name, payload, _, _ in boxes(data) if name == kind), None)


def video_track(init):
    movie = child(memoryview(init), b"moov")
    if movie is None:
        raise ValueError("Missing initialization movie")
    for name, track, _, _ in boxes(movie):
        if name != b"trak":
            continue
        media = child(track, b"mdia")
        header = child(track, b"tkhd")
        handler = child(media, b"hdlr") if media is not None else None
        if handler is not None and header is not None and bytes(handler[8:12]) == b"vide":
            return uint(header, 20 if header[0] == 1 else 12)
    raise ValueError("Missing video track")


def video_only_track(init):
    track = video_track(init)
    movie = child(memoryview(init), b"moov")
    if sum(name == b"trak" for name, *_ in boxes(movie)) != 1:
        raise ValueError("Guest stream must contain only video")
    return track


def validate_video_fragments(data, track):
    # Reject unknown tracks even if the upstream advertised video-only.
    found = False
    for name, moof, _, _ in boxes(memoryview(data)):
        if name != b"moof":
            continue
        for kind, traf, _, _ in boxes(moof):
            if kind != b"traf":
                continue
            header = child(traf, b"tfhd")
            if header is None or uint(header, 4) != track:
                raise ValueError("Unexpected guest media track")
            found = True
    if not found:
        raise ValueError("Missing guest video fragment")


def keyframe(moof, track_id):
    traf = child(moof, b"traf")
    tfhd = child(traf, b"tfhd") if traf is not None else None
    if tfhd is None:
        raise ValueError("Missing fragment header")
    if uint(tfhd, 4) != track_id:
        return False
    flags = uint(tfhd, 0) & 0xffffff
    # go2rtc uses tfhd default flags; some muxers override the first sample
    # through trun. Never assume audio or an unknown flag is a random access point.
    offset = 8 + (8 if flags & 1 else 0) + 4 * sum(bool(flags & f) for f in (2, 8, 16))
    sample = uint(tfhd, offset) if flags & 0x20 else None
    trun = child(traf, b"trun")
    if trun is not None:
        run_flags = uint(trun, 0) & 0xffffff
        if not uint(trun, 4):
            return False
        offset = 8 + (4 if run_flags & 1 else 0)
        if run_flags & 4:
            sample = uint(trun, offset)
        elif run_flags & 0x400:
            offset += 4 * sum(bool(run_flags & f) for f in (0x100, 0x200))
            sample = uint(trun, offset)
    # sample_depends_on == 2 and sample_is_non_sync_sample == 0.
    return sample is not None and sample & 0x03010000 == 0x02000000


def fragments(data, track):
    """A websocket message can contain several complete moof/mdat pairs."""
    pending = None
    for kind, payload, start, end in boxes(memoryview(data)):
        if kind == b"moof" and pending is None:
            pending = (start, keyframe(payload, track))
        elif kind == b"mdat" and pending is not None:
            start, sync = pending
            yield data[start:end], sync
            pending = None
        else:
            raise ValueError("Unexpected go2rtc fragment layout")
    if pending is not None:
        raise ValueError("Incomplete go2rtc fragment")


class ViewerTimeline:
    """Start each viewer's track clocks at its first decode timestamp.

    go2rtc starts tracks independently. A long-lived muxer may accumulate
    different clock origins; browsers require overlapping audio/video ranges.
    Only tfdt metadata changes. Sample durations, CTS offsets, and compressed
    payloads are untouched, and the shared cache remains immutable.
    """

    def __init__(self):
        self.origins = {}

    def rebase(self, packet):
        data = memoryview(packet)
        for name, moof, _, end in boxes(data):
            if name != b"moof":
                continue
            moof_offset = end - len(moof)
            for kind, traf, _, traf_end in boxes(moof):
                if kind != b"traf":
                    continue
                tfhd = child(traf, b"tfhd")
                if tfhd is None:
                    raise ValueError("Missing track fragment header")
                track = uint(tfhd, 4)
                traf_offset = moof_offset + traf_end - len(traf)
                for tag, tfdt, _, tfdt_end in boxes(traf):
                    if tag != b"tfdt":
                        continue
                    version = uint(tfdt, 0) >> 24
                    if version not in (0, 1):
                        raise ValueError("Unsupported decode timestamp version")
                    size = 8 if version else 4
                    timestamp = uint(tfdt, 4, size)
                    origin = self.origins.setdefault(track, timestamp)
                    if timestamp < origin:
                        raise ValueError("Live track timestamp reset")
                    if origin:
                        # Copy lazily, so zero-origin fragments need no copy.
                        if isinstance(packet, bytes):
                            packet = bytearray(packet)
                        offset = traf_offset + tfdt_end - len(tfdt) + 4
                        packet[offset:offset + size] = (timestamp - origin).to_bytes(size, "big")
                    break
                else:
                    raise ValueError("Missing decode timestamp")
        return bytes(packet)


class StartupBuffer:
    def __init__(self):
        self.packets = deque()
        self.size = 0
        self.started = 0.0
        self.last = 0.0

    def clear(self):
        self.packets.clear()
        self.size = 0

    def add(self, packet, sync, now):
        self.last = now
        if sync:
            self.clear()
            self.started = now
        elif not self.packets:
            return
        if (self.size + len(packet) > CACHE_BYTES or len(self.packets) >= CACHE_PACKETS
                or now - self.started > CACHE_SECONDS):
            self.clear()
            return
        self.packets.append(packet)
        self.size += len(packet)

    def snapshot(self, now):
        if not self.packets or now - self.last > 2 or now - self.started > CACHE_SECONDS:
            return ()
        return tuple(self.packets)


class Viewer:
    def __init__(self):
        self.queue = asyncio.Queue(maxsize=CACHE_PACKETS)
        self.size = 0

    def offer(self, packet):
        if self.queue.full() or self.size + len(packet) > QUEUE_BYTES:
            self.close()
            return False
        self.queue.put_nowait(packet)
        self.size += len(packet)
        return True

    def close(self):
        while not self.queue.empty():
            self.queue.get_nowait()
        self.size = 0
        self.queue.put_nowait(None)

    async def receive(self):
        packet = await self.queue.get()
        if packet is not None:
            self.size -= len(packet)
        return packet


class WarmLive:
    def __init__(self, settings, camera=None, video_only=False):
        self.settings = settings
        self.camera = camera or settings.camera
        self.video_only = video_only
        self.cache = StartupBuffer()
        self.mime = None
        self.init = None
        self.viewers = set()
        self.ready = asyncio.Event()
        self.task = None

    def start(self):
        if self.settings.go2rtc:
            self.task = asyncio.create_task(self.run())

    async def close(self):
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    def reset(self):
        self.ready.clear()
        self.cache.clear()
        self.mime = self.init = None
        for viewer in self.viewers:
            viewer.close()
        self.viewers.clear()

    async def subscribe(self):
        # No await between taking the snapshot and registering the viewer:
        # this preserves fragment order without a gap or duplicate.
        async with asyncio.timeout(20):
            while True:
                await self.ready.wait()
                packets = self.cache.snapshot(time.monotonic())
                if self.mime and self.init and packets:
                    viewer = Viewer()
                    self.viewers.add(viewer)
                    return viewer, self.mime, self.init, packets
                self.ready.clear()

    def unsubscribe(self, viewer):
        self.viewers.discard(viewer)

    async def run(self):
        target = self.settings.go2rtc.replace("https://", "wss://", 1).replace("http://", "ws://", 1)
        target += "/api/ws?src=" + quote(self.camera, safe="")
        while True:
            self.reset()
            started = time.monotonic()
            try:
                async with connect(target, open_timeout=5, close_timeout=2, max_size=MAX_PACKET,
                                   max_queue=4, proxy=None) as source:
                    await source.send(json.dumps({
                        "type": "mse",
                        "value": ("avc1.640033,avc1.64002A,avc1.640029,avc1.42001f,"
                                  "hvc1.1.6.L153.B0" + ("" if self.video_only else ",mp4a.40.2"))
                    }))
                    message = json.loads(await asyncio.wait_for(source.recv(), 15))
                    mime = message.get("value")
                    if (message.get("type") != "mse" or not isinstance(mime, str)
                            or not mime.startswith("video/mp4;") or len(mime) > 256):
                        raise ValueError("Invalid MSE negotiation")
                    self.mime = mime
                    init = await asyncio.wait_for(source.recv(), 20)
                    if not isinstance(init, bytes) or len(init) > 1024**2:
                        raise ValueError("Invalid MSE initialization")
                    track = video_only_track(init) if self.video_only else video_track(init)
                    self.init = init
                    log.info("Warm MSE negotiated and initialized in %.0fms", (time.monotonic() - started) * 1000)
                    first = True
                    while True:
                        data = await asyncio.wait_for(source.recv(), 20)
                        if not isinstance(data, bytes):
                            raise TypeError("Unexpected MSE message")
                        if self.video_only:
                            validate_video_fragments(data, track)
                        for packet, sync in fragments(data, track):
                            now = time.monotonic()
                            self.cache.add(packet, sync, now)
                            if self.cache.packets:
                                self.ready.set()
                                if first:
                                    log.info("Warm MSE first decodable video in %.0fms", (now - started) * 1000)
                                    first = False
                            else:
                                self.ready.clear()
                            for viewer in tuple(self.viewers):
                                if not viewer.offer(packet):
                                    self.unsubscribe(viewer)
            except (OSError, WebSocketException, TimeoutError, ValueError, AttributeError, TypeError) as exc:
                log.warning("Warm MSE upstream reset: %s", type(exc).__name__)
            finally:
                self.reset()
            await asyncio.sleep(1)
