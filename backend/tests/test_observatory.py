"""Exercise durable provider, owner and media boundaries without network or datasets."""
import base64
import io
import time
import zipfile
from datetime import UTC, datetime

import httpx
from fastapi.testclient import TestClient

from app.features.observation_provider import Settings, Sync, Upstream, coverage
from app.features.observation_store import Capture, Store
from app.features.owner_auth import password_hash
from app.main import app


def sample():
    return {
        "id": 557, "detection_time": "2026-12-10T05:24:11.224623Z",
        "observation_source": "frigate", "camera_name": "backyard",
        "display_name": "Unknown Bird", "score": 0.4, "frigate_score": 0.71,
        "model_id": "mobilenet_v2_birds", "frigate_event": "1796880251.224623-jv0gwf",
        "has_snapshot": True, "has_clip": True, "classification_input": {"is_cropped": True},
    }


def test_provider_pagination_revision_correction_and_backup(tmp_path, monkeypatch):
    monkeypatch.setenv("PERCH_YAWAMF_URL", "http://yawamf:8080")
    monkeypatch.setenv("PERCH_FRIGATE_URL", "http://frigate:5000")
    monkeypatch.setenv("PERCH_YAWAMF_API_KEY", "test-key")
    monkeypatch.setenv("PERCH_SITE", "lab")
    monkeypatch.setenv("PERCH_CAMERA", "backyard")
    monkeypatch.setenv("PERCH_PRESERVE_FRAMES", "false")
    row = sample()
    pages = []

    def respond(request):
        if request.url.host == "yawamf":
            assert request.headers["x-api-key"] == "test-key"
            assert request.url.params["sort"] == "oldest"
            offset = int(request.url.params["offset"])
            pages.append(offset)
            return httpx.Response(200, json=[row] if offset == 0 else [],
                                  headers={"X-Next-Offset": "1"} if offset == 0 else {})
        if request.url.path == "/api/events":
            return httpx.Response(200, json=[])
        assert request.url.path.endswith(row["frigate_event"])
        return httpx.Response(200, json={"id": row["frigate_event"], "camera": "backyard",
                                         "start_time": 1796880251.2, "end_time": 1796880264.0})

    settings = Settings()
    store = Store(tmp_path / "journal.sqlite3")
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        sync = Sync(store, settings, Upstream(settings, client))
        start, end = 1796880200, 1796880300
        sync.run(start, end)
        sync.run(start, end)
        assert pages == [0, 1, 0, 1]
        item, = store.list("lab")
        assert item.species is None and item.end == 1796880264.0
        assert len(store.evidence("lab", item.id)["revisions"]) == 1
        store.edit("lab", item.id, {"species": "Siberian Jay", "favorite": True})
        row["display_name"] = "Canada Jay"
        sync.run(start, end)
        after, = store.list("lab")
        assert after.species == "Siberian Jay" and after.provider_species == "Canada Jay"
        assert after.favorite and after.corrected
        assert len(store.evidence("lab", item.id)["revisions"]) == 2
        assert len(store.evidence("lab", item.id)["annotations"]) == 1
        assert store.list("other-site") == []
        store.preserve(item.id, item.observed_at, "image/jpeg", b"frame-bytes", 1000)
        store.preserve_clip(item.id, b"0123456789", 1000)
        backup = tmp_path / "backup.sqlite3"
        store.backup(backup)
        restored = Store(backup)
        assert restored.get("lab", item.id).preserved_frame
        assert restored.frame(item.id)["data"] == b"frame-bytes"
        assert restored.get("lab", item.id).preserved_clip
        assert b"".join(restored.clip_chunks(item.id, 2, 4)) == b"2345"
        assert restored.get("lab", item.id).species == "Siberian Jay"


def test_owner_http_media_and_access_denial(tmp_path, monkeypatch):
    monkeypatch.setenv("PERCH_STATE_PATH", str(tmp_path / "api.sqlite3"))
    monkeypatch.setenv("PERCH_OWNER_PASSWORD_HASH", password_hash("owner-only"))
    monkeypatch.setenv("PERCH_COOKIE_SECURE", "false")
    monkeypatch.setenv("PERCH_YAWAMF_API_KEY", "")
    monkeypatch.setenv("PERCH_FRIGATE_URL", "http://frigate:5000")
    monkeypatch.setenv("PERCH_SITE", "lab")
    monkeypatch.setenv("PERCH_CAMERA", "backyard")
    headers = {"X-Perch-Request": "1"}
    with TestClient(app) as client:
        store = app.state.store
        item = Capture(site="lab", provider="test", source_id="1", camera="backyard",
                       observed_at=time.time(), provider_species="Jay",
                       event_id="1796880251.224623-jv0gwf")
        oid = store.ingest(item, {"source": "synthetic fixture"})
        store.preserve(oid, item.observed_at, "image/jpeg", b"frame", 100)
        store.preserve_clip(oid, b"0123456789", 100)
        assert client.get("/api/journal").status_code == 401
        window = {"start": item.observed_at - 10, "end": item.observed_at + 10, "buckets": 4}
        assert client.get("/api/home", params=window).status_code == 401
        assert client.get(f"/api/journal/{oid}/frame").status_code == 401
        assert client.get(f"/api/journal/{oid}/snapshot").status_code == 401
        assert client.get(f"/api/journal/{oid}/photo").status_code == 401
        assert client.get("/api/statistics", params={"day": "2026-12-10", "timezone": "UTC"}).status_code == 401
        assert client.get(f"/api/journal/{oid}/clip").status_code == 401
        assert client.post("/api/session", json={"password": "owner-only"}).status_code == 403
        assert client.post("/api/session", headers=headers, json={"password": "wrong"}).status_code == 401
        response = client.post("/api/session", headers=headers, json={"password": "owner-only"})
        assert response.status_code == 200
        assert "HttpOnly" in response.headers["set-cookie"]
        assert client.get("/api/journal").json()["items"][0]["species"] == "Jay"
        day_index = client.get("/api/journal-days", params={"timezone": "UTC", "species": "Jay"})
        assert day_index.status_code == 200 and day_index.json() == [{"day": datetime.fromtimestamp(item.observed_at, UTC).date().isoformat(), "captures": 1}]
        assert client.get("/api/journal-days", params={"timezone": "UTC", "favorite": True}).json() == []
        assert client.patch(f"/api/journal/{oid}", json={"species": None}).status_code == 403
        result = client.patch(f"/api/journal/{oid}", headers=headers, json={"species": None, "favorite": True})
        assert result.status_code == 200
        assert result.json()["species"] is None and result.json()["corrected"]
        summary = client.get("/api/home", params=window)
        assert summary.status_code == 200
        data = summary.json()
        assert data["captures"] == data["favorites"] == 1
        assert data["species"] == 0
        assert sum(data["activity"]) == 1 and len(data["activity"]) == 4
        assert data["recent"][0]["id"] == data["saved"][0]["id"] == oid
        # A user title and chosen photo are separate from species and evidence.
        edit = client.patch(f"/api/journal/{oid}", headers=headers, json={"title": "Breakfast visitor"})
        assert edit.status_code == 200 and edit.json()["title"] == "Breakfast visitor"
        assert edit.json()["species"] is None
        jpeg = b"\xff\xd8\xfffake-jpeg\xff\xd9"
        encoded = base64.b64encode(jpeg).decode()
        body = {"clip_offset": 3.5, "jpeg": encoded, "thumbnail": encoded}
        assert client.post(f"/api/journal/{oid}/photo", json=body).status_code == 403
        assert client.post(f"/api/journal/{oid}/photo", headers=headers, json={**body, "jpeg": "bad!"}).status_code == 400
        selected = client.post(f"/api/journal/{oid}/photo", headers=headers, json=body)
        assert selected.status_code == 200 and selected.json()["photo_version"]
        assert client.get(f"/api/journal/{oid}/photo?thumbnail=true").content == jpeg
        assert store.frame(oid)["data"] == b"frame"
        photo_body = {"source": "clip", "clip_offset": 3.5, "jpeg": encoded, "thumbnail": encoded}
        assert client.post(f"/api/journal/{oid}/gallery", json=photo_body).status_code == 403
        first = client.post(f"/api/journal/{oid}/gallery", headers=headers, json=photo_body)
        assert first.status_code == 200
        pid = first.json()["id"]
        assert client.post(f"/api/journal/{oid}/gallery", headers=headers, json=photo_body).json()["id"] == pid
        second = client.post(f"/api/journal/{oid}/gallery", headers=headers,
                             json={**photo_body, "clip_offset": 7.5})
        assert second.status_code == 200 and second.json()["id"] != pid
        other_id = second.json()["id"]
        assert len(client.get("/api/gallery").json()["items"]) == 2
        assert client.get(f"/api/gallery/{pid}/image").content == jpeg
        assert client.get(f"/api/gallery/{pid}/image?thumbnail=true").content == jpeg
        assert store.gallery_media("other-site", pid) is None
        assert not store.gallery_remove("other-site", pid)
        archive = client.post("/api/gallery/export", headers=headers, json={"ids": [pid, other_id]})
        assert archive.status_code == 200
        with zipfile.ZipFile(io.BytesIO(archive.content)) as zipped:
            assert zipped.read(f"Perch-{pid}.jpg") == jpeg
            assert len(zipped.namelist()) == 2
        assert client.delete(f"/api/gallery/{pid}", headers=headers).status_code == 204
        assert client.get(f"/api/gallery/{pid}/image").status_code == 404
        assert client.get(f"/api/journal/{oid}/photo").content == jpeg
        assert store.evidence("lab", oid)["revisions"][0]["payload"] == {"source": "synthetic fixture"}
        stats = client.get("/api/statistics", params={
            "day": datetime.fromtimestamp(item.observed_at, UTC).date().isoformat(),
            "timezone": "UTC", "days": 7,
        })
        assert stats.status_code == 200
        assert stats.json()["timeline"][0]["title"] == "Breakfast visitor"
        assert sum(sum(d["counts"]) for d in stats.json()["days"]) == 1
        assert sum(stats.json()["profiles"][0]["counts"]) == 1
        assert client.get("/api/home", params={"start": 0, "end": 99999999}).status_code == 400
        def snapshot_response(request):
            assert request.url.path == "/api/events/1796880251.224623-jv0gwf/snapshot.jpg"
            assert dict(request.url.params) == {
                "bbox": "1", "crop": "0", "timestamp": "0", "height": "360", "quality": "85",
            }
            return httpx.Response(200, headers={"Content-Type": "image/jpeg"},
                                  stream=httpx.ByteStream(b"tracked snapshot"))

        app.state.upstream.client.close()
        app.state.upstream.client = httpx.Client(transport=httpx.MockTransport(snapshot_response))
        snapshot = client.get(f"/api/journal/{oid}/snapshot", params={"height": 360})
        assert snapshot.status_code == 200 and snapshot.content == b"tracked snapshot"
        assert client.get(f"/api/journal/{oid}/snapshot", params={"height": 9999}).status_code == 422
        assert client.get("/api/journal/99999/snapshot").status_code == 404
        frame = client.get(f"/api/journal/{oid}/frame")
        assert frame.content == b"frame" and frame.headers["cache-control"] == "no-store"
        clip = client.get(f"/api/journal/{oid}/clip", headers={"Range": "bytes=2-5"})
        assert clip.status_code == 206 and clip.content == b"2345"
        assert clip.headers["content-range"] == "bytes 2-5/10"
        assert client.get(f"/api/journal/{oid}/clip", headers={"Range": "bytes=99-"}).status_code == 416
        assert client.get("/api/journal/99999/frame").status_code == 404
        assert client.get("/api/recording", params={"start": 0, "end": 10000}).status_code == 400
        assert client.delete("/api/session", headers=headers).status_code == 200
        assert client.get("/api/journal").status_code == 401
        assert client.get(f"/api/gallery/{other_id}/image").status_code == 401
        assert client.get("/api/gallery").status_code == 401


def test_coverage_union_and_time_order(tmp_path):
    result = coverage([{"start_time": 0, "end_time": 3}, {"start_time": 2, "end_time": 6},
                       {"start_time": 8, "end_time": 11}], 0, 10)
    assert result["recorded_seconds"] == 8
    assert result["gaps"] == [[6, 8]]
    store = Store(tmp_path / "journal.sqlite3")
    for i, at in enumerate([100, 300, 200]):
        store.ingest(Capture(site="lab", provider="test", source_id=str(i),
                             camera="backyard", observed_at=at), {})
    first, second, third = store.list("lab")
    assert [first.observed_at, second.observed_at, third.observed_at] == [300, 200, 100]
    assert store.list("lab", before=second.id)[0].id == third.id


def test_v1_migration_preserves_original_evidence_and_backup(tmp_path):
    path = tmp_path / "journal.sqlite3"
    store = Store(path)
    oid = store.ingest(Capture(site="lab", provider="test", source_id="1", camera="backyard",
                               observed_at=100, provider_species="Jay"), {"original": True})
    store.preserve(oid, 100, "image/jpeg", b"original", 1000)
    # Reconstruct the actual v1 shape, then exercise the real startup migration.
    with store.connect() as db:
        db.execute("DROP TABLE personal_covers")
        db.execute("DROP TABLE personal_observations")
        db.execute("DROP TABLE personal_sounds")
        db.execute("DROP TABLE sound_annotations")
        db.execute("DROP TABLE sound_revisions")
        db.execute("DROP TABLE sounds")
        db.execute("DROP TABLE gallery_photos")
        db.execute("DROP TABLE chosen_photos")
        db.execute("ALTER TABLE observations DROP COLUMN title")
        db.execute("DROP INDEX obs_event")
        db.execute("DROP TABLE review_frames")
        db.execute("DROP TABLE classification_jobs")
        db.execute("ALTER TABLE observations DROP COLUMN review_status")
        db.execute("PRAGMA user_version=1")
    migrated = Store(path)
    assert migrated.get("lab", oid).title is None
    migrated.edit("lab", oid, {"title": "Morning jay"})
    migrated.choose_photo("lab", oid, 1.5, b"new", b"thumb", 1000)
    assert migrated.frame(oid)["data"] == b"original"
    assert migrated.chosen_photo(oid, True) == b"thumb"
    assert migrated.evidence("lab", oid)["revisions"][0]["payload"] == {"original": True}
    backup = tmp_path / "backup.sqlite3"
    migrated.backup(backup)
    from app.features.observation_admin import validate
    validate(backup)
    restored = Store(backup)
    assert restored.get("lab", oid).title == "Morning jay"
    assert restored.chosen_photo(oid) == b"new"


def test_v2_gallery_migration_and_budget(tmp_path):
    path = tmp_path / "journal.sqlite3"
    store = Store(path)
    oid = store.ingest(Capture(site="lab", provider="test", source_id="1", camera="backyard",
                               observed_at=100), {"original": True})
    store.choose_photo("lab", oid, 1.5, b"cover", b"thumb", 100)
    with store.connect() as db:
        db.execute("DROP TABLE personal_covers")
        db.execute("DROP TABLE personal_observations")
        db.execute("DROP TABLE personal_sounds")
        db.execute("DROP TABLE sound_annotations")
        db.execute("DROP TABLE sound_revisions")
        db.execute("DROP TABLE sounds")
        db.execute("DROP TABLE gallery_photos")
        db.execute("DROP INDEX obs_event")
        db.execute("DROP TABLE review_frames")
        db.execute("DROP TABLE classification_jobs")
        db.execute("ALTER TABLE observations DROP COLUMN review_status")
        db.execute("PRAGMA user_version=2")
    migrated = Store(path)
    assert migrated.chosen_photo(oid) == b"cover"
    photo = migrated.gallery_save("lab", oid, "clip:2000", 2.0, "image/jpeg", b"frame", b"thumb", 100)
    assert migrated.gallery_media("lab", photo["id"])["data"] == b"frame"
    import pytest
    with pytest.raises(ValueError, match="budget"):
        migrated.gallery_save("lab", oid, "clip:3000", 3.0, "image/jpeg", b"frame", b"thumb", 20)
    target = tmp_path / "backup.sqlite3"
    migrated.backup(target)
    from app.features.observation_admin import validate
    validate(target)
    assert Store(target).gallery_media("lab", photo["id"])["data"] == b"frame"


def test_event_vod_is_private_and_rewrites_only_scoped_media(tmp_path, monkeypatch):
    monkeypatch.setenv("PERCH_STATE_PATH", str(tmp_path / "vod.sqlite3"))
    monkeypatch.setenv("PERCH_OWNER_PASSWORD_HASH", password_hash("owner-only"))
    monkeypatch.setenv("PERCH_COOKIE_SECURE", "false")
    monkeypatch.setenv("PERCH_YAWAMF_API_KEY", "")
    monkeypatch.setenv("PERCH_FRIGATE_URL", "http://frigate:5000")
    monkeypatch.setenv("PERCH_SITE", "lab")
    monkeypatch.setenv("PERCH_CAMERA", "backyard")
    event_id = "1796880251.224623-vod"
    prefix = f"/vod/event/{event_id}/"
    with TestClient(app) as client:
        oid = app.state.store.ingest(Capture(site="lab", provider="test", source_id="vod",
            camera="backyard", event_id=event_id, observed_at=time.time(), has_clip=True), {})
        path = f"/api/journal/{oid}/vod/"
        assert client.get(path + "index.m3u8").status_code == 401
        assert client.post("/api/session", headers={"X-Perch-Request": "1"},
                           json={"password": "owner-only"}).status_code == 200
        requests = []

        def respond(request):
            requests.append(request.url.path)
            assert request.url.host == "frigate"
            if request.url.path == prefix + "index.m3u8":
                playlist = ("#EXTM3U\n#EXT-X-VERSION:6\n"
                            f'#EXT-X-MAP:URI="http://frigate:5000{prefix}init-v1.mp4"\n'
                            f"#EXTINF:2,\n{prefix}seg-1-v1.m4s\n#EXT-X-ENDLIST\n")
                return httpx.Response(200, stream=httpx.ByteStream(playlist.encode()))
            if request.url.path == prefix + "bad.m3u8":
                return httpx.Response(200, stream=httpx.ByteStream(b"#EXTM3U\n../other/secret.m4s\n"))
            assert request.url.path == prefix + "seg-1-v1.m4s"
            assert request.headers["range"] == "bytes=1-3"
            return httpx.Response(206, headers={"Content-Type": "video/iso.segment",
                "Content-Range": "bytes 1-3/5", "Content-Length": "3"},
                stream=httpx.ByteStream(b"123"))

        app.state.upstream.client.close()
        app.state.upstream.client = httpx.Client(transport=httpx.MockTransport(respond))
        playlist = client.get(path + "index.m3u8")
        assert playlist.status_code == 200
        assert playlist.headers["content-type"].startswith("application/vnd.apple.mpegurl")
        assert playlist.headers["cache-control"] == "no-store"
        assert 'URI="init-v1.mp4"' in playlist.text
        assert "\nseg-1-v1.m4s\n" in playlist.text
        assert "frigate:5000" not in playlist.text
        segment = client.get(path + "seg-1-v1.m4s", headers={"Range": "bytes=1-3"})
        assert segment.status_code == 206 and segment.content == b"123"
        assert segment.headers["content-range"] == "bytes 1-3/5"
        assert client.get(path + "bad.m3u8").status_code == 502
        assert client.get(path + "arbitrary.json").status_code == 404
        assert client.get("/api/journal/99999/vod/index.m3u8").status_code == 404
        assert len(requests) == 3


def test_native_live_hls_scoped_session(tmp_path, monkeypatch):
    monkeypatch.setenv("PERCH_STATE_PATH", str(tmp_path / "live.sqlite3"))
    monkeypatch.setenv("PERCH_OWNER_PASSWORD_HASH", password_hash("owner-only"))
    monkeypatch.setenv("PERCH_COOKIE_SECURE", "false")
    monkeypatch.setenv("PERCH_GUEST_PASSWORD_HASH", password_hash("guest-only"))
    monkeypatch.setenv("PERCH_YAWAMF_API_KEY", "")
    monkeypatch.setenv("PERCH_GO2RTC_URL", "http://go2rtc:1984")
    monkeypatch.setenv("PERCH_CAMERA", "backyard")
    with TestClient(app) as client:
        assert client.get("/api/live-qualities").status_code == 401
        assert client.get("/api/live-hls/stream.m3u8").status_code == 401
        assert client.post("/api/session", headers={"X-Perch-Request": "1"},
                           json={"password": "owner-only"}).status_code == 200
        seen = []

        def respond(request):
            seen.append(request.url.path)
            assert request.url.host == "go2rtc"
            if request.url.path == "/api/stream.m3u8":
                assert request.url.params["src"] == "backyard"
                return httpx.Response(200, stream=httpx.ByteStream(
                    b'#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=192000,CODECS="avc1.640029,mp4a.40.2"\nhls/playlist.m3u8?id=AbCd1234'))
            assert request.url.params["id"] == "AbCd1234"
            if request.url.path == "/api/hls/playlist.m3u8":
                return httpx.Response(200, stream=httpx.ByteStream(
                    b'#EXTM3U\n#EXT-X-MAP:URI="init.mp4?id=AbCd1234"\n#EXTINF:0.5,\nsegment.m4s?id=AbCd1234&n=1'))
            assert request.url.path == "/api/hls/segment.m4s"
            assert request.url.params["id"] == "AbCd1234"
            if seen.count(request.url.path) == 1:
                # A valid session can wait longer than go2rtc's first keyframe timeout.
                return httpx.Response(404)
            return httpx.Response(200, stream=httpx.ByteStream(b"media"))

        app.state.upstream.client.close()
        app.state.upstream.client = httpx.Client(transport=httpx.MockTransport(respond))
        assert client.get("/api/live-qualities").json() == ["original"]
        assert client.get("/api/live-hls/stream.m3u8?quality=sd").status_code == 404
        assert client.get("/api/live-hls/hls/segment.m4s?id=Other123&n=1").status_code == 404
        master = client.get("/api/live-hls/stream.m3u8")
        assert master.status_code == 200
        assert "/api/live-hls/hls/playlist.m3u8?id=AbCd1234" in master.text
        playlist = client.get("/api/live-hls/hls/playlist.m3u8?id=AbCd1234")
        assert playlist.status_code == 200
        assert 'URI="/api/live-hls/hls/init.mp4?id=AbCd1234"' in playlist.text
        assert "/api/live-hls/hls/segment.m4s?id=AbCd1234&n=1" in playlist.text
        assert client.get("/api/live-hls/hls/segment.m4s?id=AbCd1234&n=1").content == b"media"
        assert client.get("/api/live-hls/hls/config.json?id=AbCd1234").status_code == 404
        assert len(seen) == 4
        assert client.post("/api/session", headers={"X-Perch-Request": "1"},
                           json={"role": "guest", "password": "guest-only"}).status_code == 200
        assert client.get("/api/live-hls/hls/segment.m4s?id=AbCd1234&n=1").status_code == 404
        assert client.get("/api/camera/debug/health").status_code == 403
        assert client.get("/api/camera/debug/report").status_code == 403
        assert client.get("/api/camera/lens").status_code == 403
        assert len(seen) == 4
        # A separate guest playlist must negotiate video only and reject audio
        # even if a misbehaving upstream supplies it.
        import struct

        def box(kind, payload):
            return struct.pack(">I4s", 8 + len(payload), kind) + payload

        def track(kind, number):
            return box(b"trak", box(b"tkhd", b"\0" * 12 + struct.pack(">I", number))
                       + box(b"mdia", box(b"hdlr", b"\0" * 8 + kind)))

        video_init = box(b"moov", track(b"vide", 1))
        audio_init = box(b"moov", track(b"vide", 1) + track(b"soun", 2))
        video_segment = box(b"moof", box(b"traf", box(b"tfhd", b"\0" * 4 + struct.pack(">I", 1)))) + box(b"mdat", b"video")
        current_init = [video_init]

        def guest_response(request):
            if request.url.path == "/api/stream.m3u8":
                assert "mp4" not in request.url.params
                assert request.url.params["video"] == "h264,h265"
                return httpx.Response(200, content=b'#EXTM3U\nhls/playlist.m3u8?id=Guest123')
            if request.url.path.endswith("init.mp4"):
                return httpx.Response(200, content=current_init[0])
            return httpx.Response(200, content=video_segment)

        app.state.upstream.client.close()
        app.state.upstream.client = httpx.Client(transport=httpx.MockTransport(guest_response))
        assert client.get("/api/live-hls/stream.m3u8").status_code == 200
        assert client.get("/api/live-hls/hls/init.mp4?id=Guest123").content == video_init
        assert client.get("/api/live-hls/hls/segment.m4s?id=Guest123&n=1").content == video_segment
        current_init[0] = audio_init
        assert client.get("/api/live-hls/hls/init.mp4?id=Guest123").status_code == 502



def test_frigate_abstention_then_classification_preserves_review(tmp_path, monkeypatch):
    monkeypatch.setenv("PERCH_FRIGATE_URL", "http://frigate:5000")
    monkeypatch.setenv("PERCH_YAWAMF_URL", "http://yawamf:8080")
    monkeypatch.setenv("PERCH_YAWAMF_API_KEY", "test-key")
    monkeypatch.setenv("PERCH_IMPORT_FROM", "2026-12-10T05:23:00Z")
    raw = sample()
    event = {"id": raw["frigate_event"], "camera": "backyard", "label": "bird",
             "start_time": 1796880251.2, "end_time": 1796880264.0, "has_snapshot": True,
             "has_clip": True, "data": {"top_score": .71}}
    classified = []
    settings = Settings()
    store = Store(tmp_path / "journal.sqlite3")

    def respond(request):
        if request.url.host == "yawamf":
            return httpx.Response(200, json=classified)
        if request.url.path == "/api/events":
            return httpx.Response(200, json=[event, {**event, "id": "1796880250-false", "false_positive": True}])
        return httpx.Response(200, json=event)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        sync = Sync(store, settings, Upstream(settings, client))
        sync.run(1796880200, 1796880300)
        candidate, = store.list("lab")
        assert candidate.provider == "frigate" and candidate.species is None
        store.edit("lab", candidate.id, {"species": "Black-capped Chickadee", "review_status": "corrected", "favorite": True})
        classified.append({**raw, "display_name": "Carolina Chickadee"})
        sync.run(1796880200, 1796880300)
        reviewed, = store.list("lab")
        assert reviewed.id == candidate.id and reviewed.corrected and reviewed.favorite
        assert reviewed.species == "Black-capped Chickadee"
        assert reviewed.provider_species == "Carolina Chickadee"
        assert store.evidence("lab", reviewed.id)["annotations"][0]["payload"]["actor"] == "owner"
        store.edit("lab", reviewed.id, {"species": None, "review_status": "not_a_bird"})
        assert store.stats("lab") == []
        assert store.list("lab", account="guest") == []
        assert store.get("lab", reviewed.id).review_status == "not_a_bird"


def test_native_lens_commands_use_reported_range_and_fixed_channel():
    from app.features.camera import Lens, LensChange

    calls = []
    position = 10

    def respond(request):
        nonlocal position
        import json
        body = json.loads(request.content)[0]
        cmd = body["cmd"]
        calls.append(cmd)
        value = {}
        bounds = {}
        if cmd == "Login":
            value = {"Token": {"name": "token"}}
        elif cmd == "GetZoomFocus":
            value = {"ZoomFocus": {"zoom": {"pos": position}, "focus": {"pos": 20}}}
            bounds = {"ZoomFocus": {"zoom": {"pos": {"min": 0, "max": 40}},
                                    "focus": {"pos": {"min": 0, "max": 100}}}}
        elif cmd == "GetAutoFocus":
            value = {"AutoFocus": {"disable": 0}}
        elif cmd == "StartZoomFocus":
            assert body["param"]["ZoomFocus"] == {"channel": 0, "op": "ZoomPos", "pos": 25}
            position = 25
        return httpx.Response(200, json=[{"cmd": cmd, "code": 0, "value": value, "range": bounds}])

    import pytest
    from fastapi import HTTPException
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        lens = Lens(client, "https://camera", "user", "private")
        lens.login()
        assert lens.state().zoom.position == 10
        assert lens.apply(LensChange(control="zoom", position=25)).zoom.position == 25
        with pytest.raises(HTTPException):
            lens.apply(LensChange(control="zoom", position=100))
        with pytest.raises(HTTPException):
            lens.apply(LensChange(control="focus", position=25))
        assert calls.count("StartZoomFocus") == 1
