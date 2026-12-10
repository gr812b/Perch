"""Read-only, authenticated live MSE relay; never forward browser control messages."""
import asyncio
import json
import re
from urllib.parse import quote, urlsplit

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

router = APIRouter()


@router.websocket("/api/live")
async def live(socket: WebSocket):
    state = socket.app.state
    origin = urlsplit(socket.headers.get("origin", ""))
    host = socket.headers.get("host", "")
    if (not host or origin.netloc != host or origin.scheme not in ("http", "https")
            or (state.settings.secure_cookie and origin.scheme != "https")
            or not await asyncio.to_thread(state.auth.logged_in, socket)):
        await socket.close(code=1008)
        return
    if not state.settings.go2rtc or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", state.settings.camera):
        await socket.close(code=1011)
        return
    # No source, codecs, URLs or control messages from the browser reach go2rtc.
    if state.live_slots.locked():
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
                        else:
                            code = 1011
                            break
                    elif negotiated:
                        await asyncio.wait_for(socket.send_bytes(message), 10)
                    else:
                        code = 1011
                        break
        except (OSError, WebSocketException, TimeoutError, ValueError, WebSocketDisconnect):
            code = 1011
        finally:
            if not watcher.done():
                watcher.cancel()
                await asyncio.gather(watcher, return_exceptions=True)
            try:
                await socket.close(code=code)
            except (RuntimeError, WebSocketDisconnect, OSError):
                pass
