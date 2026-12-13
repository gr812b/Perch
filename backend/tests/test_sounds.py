"""Acoustic provider contract, private playback and independent preservation."""
import httpx
from fastapi.testclient import TestClient

from app.features.observation_admin import validate
from app.features.observation_store import Store
from app.features.owner_auth import password_hash
from app.main import app


def test_acoustic_sync_and_saved_media_survive_provider_loss(tmp_path, monkeypatch):
    monkeypatch.setenv("PERCH_STATE_PATH", str(tmp_path / "journal.sqlite3"))
    monkeypatch.setenv("PERCH_OWNER_PASSWORD_HASH", password_hash("owner-only"))
    monkeypatch.setenv("PERCH_COOKIE_SECURE", "false")
    monkeypatch.setenv("PERCH_YAWAMF_API_KEY", "")
    monkeypatch.setenv("PERCH_SITE", "lab")
    monkeypatch.setenv("PERCH_BIRDNET_URL", "")
    monkeypatch.setenv("PERCH_BIRDNET_SOURCE", "rtsp://simulator:8554/camera")
    monkeypatch.setenv("PERCH_REPLAY_PROFILE", "private-fixture")
    source = "rtsp://simulator:8554/camera"
    raw = {
        "id": 68, "source": {"id": source, "displayName": "Perch Simulator"},
        "timestamp": "2026-12-12T20:04:17-05:00",
        "beginTime": "2026-12-12T20:04:13-05:00",
        "endTime": "2026-12-12T20:04:25-05:00",
        "commonName": "Great Spotted Woodpecker", "scientificName": "Dendrocopos major",
        "confidence": 0.92, "clipName": "woodpecker.flac",
        "modelContributions": [{"modelName": "BirdNET", "modelVersion": "3.0"}],
    }
    audio = b"fLaC" + b"fixture-audio"
    image = b"\x89PNG\r\n\x1a\n" + b"fixture-image"
    headers = {"X-Perch-Request": "1"}
    offline = False

    def respond(request):
        assert request.url.host == "birdnet-go"
        if offline:
            raise httpx.ConnectError("Offline", request=request)
        if request.url.path == "/api/v2/detections":
            assert request.url.params["source"] == source
            assert request.url.params["sortBy"] == "date_asc"
            return httpx.Response(200, json={"data": [raw], "total": 1})
        if request.url.path == "/api/v2/detections/68":
            return httpx.Response(200, json=raw)
        if request.url.path == "/api/v2/media/audio":
            assert request.url.params["id"] == "68"
            return httpx.Response(200, content=audio)
        if request.url.path == "/api/v2/spectrogram/68":
            return httpx.Response(200, content=image)
        raise AssertionError(request.url)

    with TestClient(app) as client:
        provider = app.state.sounds
        provider.url = "http://birdnet-go:8080"
        provider.client.close()
        provider.client = httpx.Client(transport=httpx.MockTransport(respond))
        provider.sync()
        provider.sync()
        assert client.get("/api/sounds").status_code == 401
        assert client.get("/api/sounds/1/audio").status_code == 401
        assert client.post("/api/session", headers=headers, json={"password": "owner-only"}).status_code == 200
        item, = client.get("/api/sounds").json()["items"]
        assert item["model"] == "BirdNET 3.0" and item["confidence"] == 0.92
        oid = item["id"]
        path = f"/api/sounds/{oid}"
        assert client.get(path + "/audio").content == audio
        assert client.get(path + "/spectrogram").content == image
        assert client.get(path + "/audio?download=true").status_code == 403
        assert client.patch(path, json={"favorite": True}).status_code == 403
        provider.budget = 1
        assert client.patch(path, headers=headers, json={"favorite": True}).status_code == 507
        provider.budget = 1000
        saved = client.patch(path, headers=headers, json={"favorite": True, "species": "Woodpecker"}).json()
        assert saved["favorite"] and saved["preserved"] and saved["species"] == "Woodpecker"
        raw["confidence"] = 0.95
        provider.sync()
        saved, = client.get("/api/sounds", params={"favorite": True, "species": "Woodpecker", "sort": "species"}).json()["items"]
        assert saved["confidence"] == 0.95 and saved["provider_species"] == "Great Spotted Woodpecker"
        with provider.store.connect() as db:
            assert db.execute("SELECT COUNT(*) FROM sound_revisions").fetchone()[0] == 2
        offline = True
        part = client.get(path + "/audio", headers={"Range": "bytes=0-3"})
        assert part.status_code == 206 and part.content == b"fLaC"
        assert client.get(path + "/spectrogram").content == image
        assert client.get(path + "/audio", headers={"Range": "bytes=999-"}).status_code == 416
        assert client.patch(path, headers=headers, json={"favorite": False}).json()["preserved"]
        backup = tmp_path / "backup.sqlite3"
        provider.store.backup(backup)
        validate(backup)
        with Store(backup).connect() as db:
            assert db.execute("SELECT audio FROM sounds WHERE id=?", (oid,)).fetchone()[0] == audio
        assert client.delete("/api/session", headers=headers).status_code == 200
        assert client.get(path + "/audio").status_code == 401
