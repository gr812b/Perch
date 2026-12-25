"""FastAPI composition and bounded provider workers."""
import asyncio
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request

from app.features.camera import router as camera_router
from app.features.health import router as health_router
from app.features.live import router as live_router
from app.features.media_derivatives import Derivatives
from app.features.observation_api import router as observation_router
from app.features.observation_provider import Settings, Sync, Upstream
from app.features.observation_store import Store
from app.features.owner_auth import Auth
from app.features.sounds import Sounds
from app.features.sounds import router as sounds_router
from app.features.warm_live import WarmLive


@asynccontextmanager
async def lifespan(app):
    settings = Settings()
    store = Store(os.getenv("PERCH_STATE_PATH", "/tmp/perch/perch.sqlite3"))
    upstream = Upstream(settings)
    app.state.settings = settings
    app.state.store = store
    app.state.derivatives = Derivatives(store.path.parent)
    app.state.upstream = upstream
    app.state.auth = Auth(store, settings)
    app.state.live_slots = asyncio.Semaphore(4)
    app.state.warm_streams = {quality: WarmLive(settings, camera)
                              for quality, camera in settings.live_streams.items()}
    app.state.warm_live = app.state.warm_streams['original']
    app.state.guest_streams = {quality: WarmLive(settings, camera, video_only=True)
                               for quality, camera in settings.live_streams.items()} if settings.guest_password_hash else {}
    for stream in app.state.warm_streams.values():
        stream.start()
    app.state.sync = Sync(store, settings, upstream)
    app.state.sounds = Sounds(store, settings)
    app.state.sounds.start()
    app.state.sync.start_worker()
    try:
        yield
    finally:
        await asyncio.gather(*(stream.close() for stream in (*app.state.warm_streams.values(), *app.state.guest_streams.values())))
        app.state.sounds.close()
        app.state.sync.close()


app = FastAPI(title="Perch API", version="0.2.0", lifespan=lifespan)


@app.middleware("http")
async def private_cache(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
    return response


app.include_router(health_router)
app.include_router(observation_router)
app.include_router(live_router)
app.include_router(camera_router)

app.include_router(sounds_router)
