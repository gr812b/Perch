"""Independent acoustic journal backed by a replaceable BirdNET-Go provider."""
import hashlib
import logging
import math
import os
import re
import threading
import time
from datetime import UTC, date, datetime, timedelta
from datetime import time as clock
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from app.features.observation_api import auth, mutation, role
from app.features.observation_store import canonical, utc

router = APIRouter(prefix="/api", tags=["sounds"])
log = logging.getLogger(__name__)
MAX_AUDIO = 8 * 1024 * 1024
MAX_IMAGE = 2 * 1024 * 1024
SPECIES = "COALESCE(corrected_species, provider_species)"


class Sound(BaseModel):
    id: int
    observed_at: float
    start: float | None
    end: float | None
    provider_species: str
    species: str
    scientific_name: str
    confidence: float
    model: str
    source: str
    has_audio: bool
    favorite: bool
    preserved: bool


class AcousticStatus(BaseModel):
    configured: bool
    last_sync: float | None
    sync_error: str | None


class SoundPage(AcousticStatus):
    items: list[Sound]
    next_offset: int | None
    next_before: int | None = None


class SoundDay(BaseModel):
    day: str
    detections: int


class SoundDays(AcousticStatus):
    days: list[SoundDay]


class SoundSpeciesCount(BaseModel):
    species: str
    detections: int


class SoundSummary(BaseModel):
    detections: int
    species_count: int
    days: list[SoundDay]
    hourly: list[int]
    top_species: list[SoundSpeciesCount]


def local_zone(timezone):
    try:
        return ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise HTTPException(400, "Invalid time zone") from exc


def check_dates(start, end):
    if any(x is not None and not math.isfinite(x) for x in (start, end)) or (start is not None and end is not None and start >= end):
        raise HTTPException(400, "Invalid date range")


class SoundEdit(BaseModel):
    favorite: bool | None = None
    species: str | None = Field(default=None, max_length=160)
    reset_species: bool = False


def sound(row):
    return Sound.model_validate(dict(row))


def normalize(raw):
    pid = raw["id"]
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        raise ValueError("Invalid provider ID")
    source = raw["source"]["id"]
    stamp = utc(raw["timestamp"])
    start = utc(raw["beginTime"]) if raw.get("beginTime") else None
    end = utc(raw["endTime"]) if raw.get("endTime") else None
    score = float(raw["confidence"])
    if not math.isfinite(score) or not 0 <= score <= 1 or (start is not None and end is not None and end < start):
        raise ValueError("Invalid acoustic detection")
    if not isinstance(source, str) or not source or not raw["commonName"] or not raw["scientificName"]:
        raise ValueError("Missing acoustic identity")
    models = sorted({f'{m["modelName"]} {m["modelVersion"]}' for m in (raw.get("modelContributions") or [])})
    return (pid, source, stamp, start, end, raw["commonName"], raw["scientificName"],
            score, ", ".join(models) or "Unknown model", raw.get("clipName") or "")


class Sounds:
    def __init__(self, store, settings):
        self.store = store
        self.site = settings.site
        self.url = os.getenv("PERCH_BIRDNET_URL", "").rstrip("/")
        self.source = os.getenv("PERCH_BIRDNET_SOURCE", "")
        cutoff = os.getenv("PERCH_BIRDNET_IMPORT_FROM") or os.getenv("PERCH_IMPORT_FROM")
        self.cutoff = utc(cutoff) if cutoff else None
        self.budget = int(os.getenv("PERCH_SOUND_BUDGET_MB", "512")) * 1024 * 1024
        self.client = httpx.Client(timeout=httpx.Timeout(30, connect=5), follow_redirects=False,
                                   trust_env=False, limits=httpx.Limits(max_connections=4))
        self.stop = threading.Event()
        self.thread = None
        self.state_key = f"sounds:{self.site}:{self.source}"
        if self.url:
            parsed = urlsplit(self.url)
            if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.path or parsed.query or parsed.fragment or parsed.username or not self.source:
                raise ValueError("Configure a fixed BirdNET-Go origin and exact source ID")

    def status(self):
        return self.store.get_state(self.state_key, {})

    def start(self):
        if self.url:
            self.thread = threading.Thread(target=self.run, daemon=True, name="perch-sounds")
            self.thread.start()

    def close(self):
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=35)
        self.client.close()

    def run(self):
        while not self.stop.is_set():
            try:
                self.sync()
            except Exception:
                log.exception("Acoustic sync failed")
                self.store.set_state(self.state_key, {**self.status(), "error": "BirdNET-Go sync failed; see API logs"})
            self.stop.wait(45)

    def get_json(self, path, **params):
        r = self.client.get(self.url + "/api/v2/" + path, params=params)
        r.raise_for_status()
        return r.json()

    def sync(self):
        now = time.time()
        previous = self.status().get("last_sync", now - 86400)
        # Provider date filters use its local zone. Include a full extra day
        # around the UTC watermark and deduplicate provider revisions.
        since = max(self.cutoff or 0, previous - 3600)
        first = (datetime.fromtimestamp(since, UTC) - timedelta(days=1)).date().isoformat()
        last = (datetime.fromtimestamp(now, UTC) + timedelta(days=1)).date().isoformat()
        offset = 0
        for _ in range(100):
            if self.stop.is_set():
                return
            page = self.get_json("detections", start_date=first, end_date=last,
                                 source=self.source, limit=200, offset=offset, sortBy="date_asc")
            rows = page["data"]
            if not isinstance(rows, list):
                raise TypeError("Unexpected acoustic page")
            for raw in rows:
                if raw["source"]["id"] != self.source:
                    continue
                values = normalize(raw)
                if self.cutoff is not None and values[2] < self.cutoff:
                    continue
                self.ingest(values, raw)
            offset += len(rows)
            if offset >= page["total"]:
                self.store.set_state(self.state_key, {"last_sync": now, "error": None})
                return
            if not rows:
                raise ValueError("Incomplete acoustic page")
        raise ValueError("Acoustic catch-up exceeded bounded page limit")

    def ingest(self, values, raw):
        payload = canonical(raw)
        with self.store.connect() as db:
            db.execute("""
                INSERT INTO sounds(site, provider_id, source, observed_at, start, end,
                    provider_species, scientific_name, confidence, model, clip_name)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(site,source,provider_id,observed_at) DO UPDATE SET
                    start=excluded.start,end=excluded.end,provider_species=excluded.provider_species,
                    scientific_name=excluded.scientific_name,confidence=excluded.confidence,
                    model=excluded.model,clip_name=excluded.clip_name
                """, (self.site, *values))
            oid = db.execute("SELECT id FROM sounds WHERE site=? AND source=? AND provider_id=? AND observed_at=?",
                             (self.site, values[1], values[0], values[2])).fetchone()[0]
            db.execute("INSERT OR IGNORE INTO sound_revisions VALUES (?,?,?,?)",
                       (oid, hashlib.sha256(payload.encode()).hexdigest(), time.time(), payload))

    def row(self, oid):
        with self.store.connect() as db:
            row = db.execute("SELECT *, " + SPECIES + " AS species, "
                             "(clip_name!='' OR audio IS NOT NULL) AS has_audio, "
                             "(audio IS NOT NULL) AS preserved FROM sounds WHERE site=? AND id=?",
                             (self.site, oid)).fetchone()
        if row is None:
            raise HTTPException(404, "Sound not found")
        return row

    def filters(self, species, favorite, confidence, start, end, account):
        where, args = ["site=?", "confidence>=?"], [self.site, confidence]
        for condition, value in ((SPECIES+"=?", species), ("observed_at>=?", start),
                                 ("observed_at<?", end)):
            if value is not None:
                where.append(condition)
                args.append(value)
        if favorite:
            if account == "owner":
                where.append("favorite=1")
            elif account == "guest":
                where.append("0=1")
            else:
                where.append("EXISTS(SELECT 1 FROM personal_sounds p WHERE p.sound_id=sounds.id AND p.account=? AND p.favorite=1)")
                args.append(account)
        return where, args

    def public_status(self, account):
        status = self.status()
        return {"configured": bool(self.url), "last_sync": status.get("last_sync"),
                "sync_error": status.get("error") if account != "guest" else None}

    def page(self, limit, offset, species, favorite, confidence, start, end, sort, account="owner", before=None):
        where, args = self.filters(species, favorite, confidence, start, end, account)
        order = {"time": "observed_at DESC,id DESC",
                 "species": SPECIES + " COLLATE NOCASE,observed_at DESC,id DESC",
                 "confidence": "confidence DESC,observed_at DESC,id DESC"}[sort]
        with self.store.connect() as db:
            if before is not None:
                cursor = db.execute("SELECT observed_at,confidence," + SPECIES + " AS species FROM sounds WHERE site=? AND id=?",
                                    (self.site, before)).fetchone()
                if cursor is None:
                    raise HTTPException(400, "Invalid pagination cursor")
                tail = "(observed_at < ? OR (observed_at = ? AND id < ?))"
                tail_args = [cursor["observed_at"], cursor["observed_at"], before]
                if sort == "species":
                    expression = SPECIES + " COLLATE NOCASE"
                    tail = f"({expression} > ? OR ({expression} = ? AND {tail}))"
                    tail_args = [cursor["species"], cursor["species"], *tail_args]
                elif sort == "confidence":
                    tail = f"(confidence < ? OR (confidence = ? AND {tail}))"
                    tail_args = [cursor["confidence"], cursor["confidence"], *tail_args]
                where.append(tail)
                args.extend(tail_args)
            rows = db.execute("SELECT id,observed_at,start,end,provider_species," + SPECIES +
                              " AS species,scientific_name,confidence,model,source,favorite,"
                              "(clip_name!='' OR audio IS NOT NULL) AS has_audio,"
                              "(audio IS NOT NULL) AS preserved FROM sounds WHERE " +
                              " AND ".join(where) + " ORDER BY " + order + " LIMIT ? OFFSET ?",
                              (*args, limit+1, offset)).fetchall()
            items = [self.account_sound(db, r, account) for r in rows[:limit]]
        return SoundPage(items=items, next_offset=offset+limit if len(rows)>limit and before is None else None,
                         next_before=items[-1].id if len(rows)>limit else None, **self.public_status(account))

    def days(self, zone, species, favorite, confidence, start, end, account):
        where, args = self.filters(species, favorite, confidence, start, end, account)
        with self.store.connect() as db:
            db.create_function("local_day", 1, lambda at: datetime.fromtimestamp(at, zone).date().isoformat(), deterministic=True)
            rows = db.execute("SELECT local_day(observed_at) AS day, COUNT(*) AS detections FROM sounds WHERE "
                              + " AND ".join(where) + " GROUP BY day ORDER BY day DESC", args).fetchall()
        return SoundDays(days=[SoundDay(**dict(row)) for row in rows], **self.public_status(account))

    def summary(self, zone, last, days, species=None, favorite=False, confidence=0, account="owner"):
        try:
            first = last - timedelta(days=days-1)
            start = datetime.combine(first, clock.min, zone).timestamp()
            end = datetime.combine(last + timedelta(days=1), clock.min, zone).timestamp()
        except (OverflowError, ValueError) as exc:
            raise HTTPException(400, "Invalid acoustic summary date") from exc
        where, args = self.filters(species, favorite, confidence, start, end, account)
        daily = {(first + timedelta(days=i)).isoformat(): 0 for i in range(days)}
        hourly = [0] * 24
        species_counts = {}
        with self.store.connect() as db:
            db.create_function("local_day", 1, lambda at: datetime.fromtimestamp(at, zone).date().isoformat(), deterministic=True)
            db.create_function("local_hour", 1, lambda at: datetime.fromtimestamp(at, zone).hour, deterministic=True)
            rows = db.execute("SELECT local_day(observed_at) AS day,local_hour(observed_at) AS hour,"
                              + SPECIES + " AS species,COUNT(*) AS detections FROM sounds "
                              "WHERE " + " AND ".join(where) + " GROUP BY day,hour,species", args)
            for row in rows:
                count = row["detections"]
                daily[row["day"]] += count
                hourly[row["hour"]] += count
                label = row["species"]
                species_counts[label] = species_counts.get(label, 0) + count
        ranked = sorted(species_counts.items(), key=lambda pair: (-pair[1], pair[0].casefold(), pair[0]))
        return SoundSummary(detections=sum(hourly), species_count=len(species_counts),
                            days=[SoundDay(day=day, detections=count) for day, count in daily.items()],
                            hourly=hourly, top_species=[SoundSpeciesCount(species=label, detections=count) for label, count in ranked[:5]])

    @staticmethod
    def account_sound(db, row, account):
        item = sound(row)
        if account == "owner":
            return item
        favorite = db.execute("SELECT favorite FROM personal_sounds WHERE account=? AND sound_id=?", (account, item.id)).fetchone()
        return item.model_copy(update={"favorite": bool(favorite[0]) if favorite and account != "guest" else False,
                                       "preserved": item.preserved if account != "guest" else False})

    def species(self):
        with self.store.connect() as db:
            return [r[0] for r in db.execute("SELECT DISTINCT " + SPECIES +
                                            " AS species FROM sounds WHERE site=? ORDER BY species COLLATE NOCASE",
                                            (self.site,))]

    def media(self, row, image=False):
        cached = row["spectrogram"] if image else row["audio"]
        if cached is not None:
            return bytes(cached), "image/png" if image else "audio/flac"
        if not self.url or row["source"] != self.source or not row["clip_name"]:
            raise HTTPException(404, "Sound media unavailable")
        pid = row["provider_id"]
        try:
            # IDs may be reused after an upstream database reset. Check the
            # original timestamp, source and clip identity before serving media.
            raw = self.get_json(f"detections/{pid}")
            if (raw["id"] != pid or raw["source"]["id"] != row["source"]
                    or utc(raw["timestamp"]) != row["observed_at"]
                    or raw.get("clipName") != row["clip_name"]):
                raise HTTPException(404, "Original sound unavailable")
            path = f"spectrogram/{pid}?raw=true&size=lg" if image else f"media/audio?id={pid}"
            cap = MAX_IMAGE if image else MAX_AUDIO
            data = bytearray()
            with self.client.stream("GET", self.url + "/api/v2/" + path) as r:
                if r.status_code == 404:
                    raise HTTPException(404, "Sound media expired or not yet available")
                r.raise_for_status()
                for chunk in r.iter_bytes():
                    data.extend(chunk)
                    if len(data) > cap:
                        raise ValueError("Oversized sound media")
            signature = b"\x89PNG\r\n\x1a\n" if image else b"fLaC"
            if not data.startswith(signature):
                raise ValueError("Unexpected sound media format")
            return bytes(data), "image/png" if image else "audio/flac"
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            raise HTTPException(502, "BirdNET-Go media unavailable") from exc

    def edit(self, oid, edit, account="owner"):
        row = self.row(oid)
        data = image = None
        if edit.favorite is True and row["audio"] is None:
            data, _ = self.media(row)
            try:
                image, _ = self.media(row, image=True)
            except HTTPException:
                pass  # Audio preservation must not depend on a generated preview.
        if edit.species is not None and (not edit.species.strip() or edit.reset_species):
            raise HTTPException(400, "Choose a correction or reset")
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute("SELECT audio FROM sounds WHERE site=? AND id=?",
                                 (self.site, oid)).fetchone()
            if data is not None and current[0] is None:
                used = db.execute("SELECT COALESCE(SUM(COALESCE(length(audio),0)+COALESCE(length(spectrogram),0)),0) FROM sounds").fetchone()[0]
                if used + len(data) + len(image or b"") > self.budget:
                    raise HTTPException(507, "Saved sound storage budget reached")
                db.execute("UPDATE sounds SET audio=?,spectrogram=? WHERE id=?", (data,image,oid))
            if edit.favorite is not None:
                if account == "owner":
                    db.execute("UPDATE sounds SET favorite=? WHERE id=?", (edit.favorite,oid))
                else:
                    db.execute("INSERT INTO personal_sounds(account,sound_id,favorite) VALUES (?,?,?) ON CONFLICT(account,sound_id) DO UPDATE SET favorite=excluded.favorite", (account,oid,edit.favorite))
            if edit.reset_species or edit.species is not None:
                db.execute("UPDATE sounds SET corrected_species=? WHERE id=?",
                           (None if edit.reset_species else edit.species.strip(),oid))
            db.execute("INSERT INTO sound_annotations(sound_id,created_at,payload) VALUES (?,?,?)",
                       (oid,time.time(),canonical(edit.model_dump(exclude_unset=True))))
        with self.store.connect() as db:
            return self.account_sound(db, self.row(oid), account)


@router.get("/sounds", dependencies=[Depends(auth)])
def list_sounds(request: Request, limit: int = Query(40, ge=1, le=100),
                offset: int = Query(0, ge=0), species: str | None = None,
                favorite: bool = False, confidence: float = Query(0, ge=0, le=1),
                start: float | None = None, end: float | None = None,
                sort: str = Query("time", pattern="^(time|species|confidence)$"),
                before: int | None = Query(None, ge=1)) -> SoundPage:
    check_dates(start, end)
    if before is not None and offset:
        raise HTTPException(400, "Choose cursor or offset pagination")
    return request.app.state.sounds.page(limit,offset,species,favorite,confidence,start,end,sort,account=role(request),before=before)


@router.get("/sounds/days", dependencies=[Depends(auth)])
def sound_days(request: Request, timezone: str = Query(max_length=100),
               species: str | None = None, favorite: bool = False, confidence: float = Query(0, ge=0, le=1),
               start: float | None = None, end: float | None = None) -> SoundDays:
    check_dates(start, end)
    return request.app.state.sounds.days(local_zone(timezone),species,favorite,confidence,start,end,role(request))


@router.get("/sounds/summary", dependencies=[Depends(auth)])
def sound_summary(request: Request, timezone: str = Query(max_length=100),
                  days: int = Query(7, ge=1, le=30), day: date | None = None,
                  species: str | None = None, favorite: bool = False,
                  confidence: float = Query(0, ge=0, le=1)) -> SoundSummary:
    zone = local_zone(timezone)
    return request.app.state.sounds.summary(zone, day or datetime.now(zone).date(),
                                              days, species, favorite, confidence, role(request))


@router.get("/sounds/species", dependencies=[Depends(auth)])
def sound_species(request: Request) -> list[str]:
    return request.app.state.sounds.species()


@router.patch("/sounds/{oid}", dependencies=[Depends(mutation)])
def edit_sound(oid: int, edit: SoundEdit, request: Request) -> Sound:
    return request.app.state.sounds.edit(oid,edit,account=role(request))


@router.get("/sounds/{oid}/audio", dependencies=[Depends(auth)], response_class=Response)
def audio(oid: int, request: Request, download: bool = False):
    provider = request.app.state.sounds
    row = provider.row(oid)
    data, mime = provider.media(row)
    headers = {"Accept-Ranges": "bytes"}
    if download:
        if request.app.state.settings.replay_profile or role(request) == "guest":
            raise HTTPException(403, "Media export unavailable")
        headers["Content-Disposition"] = f'attachment; filename="Perch-sound-{oid}.flac"'
    value = request.headers.get("range")
    if not value:
        return Response(data, media_type=mime, headers=headers)
    match = re.fullmatch(r"bytes=(\d*)-(\d*)", value)
    if not match or not any(match.groups()):
        return Response(status_code=416, headers={"Content-Range": f"bytes */{len(data)}"})
    first,last = match.groups()
    start = int(first) if first else max(0,len(data)-int(last))
    end = min(len(data)-1,int(last)) if first and last else len(data)-1
    if start>end:
        return Response(status_code=416, headers={"Content-Range": f"bytes */{len(data)}"})
    headers["Content-Range"] = f"bytes {start}-{end}/{len(data)}"
    return Response(data[start:end+1],status_code=206,media_type=mime,headers=headers)


@router.get("/sounds/{oid}/spectrogram", dependencies=[Depends(auth)], response_class=Response)
def spectrogram(oid: int, request: Request):
    provider = request.app.state.sounds
    data,mime = provider.media(provider.row(oid),image=True)
    return Response(data,media_type=mime)
