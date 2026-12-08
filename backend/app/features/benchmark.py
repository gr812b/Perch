"""CPU bird-detection experiment. Optional ML imports are isolated from the API."""

import argparse
import json
import random
import statistics
import time
from collections import defaultdict
from importlib.metadata import version
from pathlib import Path

Box = tuple[float, float, float, float]
Detection = tuple[Box, float]


def iou(a: Box, b: Box) -> float:
    overlap = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(
        0, min(a[3], b[3]) - max(a[1], b[1])
    )
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - overlap
    return overlap / union if union > 0 else 0.0


def nms(detections: list[Detection], threshold: float = 0.5) -> list[Detection]:
    kept: list[Detection] = []
    for item in sorted(detections, key=lambda d: -d[1]):
        if all(iou(item[0], other[0]) <= threshold for other in kept):
            kept.append(item)
    return kept


def match(
    predictions: list[Detection], truth: list[Box], threshold: float = 0.5
) -> tuple[set[int], int]:
    """Confidence-ordered, one-to-one matches; duplicates are false positives."""
    matched: set[int] = set()
    false_positives = 0
    for box, _ in sorted(predictions, key=lambda d: -d[1]):
        remaining = [(iou(box, target), i) for i, target in enumerate(truth) if i not in matched]
        best, index = max(remaining, default=(0.0, -1))
        if index >= 0 and best >= threshold:
            matched.add(index)
        else:
            false_positives += 1
    return matched, false_positives


def tiles(width: int, height: int, size: int, overlap: float) -> list[tuple[int, int, int, int]]:
    if size == 0:
        return [(0, 0, width, height)]
    stride = max(1, int(size * (1 - overlap)))

    def starts(length: int) -> list[int]:
        end = max(0, length - size)
        return sorted(set(range(0, end + 1, stride)) | {end})

    return [
        (x, y, min(x + size, width), min(y + size, height))
        for y in starts(height)
        for x in starts(width)
    ]


def size_band(box: Box) -> str:
    extent = max(box[2] - box[0], box[3] - box[1])
    return next((f"<{limit}" for limit in (20, 40, 80, 150, 300) if extent < limit), ">=300")


def read_coco(path: Path, positive: int, negative: int, seed: int):
    data = json.loads(path.read_text())
    bird_ids = {c["id"] for c in data["categories"] if c["name"].lower() == "bird"}
    if not bird_ids:
        raise ValueError("Annotation file does not define a bird category")
    boxes = defaultdict(list)
    crowds = set()
    for ann in data["annotations"]:
        if ann["category_id"] not in bird_ids:
            continue
        if ann.get("iscrowd"):
            crowds.add(ann["image_id"])
            continue
        x, y, w, h = ann["bbox"]
        if w > 0 and h > 0:
            boxes[ann["image_id"]].append((x, y, x + w, y + h))
    images = sorted(data["images"], key=lambda im: im["id"])
    positives = [im for im in images if im["id"] in boxes and im["id"] not in crowds]
    negatives = [im for im in images if im["id"] not in boxes and im["id"] not in crowds]
    rng = random.Random(seed)
    selected = rng.sample(positives, min(positive, len(positives))) + rng.sample(
        negatives, min(negative, len(negatives))
    )
    if not selected:
        raise ValueError("No eligible images selected")
    return [(im, boxes[im["id"]]) for im in selected]


def make_detector(args):
    import torch

    torch.set_num_threads(args.threads)
    torch.set_num_interop_threads(1)
    if args.model == "rfdetr-nano":
        from rfdetr import RFDETRNano

        model = RFDETRNano(device="cpu")

        def detect(image):
            results = model.predict(image, threshold=args.confidence, include_source_image=False)
            # COCO sparse category ID 16 is bird (not the contiguous YOLO index 14).
            return [
                (tuple(map(float, box)), float(score))
                for box, score, cls in zip(
                    results.xyxy, results.confidence, results.class_id, strict=True
                )
                if int(cls) == 16
            ]

        return detect, {"rfdetr": version("rfdetr"), "torch": version("torch")}

    from ultralytics import YOLO

    model = YOLO(args.model)
    if args.export_openvino:
        model = YOLO(model.export(format="openvino", imgsz=args.imgsz, device="cpu"))

    def detect(image):
        result = model.predict(
            image, imgsz=args.imgsz, conf=args.confidence, device="cpu", verbose=False
        )[0]
        return [
            (tuple(map(float, box)), float(score))
            for box, score, cls in zip(
                result.boxes.xyxy.tolist(),
                result.boxes.conf.tolist(),
                result.boxes.cls.tolist(),
                strict=True,
            )
            if result.names[int(cls)].lower() == "bird"
        ]

    versions = {"ultralytics": version("ultralytics"), "torch": version("torch")}
    if args.export_openvino:
        versions["openvino"] = version("openvino")
    return detect, versions


def ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def run(args) -> dict:
    from PIL import Image

    samples = read_coco(args.annotations, args.positive, args.negative, args.seed)
    for image, _ in samples:
        if not (args.images / image["file_name"]).is_file():
            raise FileNotFoundError(image["file_name"])
    start = time.perf_counter()
    detect, versions = make_detector(args)
    setup_seconds = time.perf_counter() - start
    with Image.open(args.images / samples[0][0]["file_name"]) as source:
        detect(source.convert("RGB").crop((0, 0, min(source.width, 640), min(source.height, 640))))

    timings = []
    rows = []
    bands = defaultdict(lambda: {"truth": 0, "matched": 0})
    tp = fp = fn = negative_images = negative_alerts = 0
    for image, truth in samples:
        with Image.open(args.images / image["file_name"]) as source:
            frame = source.convert("RGB")
        if frame.size != (image["width"], image["height"]):
            raise ValueError(f"Image dimensions mismatch: {image['file_name']}")
        start = time.perf_counter()
        windows = tiles(frame.width, frame.height, args.tile, args.overlap)
        predictions = []
        for x, y, right, bottom in windows:
            for (x1, y1, x2, y2), score in detect(frame.crop((x, y, right, bottom))):
                predictions.append(((x1 + x, y1 + y, x2 + x, y2 + y), score))
        if len(windows) > 1:
            predictions = nms(predictions)
        elapsed = time.perf_counter() - start
        timings.append(elapsed)
        matched, false_positive = match(predictions, truth, args.match_iou)
        tp += len(matched)
        fp += false_positive
        fn += len(truth) - len(matched)
        negative_images += not truth
        negative_alerts += not truth and bool(predictions)
        for i, box in enumerate(truth):
            band = bands[size_band(box)]
            band["truth"] += 1
            band["matched"] += i in matched
        rows.append(
            {
                "image_id": image["id"],
                "file": image["file_name"],
                "truth": truth,
                "predictions": predictions,
                "tiles": len(windows),
                "seconds": elapsed,
            }
        )
    return {
        "schema_version": 1,
        "model": args.model,
        "versions": versions,
        "settings": {
            "threads": args.threads,
            "imgsz_yolo_only": args.imgsz,
            "tile": args.tile,
            "overlap": args.overlap,
            "confidence": args.confidence,
            "match_iou": args.match_iou,
            "seed": args.seed,
            "export_openvino": args.export_openvino,
        },
        "setup_seconds": setup_seconds,
        "images": len(rows),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": ratio(tp, tp + fp),
        "recall": ratio(tp, tp + fn),
        "negative_image_alert_rate": ratio(negative_alerts, negative_images),
        "recall_by_max_box_extent_px": {
            key: {**value, "recall": ratio(value["matched"], value["truth"])}
            for key, value in sorted(bands.items())
        },
        "median_frame_ms": 1000 * statistics.median(timings),
        "serial_frames_per_second": len(timings) / sum(timings),
        "rows": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--annotations", type=Path, required=True)
    parser.add_argument("--images", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model", default="yolov8n.pt")
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--imgsz", type=int, default=640)
    parser.add_argument("--tile", type=int, default=0)
    parser.add_argument("--overlap", type=float, default=0.2)
    parser.add_argument("--confidence", type=float, default=0.25)
    parser.add_argument("--match-iou", type=float, default=0.5)
    parser.add_argument("--positive", type=int, default=40)
    parser.add_argument("--negative", type=int, default=40)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--export-openvino", action="store_true")
    args = parser.parse_args()
    if (
        args.threads < 1
        or args.imgsz < 32
        or args.tile < 0
        or not 0 <= args.overlap < 1
        or not 0 < args.confidence <= 1
        or not 0 < args.match_iou <= 1
        or min(args.positive, args.negative) < 0
        or (args.model == "rfdetr-nano" and args.export_openvino)
    ):
        parser.error("Invalid benchmark settings")
    if args.output.exists():
        parser.error("Output already exists; choose a new report path")
    report = run(args)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as file:
        json.dump(report, file, indent=2, allow_nan=False)
    print(json.dumps({key: value for key, value in report.items() if key != "rows"}, indent=2))


if __name__ == "__main__":
    main()
