"""Account boundaries, including upgrading existing owner data."""
import base64
import hashlib
import time

from fastapi.testclient import TestClient

from app.features.observation_admin import validate
from app.features.observation_provider import Settings
from app.features.observation_store import Capture, Store
from app.features.owner_auth import COOKIE, Auth, password_hash
from app.main import app


def test_existing_owner_and_new_accounts_are_isolated(tmp_path, monkeypatch):
    path = tmp_path / "perch.sqlite3"
    owner_hash = password_hash("owner-only")
    monkeypatch.setenv("PERCH_STATE_PATH", str(path))
    monkeypatch.setenv("PERCH_OWNER_PASSWORD_HASH", owner_hash)
    monkeypatch.setenv("PERCH_ADMIN_PASSWORD_HASH", password_hash("admin-only"))
    monkeypatch.setenv("PERCH_GUEST_PASSWORD_HASH", password_hash("guest-only"))
    monkeypatch.setenv("PERCH_COOKIE_SECURE", "false")
    monkeypatch.setenv("PERCH_REPLAY_PROFILE", "")
    monkeypatch.setenv("PERCH_SITE", "lab")
    monkeypatch.setenv("PERCH_CAMERA", "backyard")
    monkeypatch.setenv("PERCH_YAWAMF_API_KEY", "")
    monkeypatch.setenv("PERCH_GO2RTC_URL", "")
    store = Store(path)
    oid = store.ingest(Capture(site="lab", provider="test", source_id="1", camera="backyard",
                               observed_at=1000, start=998, end=1002, has_clip=True,
                               provider_species="Jay"), {"original": True})
    store.edit("lab", oid, {"title": "Dad title", "note": "Dad private note", "favorite": True})
    store.choose_photo("lab", oid, 1, b"dad-cover", b"thumb", 10000, "clip")
    owner_photo = store.gallery_save("lab", oid, "clip:1000", 1, "image/jpeg",
                                     b"dad-photo", b"thumb", 10000)["id"]
    with store.connect() as db:
        db.execute("""INSERT INTO sounds(site,provider_id,source,observed_at,provider_species,
            scientific_name,confidence,model,clip_name,favorite,audio)
            VALUES ('lab',1,'camera',1000,'Jay','Jay',0.9,'test','clip',1,?)""", (b"fLaC",))
        # Reconstruct the v4 schema (gallery IDs and media must survive).
        db.executescript("""
            DROP TABLE personal_covers;
            DROP TABLE personal_observations;
            DROP TABLE personal_sounds;
            ALTER TABLE gallery_photos RENAME TO gallery_new;
            CREATE TABLE gallery_photos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                observation_id INTEGER NOT NULL REFERENCES observations(id),
                digest TEXT NOT NULL, source_key TEXT NOT NULL, clip_offset REAL,
                saved_at REAL NOT NULL, media_type TEXT NOT NULL, data BLOB NOT NULL,
                thumbnail BLOB NOT NULL, UNIQUE(observation_id, source_key)
            );
            INSERT INTO gallery_photos SELECT id,observation_id,digest,source_key,clip_offset,
                saved_at,media_type,data,thumbnail FROM gallery_new;
            DROP TABLE gallery_new;
            CREATE INDEX gallery_observation ON gallery_photos(observation_id);
            DROP INDEX obs_event;
            DROP TABLE review_frames;
            DROP TABLE classification_jobs;
            ALTER TABLE observations DROP COLUMN review_status;
            PRAGMA user_version=4;
        """)
    # A previously issued owner cookie still authenticates after the upgrade.
    store.session("legacy-session", hashlib.sha256(owner_hash.encode()).hexdigest(), time.time()+600)
    headers = {"X-Perch-Request": "1"}
    base = f"/api/journal/{oid}"
    window = {"start": 990, "end": 1010, "buckets": 4}
    date_query = {"timezone": "UTC", "favorite": True}
    jpeg = base64.b64encode(b"\xff\xd8\xffadmin\xff\xd9").decode()
    with TestClient(app) as client:
        client.cookies.set(COOKIE, "legacy-session")
        assert client.get("/api/session").json()["role"] == "owner"
        assert client.get(base).json()["note"] == "Dad private note"
        assert client.get(base+"/photo").content == b"dad-cover"
        assert client.get(f"/api/gallery/{owner_photo}/image").content == b"dad-photo"

        def login(account, password):
            result = client.post("/api/session", headers=headers,
                                 json={"role": account, "password": password})
            assert result.status_code == 200, result.text
            assert result.json()["role"] == account

        client.cookies.clear()
        login("admin", "admin-only")
        assert client.get(base).json()["title"] is None
        assert client.get(base).json()["note"] == ""
        assert client.get(base).json()["favorite"] is False
        assert client.get(base+"/photo").status_code == 404
        assert client.get(f"/api/gallery/{owner_photo}/image").status_code == 404
        assert client.delete(f"/api/gallery/{owner_photo}", headers=headers).status_code == 404
        assert client.post("/api/gallery/export", headers=headers,
                           json={"ids": [owner_photo]}).status_code == 404
        assert client.get("/api/sounds?favorite=true").json()["items"] == []
        assert client.get("/api/sounds/days?favorite=true&timezone=UTC").json()["days"] == []
        assert client.get(base+"/evidence").json()["annotations"] == []
        assert client.patch(base, headers=headers, json={"title":"Admin title","note":"Admin note",
                                                         "favorite":True}).status_code == 200
        assert client.get("/api/home", params=window).json()["favorites"] == 1
        assert client.get("/api/journal-days", params=date_query).json()
        assert client.get("/api/journal?favorite=true").json()["items"][0]["title"] == "Admin title"
        assert client.patch("/api/sounds/1", headers=headers, json={"favorite":True}).status_code == 200
        assert client.get("/api/sounds?favorite=true").json()["items"][0]["favorite"]
        assert client.get("/api/sounds/days?favorite=true&timezone=UTC").json()["days"] == [{"day": "1970-01-01", "detections": 1}]
        cover = {"jpeg":jpeg,"thumbnail":jpeg,"clip_offset":1,"source":"clip"}
        assert client.post(base+"/photo", headers=headers, json=cover).status_code == 200
        admin = client.post(base+"/gallery", headers=headers, json={**cover, "source":"clip"})
        assert admin.status_code == 200, admin.text
        admin_photo = admin.json()["id"]
        assert admin_photo != owner_photo
        assert client.get("/api/gallery").json()["items"][0]["id"] == admin_photo

        login("guest", "guest-only")
        row = client.get(base).json()
        assert (row["title"],row["note"],row["favorite"],row["photo_version"]) == (None,"",False,None)
        assert client.get("/api/home", params=window).json()["favorites"] == 0
        assert client.get("/api/home", params=window).json()["saved"] == []
        assert client.get("/api/journal?favorite=true").json()["items"] == []
        assert client.get("/api/journal-days", params=date_query).json() == []
        assert client.get("/api/sounds?favorite=true").json()["items"] == []
        assert client.get("/api/sounds/days?favorite=true&timezone=UTC").json()["days"] == []
        assert not client.get("/api/sounds").json()["items"][0]["favorite"]
        assert client.get("/api/statistics", params={"day":"1970-01-01","timezone":"UTC"}).json()["timeline"][0]["title"] is None
        for url in ("/api/gallery", f"/api/gallery/{owner_photo}/image",
                    f"/api/gallery/{admin_photo}/image", base+"/photo", base+"/evidence",
                    "/api/status", "/api/recording?start=990&end=1000"):
            assert client.get(url).status_code == 403, url
        for url, body in ((base, {"favorite":False}), ("/api/sounds/1", {"favorite":False})):
            assert client.patch(url, headers=headers, json=body).status_code == 403
        assert client.post(base+"/photo", headers=headers, json=cover).status_code == 403
        assert client.post(base+"/gallery", headers=headers, json=cover).status_code == 403
        assert client.delete(f"/api/gallery/{owner_photo}", headers=headers).status_code == 403
        assert client.get("/api/sounds/1/audio").content == b"fLaC"
        # Rotating only the guest password invalidates the existing guest session.
        monkeypatch.setenv("PERCH_GUEST_PASSWORD_HASH", password_hash("new-guest-only"))
        app.state.auth = Auth(app.state.store, Settings())
        assert client.get("/api/session").json()["authenticated"] is False
        login("owner", "owner-only")
        row = client.get(base).json()
        assert row["title"] == "Dad title" and row["note"] == "Dad private note" and row["favorite"]
        assert client.get(base+"/photo").content == b"dad-cover"
        assert client.get("/api/gallery").json()["items"][0]["id"] == owner_photo
        assert client.get(f"/api/gallery/{admin_photo}/image").status_code == 404
        assert client.get("/api/sounds?favorite=true").json()["items"][0]["favorite"]
        assert client.get("/api/sounds/days?favorite=true&timezone=UTC").json()["days"] == [{"day": "1970-01-01", "detections": 1}]
        validate(path)

        monkeypatch.setenv("PERCH_REPLAY_PROFILE", "restricted-test")
        # The running API retains its startup settings independently of Auth.
        monkeypatch.setattr(app.state.settings, "replay_profile", "restricted-test")
        app.state.auth = Auth(app.state.store, Settings())
        assert "guest" in client.get("/api/session").json()["accounts"]
        for username, password, expected in (
            ("Dad", "owner-only", "owner"),
            (" ADMIN ", "admin-only", "admin"),
            ("guest", "new-guest-only", "guest"),
        ):
            response = client.post("/api/session", headers=headers,
                                   json={"username":username,"password":password})
            assert response.status_code == 200
            assert response.json()["role"] == expected
            assert not response.json()["sharing_allowed"]
        assert client.get("/api/gallery").status_code == 403
        assert client.post("/api/session", headers=headers,
                           json={"username":"guest","password":"owner-only"}).status_code == 401
        assert client.post("/api/session", headers=headers,
                           json={"username":"unknown","password":"owner-only"}).status_code == 401
