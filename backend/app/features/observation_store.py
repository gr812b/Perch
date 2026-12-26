"""Durable observation journal. Raw provider revisions are append-only."""
import hashlib
import json
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel


class Capture(BaseModel):
    site: str
    provider: str
    source_id: str
    camera: str
    event_id: str | None = None
    observed_at: float
    start: float | None = None
    end: float | None = None
    provider_species: str | None = None
    species_score: float | None = None
    detection_score: float | None = None
    model: str | None = None
    has_frame: bool = False
    has_clip: bool = False
    hidden: bool = False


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
    preserved_frame: bool = False
    preserved_clip: bool = False
    preserved_context: bool = False
    title: str | None = None
    photo_version: str | None = None
    photo_offset: float | None = None
    photo_source: str | None = None
    review_status: Literal["unreviewed", "confirmed", "corrected", "needs_review", "not_a_bird"] = "unreviewed"


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def utc(value):
    date = datetime.fromisoformat(value)
    if date.tzinfo is None:
        raise ValueError("Provider timestamp must have a timezone")
    return date.timestamp()


class Store:
    def __init__(self, path, *, migrate=True):
        self.path = Path(path)
        if not migrate:
            with self.connect() as db:
                if db.execute("PRAGMA user_version").fetchone()[0] != 7:
                    raise RuntimeError("Classifier requires the matching API schema")
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > 7:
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
                CREATE TABLE IF NOT EXISTS frames (
                    observation_id INTEGER PRIMARY KEY REFERENCES observations(id),
                    requested_at REAL NOT NULL, captured_at REAL NOT NULL,
                    digest TEXT NOT NULL, media_type TEXT NOT NULL, data BLOB NOT NULL
                );
                CREATE TABLE IF NOT EXISTS clips (
                    observation_id INTEGER PRIMARY KEY REFERENCES observations(id),
                    captured_at REAL NOT NULL, digest TEXT NOT NULL, data BLOB NOT NULL
                );
                CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS sessions (
                    digest TEXT PRIMARY KEY, expires REAL NOT NULL, auth_version TEXT NOT NULL
                );
                PRAGMA user_version=1;
                COMMIT;
                """)
            if version < 2:
                db.executescript("""
                BEGIN IMMEDIATE;
                ALTER TABLE observations ADD COLUMN title TEXT;
                CREATE TABLE chosen_photos (
                    observation_id INTEGER PRIMARY KEY REFERENCES observations(id),
                    clip_offset REAL NOT NULL, selected_at REAL NOT NULL,
                    digest TEXT NOT NULL, data BLOB NOT NULL, thumbnail BLOB NOT NULL
                );
                PRAGMA user_version=2;
                COMMIT;
                """)

            if version < 3:
                db.executescript("""
                BEGIN IMMEDIATE;
                CREATE TABLE gallery_photos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    observation_id INTEGER NOT NULL REFERENCES observations(id),
                    digest TEXT NOT NULL, source_key TEXT NOT NULL,
                    clip_offset REAL, saved_at REAL NOT NULL,
                    media_type TEXT NOT NULL, data BLOB NOT NULL, thumbnail BLOB NOT NULL,
                    UNIQUE(observation_id, source_key)
                );
                CREATE INDEX gallery_observation ON gallery_photos(observation_id);
                PRAGMA user_version=3;
                COMMIT;
                """)

            if version < 4:
                db.executescript("""
                BEGIN IMMEDIATE;
                CREATE TABLE sounds (
                    id INTEGER PRIMARY KEY, site TEXT NOT NULL, provider_id INTEGER NOT NULL,
                    source TEXT NOT NULL, observed_at REAL NOT NULL, start REAL, end REAL,
                    provider_species TEXT NOT NULL, scientific_name TEXT NOT NULL,
                    confidence REAL NOT NULL, model TEXT NOT NULL, clip_name TEXT NOT NULL,
                    corrected_species TEXT, favorite INTEGER NOT NULL DEFAULT 0,
                    audio BLOB, spectrogram BLOB,
                    UNIQUE(site,source,provider_id,observed_at)
                );
                CREATE INDEX sounds_time ON sounds(site,observed_at DESC,id DESC);
                CREATE TABLE sound_revisions (
                    sound_id INTEGER NOT NULL REFERENCES sounds(id),
                    digest TEXT NOT NULL, captured_at REAL NOT NULL, payload TEXT NOT NULL,
                    PRIMARY KEY(sound_id,digest)
                );
                CREATE TABLE sound_annotations (
                    id INTEGER PRIMARY KEY, sound_id INTEGER NOT NULL REFERENCES sounds(id),
                    created_at REAL NOT NULL, payload TEXT NOT NULL
                );
                PRAGMA user_version=4;
                COMMIT;
                """)

            if version < 5:
                db.executescript("""
                BEGIN IMMEDIATE;
                CREATE TABLE IF NOT EXISTS personal_observations (
                    account TEXT NOT NULL, observation_id INTEGER NOT NULL REFERENCES observations(id),
                    favorite INTEGER NOT NULL DEFAULT 0, note TEXT NOT NULL DEFAULT '', title TEXT,
                    PRIMARY KEY(account, observation_id)
                );
                CREATE TABLE IF NOT EXISTS personal_covers (
                    account TEXT NOT NULL, observation_id INTEGER NOT NULL REFERENCES observations(id),
                    clip_offset REAL NOT NULL, selected_at REAL NOT NULL, digest TEXT NOT NULL,
                    data BLOB NOT NULL, thumbnail BLOB NOT NULL, source TEXT,
                    PRIMARY KEY(account, observation_id)
                );
                CREATE TABLE IF NOT EXISTS personal_sounds (
                    account TEXT NOT NULL, sound_id INTEGER NOT NULL REFERENCES sounds(id),
                    favorite INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(account, sound_id)
                );
                ALTER TABLE gallery_photos RENAME TO gallery_photos_legacy;
                CREATE TABLE gallery_photos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    observation_id INTEGER NOT NULL REFERENCES observations(id),
                    digest TEXT NOT NULL, source_key TEXT NOT NULL,
                    clip_offset REAL, saved_at REAL NOT NULL,
                    media_type TEXT NOT NULL, data BLOB NOT NULL, thumbnail BLOB NOT NULL,
                    account TEXT NOT NULL DEFAULT 'owner',
                    UNIQUE(account, observation_id, source_key)
                );
                INSERT INTO gallery_photos(id,observation_id,digest,source_key,clip_offset,saved_at,media_type,data,thumbnail)
                    SELECT id,observation_id,digest,source_key,clip_offset,saved_at,media_type,data,thumbnail
                    FROM gallery_photos_legacy;
                DROP TABLE gallery_photos_legacy;
                CREATE INDEX gallery_observation ON gallery_photos(account, observation_id);
                PRAGMA user_version=5;
                COMMIT;
                """)

            if version < 6:
                db.executescript("""
                BEGIN IMMEDIATE;
                ALTER TABLE observations ADD COLUMN review_status TEXT NOT NULL DEFAULT 'unreviewed';
                UPDATE observations SET review_status='corrected' WHERE corrected=1 AND corrected_species IS NOT NULL;
                CREATE TABLE review_frames (
                    observation_id INTEGER PRIMARY KEY REFERENCES observations(id),
                    captured_at REAL NOT NULL, digest TEXT NOT NULL, data BLOB NOT NULL
                );
                CREATE INDEX IF NOT EXISTS obs_event ON observations(site,camera,event_id);
                PRAGMA user_version=6;
                COMMIT;
                """)

            if version < 7:
                db.executescript("""
                BEGIN IMMEDIATE;
                CREATE TABLE classification_jobs (
                    observation_id INTEGER NOT NULL REFERENCES observations(id),
                    run_key TEXT NOT NULL, status TEXT NOT NULL,
                    attempts INTEGER NOT NULL, due REAL NOT NULL,
                    lease TEXT, result TEXT, published_at REAL, updated_at REAL NOT NULL,
                    PRIMARY KEY(observation_id,run_key)
                );
                CREATE INDEX classification_due ON classification_jobs(run_key,status,due);
                PRAGMA user_version=7;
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

    def ingest(self, capture: Capture, evidence):
        if capture.start is not None and capture.end is not None and capture.end < capture.start:
            raise ValueError("Invalid event interval")
        payload = canonical(evidence)
        digest = hashlib.sha256(payload.encode()).hexdigest()
        fields = (capture.site, capture.provider, capture.source_id, capture.camera, capture.event_id,
                  capture.observed_at, capture.start, capture.end, capture.provider_species,
                  capture.species_score, capture.detection_score, capture.model, capture.has_frame,
                  capture.has_clip, capture.hidden)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            # A Frigate candidate and a later species result describe one
            # observation. Keep the original journal ID, edits and media.
            if capture.event_id and capture.provider in ("frigate", "yawamf"):
                existing = db.execute(
                    "SELECT * FROM observations WHERE site=? AND camera=? AND event_id=? "
                    "AND provider IN ('frigate','yawamf') ORDER BY provider='yawamf' DESC,id LIMIT 1",
                    (capture.site, capture.camera, capture.event_id),
                ).fetchone()
                if existing and ((capture.provider == "frigate" and existing["provider"] == "yawamf")
                                 or (existing["model"] or "").startswith("perch-consensus:")):
                    oid = existing["id"]
                    db.execute("UPDATE observations SET start=COALESCE(?,start),end=COALESCE(?,end), "
                               "has_frame=MAX(has_frame,?),has_clip=MAX(has_clip,?), "
                               "detection_score=COALESCE(?,detection_score) WHERE id=?",
                               (capture.start,capture.end,capture.has_frame,capture.has_clip,capture.detection_score,oid))
                    db.execute("INSERT OR IGNORE INTO revisions VALUES (?,?,?,?)",
                               (oid,digest,time.time(),payload))
                    return oid
                if existing and capture.provider == "yawamf" and existing["provider"] == "frigate":
                    db.execute("UPDATE observations SET provider=?,source_id=? WHERE id=?",
                               (capture.provider,capture.source_id,existing["id"]))
            db.execute("""
              INSERT INTO observations(site,provider,source_id,camera,event_id,observed_at,start,end,
                provider_species,species_score,detection_score,model,has_frame,has_clip,hidden)
              VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
              ON CONFLICT(site,provider,source_id) DO UPDATE SET
                camera=excluded.camera,event_id=excluded.event_id,observed_at=excluded.observed_at,
                start=COALESCE(excluded.start,observations.start),
                end=COALESCE(excluded.end,observations.end),provider_species=excluded.provider_species,
                species_score=excluded.species_score,detection_score=excluded.detection_score,
                model=excluded.model,has_frame=MAX(observations.has_frame,excluded.has_frame),
                has_clip=MAX(observations.has_clip,excluded.has_clip),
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

    def account_view(self, db, row, account):
        item = self.observation(row)
        if item.preserved_clip:
            item.preserved_context = db.execute("SELECT 1 FROM state WHERE key=?", (f"clip-context:{item.id}",)).fetchone() is not None
        if account == "owner":
            return item
        personal = db.execute(
            "SELECT favorite,note,title FROM personal_observations WHERE account=? AND observation_id=?",
            (account, item.id),
        ).fetchone()
        cover = db.execute("SELECT digest,clip_offset,source FROM personal_covers WHERE account=? AND observation_id=?", (account, item.id)).fetchone() if account != "guest" else None
        return item.model_copy(update={
            "favorite": bool(personal["favorite"]) if personal and account != "guest" else False,
            "note": personal["note"] if personal and account != "guest" else "",
            "title": personal["title"] if personal and account != "guest" else None,
            "photo_version": cover["digest"] if cover else None,
            "photo_offset": cover["clip_offset"] if cover else None,
            "photo_source": cover["source"] if cover else None,
        })

    @staticmethod
    def favorite_filter(where, args, account):
        if account == "owner":
            where.append("favorite=1")
        elif account == "guest":
            where.append("0=1")
        else:
            where.append("EXISTS(SELECT 1 FROM personal_observations p WHERE p.observation_id=observations.id AND p.account=? AND p.favorite=1)")
            args.append(account)

    def list(self, site, limit=50, before=None, species=None, favorite=False, unknown=False, start=None, end=None, account="owner"):
        where, values = ["site=?", "hidden=0"], [site]
        if account == "guest":
            where.append("review_status!='not_a_bird'")
        if before is not None:
            with self.connect() as db:
                cursor = db.execute("SELECT observed_at,id FROM observations WHERE site=? AND id=?",
                                    (site, before)).fetchone()
            if cursor is None:
                raise ValueError("Invalid pagination cursor")
            where.append("(observed_at < ? OR (observed_at = ? AND id < ?))")
            values.extend((cursor["observed_at"], cursor["observed_at"], cursor["id"]))
        if species is not None:
            where.append("(CASE WHEN corrected THEN corrected_species ELSE provider_species END)=?")
            values.append(species)
        if unknown:
            where.append("(CASE WHEN corrected THEN corrected_species ELSE provider_species END) IS NULL")
        if start is not None:
            where.append("observed_at>=?")
            values.append(start)
        if end is not None:
            where.append("observed_at<?")
            values.append(end)
        if favorite:
            self.favorite_filter(where, values, account)
        with self.connect() as db:
            rows = db.execute("SELECT observations.*, EXISTS(SELECT 1 FROM frames WHERE observation_id=observations.id) AS preserved_frame, EXISTS(SELECT 1 FROM clips WHERE observation_id=observations.id) AS preserved_clip, (SELECT digest FROM chosen_photos WHERE observation_id=observations.id) AS photo_version, (SELECT clip_offset FROM chosen_photos WHERE observation_id=observations.id) AS photo_offset, (SELECT json_extract(payload,'$.photo_source') FROM annotations WHERE observation_id=observations.id AND json_extract(payload,'$.chosen_photo') IS NOT NULL ORDER BY id DESC LIMIT 1) AS photo_source FROM observations WHERE " + " AND ".join(where)
                              + " ORDER BY observed_at DESC,id DESC LIMIT ?", (*values, limit)).fetchall()
            return [self.account_view(db, row, account) for row in rows]

    def journal_days(self, site, zone, species=None, favorite=False, unknown=False, account="owner"):
        where, args = ["site=?", "hidden=0"], [site]
        if account == "guest":
            where.append("review_status!='not_a_bird'")
        if species is not None:
            where.append("(CASE WHEN corrected THEN corrected_species ELSE provider_species END)=?")
            args.append(species)
        if unknown:
            where.append("(CASE WHEN corrected THEN corrected_species ELSE provider_species END) IS NULL")
        if favorite:
            self.favorite_filter(where, args, account)
        with self.connect() as db:
            db.create_function("local_day", 1, lambda at: datetime.fromtimestamp(at, zone).date().isoformat(),
                               deterministic=True)
            rows = db.execute("SELECT local_day(observed_at) AS day, COUNT(*) AS captures FROM observations WHERE "
                              + " AND ".join(where) + " GROUP BY day ORDER BY day DESC", args).fetchall()
            return [dict(row) for row in rows]

    def get(self, site, oid, account="owner"):
        with self.connect() as db:
            row = db.execute("SELECT observations.*, EXISTS(SELECT 1 FROM frames WHERE observation_id=observations.id) AS preserved_frame, EXISTS(SELECT 1 FROM clips WHERE observation_id=observations.id) AS preserved_clip, (SELECT digest FROM chosen_photos WHERE observation_id=observations.id) AS photo_version, (SELECT clip_offset FROM chosen_photos WHERE observation_id=observations.id) AS photo_offset, (SELECT json_extract(payload,'$.photo_source') FROM annotations WHERE observation_id=observations.id AND json_extract(payload,'$.chosen_photo') IS NOT NULL ORDER BY id DESC LIMIT 1) AS photo_source FROM observations WHERE site=? AND id=? AND hidden=0",
                             (site, oid)).fetchone()
            return self.account_view(db, row, account) if row and (account != "guest" or row["review_status"] != "not_a_bird") else None

    def edit(self, site, oid, changes, account="owner"):
        with self.connect() as db:
            row = db.execute("SELECT * FROM observations WHERE site=? AND id=? AND hidden=0",
                             (site, oid)).fetchone()
            if not row:
                return None
            updates = dict(changes)
            if account != "owner":
                personal = {k: updates.pop(k) for k in ("favorite", "note", "title") if k in updates}
                if personal:
                    db.execute("INSERT OR IGNORE INTO personal_observations(account,observation_id) VALUES (?,?)", (account, oid))
                    db.execute("UPDATE personal_observations SET " + ",".join(f"{k}=?" for k in personal) + " WHERE account=? AND observation_id=?", (*personal.values(), account, oid))
                changes = updates.copy()
            if "species" in updates:
                updates.setdefault("review_status", "corrected" if updates["species"] else "needs_review")
                updates["corrected"] = True
                updates["corrected_species"] = updates.pop("species")
            if updates.pop("reset_species", False):
                updates["corrected"] = False
                updates["corrected_species"] = None
                updates["review_status"] = "unreviewed"
            if updates:
                db.execute("UPDATE observations SET " + ",".join(f"{k}=?" for k in updates)
                           + " WHERE id=?", (*updates.values(), oid))
                db.execute("INSERT INTO annotations(observation_id,created_at,payload) VALUES (?,?,?)",
                           (oid, time.time(), canonical({**changes, "actor": account, "review_status": updates.get("review_status",row["review_status"]), "provider_species": row["provider_species"], "species_score": row["species_score"], "model": row["model"], "event_id": row["event_id"]})))
            return self.account_view(db, db.execute("SELECT observations.*, EXISTS(SELECT 1 FROM frames WHERE observation_id=observations.id) AS preserved_frame, EXISTS(SELECT 1 FROM clips WHERE observation_id=observations.id) AS preserved_clip, (SELECT digest FROM chosen_photos WHERE observation_id=observations.id) AS photo_version, (SELECT clip_offset FROM chosen_photos WHERE observation_id=observations.id) AS photo_offset, (SELECT json_extract(payload,'$.photo_source') FROM annotations WHERE observation_id=observations.id AND json_extract(payload,'$.chosen_photo') IS NOT NULL ORDER BY id DESC LIMIT 1) AS photo_source FROM observations WHERE id=?", (oid,)).fetchone(), account)

    def stats(self, site):
        with self.connect() as db:
            rows = db.execute("""
              SELECT CASE WHEN corrected THEN corrected_species ELSE provider_species END AS species,
                     COUNT(*) AS captures FROM observations WHERE site=? AND hidden=0 AND review_status!='not_a_bird'
              GROUP BY species ORDER BY captures DESC
            """, (site,)).fetchall()
            return [dict(row) for row in rows]

    def home_summary(self, site, start, end, buckets, account="owner"):
        width = (end - start) / buckets
        with self.connect() as db:
            counts = db.execute("""
                SELECT COUNT(*) AS captures, COALESCE(SUM(favorite), 0) AS favorites,
                       COUNT(DISTINCT CASE WHEN corrected THEN corrected_species
                                           ELSE provider_species END) AS species
                FROM observations
                WHERE site=? AND hidden=0 AND review_status!='not_a_bird' AND observed_at>=? AND observed_at<?
            """, (site, start, end)).fetchone()
            favorites = counts["favorites"]
            if account != "owner":
                favorites = 0 if account == "guest" else db.execute(
                    "SELECT COUNT(*) FROM personal_observations p JOIN observations o ON o.id=p.observation_id WHERE p.account=? AND p.favorite=1 AND o.site=? AND o.hidden=0 AND o.review_status!='not_a_bird' AND o.observed_at>=? AND o.observed_at<?",
                    (account, site, start, end),
                ).fetchone()[0]
            activity = [0] * buckets
            rows = db.execute("""
                SELECT CAST((observed_at-?)/? AS INTEGER) AS bucket, COUNT(*) AS captures
                FROM observations
                WHERE site=? AND hidden=0 AND review_status!='not_a_bird' AND observed_at>=? AND observed_at<?
                GROUP BY bucket
            """, (start, width, site, start, end))
            for row in rows:
                activity[min(buckets - 1, row["bucket"])] += row["captures"]
        return {
            **dict(counts), "favorites": favorites, "activity": activity,
            "recent": self.list(site, limit=8, start=start, end=end, account=account),
            "saved": self.list(site, limit=4, favorite=True, start=start, end=end, account=account),
        }

    def evidence(self, site, oid):
        if not self.get(site, oid):
            return None
        with self.connect() as db:
            rows = db.execute("SELECT captured_at,digest,payload FROM revisions WHERE observation_id=? ORDER BY captured_at",
                              (oid,)).fetchall()
            frame = db.execute("SELECT requested_at,captured_at,digest,media_type,length(data) AS bytes FROM frames WHERE observation_id=?", (oid,)).fetchone()
            clip = db.execute("SELECT captured_at,digest,length(data) AS bytes FROM clips WHERE observation_id=?", (oid,)).fetchone()
            edits = db.execute("SELECT created_at,payload FROM annotations WHERE observation_id=? ORDER BY id",
                               (oid,)).fetchall()
            return {"revisions": [{**dict(r), "payload": json.loads(r["payload"])} for r in rows],
                    "annotations": [{**dict(r), "payload": json.loads(r["payload"])} for r in edits],
                    "preserved_frame": dict(frame) if frame else None,
                    "preserved_clip": dict(clip) if clip else None}

    def chosen_photo(self, oid, thumbnail=False, account="owner"):
        with self.connect() as db:
            column = "thumbnail" if thumbnail else "data"
            if account == "owner":
                row = db.execute(f"SELECT {column} FROM chosen_photos WHERE observation_id=?", (oid,)).fetchone()
            else:
                row = db.execute(f"SELECT {column} FROM personal_covers WHERE observation_id=? AND account=?", (oid, account)).fetchone()
            return bytes(row[0]) if row else None

    def choose_photo(self, site, oid, offset, data, thumbnail, budget, source=None, account="owner"):
        digest = hashlib.sha256(data).hexdigest()
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM observations WHERE site=? AND id=? AND hidden=0",
                              (site, oid)).fetchone():
                raise LookupError("Observation not found")
            used = db.execute("SELECT (SELECT COALESCE(SUM(length(data)),0) FROM frames)+(SELECT COALESCE(SUM(length(data)),0) FROM review_frames)").fetchone()[0]
            used += db.execute("SELECT COALESCE(SUM(length(data)+length(thumbnail)),0) FROM chosen_photos WHERE observation_id!=? OR ?!=\'owner\'", (oid, account)).fetchone()[0]
            used += db.execute("SELECT COALESCE(SUM(length(data)+length(thumbnail)),0) FROM personal_covers WHERE observation_id!=? OR account!=?", (oid, account)).fetchone()[0]
            used += db.execute("SELECT COALESCE(SUM(length(data)+length(thumbnail)),0) FROM gallery_photos").fetchone()[0]
            if used + len(data) + len(thumbnail) > budget:
                raise ValueError("Photo storage budget reached")
            if account != "owner":
                db.execute("""
                    INSERT INTO personal_covers VALUES (?,?,?,?,?,?,?,?)
                    ON CONFLICT(account,observation_id) DO UPDATE SET clip_offset=excluded.clip_offset,
                        selected_at=excluded.selected_at,digest=excluded.digest,data=excluded.data,
                        thumbnail=excluded.thumbnail,source=excluded.source
                """, (account, oid, offset, time.time(), digest, data, thumbnail, source))
                return
            db.execute("""
                INSERT INTO chosen_photos VALUES (?,?,?,?,?,?)
                ON CONFLICT(observation_id) DO UPDATE SET clip_offset=excluded.clip_offset,
                    selected_at=excluded.selected_at,digest=excluded.digest,data=excluded.data,
                    thumbnail=excluded.thumbnail
            """, (oid, offset, time.time(), digest, data, thumbnail))
            db.execute("INSERT INTO annotations(observation_id,created_at,payload) VALUES (?,?,?)",
                       (oid, time.time(), canonical({"chosen_photo": digest, "clip_offset": offset, "photo_source": source})))

    @staticmethod
    def gallery_columns():
        return """g.id,g.observation_id,g.digest,g.source_key,g.clip_offset,g.saved_at,
                  g.media_type,length(g.data) AS bytes,o.observed_at,CASE WHEN g.account=\'owner\' THEN o.title ELSE (SELECT title FROM personal_observations p WHERE p.observation_id=o.id AND p.account=g.account) END AS title,
                  CASE WHEN o.corrected THEN o.corrected_species ELSE o.provider_species END AS species"""

    def gallery_list(self, site, limit=60, before=None, oid=None, species=None, account="owner"):
        where, args = ["o.site=?", "g.account=?"], [site, account]
        if before is not None:
            where.append("g.id<?")
            args.append(before)
        if oid is not None:
            where.append("g.observation_id=?")
            args.append(oid)
        if species is not None:
            where.append("(CASE WHEN o.corrected THEN o.corrected_species ELSE o.provider_species END)=?")
            args.append(species)
        with self.connect() as db:
            rows = db.execute("SELECT " + self.gallery_columns() +
                              " FROM gallery_photos g JOIN observations o ON o.id=g.observation_id WHERE " +
                              " AND ".join(where) + " ORDER BY g.id DESC LIMIT ?", (*args, limit)).fetchall()
            return [dict(row) for row in rows]

    def gallery_save(self, site, oid, source_key, offset, mime, data, thumbnail, budget, account="owner"):
        digest = hashlib.sha256(data).hexdigest()
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM observations WHERE site=? AND id=? AND hidden=0",
                              (site, oid)).fetchone():
                raise LookupError("Observation not found")
            existing = db.execute("SELECT id FROM gallery_photos WHERE observation_id=? AND source_key=? AND account=?",
                                  (oid, source_key, account)).fetchone()
            if existing:
                pid = existing[0]
            else:
                used = db.execute("SELECT (SELECT COALESCE(SUM(length(data)),0) FROM frames)+(SELECT COALESCE(SUM(length(data)),0) FROM review_frames)").fetchone()[0]
                for table in ("chosen_photos", "gallery_photos", "personal_covers"):
                    used += db.execute(f"SELECT COALESCE(SUM(length(data)+length(thumbnail)),0) FROM {table}").fetchone()[0]
                if used + len(data) + len(thumbnail) > budget:
                    raise ValueError("Photo storage budget reached")
                pid = db.execute("""
                    INSERT INTO gallery_photos(observation_id,digest,source_key,clip_offset,saved_at,media_type,data,thumbnail,account)
                    VALUES (?,?,?,?,?,?,?,?,?)
                """, (oid, digest, source_key, offset, time.time(), mime, data, thumbnail, account)).lastrowid
            return dict(db.execute("SELECT " + self.gallery_columns() +
                                   " FROM gallery_photos g JOIN observations o ON o.id=g.observation_id WHERE g.id=?",
                                   (pid,)).fetchone())

    def gallery_media(self, site, pid, thumbnail=False, account="owner"):
        column = "thumbnail" if thumbnail else "data"
        with self.connect() as db:
            row = db.execute(f"SELECT g.{column} AS data,g.media_type FROM gallery_photos g "
                             "JOIN observations o ON o.id=g.observation_id WHERE o.site=? AND g.id=? AND g.account=?",
                             (site, pid, account)).fetchone()
            return dict(row) if row else None

    def gallery_remove(self, site, pid, account="owner"):
        with self.connect() as db:
            return db.execute("DELETE FROM gallery_photos WHERE id=? AND account=? AND observation_id IN "
                              "(SELECT id FROM observations WHERE site=?)", (pid, account, site)).rowcount > 0

    def activity_rows(self, site, start, end):
        with self.connect() as db:
            rows = db.execute("""
                SELECT observed_at, CASE WHEN corrected THEN corrected_species ELSE provider_species END AS species,
                       COUNT(*) AS captures
                FROM observations WHERE site=? AND hidden=0 AND review_status!='not_a_bird' AND observed_at>=? AND observed_at<?
                GROUP BY observed_at, species ORDER BY observed_at
            """, (site, start, end))
            return [dict(row) for row in rows]

    def timeline(self, site, start, end, limit=5001, account="owner"):
        with self.connect() as db:
            rows = db.execute("""
                SELECT id, title, observed_at, start, end,
                       CASE WHEN corrected THEN corrected_species ELSE provider_species END AS species
                FROM observations WHERE site=? AND hidden=0 AND review_status!='not_a_bird' AND (
                    (observed_at>=? AND observed_at<?)
                    OR (start IS NOT NULL AND end IS NOT NULL AND start<? AND end>?)
                ) ORDER BY observed_at,id LIMIT ?
            """, (site, start, end, end, start, limit)).fetchall()
            result = [dict(row) for row in rows]
            if account != "owner":
                for item in result:
                    personal = db.execute("SELECT title FROM personal_observations WHERE account=? AND observation_id=?", (account, item["id"])).fetchone()
                    item["title"] = personal["title"] if personal and account != "guest" else None
            return result

    def frame(self, oid):
        with self.connect() as db:
            row = db.execute("SELECT * FROM frames WHERE observation_id=?", (oid,)).fetchone()
            return dict(row) if row else None

    def preserve(self, oid, requested_at, media_type, data, budget):
        digest = hashlib.sha256(data).hexdigest()
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM frames WHERE observation_id=?", (oid,)).fetchone():
                return
            used = db.execute("SELECT (SELECT COALESCE(SUM(length(data)),0) FROM frames)+(SELECT COALESCE(SUM(length(data)),0) FROM review_frames)").fetchone()[0]
            used += db.execute("SELECT COALESCE(SUM(length(data)+length(thumbnail)),0) FROM chosen_photos").fetchone()[0]
            used += db.execute("SELECT COALESCE(SUM(length(data)+length(thumbnail)),0) FROM gallery_photos").fetchone()[0]
            used += db.execute("SELECT COALESCE(SUM(length(data)+length(thumbnail)),0) FROM personal_covers").fetchone()[0]
            if used + len(data) > budget:
                raise ValueError("Frame preservation budget reached")
            db.execute("INSERT INTO frames VALUES (?,?,?,?,?,?)",
                       (oid, requested_at, time.time(), digest, media_type, data))

    def review_frame(self, oid):
        with self.connect() as db:
            row = db.execute("SELECT * FROM review_frames WHERE observation_id=?", (oid,)).fetchone()
            return dict(row) if row else None

    def preserve_review_frame(self, oid, data, budget):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM review_frames WHERE observation_id=?", (oid,)).fetchone():
                return
            used = db.execute("SELECT (SELECT COALESCE(SUM(length(data)),0) FROM frames)+(SELECT COALESCE(SUM(length(data)),0) FROM review_frames)").fetchone()[0]
            for table in ("chosen_photos", "gallery_photos", "personal_covers"):
                used += db.execute(f"SELECT COALESCE(SUM(length(data)+length(thumbnail)),0) FROM {table}").fetchone()[0]
            if used + len(data) > budget:
                raise ValueError("Frame preservation budget reached")
            db.execute("INSERT INTO review_frames VALUES (?,?,?,?)",
                       (oid, time.time(), hashlib.sha256(data).hexdigest(), data))

    def clip_info(self, oid):
        with self.connect() as db:
            row = db.execute("SELECT captured_at,digest,length(data) AS bytes FROM clips WHERE observation_id=?", (oid,)).fetchone()
            return dict(row) if row else None

    def preserve_clip(self, oid, data, budget, context_track=None):
        digest = hashlib.sha256(data).hexdigest()
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM clips WHERE observation_id=?", (oid,)).fetchone():
                return
            used = db.execute("SELECT COALESCE(SUM(length(data)),0) FROM clips").fetchone()[0]
            if used + len(data) > budget:
                raise ValueError("Clip preservation budget reached")
            db.execute("INSERT INTO clips VALUES (?,?,?,?)", (oid, time.time(), digest, data))
            if context_track is not None:
                db.execute("INSERT INTO state VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                           (f"clip-context:{oid}", canonical(context_track)))

    def clip_chunks(self, oid, start, count):
        # StreamingResponse iterates synchronously in a thread pool; one private
        # connection is used sequentially, never concurrently, across iterations.
        with (
            closing(sqlite3.connect(self.path, check_same_thread=False)) as db,
            db.blobopen("clips", "data", oid, readonly=True) as blob,
        ):
            blob.seek(start)
            while count:
                chunk = blob.read(min(count, 256 * 1024))
                if not chunk:
                    raise RuntimeError("Preserved clip unexpectedly truncated")
                count -= len(chunk)
                yield chunk

    def session(self, token, auth_version, expires=None):
        key = hashlib.sha256(token.encode()).hexdigest()
        with self.connect() as db:
            if expires is not None:
                db.execute("DELETE FROM sessions WHERE expires<=?", (time.time(),))
                db.execute("INSERT INTO sessions VALUES (?,?,?)", (key, expires, auth_version))
                return True
            return bool(db.execute("SELECT 1 FROM sessions WHERE digest=? AND auth_version=? AND expires>?",
                                   (key, auth_version, time.time())).fetchone())

    def revoke(self, token):
        with self.connect() as db:
            db.execute("DELETE FROM sessions WHERE digest=?",
                       (hashlib.sha256(token.encode()).hexdigest(),))

    def backup(self, target):
        with self.connect() as src, closing(sqlite3.connect(target)) as dest:
            src.backup(dest)


def iso(value):
    return datetime.fromtimestamp(value, UTC).isoformat()
