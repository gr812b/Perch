"""Durable, opt-in classifier worker. No public server or live video decoding."""

import argparse
import hashlib
import json
import logging
import os
import signal
import threading
import time
import uuid

import httpx

from app.features.observation_provider import Settings, Upstream
from app.features.observation_store import Store, canonical, utc
from app.features.species_classifier import choose_samples, crop_frame, load_models
from app.features.tracking import archive_track, numeric

LOG = logging.getLogger(__name__)
LEASE_SECONDS = 600
MAX_ATTEMPTS = 3
DELAY_SECONDS = 15


class Queue:
    def __init__(self, store, settings, cutoff, run_key):
        self.store, self.settings, self.cutoff, self.run_key = store, settings, cutoff, run_key

    @property
    def scope(self):
        return self.settings.site, self.settings.camera, self.cutoff

    def claim(self, now=None):
        now = time.time() if now is None else now
        token = uuid.uuid4().hex
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                """
                UPDATE classification_jobs SET status='failed',lease=NULL,updated_at=?
                WHERE run_key=? AND status='running' AND attempts>=? AND due<=?
            """,
                (now, self.run_key, MAX_ATTEMPTS, now),
            )
            row = db.execute(
                """
                SELECT o.*,COALESCE(j.attempts,0) AS attempts FROM observations o
                LEFT JOIN classification_jobs j ON j.observation_id=o.id AND j.run_key=?
                WHERE o.site=? AND o.camera=? AND o.observed_at>=?
                  AND o.provider IN ('frigate','yawamf') AND o.hidden=0
                  AND o.review_status!='not_a_bird' AND o.event_id IS NOT NULL
                  AND o.end IS NOT NULL AND o.end<=? AND o.has_clip=1
                  AND (j.status IS NULL OR (j.status IN ('retry','running') AND j.due<=?
                       AND j.attempts<?))
                ORDER BY o.observed_at DESC,o.id DESC LIMIT 1
            """,
                (self.run_key, *self.scope, now - 30, now, MAX_ATTEMPTS),
            ).fetchone()
            if row is None:
                return None
            job = dict(row)
            job["attempts"] += 1
            job["lease"] = token
            db.execute(
                """
                INSERT INTO classification_jobs(observation_id,run_key,status,attempts,due,lease,updated_at)
                VALUES (?,?,'running',?,?,?,?)
                ON CONFLICT(observation_id,run_key) DO UPDATE SET status='running',
                attempts=excluded.attempts,due=excluded.due,lease=excluded.lease,
                updated_at=excluded.updated_at
            """,
                (job["id"], self.run_key, job["attempts"], now + LEASE_SECONDS, token, now),
            )
            return job

    def finish(self, job, result, *, error=False, now=None):
        now = time.time() if now is None else now
        payload = canonical(result)
        status = ("failed" if job["attempts"] >= MAX_ATTEMPTS else "retry") if error else "done"
        due = now + 60 * 2 ** (job["attempts"] - 1) if status == "retry" else now
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            changed = db.execute(
                """
                UPDATE classification_jobs SET status=?,due=?,lease=NULL,result=?,updated_at=?
                WHERE observation_id=? AND run_key=? AND lease=? AND status='running'
            """,
                (status, due, payload, now, job["id"], self.run_key, job["lease"]),
            ).rowcount
            if changed:
                db.execute(
                    "INSERT OR IGNORE INTO revisions VALUES (?,?,?,?)",
                    (
                        job["id"],
                        hashlib.sha256(payload.encode()).hexdigest(),
                        now,
                        payload,
                    ),
                )
            return bool(changed)

    def publish(self):
        """Explicit active mode may fill unknowns only, including completed shadow jobs."""
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute(
                """
                SELECT j.observation_id,j.result FROM classification_jobs j
                JOIN observations o ON o.id=j.observation_id
                WHERE j.run_key=? AND j.status='done' AND j.published_at IS NULL
                  AND o.site=? AND o.camera=? AND o.observed_at>=?
                LIMIT 100
            """,
                (self.run_key, *self.scope),
            ).fetchall()
            applied = 0
            for row in rows:
                result = json.loads(row["result"])
                if result.get("outcome") == "identified":
                    # Review can change during inference. Check it under the same
                    # transaction as the update; never overwrite a known label.
                    applied += db.execute(
                        """
                        UPDATE observations SET provider_species=?,species_score=?,model=?
                        WHERE id=? AND hidden=0 AND corrected=0 AND review_status='unreviewed'
                          AND provider_species IS NULL
                    """,
                        (
                            result["species"],
                            result["score"],
                            f"perch-consensus:{self.run_key}",
                            row["observation_id"],
                        ),
                    ).rowcount
                db.execute(
                    """
                    UPDATE classification_jobs SET published_at=? WHERE observation_id=? AND run_key=?
                """,
                    (time.time(), row["observation_id"], self.run_key),
                )
            return applied


def classify(job, settings, store, upstream, classifier, metadata, max_frames):
    result = {
        "kind": "perch_classification",
        "run": metadata,
        "event_id": job["event_id"],
        "attempt": job["attempts"],
        "frames": [],
        "outcome": "unknown",
        "score_semantics": "minimum of two raw model scores; not calibrated accuracy",
    }
    event = upstream.event(job["event_id"])
    if event is None:
        return {**result, "reason": "event_unavailable"}
    if (
        event.get("id") != job["event_id"]
        or event.get("camera") != settings.camera
        or event.get("label") != "bird"
        or event.get("false_positive")
    ):
        return {**result, "reason": "event_mismatch"}
    if not numeric(event.get("end_time")) or event["end_time"] > time.time() - 30:
        raise ValueError("Event not finalized")
    track = archive_track(store, settings, upstream, event)
    at = (event.get("data") or {}).get("snapshot_frame_time")
    samples = choose_samples(track, at if numeric(at) else None, max_frames)
    if not samples:
        return {**result, "reason": "no_measured_boxes"}
    unavailable = 0
    for sample in samples:
        at = track.origin + sample.offset
        evidence = {
            "requested_at": at,
            "box": list(sample.box),
            "timestamp_source": "measured_frigate_box; requested recording snapshot",
        }
        result["frames"].append(evidence)
        try:
            _, data = upstream.frame(settings.camera, at)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code not in (404, 410):
                raise
            evidence["rejected"] = "recording_unavailable"
            unavailable += 1
            continue
        evidence["frame_sha256"] = hashlib.sha256(data).hexdigest()
        crop, reason = crop_frame(data, sample.box)
        if reason:
            evidence["rejected"] = reason
            continue
        evidence["crop_size"] = list(crop.size)
        accepted, predictions = classifier.frame(crop)
        evidence.update(predictions)
        if accepted:
            return {**result, **accepted, "outcome": "identified"}
    if unavailable == len(samples):
        return {**result, "outcome": "error", "reason": "recording_snapshots_unavailable"}
    reason = (
        "regional_exclusion"
        if any(f.get("regional_exclusion") for f in result["frames"])
        else "no_same_frame_agreement"
    )
    return {**result, "reason": reason}


def status(store, settings):
    with store.connect() as db:
        rows = db.execute(
            """
            SELECT j.run_key,j.status, json_extract(j.result,'$.outcome') AS outcome,
            COUNT(*) AS count, SUM(j.published_at IS NOT NULL) AS publication_checked
            FROM classification_jobs j JOIN observations o ON o.id=j.observation_id
            WHERE o.site=? AND o.camera=? GROUP BY 1,2,3 ORDER BY 1,2,3
        """,
            (settings.site, settings.camera),
        ).fetchall()
    return [dict(row) for row in rows]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["run", "status"], default="run", nargs="?")
    parser.add_argument("--once", action="store_true", help="Process at most one eligible event")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = Settings()
    store = Store(os.environ["PERCH_STATE_PATH"], migrate=False)
    if args.command == "status":
        print(json.dumps(status(store, settings), indent=2))
        return
    mode = os.getenv("PERCH_CLASSIFIER_MODE", "shadow")
    if mode not in ("shadow", "active") or not settings.frigate:
        raise ValueError("Classifier requires Frigate and shadow or active mode")
    if mode == "active" and os.getenv("PERCH_YAWAMF_ENABLED", "true").lower() != "false":
        raise ValueError("Active classifier requires PERCH_YAWAMF_ENABLED=false")
    # Explicit cutoff keeps an accidental start from sweeping the entire archive.
    cutoff = utc(os.environ["PERCH_CLASSIFIER_FROM"])
    if settings.import_from is not None:
        cutoff = max(cutoff, settings.import_from)
    threads = min(2, max(1, int(os.getenv("PERCH_CLASSIFIER_THREADS", "2"))))
    max_frames = min(5, max(1, int(os.getenv("PERCH_CLASSIFIER_MAX_FRAMES", "5"))))
    classifier, run_key, metadata = load_models(
        os.getenv("PERCH_CLASSIFIER_MODEL_DIR", "/models"),
        threads,
        max_frames,
        os.getenv("PERCH_CLASSIFIER_EXCLUDED_SPECIES", "").split("|"),
    )
    queue = Queue(store, settings, cutoff, run_key)
    upstream = Upstream(settings)
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    LOG.info("Classifier ready: mode=%s run=%s threads=%d", mode, run_key, threads)
    try:
        while not stop.is_set():
            if mode == "active":
                count = queue.publish()
                if count:
                    LOG.info("Published %d species suggestions", count)
            job = queue.claim()
            if job:
                started = time.monotonic()
                try:
                    result = classify(
                        job, settings, store, upstream, classifier, metadata, max_frames
                    )
                except Exception as exc:  # noqa: BLE001 - Worker boundary: bounded retry, no credentials in logs.
                    queue.finish(
                        job,
                        {
                            "kind": "perch_classification",
                            "run": metadata,
                            "event_id": job["event_id"],
                            "attempt": job["attempts"],
                            "outcome": "error",
                            "error": type(exc).__name__,
                        },
                        error=True,
                    )
                    LOG.warning("Observation %s failed: %s", job["id"], type(exc).__name__)
                else:
                    result["elapsed_seconds"] = round(time.monotonic() - started, 3)
                    queue.finish(job, result, error=result["outcome"] == "error")
                    LOG.info(
                        "Observation %s: %s, %.2fs",
                        job["id"],
                        result["outcome"],
                        result["elapsed_seconds"],
                    )
                    if mode == "active":
                        queue.publish()
            if args.once:
                break
            stop.wait(1 if job else DELAY_SECONDS)
    finally:
        upstream.client.close()


if __name__ == "__main__":
    main()
