"""Read-only, authenticated live MSE relay; never forward browser control messages."""
import asyncio
import json
import logging
import re
import time
from urllib.parse import parse_qs, quote, urlencode, urlsplit

import httpx
from fastapi import APIRouter, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

router = APIRouter()
log = logging.getLogger(__name__)


@router.websocket("/api/live")
async def live(socket: WebSocket):
    state = socket.app.state
    origin = urlsplit(socket.headers.get("origin", ""))
    host = socket.headers.get("host", "")
    if (not host or origin.netloc != host or origin.scheme not in ("http", "https")
            or (state.settings.secure_cookie and origin.scheme != "https")
            or not await asyncio.to_thread(state.auth.logged_in, socket)):
        log.info("Live MSE rejected: origin or owner session")
        await socket.close(code=1008)
        return
    if not state.settings.go2rtc or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", state.settings.camera):
        log.warning("Live MSE unavailable: camera configuration")
        await socket.close(code=1011)
        return
    # No source, codecs, URLs or control messages from the browser reach go2rtc.
    if state.live_slots.locked():
        log.info("Live MSE busy: relay capacity reached")
        await socket.close(code=1013)
        return
    async with state.live_slots:
        await socket.accept()
        target = state.settings.go2rtc.replace("https://", "wss://", 1).replace("http://", "ws://", 1)
        target += "/api/ws?src=" + quote(state.settings.camera, safe="")
        watcher = asyncio.create_task(socket.receive())
        code = 1000
        try:
            async with connect(target, open_timeout=5, close_timeout=2,
                               max_size=8*1024**2, max_queue=4, proxy=None) as source:
                await source.send(json.dumps({"type": "mse", "value": "avc1.640033,avc1.64002A,avc1.640029,mp4a.40.2"}))
                negotiated = False
                loop = asyncio.get_running_loop()
                recheck = loop.time() + 10
                while True:
                    incoming = asyncio.create_task(source.recv())
                    try:
                        done, _ = await asyncio.wait((incoming, watcher), timeout=20,
                                                     return_when=asyncio.FIRST_COMPLETED)
                        if watcher in done:
                            break
                        if incoming not in done:
                            log.warning("Live MSE upstream receive timeout")
                            code = 1011
                            break
                        message = incoming.result()
                    finally:
                        if not incoming.done():
                            incoming.cancel()
                            await asyncio.gather(incoming, return_exceptions=True)
                    if loop.time() >= recheck:
                        if not await asyncio.to_thread(state.auth.logged_in, socket):
                            code = 1008
                            break
                        recheck = loop.time() + 10
                    if isinstance(message, str):
                        obj = json.loads(message)
                        mime = obj.get("value", "")
                        if (not negotiated and obj.get("type") == "mse" and isinstance(mime, str)
                                and mime.startswith("video/mp4;") and len(mime) <= 256):
                            await asyncio.wait_for(socket.send_json({"type": "mse", "value": mime}), 10)
                            negotiated = True
                            log.info("Live MSE negotiated")
                        else:
                            log.warning("Live MSE unexpected upstream control message")
                            code = 1011
                            break
                    elif negotiated:
                        await asyncio.wait_for(socket.send_bytes(message), 10)
                    else:
                        code = 1011
                        break
        except (OSError, WebSocketException, TimeoutError, ValueError, WebSocketDisconnect) as exc:
            log.warning("Live MSE relay failed: %s", type(exc).__name__)
            code = 1011
        finally:
            log.info("Live MSE relay closed: %s", code)
            if not watcher.done():
                watcher.cancel()
                await asyncio.gather(watcher, return_exceptions=True)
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


@router.get("/api/live-hls/stream.m3u8")
def live_hls_start(request: Request):
    state = live_hls_state(request)
    data = live_hls_fetch(state, "/api/stream.m3u8", {"src": state.settings.camera, "mp4": ""}, 65536)
    try:
        playlist, sid = live_hls_playlist(data.decode("utf-8"))
    except ValueError as exc:
        raise HTTPException(502, "Invalid live playlist") from exc
    upstream = state.upstream
    with upstream.live_hls_lock:
        upstream.live_hls_sessions[sid] = time.monotonic()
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
    upstream = state.upstream
    with upstream.live_hls_lock:
        stamp = upstream.live_hls_sessions.get(id)
        if stamp is None or time.monotonic() - stamp > 30:
            upstream.live_hls_sessions.pop(id, None)
            raise HTTPException(404, "Live session expired")
        upstream.live_hls_sessions[id] = time.monotonic()
        upstream.live_hls_sessions.move_to_end(id)
    params = {"id": id}
    if n is not None:
        params["n"] = n
    data = live_hls_fetch(state, "/api/hls/" + filename, params, 16 * 1024**2)
    if filename.endswith(".m3u8"):
        try:
            playlist, _ = live_hls_playlist(data.decode("utf-8"), id)
            data = playlist.encode()
        except ValueError as exc:
            raise HTTPException(502, "Invalid live playlist") from exc
    return Response(data, media_type=HLS_FILES[filename], headers={"Cache-Control": "no-store"})
