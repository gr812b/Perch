"""Offline vertical slice: bounded capture -> visual/audio evidence and review artifacts."""

import argparse
import csv
import gc
import json
import math
import os
import subprocess
import tempfile
import time
from argparse import Namespace
from importlib.metadata import version
from pathlib import Path

from app.features.benchmark import iou, make_detector, nms, tiles
from app.features.ingest import capture


def associate(active, detections, timestamp, max_gap, threshold):
    """Greedy one-to-one IoU baseline; track IDs are local to one clip."""
    candidates = []
    for track in active:
        if timestamp - track["last_seconds"] > max_gap:
            continue
        for index, (box, _) in enumerate(detections):
            score = iou(track["last_box"], box)
            if score >= threshold:
                candidates.append((score, track["id"], index))
    assigned = {}
    used = set()
    for _, track_id, index in sorted(candidates, reverse=True):
        if track_id not in used and index not in assigned:
            assigned[index] = track_id
            used.add(track_id)
    return assigned


def visual(media, directory, stream, args, detect):
    """Decode a fixed sampling grid, preserve native crops, write sampled preview."""
    import cv2
    import numpy as np
    from PIL import Image

    width, height = stream["width"], stream["height"]
    crop_dir = directory / "bird_crops"
    crop_dir.mkdir()
    preview = directory / "annotated.mp4"
    writer = cv2.VideoWriter(
        str(preview), cv2.VideoWriter_fourcc(*"mp4v"), args.fps, (width, height)
    )
    if not writer.isOpened():
        raise RuntimeError("Cannot create annotated preview")
    command = [
        "ffmpeg", "-nostdin", "-v", "error", "-xerror", "-noautorotate",
        "-i", str(media), "-map", "0:v:0", "-an", "-vf", f"fps={args.fps}:start_time=0",
        "-pix_fmt", "rgb24", "-f", "rawvideo", "-threads", "1", "pipe:1",
    ]
    tracks = {}
    frame_count = 0
    start = time.perf_counter()
    windows = tiles(width, height, args.tile, args.overlap)
    try:
        with (directory / "frames.jsonl").open("x") as evidence:
            process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            try:
                assert process.stdout is not None
                size = width * height * 3
                while raw := process.stdout.read(size):
                    if len(raw) != size:
                        raise RuntimeError("Incomplete decoded frame")
                    timestamp = frame_count / args.fps
                    frame = np.frombuffer(raw, dtype=np.uint8).reshape(height, width, 3)
                    image = Image.fromarray(frame)
                    detections = []
                    for x, y, right, bottom in windows:
                        for (x1, y1, x2, y2), score in detect(image.crop((x, y, right, bottom))):
                            box = (
                                max(x, x1 + x), max(y, y1 + y),
                                min(right, x2 + x), min(bottom, y2 + y),
                            )
                            if box[2] > box[0] and box[3] > box[1]:
                                detections.append((box, score))
                    if len(windows) > 1:
                        detections = nms(detections)
                    ids = associate(
                        tracks.values(), detections, timestamp, args.max_gap, args.track_iou
                    )
                    rendered = cv2.cvtColor(frame, cv2.COLOR_RGB2BGR)
                    observations = []
                    for index, (box, score) in enumerate(detections):
                        track_id = ids.get(index)
                        if track_id is None:
                            track_id = len(tracks) + 1
                            tracks[track_id] = {
                                "id": track_id, "first_seconds": timestamp,
                                "best_score": -1.0, "detections": 0,
                            }
                        track = tracks[track_id]
                        track["last_seconds"] = timestamp
                        track["last_box"] = box
                        track["detections"] += 1
                        x1, y1 = math.floor(box[0]), math.floor(box[1])
                        x2, y2 = math.ceil(box[2]), math.ceil(box[3])
                        # A simple confidence-weighted area heuristic, not a sharpness metric.
                        quality = score * math.sqrt((x2 - x1) * (y2 - y1))
                        if quality > track["best_score"]:
                            crop = crop_dir / f"track-{track_id:05d}.jpg"
                            image.crop((x1, y1, x2, y2)).save(crop, quality=95)
                            track.update(
                                best_score=quality, best_seconds=timestamp,
                                crop=str(crop.relative_to(directory)),
                            )
                        observations.append({"track_id": track_id, "box": box, "score": score})
                        cv2.rectangle(rendered, (x1, y1), (x2 - 1, y2 - 1), (30, 220, 30), 2)
                        cv2.putText(
                            rendered, f"bird #{track_id} {score:.2f}", (x1, max(15, y1 - 5)),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.55, (30, 220, 30), 2,
                        )
                    writer.write(rendered)
                    evidence.write(json.dumps({
                        "sample_seconds": timestamp, "detections": observations,
                    }, allow_nan=False) + "\n")
                    frame_count += 1
                if process.wait() != 0:
                    raise RuntimeError("FFmpeg visual decoding failed")
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
                if process.stdout:
                    process.stdout.close()
    finally:
        writer.release()
    if not frame_count or not preview.is_file() or preview.stat().st_size == 0:
        raise RuntimeError("No reviewable frames produced")
    return list(tracks.values()), {
        "sampled_frames": frame_count,
        "tiles_per_frame": len(windows),
        "wall_seconds": time.perf_counter() - start,
        "sampling_fps": args.fps,
        "timestamp_basis": "fixed video sample grid, relative to video start",
        "preview_has_audio": False,
    }


def classify(tracks, directory, species_path, threads):
    """Closed-list BioCLIP cosine rankings, explicitly not calibrated probabilities."""
    import open_clip
    import torch
    from PIL import Image

    labels = list(dict.fromkeys(
        line.strip() for line in species_path.read_text().splitlines()
        if line.strip() and not line.startswith("#")
    ))
    if len(labels) < 2:
        raise ValueError("Species list needs at least two candidate names")
    model_id = "hf-hub:imageomics/bioclip-2"
    if tracks:
        torch.set_num_threads(threads)
        model, _, preprocess = open_clip.create_model_and_transforms(model_id, device="cpu")
        tokenizer = open_clip.get_tokenizer(model_id)
        model.eval()
        with torch.inference_mode():
            texts = tokenizer([f"a photo of a {name}" for name in labels])
            features = torch.nn.functional.normalize(model.encode_text(texts), dim=-1)
            for track in tracks:
                with Image.open(directory / track["crop"]) as crop:
                    tensor = preprocess(crop.convert("RGB")).unsqueeze(0)
                vector = torch.nn.functional.normalize(model.encode_image(tensor), dim=-1)
                scores = (vector @ features.T).squeeze(0)
                values, indices = scores.topk(min(5, len(labels)))
                track["species_candidates"] = [
                    {"label": labels[i], "cosine_similarity": value}
                    for value, i in zip(values.tolist(), indices.tolist(), strict=True)
                ]
    return {
        "status": "completed" if tracks else "no_visual_tracks",
        "model": model_id,
        "open_clip_version": version("open-clip-torch"),
        "candidate_labels": labels,
        "accepted_species": None,
        "score_semantics": "closed-list cosine similarity; not calibrated; unknown remains possible",
    }


def read_birdnet_csv(path):
    with path.open(newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file)
        columns = {
            "Start (s)", "End (s)", "Scientific name", "Common name", "Confidence",
        }
        if not columns <= set(reader.fieldnames or []):
            raise ValueError("Unexpected BirdNET CSV format")
        return [
            {
                "start_seconds": float(row["Start (s)"]),
                "end_seconds": float(row["End (s)"]),
                "scientific_name": row["Scientific name"],
                "common_name": row["Common name"],
                "score": float(row["Confidence"]),
                "location": None,
            }
            for row in reader
        ]


def acoustic(media, directory, executable, threads, confidence):
    """BirdNET 3.0 runs in a separate environment; raw results retained."""
    wav = directory / "audio.wav"
    results = directory / "birdnet"
    results.mkdir()
    subprocess.run([
        "ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", str(media),
        "-map", "0:a:0", "-vn", "-ac", "1", "-ar", "48000", str(wav),
    ], check=True, timeout=300)
    subprocess.run([
        executable, str(wav), "-o", str(results), "--birdnet", "3.0",
        "--rtype", "csv", "--min_conf", str(confidence),
        "--n_workers", "1", "--n_producers", "1", "--split_tables",
    ], check=True, timeout=3600, env={**os.environ, "OMP_NUM_THREADS": str(threads), "MKL_NUM_THREADS": str(threads)})
    tables = sorted(results.rglob("*.BirdNET.results.csv"))
    if len(tables) != 1:
        raise RuntimeError("Expected exactly one per-file BirdNET CSV; check analyzer version")
    return {
        "status": "completed",
        "model": "BirdNET 3.0",
        "timestamp_basis": "relative to extracted audio start; not synchronized to video",
        "detections": read_birdnet_csv(tables[0]),
    }


def analyze(recording, args, detector_factory=make_detector, classifier=classify, audio=acoustic):
    """Keep the original even when analysis fails. Publish only complete analysis folders."""
    metadata = json.loads((recording / "metadata.json").read_text())
    stream = next(item for item in metadata["streams"] if item["codec_type"] == "video")
    media = recording / metadata["media_file"]
    destination = recording / "analysis"
    if destination.exists():
        raise FileExistsError("Analysis already exists; use another capture")
    with tempfile.TemporaryDirectory(prefix=".analysis-", dir=recording) as temporary:
        directory = Path(temporary)
        model_args = Namespace(
            model=args.model, threads=args.threads, imgsz=args.imgsz,
            confidence=args.confidence, export_openvino=args.export_openvino,
        )
        detect, versions = detector_factory(model_args)
        tracks, performance = visual(media, directory, stream, args, detect)
        del detect
        gc.collect()
        classification = {"status": "disabled", "accepted_species": None}
        if args.species:
            classification = classifier(tracks, directory, args.species, args.threads)
        gc.collect()
        audio_result = {"status": "disabled", "detections": []}
        if args.birdnet:
            audio_result = (
                audio(media, directory, args.birdnet, args.threads, args.audio_confidence)
                if metadata["has_audio"] else {"status": "no_audio", "detections": []}
            )
        report = {
            "schema_version": 1,
            "capture_id": metadata["capture_id"],
            "source": "../recording.mkv",
            "detector": {"model": args.model, "versions": versions},
            "settings": {
                "fps": args.fps, "tile": args.tile, "overlap": args.overlap,
                "imgsz": args.imgsz, "threads": args.threads,
                "confidence": args.confidence, "max_gap": args.max_gap,
                "track_iou": args.track_iou, "export_openvino": args.export_openvino,
                "audio_confidence": args.audio_confidence,
            },
            "performance": performance,
            "classification": classification,
            "visual_tracks": tracks,
            "acoustic": audio_result,
            "limitations": [
                "Track IDs are clip-local hypotheses, not individual identities or visit counts.",
                "No audio-visual association or calibrated species acceptance yet.",
                "Sampled preview omits audio; original recording is preserved.",
            ],
        }
        (directory / "observations.json").write_text(
            json.dumps(report, indent=2, allow_nan=False) + "\n"
        )
        directory.rename(destination)
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sources = parser.add_mutually_exclusive_group(required=True)
    sources.add_argument("--file", type=Path)
    sources.add_argument("--rtsp", action="store_true")
    sources.add_argument("--recording", type=Path, help="Analyze an existing capture directory")
    parser.add_argument("--output", type=Path, default=Path("recordings"))
    parser.add_argument("--seconds", type=int, default=30)
    parser.add_argument("--model", default="yolov8n.pt")
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--fps", type=float, default=2)
    parser.add_argument("--imgsz", type=int, default=640)
    parser.add_argument("--tile", type=int, default=0)
    parser.add_argument("--overlap", type=float, default=0.2)
    parser.add_argument("--confidence", type=float, default=0.25)
    parser.add_argument("--track-iou", type=float, default=0.2)
    parser.add_argument("--max-gap", type=float, default=2)
    parser.add_argument("--export-openvino", action="store_true")
    parser.add_argument("--species", type=Path, help="Candidate names, one per line")
    parser.add_argument("--birdnet", help="Path to BirdNET 3.0 birdnet-analyze executable")
    parser.add_argument("--audio-confidence", type=float, default=0.25)
    args = parser.parse_args()
    if not (
        0.1 <= args.fps <= 10 and 1 <= args.threads <= 32 and args.imgsz >= 32
        and args.tile >= 0 and 0 <= args.overlap < 1 and 0 < args.confidence <= 1
        and 0 < args.track_iou <= 1 and 0 < args.max_gap <= 60
        and 0 < args.audio_confidence <= 0.99
        and not (args.export_openvino and args.model == "rfdetr-nano")
    ):
        parser.error("Invalid analysis settings")
    if args.recording:
        recording = args.recording
    else:
        source = os.environ.get("PERCH_RTSP_URL", "") if args.rtsp else str(args.file)
        recording = capture(source, "rtsp" if args.rtsp else "file", args.output, args.seconds)
    print(f"Capture preserved: {recording}", flush=True)
    print(analyze(recording, args))


if __name__ == "__main__":
    main()
