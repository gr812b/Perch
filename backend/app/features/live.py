"""Read-only, authenticated live MSE relay; never forward browser control messages."""
import asyncio
import logging
import re
import time
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
from fastapi import APIRouter, HTTPException, Request, Response, WebSocket, WebSocketDisconnect

from .warm_live import ViewerTimeline, validate_video_fragments, video_only_track

router = APIRouter()
log = logging.getLogger("uvicorn.error.perch.live")


def startup_batches(packets):
    # Batch complete fragments for the initial burst, not steady-state live
    # data. This avoids hundreds of browser SourceBuffer append operations.
    batch = bytearray()
    for packet in packets:
        if batch and len(batch) + len(packet) > 1024**2:
            yield bytes(batch)
            batch.clear()
        if len(packet) >= 1024**2:
            yield packet
        else:
            batch.extend(packet)
    if batch:
        yield bytes(batch)


@router.websocket("/api/live")
async def live(socket: WebSocket):
    state = socket.app.state
    origin = urlsplit(socket.headers.get("origin", ""))
    host = socket.headers.get("host", "")
    role = await asyncio.to_thread(state.auth.role, socket)
    if (not host or origin.netloc != host or origin.scheme not in ("http", "https")
            or (state.settings.secure_cookie and origin.scheme != "https")
            or role is None):
        log.info("Live MSE rejected: origin or owner session")
        await socket.close(code=1008)
        return
    if not state.settings.go2rtc or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", state.settings.camera):
        await socket.close(code=1011)
        return
    quality = socket.query_params.get('quality', 'original')
    warm = (state.guest_streams if role == "guest" else state.warm_streams).get(quality)
    if warm is None:
        await socket.close(code=1008)
        return
    if state.live_slots.locked():
        await socket.close(code=1013)
        return
    if role == "guest" and warm.task is None:
        warm.start()
    async with state.live_slots:
        await socket.accept()
        watcher = asyncio.create_task(socket.receive())
        viewer = None
        pending = None
        code = 1000
        started = time.monotonic()
        recheck = started

        async def receive_or_close(awaitable):
            nonlocal pending
            pending = asyncio.create_task(awaitable)
            done, _ = await asyncio.wait((pending, watcher), return_when=asyncio.FIRST_COMPLETED)
            # If both finish, consume the subscription result so it can be
            # released in finally; a subsequent send observes disconnection.
            if pending in done:
                return pending.result()
            raise WebSocketDisconnect()

        async def authorized():
            nonlocal recheck
            if time.monotonic() >= recheck:
                recheck = time.monotonic() + 10
                return await asyncio.to_thread(state.auth.role, socket) == role
            return True

        try:
            viewer, mime, init, packets = await receive_or_close(warm.subscribe())
            if not await authorized():
                code = 1008
                return
            await asyncio.wait_for(socket.send_json({"type": "mse", "value": mime}), 5)
            await asyncio.wait_for(socket.send_bytes(init), 5)
            log.info("Live MSE subscriber warm start: %.0fms, %s cached fragments",
                     (time.monotonic() - started) * 1000, len(packets))
            timeline = ViewerTimeline()
            for batch in startup_batches(packets):
                if watcher.done() or not await authorized():
                    code = 1008 if not watcher.done() else 1000
                    return
                await asyncio.wait_for(socket.send_bytes(timeline.rebase(batch)), 5)
            del packets
            log.info("Live MSE initial burst sent: %.0fms; track decode origins (ticks): %s",
                     (time.monotonic() - started) * 1000, timeline.origins)
            while True:
                packet = await receive_or_close(asyncio.wait_for(viewer.receive(), 10))
                if packet is None:
                    code = 1011
                    break
                if not await authorized():
                    code = 1008
                    break
                # Briefly coalesce complete fragments to reduce WebSocket overhead
                # and browser append operations, without transcoding or dropping data.
                await asyncio.sleep(0.1)
                batch = [packet]
                ended = False
                while not viewer.queue.empty():
                    following = await viewer.receive()
                    if following is None:
                        ended = True
                        break
                    batch.append(following)
                for part in startup_batches(batch):
                    if watcher.done():
                        return
                    await asyncio.wait_for(socket.send_bytes(timeline.rebase(part)), 5)
                if ended:
                    code = 1011
                    break
        except WebSocketDisconnect:
            pass
        except (OSError, TimeoutError, RuntimeError, ValueError) as exc:
            log.warning("Live MSE relay failed: %s", type(exc).__name__)
            code = 1011
        finally:
            if viewer is not None:
                warm.unsubscribe(viewer)
            for task in (pending, watcher):
                if task is not None and not task.done():
                    task.cancel()
            await asyncio.gather(*(task for task in (pending, watcher) if task is not None),
                                 return_exceptions=True)
            try:
                await socket.close(code=code)
            except (RuntimeError, WebSocketDisconnect, OSError):
                pass


# Only session identifiers issued by the configured camera may be relayed.
# go2rtc expires idle HLS consumers itself; this registry is also time/count bounded.
HLS_FILES = {"playlist.m3u8": "application/vnd.apple.mpegurl", "init.mp4": "video/mp4",
             "segment.m4s": "video/iso.segment", "segment.ts": "video/mp2t"}


def live_hls_uri(value, sid=None):
    uri = urlsplit(value)
    filename = uri.path.removeprefix("hls/")
    query = parse_qs(uri.query, strict_parsing=True)
    if (uri.scheme or uri.netloc or uri.fragment or filename not in HLS_FILES
            or not set(query) <= {"id", "n"} or any(len(v) != 1 for v in query.values())):
        raise ValueError("Unexpected live HLS URI")
    identifier = query.get("id", [""])[0]
    if not re.fullmatch(r"[A-Za-z0-9]{8,64}", identifier) or (sid and identifier != sid):
        raise ValueError("Unexpected live HLS session")
    if "n" in query and not re.fullmatch(r"[0-9]{1,12}", query["n"][0]):
        raise ValueError("Unexpected live HLS segment")
    return "/api/live-hls/hls/" + filename + "?" + urlencode({k: v[0] for k, v in query.items()}), identifier


def live_hls_playlist(value, sid=None):
    lines = value.splitlines()
    if not lines or lines[0].strip() != "#EXTM3U":
        raise ValueError("Invalid live playlist")
    ids = set()

    def rewrite(uri):
        path, identifier = live_hls_uri(uri, sid)
        ids.add(identifier)
        return path

    rewritten = []
    for line in lines:
        if line.startswith("#"):
            rewritten.append(re.sub(r'URI="([^"]+)"', lambda m: 'URI="' + rewrite(m[1]) + '"', line))
        elif line.strip():
            rewritten.append(rewrite(line.strip()))
        else:
            rewritten.append(line)
    if len(ids) != 1:
        raise ValueError("Invalid live HLS session")
    return "\n".join(rewritten) + "\n", ids.pop()


def live_hls_state(request):
    state = request.app.state
    state.auth.require(request)
    if not state.settings.go2rtc or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", state.settings.camera):
        raise HTTPException(404, "Camera unavailable")
    return state


def live_hls_fetch(state, path, params, limit):
    # go2rtc can answer 404 after ~3 s while a new consumer waits for its
    # first keyframe. Retrying media on the same scoped session gives it
    # time to receive packets without requesting a new camera or encoding.
    media = path in ("/api/hls/init.mp4", "/api/hls/segment.m4s", "/api/hls/segment.ts")
    attempts = 4 if media else 1
    for attempt in range(attempts):
        try:
            with state.upstream.client.stream("GET", state.settings.go2rtc + path, params=params) as upstream:
                upstream.raise_for_status()
                data = bytearray()
                for chunk in upstream.iter_bytes():
                    data.extend(chunk)
                    if len(data) > limit:
                        raise ValueError("Live media exceeds limit")
                if not data:
                    raise ValueError("Empty live media")
                return bytes(data)
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if status == 404 and attempt + 1 < attempts:
                time.sleep(0.15)
                continue
            log.warning("Live HLS upstream %s returned %s", path, status)
            raise HTTPException(404 if status == 404 else 502, "Live media unavailable") from exc
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("Live HLS upstream %s failed: %s", path, type(exc).__name__)
            raise HTTPException(502, "Live media unavailable") from exc


@router.get("/api/live-qualities")
def live_qualities(request: Request) -> list[str]:
    state = live_hls_state(request)
    return list(state.settings.live_streams)


@router.get("/api/live-hls/stream.m3u8")
def live_hls_start(request: Request, quality: str = "original"):
    state = live_hls_state(request)
    camera = state.settings.live_streams.get(quality)
    if camera is None:
        raise HTTPException(404, "Live quality unavailable")
    account = state.auth.require(request)
    params = {"src": camera, "mp4": ""}
    if account == "guest":
        # go2rtc 1.9.14: mp4 takes precedence over video/audio filters.
        params = {"src": camera, "video": "h264,h265"}
    data = live_hls_fetch(state, "/api/stream.m3u8", params, 65536)
    try:
        playlist, sid = live_hls_playlist(data.decode("utf-8"))
    except ValueError as exc:
        raise HTTPException(502, "Invalid live playlist") from exc
    upstream = state.upstream
    with upstream.live_hls_lock:
        upstream.live_hls_sessions[sid] = (time.monotonic(), account, None)
        upstream.live_hls_sessions.move_to_end(sid)
        while len(upstream.live_hls_sessions) > 16:
            upstream.live_hls_sessions.popitem(last=False)
    return Response(playlist, media_type=HLS_FILES["playlist.m3u8"], headers={"Cache-Control": "no-store"})


@router.get("/api/live-hls/hls/{filename}")
def live_hls_segment(filename: str, request: Request, id: str, n: str | None = None):
    state = live_hls_state(request)
    if (filename not in HLS_FILES or not re.fullmatch(r"[A-Za-z0-9]{8,64}", id)
            or (n is not None and not re.fullmatch(r"[0-9]{1,12}", n))):
        raise HTTPException(404, "Live media unavailable")
    account = state.auth.require(request)
    upstream = state.upstream
    with upstream.live_hls_lock:
        stamp = upstream.live_hls_sessions.get(id)
        if stamp is None or time.monotonic() - stamp[0] > 30:
            upstream.live_hls_sessions.pop(id, None)
            raise HTTPException(404, "Live session expired")
        if stamp[1] != account:
            raise HTTPException(404, "Live session unavailable")
        upstream.live_hls_sessions[id] = (time.monotonic(), account, stamp[2])
        upstream.live_hls_sessions.move_to_end(id)
    params = {"id": id}
    if n is not None:
        params["n"] = n
    if account == "guest" and filename == "segment.ts":
        raise HTTPException(404, "Video-only live media unavailable")
    data = live_hls_fetch(state, "/api/hls/" + filename, params, 16 * 1024**2)
    if account == "guest":
        try:
            track = stamp[2]
            if filename == "init.mp4":
                track = video_only_track(data)
            elif filename == "segment.m4s":
                if track is None:
                    init = live_hls_fetch(state, "/api/hls/init.mp4", {"id": id}, 1024**2)
                    track = video_only_track(init)
                validate_video_fragments(data, track)
            if track is not None:
                with upstream.live_hls_lock:
                    session = upstream.live_hls_sessions.get(id)
                    if session and session[1] == account:
                        upstream.live_hls_sessions[id] = (session[0], account, track)
        except ValueError as exc:
            raise HTTPException(502, "Video-only live media unavailable") from exc
    if filename.endswith(".m3u8"):
        try:
            playlist, _ = live_hls_playlist(data.decode("utf-8"), id)
            data = playlist.encode()
        except ValueError as exc:
            raise HTTPException(502, "Invalid live playlist") from exc
    return Response(data, media_type=HLS_FILES[filename], headers={"Cache-Control": "no-store"})
