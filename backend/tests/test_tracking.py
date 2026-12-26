from app.features.tracking import normalize_track


def test_tracking_keeps_measured_boxes_and_marks_nearby_path_estimates():
    event = {
        "id": "100-a",
        "camera": "backyard",
        "start_time": 100,
        "end_time": 110,
        "data": {"path_data": [[[0.3, 0.4], 101], [[0.4, 0.5], 102], [[0.5, 0.6], 108]]},
    }
    row = {
        "source_id": event["id"],
        "camera": event["camera"],
        "source": "tracked_object",
        "class_type": "visible",
        "timestamp": 101,
        "data": {"label": "bird", "box": [0.2, 0.2, 0.2, 0.2]},
    }
    track = normalize_track(
        event,
        [
            row,
            {**row, "timestamp": 103, "source_id": "100-other"},
            {**row, "timestamp": 104, "data": {"label": "bird", "box": [1, 1, 2, 2]}},
        ],
    )
    assert track.duration == 10
    assert len(track.samples) == 2
    assert track.samples[0].offset == 1 and not track.samples[0].estimated
    assert track.samples[1].offset == 2 and track.samples[1].estimated
    assert abs(track.samples[1].box[0] - 0.3) < 1e-6
    assert not normalize_track(event, []).samples


def test_tracking_endpoint_and_diagnostics_use_fixed_camera(tmp_path, monkeypatch):
    import time

    import httpx
    from fastapi.testclient import TestClient

    from app.features.observation_store import Capture
    from app.features.owner_auth import password_hash
    from app.main import app

    monkeypatch.setenv("PERCH_STATE_PATH", str(tmp_path / "journal.sqlite3"))
    monkeypatch.setenv("PERCH_OWNER_PASSWORD_HASH", password_hash("owner-only"))
    monkeypatch.setenv("PERCH_ADMIN_PASSWORD_HASH", password_hash("admin-only"))
    monkeypatch.setenv("PERCH_COOKIE_SECURE", "false")
    monkeypatch.setenv("PERCH_YAWAMF_API_KEY", "")
    monkeypatch.setenv("PERCH_FRIGATE_URL", "http://frigate:5000")
    monkeypatch.setenv("PERCH_SITE", "lab")
    monkeypatch.setenv("PERCH_CAMERA", "backyard")
    start = time.time() - 120
    end = start + 10
    event = {
        "id": "100-a",
        "camera": "backyard",
        "label": "bird",
        "start_time": start,
        "end_time": end,
        "has_clip": True,
        "data": {"top_score": 0.7},
    }
    seen = []

    def respond(request):
        path = request.url.path
        seen.append(path)
        if path == "/api/events/100-a":
            return httpx.Response(200, json=event)
        if path == "/api/timeline":
            assert request.url.params["source_id"] == event["id"]
            return httpx.Response(
                200,
                json=[
                    {
                        "source_id": event["id"],
                        "camera": "backyard",
                        "source": "tracked_object",
                        "class_type": "visible",
                        "timestamp": start + 2,
                        "data": {"label": "bird", "box": [0.1, 0.2, 0.3, 0.4]},
                    }
                ],
            )
        if path == "/api/backyard/recordings":
            return httpx.Response(200, json=[{"start_time": start, "end_time": end}])
        if path == "/api/events":
            return httpx.Response(200, json=[event])
        return httpx.Response(404)

    with TestClient(app) as client:
        store = app.state.store
        oid = store.ingest(
            Capture(
                site="lab",
                provider="frigate",
                source_id=event["id"],
                camera="backyard",
                event_id=event["id"],
                observed_at=start,
                start=start,
                end=end,
                has_clip=True,
            ),
            {"source": "test"},
        )
        app.state.upstream.client.close()
        app.state.upstream.client = httpx.Client(transport=httpx.MockTransport(respond))
        assert client.get(f"/api/journal/{oid}/video-track").status_code == 401
        headers = {"X-Perch-Request": "1"}
        assert (
            client.post(
                "/api/session", headers=headers, json={"password": "owner-only"}
            ).status_code
            == 200
        )
        assert client.get("/api/camera/debug/report").status_code == 403
        track = client.get(f"/api/journal/{oid}/video-track").json()
        assert track["duration"] == 10 and track["samples"][0]["offset"] == 2
        assert client.get(f"/api/journal/{oid}/video-track").json() == track
        assert seen.count("/api/timeline") == 1
        assert (
            client.post(
                "/api/session", headers=headers, json={"role": "admin", "password": "admin-only"}
            ).status_code
            == 200
        )
        report = client.get("/api/camera/debug/report").json()
        assert report["recorded_seconds"] == 10
        assert report["event_count"] == 1 and report["recent_events"][0]["observation_id"] == oid
