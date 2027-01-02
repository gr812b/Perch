"""Bounded RT-DETR-L evidence extraction on local clips, never production publishing.

The input is a local video, not a Frigate detection or a species label. Track IDs
are clip-local hypotheses; between-detector positions are estimates, not images
verified to contain a bird. Reuse the decision experiment's detector/association.
"""
from __future__ import annotations

import argparse
import collections
import gzip
import json
import math
import os
import re
import time
from pathlib import Path

import baseline_spike as b
import decision_spike as d
import expanded_spike as x

CANDIDATE = next(c for c in d.CANDIDATES if c.name == "detr-full")


def choose_samples(rows, count=6, spacing=.25):
    """Pick good, temporally separated measured candidates; never rank estimates."""
    chosen = []
    for row in sorted(rows, key=lambda r: (-r["rank"], r["frame"])):
        q = row["quality"]
        if q["green"] > .90 or q["area"] < 32 * 32:
            continue
        if all(abs(row["seconds"] - v["seconds"]) >= spacing for v in chosen):
            chosen.append(row)
            if len(chosen) == count:
                break
    return sorted(chosen, key=lambda r: r["frame"])


def track_frames(frames, detector, output, *, rate=5., count=6, deadline=float("inf")):
    """One detection at each source-time cadence, output all decoded-frame positions."""
    search = d.Search(CANDIDATE, {"rtdetr-l": detector})
    tracker = d.Associator("appearance", 5 if rate == 5 else 10)
    tracks = {}
    next_sample = 0.
    last = None
    n = calls = 0
    detector_seconds = 0.
    elapsed = 0.
    start = time.monotonic()
    for i, t, frame in frames:
        if time.monotonic() >= deadline:
            raise TimeoutError("Clip exceeded pilot time budget")
        if not math.isfinite(t) or (last is not None and t <= last):
            raise ValueError("Decoder produced non-increasing timestamps")
        h, w = frame.shape[:2]
        discontinuity = last is not None and t - last > .8
        changed = search.context(frame)
        if discontinuity or changed:
            tracker.reset()
        if t + 1e-6 >= next_sample or discontinuity or changed:
            measured, _, cost, c = search.detect(frame, i)
            detector_seconds += cost
            calls += c
            # Skip missed ticks rather than requesting multiple measurements of one image.
            next_sample = (math.floor((t + 1e-6) * rate) + 1) / rate
        else:
            measured = None
        positions = tracker.step(measured, frame, t)
        for pos in positions:
            ident = pos["id"]
            track = tracks.setdefault(ident, {"id": ident, "first_seconds": t,
                "last_measured_seconds": None, "last_position_seconds": t,
                "measured": [], "estimated_count": 0})
            track["last_position_seconds"] = t
            if pos["source"] != "detector":
                track["estimated_count"] += 1
                continue
            q = d.quality(frame, pos["box"])
            rank = math.log1p(q["area"]) + math.log1p(q["sharpness"]) - 20 * q["green"]
            track["last_measured_seconds"] = t
            track["measured"].append({"frame": i, "seconds": t, "box": pos["box"],
                "score": pos["score"], "model": pos["model"], "quality": q, "rank": rank,
                "source": "detector", "width": w, "height": h})
        output.write(json.dumps({"frame": i, "seconds": t, "width": w, "height": h,
            "scene_change": changed, "timestamp_gap": discontinuity,
            "measurements": measured, "positions": positions}, separators=(",", ":")) + "\n")
        n += 1
        if last is not None:
            elapsed = t - last
        last = t
        if n % 150 == 0:
            print(f"  {n} frames, {t:.2f}s source, {time.monotonic()-start:.1f}s wall", flush=True)
    if not n:
        raise ValueError("No readable frames")
    for track in tracks.values():
        measured = track.pop("measured")
        track["measured_count"] = len(measured)
        track["samples"] = choose_samples(measured, count)
    return {"frames": n, "source_seconds": last + (elapsed or .04),
            "detector_calls": calls, "detector_seconds": detector_seconds,
            "tracks": list(tracks.values())}


def write_crops(source, tracks, directory, deadline):
    """Exact-index second decode. Record padded native crop coordinates and a digest."""
    import cv2
    pending = collections.defaultdict(list)
    for track in tracks:
        for sample in track["samples"]:
            pending[sample["frame"]].append((track["id"], sample))
    if not pending:
        return 0
    directory.mkdir()
    written = 0
    for i, t, frame in b.read_frames(source):
        if time.monotonic() >= deadline:
            raise TimeoutError("Crop export exceeded pilot time budget")
        for ident, s in pending.pop(i, []):
            h, w = frame.shape[:2]
            if (w, h) != (s["width"], s["height"]) or abs(t - s["seconds"]) > .001:
                raise ValueError("Second decode differs from measured source frame")
            l, top, r, bottom = s["box"]
            dx, dy = .10 * (r - l), .10 * (bottom - top)
            box = [max(0, math.floor(l-dx)), max(0, math.floor(top-dy)),
                   min(w, math.ceil(r+dx)), min(h, math.ceil(bottom+dy))]
            a, z, c, e = box
            ok, encoded = cv2.imencode(".jpg", frame[z:e, a:c], [cv2.IMWRITE_JPEG_QUALITY, 95])
            if not ok:
                raise RuntimeError("JPEG crop encoding failed")
            path = directory / f"track-{ident.replace(':', '-')}-frame-{i:06}.jpg"
            path.write_bytes(encoded.tobytes())
            s.update(crop=f"crops/{path.name}", crop_box=box, crop_sha256=x.digest(path))
            written += 1
        if not pending:
            break
    if pending:
        raise ValueError("Selected source frames missing during crop export")
    return written


def prepare_inputs(args):
    if args.manifest:
        base = args.manifest.resolve().parent
        data = json.loads(args.manifest.read_text(encoding="utf-8"))
        by_id = {c["id"]: c for c in data["clips"]}
        if not args.ids:
            raise ValueError("Specify --ids for the small regression set")
        result = [(ident, x.source_path(base, by_id[ident]), by_id[ident]["sha256"])
                  for ident in args.ids]
    else:
        if args.ids:
            raise ValueError("--ids requires --manifest")
        paths = sorted(args.directory.glob("*.mp4")) if args.directory else args.inputs
        result = [(p.stem, p.resolve(), None) for p in paths]
    if not 1 <= len(result) <= 12 or len({ident for ident, _, _ in result}) != len(result):
        raise ValueError("Choose 1–12 clips with distinct IDs")
    for ident, path, _ in result:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", ident) or not path.is_file():
            raise ValueError(f"Invalid clip ID or missing input: {ident}")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--manifest", type=Path)
    inputs.add_argument("--inputs", type=Path, nargs="+")
    inputs.add_argument("--directory", type=Path, help="Flat directory of up to 12 MP4 clips")
    parser.add_argument("--ids", nargs="+")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cuda")
    parser.add_argument("--rate", type=float, choices=(2.5, 5.), default=5.)
    parser.add_argument("--threads", type=int, choices=(1, 2, 4), default=2)
    parser.add_argument("--max-seconds", type=float, default=30.)
    parser.add_argument("--minutes", type=float, default=30.)
    parser.add_argument("--models-dir", type=Path, default=x.LOCAL/"models")
    parser.add_argument("--decision-settings", type=Path,
                        help="Verify weights against the completed decision experiment")
    args = parser.parse_args()
    if not 1 <= args.max_seconds <= 120 or not 1 <= args.minutes <= 120:
        parser.error("Invalid pilot time bound")
    sources = prepare_inputs(args)
    weights = x.weight_path(args.models_dir.resolve(), "rtdetr-l")
    if not weights.is_file():
        raise FileNotFoundError(f"Missing previously tested checkpoint: {weights}")
    weight_hash = x.digest(weights)
    if args.decision_settings:
        prior = json.loads(args.decision_settings.read_text(encoding="utf-8"))
        if prior["weights"]["rtdetr-l"] != weight_hash:
            raise ValueError("Checkpoint differs from decision experiment")
    os.environ.setdefault("YOLO_CONFIG_DIR", str(x.LOCAL/"ultralytics-config"))
    os.environ.setdefault("YOLO_AUTOINSTALL", "false")
    from importlib.metadata import version
    cv2, _, _ = x.setup_runtime(args.device, args.threads, args.models_dir.resolve())
    b.MAX_SECONDS = args.max_seconds
    root = args.out.resolve()
    root.mkdir(parents=True, exist_ok=False)
    config = {"model": "rtdetr-l", "weight_sha256": weight_hash,
        "policy": CANDIDATE.__dict__, "device": args.device, "rate": args.rate,
        "threads": args.threads, "max_seconds": args.max_seconds,
        "code": {p.name: x.digest(p) for p in (Path(__file__), Path(d.__file__),
            Path(x.__file__), Path(b.__file__), Path(__file__).with_name("association.py"))},
        "versions": {p: version(p) for p in ("torch", "ultralytics", "opencv-python")},
        "units": "clip-relative seconds; native pixel XYXY; clip-local track hypotheses"}
    x.emit(root/"settings.json", config)
    started = time.monotonic()
    deadline = started + args.minutes * 60
    detector = x.Detector("rtdetr-l")
    results = []
    for ident, path, expected in sources:
        begin = time.monotonic()
        if begin >= deadline:
            results.append({"id": ident, "status": "not_attempted_budget"})
            continue
        target = root/ident
        target.mkdir()
        print(f"Processing {ident} ({args.device}, {args.rate:g} Hz)", flush=True)
        try:
            checksum = x.digest(path)
            if expected and checksum != expected:
                raise ValueError("Source hash mismatch")
            cap = cv2.VideoCapture(str(path))
            declared_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            fps = cap.get(cv2.CAP_PROP_FPS) or 25.
            cap.release()
            with gzip.open(target/"positions.jsonl.gz", "wt", encoding="utf-8", compresslevel=3) as f:
                result = track_frames(b.read_frames(path), detector, f, rate=args.rate, deadline=deadline)
            result["crop_count"] = write_crops(path, result["tracks"], target/"crops", deadline)
            if x.digest(path) != checksum:
                raise ValueError("Source changed during extraction")
            result.update(id=ident, source=path.name, source_sha256=checksum, nominal_fps=fps,
                declared_frames=declared_frames, source_complete=(result["frames"] == declared_frames
                    if declared_frames > 0 else None), wall_seconds=time.monotonic()-begin, status="done")
            result["rtf"] = result["wall_seconds"] / result["source_seconds"]
            result["track_count"] = len(result["tracks"])
            result["confirmed_hypotheses"] = sum(t["measured_count"] >= 2 for t in result["tracks"])
            x.emit(target/"manifest.json", result)
            results.append({k: v for k, v in result.items() if k != "tracks"})
        except Exception as exc:
            results.append({"id": ident, "status": "error", "error": f"{type(exc).__name__}: {exc}"})
        x.emit(root/"summary.json", results)
        print(json.dumps(results[-1]), flush=True)
    x.emit(root/"summary.json", results)
    if any(r["status"] != "done" for r in results):
        raise SystemExit("Some clips were incomplete; inspect summary.json")


if __name__ == "__main__":
    main()
