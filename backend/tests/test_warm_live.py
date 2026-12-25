"""Exercise the live cache with real compressed H264 and HEVC fragments over a websocket."""
import asyncio
import json
import struct
import subprocess
import time
from types import SimpleNamespace

import pytest
from websockets.asyncio.server import serve

from app.features.warm_live import (
    StartupBuffer,
    ViewerTimeline,
    WarmLive,
    boxes,
    fragments,
    video_track,
)


@pytest.mark.parametrize(("encoder", "codec", "encoder_args"), [
    ("libx264", "avc1.42c00a", ["-g", "10", "-sc_threshold", "0"]),
    ("libx265", "hvc1.1.6.L153.B0", [
        "-tag:v", "hvc1", "-x265-params",
        "keyint=10:min-keyint=10:scenecut=0:bframes=0:pools=1:frame-threads=1:log-level=error",
    ]),
])
def test_warm_live_shares_keyframe_aligned_media_and_invalidates_on_disconnect(
    tmp_path, encoder, codec, encoder_args,
):
    movie = tmp_path / "live.mp4"
    subprocess.run([
        "ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=160x90:rate=10",
        "-t", "2.2", "-an", "-c:v", encoder, "-preset", "ultrafast", "-threads", "1",
        *encoder_args,
        "-movflags", "+empty_moov+frag_every_frame+default_base_moof", str(movie),
    ], check=True)
    data = movie.read_bytes()
    top = list(boxes(memoryview(data)))
    first = next(start for kind, _, start, _ in top if kind == b"moof")
    last = next(end for kind, _, _, end in reversed(top) if kind == b"mdat")
    init = data[:first]
    packets = list(fragments(data[first:last], video_track(init)))
    assert [i for i, (_, sync) in enumerate(packets) if sync] == [0, 10, 20]

    async def exercise():
        first_batch = asyncio.Event()
        advance = asyncio.Event()
        disconnect = asyncio.Event()
        connections = 0

        async def upstream(ws):
            nonlocal connections
            connections += 1
            offer = json.loads(await ws.recv())
            assert offer["type"] == "mse"
            # go2rtc selects compatible video by codec family. An AAC-only match
            # cannot initialize the video cache, as with the native HEVC camera.
            assert any(c.split(".")[0] == codec.split(".")[0] for c in offer["value"].split(","))
            await ws.send(json.dumps({"type": "mse", "value": f'video/mp4; codecs="{codec}"'}))
            await ws.send(init)
            # Like go2rtc's initial WriteBuffer, one message may contain many fragments.
            await ws.send(b"".join(packet for packet, _ in packets[:13]))
            first_batch.set()
            await advance.wait()
            await ws.send(packets[13][0])
            await disconnect.wait()
            await ws.close()

        async with serve(upstream, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            live = WarmLive(SimpleNamespace(go2rtc=f"http://127.0.0.1:{port}", camera="backyard"))
            live.start()
            try:
                await asyncio.wait_for(first_batch.wait(), 5)
                one, mime, initial, cached = await asyncio.wait_for(live.subscribe(), 5)
                two, _, _, same = await asyncio.wait_for(live.subscribe(), 5)
                assert initial == init and mime == f'video/mp4; codecs="{codec}"'
                assert cached == same == tuple(packet for packet, _ in packets[10:13])
                assert connections == 1
                advance.set()
                assert await asyncio.wait_for(one.receive(), 5) == packets[13][0]
                assert await asyncio.wait_for(two.receive(), 5) == packets[13][0]
                disconnect.set()
                assert await asyncio.wait_for(one.receive(), 5) is None
                assert await asyncio.wait_for(two.receive(), 5) is None
                assert not live.cache.snapshot(time.monotonic())
            finally:
                advance.set()
                disconnect.set()
                await live.close()

    asyncio.run(exercise())


def test_startup_buffer_expires_and_never_starts_from_dependent_frames(monkeypatch):
    monkeypatch.setattr("app.features.warm_live.CACHE_BYTES", 8)
    cache = StartupBuffer()
    cache.add(b"delta", False, 1)
    assert not cache.snapshot(1)
    cache.add(b"key", True, 2)
    cache.add(b"next", False, 3)
    assert cache.snapshot(3) == (b"key", b"next")
    assert not cache.snapshot(6)
    cache.add(b"overflow", False, 6)
    assert not cache.snapshot(6)
    cache.add(b"new", True, 7)
    assert cache.snapshot(7) == (b"new",)


def test_viewer_timeline_rebases_each_track_without_touching_payload_or_shared_cache():
    def box(kind, data):
        return struct.pack(">I4s", len(data) + 8, kind) + data

    def packet(track, timestamp, version):
        tfhd = box(b"tfhd", struct.pack(">II", 0, track))
        tfdt = box(b"tfdt", struct.pack(">I", version << 24)
                   + timestamp.to_bytes(8 if version else 4, "big"))
        return box(b"moof", box(b"traf", tfhd + tfdt)) + box(b"mdat", b"compressed sample")

    video = 90000 * 3600
    audio = 48000 * 3650
    cached = packet(1, video, 1) + packet(2, audio, 0)
    first = ViewerTimeline()
    assert first.rebase(cached) == packet(1, 0, 1) + packet(2, 0, 0)
    later = packet(1, video + 9000, 1) + packet(2, audio + 4800, 0)
    assert first.rebase(later) == packet(1, 9000, 1) + packet(2, 4800, 0)
    assert ViewerTimeline().rebase(later) == packet(1, 0, 1) + packet(2, 0, 0)
    assert cached == packet(1, video, 1) + packet(2, audio, 0)


def test_guest_media_validation_rejects_audio(tmp_path):
    from app.features.warm_live import validate_video_fragments, video_only_track

    def movie(audio):
        path = tmp_path / f"{audio}.mp4"
        subprocess.run([
            "ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=160x90:rate=10",
            *(["-f", "lavfi", "-i", "sine=frequency=400", "-c:a", "aac"] if audio else ["-an"]),
            "-t", "1", "-c:v", "libx264", "-threads", "1",
            "-movflags", "+empty_moov+frag_every_frame+default_base_moof", str(path),
        ], check=True)
        data = path.read_bytes()
        first = next(start for kind, _, start, _ in boxes(memoryview(data)) if kind == b"moof")
        return data[:first], data[first:]

    init, fragments_data = movie(False)
    track = video_only_track(init)
    validate_video_fragments(fragments_data, track)
    av_init, av_data = movie(True)
    with pytest.raises(ValueError, match="only video"):
        video_only_track(av_init)
    with pytest.raises(ValueError, match="Unexpected guest media track"):
        validate_video_fragments(av_data, track)
