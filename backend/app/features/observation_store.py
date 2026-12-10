"""Durable observation journal. Raw provider revisions are append-only."""
import hashlib
import json
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel


class Observation(BaseModel):
    id: int
    site: str
    provider: str
    source_id: str
    camera: str
    event_id: str | None
    observed_at: float
    start: float | None
    end: float | None
    provider_species: str | None
    species: str | None
    species_score: float | None
    detection_score: float | None
    model: str | None
    favorite: bool
    corrected: bool
    note: str
    has_frame: bool
    has_clip: bool


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def utc(value):
    date = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if date.tzinfo is None:
        raise ValueError("Provider timestamp must have a timezone")
    return date.timestamp()


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > 1:
                raise RuntimeError("Database newer than this release; restore matching backup")
            if version == 0:
                db.executescript("""
                BEGIN IMMEDIATE;
                CREATE TABLE IF NOT EXISTS observations (
                    id INTEGER PRIMARY KEY, site TEXT NOT NULL, provider TEXT NOT NULL,
                    source_id TEXT NOT NULL, camera TEXT NOT NULL, event_id TEXT,
                    observed_at REAL NOT NULL, start REAL, end REAL,
                    provider_species TEXT, species_score REAL, detection_score REAL,
                    model TEXT, has_frame INTEGER NOT NULL, has_clip INTEGER NOT NULL,
                    favorite INTEGER NOT NULL DEFAULT 0,
                    corrected INTEGER NOT NULL DEFAULT 0, corrected_species TEXT,
                    note TEXT NOT NULL DEFAULT '', hidden INTEGER NOT NULL DEFAULT 0,
                    UNIQUE(site, provider, source_id)
                );
                CREATE INDEX IF NOT EXISTS obs_time ON observations(site, observed_at DESC, id DESC);
                CREATE TABLE IF NOT EXISTS revisions (
                    observation_id INTEGER NOT NULL REFERENCES observations(id),
                    digest TEXT NOT NULL, captured_at REAL NOT NULL, payload TEXT NOT NULL,
                    PRIMARY KEY(observation_id, digest)
                );
                CREATE TABLE IF NOT EXISTS annotations (
                    id INTEGER PRIMARY KEY, observation_id INTEGER NOT NULL REFERENCES observations(id),
                    created_at REAL NOT NULL, payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS sessions (
                    digest TEXT PRIMARY KEY, expires REAL NOT NULL, auth_version TEXT NOT NULL
                );
                PRAGMA user_version=1;
                COMMIT;
                """)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def get_state(self, key, default=None):
        with self.connect() as db:
            row = db.execute("SELECT value FROM state WHERE key=?", (key,)).fetchone()
            return json.loads(row[0]) if row else default

    def set_state(self, key, value):
        with self.connect() as db:
            db.execute("INSERT INTO state VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                       (key, canonical(value)))

    def ingest(self, site, raw, event):
        # Source IDs are stable within one configured site/provider database.
        # No inferred duration or identity when upstream timing is unavailable.
        camera = raw.get("camera_name")
        if not camera or raw.get("id") is None:
            raise ValueError("Missing provider camera or ID")
        at = utc(raw["detection_time"])
        event_id = raw.get("frigate_event")
        if event and (event.get("camera") != camera or event.get("id") != event_id):
            raise ValueError("Frigate event does not match provider observation")
        name = raw.get("common_name") or raw.get("display_name")
        if not name or name.casefold().startswith("unknown"):
            name = None
        start, end = (event.get("start_time"), event.get("end_time")) if event else (None, None)
        if start is not None and end is not None and end < start:
            raise ValueError("Invalid Frigate event interval")
        payload = canonical({"provider": raw, "frigate_event": event})
        digest = hashlib.sha256(payload.encode()).hexdigest()
        fields = (site, "yawamf", str(raw["id"]), camera, event_id, at, start, end,
                  name, raw.get("score"), raw.get("frigate_score"), raw.get("model_id"),
                  bool(event_id and raw.get("has_snapshot")), bool(event_id and raw.get("has_clip")),
                  bool(raw.get("is_hidden")))
        with self.connect() as db:
            db.execute("""
              INSERT INTO observations(site,provider,source_id,camera,event_id,observed_at,start,end,
                provider_species,species_score,detection_score,model,has_frame,has_clip,hidden)
              VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
              ON CONFLICT(site,provider,source_id) DO UPDATE SET
                camera=excluded.camera,event_id=excluded.event_id,observed_at=excluded.observed_at,
                start=COALESCE(excluded.start,observations.start),
                end=COALESCE(excluded.end,observations.end),provider_species=excluded.provider_species,
                species_score=excluded.species_score,detection_score=excluded.detection_score,
                model=excluded.model,has_frame=excluded.has_frame,has_clip=excluded.has_clip,
                hidden=excluded.hidden
            """, fields)
            oid = db.execute("SELECT id FROM observations WHERE site=? AND provider=? AND source_id=?",
                             fields[:3]).fetchone()[0]
            db.execute("INSERT OR IGNORE INTO revisions VALUES (?,?,?,?)",
                       (oid, digest, time.time(), payload))
        return oid

    @staticmethod
    def observation(row):
        value = dict(row)
        value["species"] = value["corrected_species"] if value["corrected"] else value["provider_species"]
        return Observation.model_validate(value)

    def list(self, site, limit=50, before=None, species=None, favorite=False):
        where, values = ["site=?", "hidden=0"], [site]
        if before is not None:
            where.append("id < ?")
            values.append(before)
        if species is not None:
            where.append("(CASE WHEN corrected THEN corrected_species ELSE provider_species END)=?")
            values.append(species)
        if favorite:
            where.append("favorite=1")
        with self.connect() as db:
            rows = db.execute("SELECT * FROM observations WHERE " + " AND ".join(where)
                              + " ORDER BY id DESC LIMIT ?", (*values, limit)).fetchall()
            return [self.observation(row) for row in rows]

    def get(self, site, oid):
        with self.connect() as db:
            row = db.execute("SELECT * FROM observations WHERE site=? AND id=? AND hidden=0",
                             (site, oid)).fetchone()
            return self.observation(row) if row else None

    def edit(self, site, oid, changes):
        with self.connect() as db:
            row = db.execute("SELECT * FROM observations WHERE site=? AND id=? AND hidden=0",
                             (site, oid)).fetchone()
            if not row:
                return None
            updates = dict(changes)
            if "species" in updates:
                updates["corrected"] = True
                updates["corrected_species"] = updates.pop("species")
            if updates.pop("reset_species", False):
                updates["corrected"] = False
                updates["corrected_species"] = None
            if updates:
                db.execute("UPDATE observations SET " + ",".join(f"{k}=?" for k in updates)
                           + " WHERE id=?", (*updates.values(), oid))
                db.execute("INSERT INTO annotations(observation_id,created_at,payload) VALUES (?,?,?)",
                           (oid, time.time(), canonical(changes)))
            return self.observation(db.execute("SELECT * FROM observations WHERE id=?", (oid,)).fetchone())

    def stats(self, site):
        with self.connect() as db:
            rows = db.execute("""
              SELECT CASE WHEN corrected THEN corrected_species ELSE provider_species END AS species,
                     COUNT(*) AS captures FROM observations WHERE site=? AND hidden=0
              GROUP BY species ORDER BY captures DESC
            """, (site,)).fetchall()
            return [dict(row) for row in rows]

    def evidence(self, site, oid):
        if not self.get(site, oid):
            return None
        with self.connect() as db:
            rows = db.execute("SELECT captured_at,digest,payload FROM revisions WHERE observation_id=? ORDER BY captured_at",
                              (oid,)).fetchall()
            edits = db.execute("SELECT created_at,payload FROM annotations WHERE observation_id=? ORDER BY id",
                               (oid,)).fetchall()
            return {"revisions": [{**dict(r), "payload": json.loads(r["payload"])} for r in rows],
                    "annotations": [{**dict(r), "payload": json.loads(r["payload"])} for r in edits]}

    def session(self, token, auth_version, expires=None):
        key = hashlib.sha256(token.encode()).hexdigest()
        with self.connect() as db:
            db.execute("DELETE FROM sessions WHERE expires<=?", (time.time(),))
            if expires is not None:
                db.execute("INSERT INTO sessions VALUES (?,?,?)", (key, expires, auth_version))
                return True
            return bool(db.execute("SELECT 1 FROM sessions WHERE digest=? AND auth_version=?",
                                   (key, auth_version)).fetchone())

    def revoke(self, token):
        with self.connect() as db:
            db.execute("DELETE FROM sessions WHERE digest=?",
                       (hashlib.sha256(token.encode()).hexdigest(),))

    def backup(self, target):
        with self.connect() as src, sqlite3.connect(target) as dest:
            src.backup(dest)


def iso(value):
    return datetime.fromtimestamp(value, timezone.utc).isoformat()
