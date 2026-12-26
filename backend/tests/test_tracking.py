from app.features.tracking import map_track, normalize_track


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


def test_context_mapping_uses_actual_clip_origin_and_skips_missing_footage():
    event = {
        "id": "100-a", "camera": "backyard", "label": "bird",
        "start_time": 100, "end_time": 110,
        "data": {"snapshot_frame_time": 104, "box": [.2, .2, .2, .2],
                 "path_data": [[[.3, .3], 104], [[.4, .3], 105], [[.5, .3], 106]]},
    }
    raw = normalize_track(event, [])
    assert raw.samples[0].offset == 4 and not raw.samples[0].estimated
    assert raw.samples[1].estimated
    # Initial clip is trimmed from the nominal requested pre-roll; the gap
    # between segments is absent from media time, not a reason to lose all boxes.
    manifest = {"durations": [5000, 5000], "sequences": [{"clips": [
        {"path": "/media/frigate/recordings/1970-01-01/00/backyard/01.38.mp4", "clipFrom": 1000},
        {"path": "/media/frigate/recordings/1970-01-01/00/backyard/01.45.mp4"}
    ]}]}
    recordings = [{"id": "98.0-one", "start_time": 98, "end_time": 104},
                  {"id": "105.0-two", "start_time": 105, "end_time": 110}]
    mapped = map_track(raw, recordings, manifest, "backyard")
    assert mapped.duration == 10
    assert [s.offset for s in mapped.samples] == [5, 6]
    assert all(s.estimated for s in mapped.samples)
    assert map_track(raw, recordings[:1], manifest, "backyard").reason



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
            return httpx.Response(200, json=[{"path": "segment", "start_time": start-5, "end_time": end+3}])
        if path.startswith("/api/vod/backyard/start/"):
            assert path == f"/api/vod/backyard/start/{start-5:.6f}/end/{end+3:.6f}"
            return httpx.Response(200, json={"durations": [18000], "sequences": [{"clips": [{"path": "segment"}]}]})
        if path.startswith("/vod/backyard/start/"):
            assert path == f"/vod/backyard/start/{start-5:.6f}/end/{end+3:.6f}/index.m3u8"
            return httpx.Response(200, text="#EXTM3U\n#EXTINF:18,\nseg-1.m4s\n#EXT-X-ENDLIST\n")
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
        assert track["duration"] == 18 and track["samples"][0]["offset"] == 7
        assert client.get(f"/api/journal/{oid}/vod/index.m3u8").status_code == 200
        assert client.get(f"/api/journal/{oid}/video-track").json() == track
        assert seen.count("/api/timeline") == 1
        assert (
            client.post(
                "/api/session", headers=headers, json={"role": "admin", "password": "admin-only"}
            ).status_code
            == 200
        )
        report = client.get("/api/camera/debug/report").json()
        assert report["recorded_seconds"] == 18
        assert report["event_count"] == 1 and report["recent_events"][0]["observation_id"] == oid
