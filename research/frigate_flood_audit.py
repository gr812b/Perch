"""Run via stdin inside the Perch API container; read-only DB and recorder requests.

Default: JSON report. --bundle: private ZIP to stdout with report and <=6 short
original clips; no credentials, DB modifications, or recorder configuration writes.
"""
import argparse
import collections
import hashlib
import json
import os
import shutil
import sqlite3
import statistics
import sys
import tempfile
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote


def sample_windows(events, start, end):
    """Three time-spread samples independent of event times, three busy-bin examples."""
    if end-start < 12:
        return []
    windows = []
    def add(name, middle):
        a = min(end-12, max(start, middle-6))
        if all(abs(a-w["start"]) >= 12 for w in windows):
            windows.append({"name": name, "start": a, "end": a+12})
    for i in range(3):
        add(f"uniform-{i+1}", start+(i+.5)*(end-start)/3)
    bins = collections.defaultdict(list)
    for event in events:
        t = float(event["start_time"])
        if start <= t < end:
            bins[int(t//300)].append(t)
    for i, ts in enumerate(sorted(bins.values(), key=lambda t: (-len(t), min(t)))[:3]):
        add(f"burst-{i+1}", statistics.median(ts))
    return windows


def summarize(events):
    def scores():
        for event in events:
            data = event.get("data") or {}
            score = data.get("top_score", event.get("top_score"))
            if isinstance(score, (int, float)):
                yield float(score)
    vals = sorted(scores())
    durations = [max(0., e["end_time"]-e["start_time"]) for e in events
                 if isinstance(e.get("end_time"), (int,float))]
    bins = collections.Counter(datetime.fromtimestamp(e["start_time"]//300*300, timezone.utc).isoformat()
                               for e in events)
    return {"unique_events": len(events), "ended": len(durations),
        "duration_median_s": statistics.median(durations) if durations else None,
        "under_one_second": sum(t<1 for t in durations), "under_three_seconds": sum(t<3 for t in durations),
        "top_score_median": statistics.median(vals) if vals else None,
        "top_score_bins": dict(collections.Counter(f"{int(s*10)/10:.1f}" for s in vals)),
        "events_per_five_minutes_utc": dict(sorted(bins.items()))}


def main():
    from app.features.observation_provider import Settings, Upstream, coverage
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", action="store_true")
    args = parser.parse_args()
    now = time.time()-45
    settings = Settings()
    uri = Path(os.environ["PERCH_STATE_PATH"]).resolve().as_uri()+"?mode=ro"
    with sqlite3.connect(uri, uri=True) as db:
        busiest = db.execute("""
            SELECT CAST(observed_at/3600 AS INTEGER)*3600 AS hour, COUNT(*) AS n
            FROM observations WHERE observed_at BETWEEN ? AND ? AND provider='frigate'
            AND site=? AND camera=? GROUP BY hour ORDER BY n DESC, hour DESC LIMIT 1
        """, (now-86400, now, settings.site, settings.camera)).fetchone()
        counts = {}
        for hours in (1,24):
            counts[str(hours)] = [list(row) for row in db.execute("""
                SELECT provider,COUNT(*),COUNT(DISTINCT event_id),SUM(hidden=0)
                FROM observations WHERE observed_at BETWEEN ? AND ? AND site=? AND camera=?
                GROUP BY provider
            """, (now-hours*3600, now, settings.site, settings.camera))]
    start = max(now-86400, float(busiest[0])) if busiest else now-3600
    end = min(start+3600, now)
    if end-start < 12:
        start = now-3600
        end = now
    upstream = Upstream(settings)
    try:
        config = upstream.client.get(settings.frigate+"/api/config", timeout=10)
        config.raise_for_status()
        cam = config.json()["cameras"][settings.camera]
        stats = upstream.client.get(settings.frigate+"/api/stats", timeout=10)
        stats.raise_for_status()
        health = stats.json()["cameras"][settings.camera]
        events = list({e["id"]: e for e in upstream.bird_events(start,end)
                       if start <= e["start_time"] < end}.values())
        detect = cam["detect"]
        bird = cam["objects"]["filters"].get("bird", {})
        report = {"camera": settings.camera, "window_utc": [datetime.fromtimestamp(t, timezone.utc).isoformat()
                  for t in (start,end)], "perch_rows_unique_visible_by_provider": counts,
                  "frigate": summarize(events), "detect": {k: detect.get(k) for k in
                    ("enabled","width","height","fps","min_initialized","max_disappeared","stationary")},
                  "bird_filter": {k: bird.get(k) for k in ("min_area","max_area","min_ratio","max_ratio",
                    "threshold","min_score")}, "camera_health": {k: health.get(k) for k in
                    ("camera_fps","process_fps","skipped_fps","connection_quality","reconnects_last_hour","stalls_last_hour")},
                  "windows": sample_windows(events,start,end)}
        if not args.bundle:
            print(json.dumps(report,indent=2))
            return
        # Write archive to a temporary file and only send after closing the ZIP.
        # Archive contains short private media; do not upload to GitHub.
        with tempfile.TemporaryFile() as bundle:
            with zipfile.ZipFile(bundle, "w", compression=zipfile.ZIP_STORED) as archive:
                for window in report["windows"]:
                    a,z = window["start"],window["end"]
                    try:
                        c = coverage(upstream.recording_intervals(a,z),a,z)
                        window["recorded_seconds"] = c["recorded_seconds"]
                        if c["recorded_seconds"] < 11:
                            raise ValueError("Less than 11 seconds of 12 retained")
                        endpoint = f"/api/{quote(settings.camera,safe='')}/start/{a:.6f}/end/{z:.6f}/clip.mp4"
                        body = bytearray()
                        with upstream.client.stream("GET",settings.frigate+endpoint, timeout=60) as response:
                            response.raise_for_status()
                            if response.headers.get("content-type","").split(";")[0] not in (
                                "video/mp4","application/octet-stream"):
                                raise ValueError("Unexpected clip content type")
                            for chunk in response.iter_bytes():
                                body.extend(chunk)
                                if len(body)>24*1024**2:
                                    raise ValueError("Clip above 24 MiB limit")
                        if not body:
                            raise ValueError("Empty clip")
                        name = window["name"]+".mp4"
                        archive.writestr(name,body)
                        window.update(file=name,bytes=len(body),sha256=hashlib.sha256(body).hexdigest())
                    except Exception as exc:
                        # Do not print exception strings containing upstream details.
                        window["error"] = type(exc).__name__ + (": "+str(exc) if isinstance(exc,ValueError) else "")
                archive.writestr("report.json",json.dumps(report,indent=2))
            print(json.dumps(report,indent=2),file=sys.stderr,flush=True)
            bundle.seek(0)
            shutil.copyfileobj(bundle,sys.stdout.buffer)
    finally:
        upstream.client.close()


if __name__ == "__main__":
    main()
