"""FastAPI app composition. Endpoints and domain logic live in their owning features."""

from fastapi import FastAPI

from app.features.health import router as health_router

app = FastAPI(title="Starter API", version="0.1.0")
app.include_router(health_router)
