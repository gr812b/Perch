"""Local, CPU-only inference contracts for the two benchmarked model artifacts.

Models are supplied by the operator, never downloaded by the service. The
taxonomy crosswalk is an ordered label catalogue, not observation ground truth.
"""

import re
from collections import defaultdict
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from app.features.observation_store import canonical
from app.features.tracking import valid_box

ROPE = "rope_vit_b14_inat21"
BINOCULAR = "medium_birds_na_binocular_candidate"
POLICY = "same-frame-consensus-v1"
ROPE_MIN = 0.45
BINOCULAR_MIN = 0.65
ARTIFACTS = {
    f"{ROPE}.onnx": "59e80421d89d3018af817c09d1ab9da4b0e379830302d04d3c660dece5e3c0aa",
    f"{ROPE}_labels.txt": "6ec358029cdad4cb9182e159f7eee44fba5a3842e2c81590e2b8a2f11cc0f188",
    f"{BINOCULAR}.onnx": "5c3e6b63f865dd94b1c283e551e892c2a45cb5499f06d87daf888c1d7266d015",
    "model.onnx.data": "46d188c7baa1c917d23115d1d8f9e8a469796e50ae7e3dbdb45972320e55bcca",
    f"{BINOCULAR}_labels.txt": "040ef98617b146efe34fa8db4276d191226de69332a1219749dde991472beb11",
}


def file_digest(path):
    with path.open("rb") as handle:
        digest = sha256()
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
        return digest.hexdigest()


def normalized(text):
    return text.strip().casefold().replace("’", "'")


def scientific_label(text):
    # iNat21 ordered labels may include a numeric ID and taxonomic hierarchy.
    parts = text.strip().split("_")
    if len(parts) > 1 and parts[0].isdigit():
        for idx in range(len(parts) - 1, 1, -1):
            if parts[idx].islower():
                first = idx
                while first > 1 and parts[first - 1].islower():
                    first -= 1
                if parts[first - 1][:1].isupper():
                    return " ".join(parts[first - 1 : idx + 1])
                break
    return text.strip()


def common_label(text):
    return re.sub(r"\s+\([^()]+\)$", "", text.strip())


def crosswalk(path):
    mapping = {}
    for line in path.read_text().splitlines():
        match = re.fullmatch(r"(.+?)\s*\(([^()]+)\)", line.strip())
        if match:
            scientific, common = match.groups()
            key = normalized(scientific)
            if key in mapping and mapping[key] != common:
                raise ValueError("Ambiguous scientific label crosswalk")
            mapping[key] = common
    if len(mapping) < 500:
        raise ValueError("Incomplete bird taxonomy crosswalk")
    return mapping


class OnnxClassifier:
    def __init__(self, root, name, threads):
        import onnxruntime as ort

        self.name = name
        self.labels = [
            (scientific_label(line) if name == ROPE else common_label(line))
            for line in (root / f"{name}_labels.txt").read_text().splitlines()
            if line.strip()
        ]
        expected = 10000 if name == ROPE else 555
        if len(self.labels) != expected:
            raise ValueError(f"Unexpected label count for {name}")
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = 1
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        self.session = ort.InferenceSession(
            str(root / f"{name}.onnx"),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )
        inputs = self.session.get_inputs()
        if len(inputs) != 1 or inputs[0].type != "tensor(float)":
            raise ValueError(f"Unexpected input contract for {name}")
        self.input = inputs[0].name

    def predict(self, image):
        import numpy as np
        from PIL import Image

        if self.name == ROPE:
            w, h = image.size
            scale = 224 / min(w, h)
            w, h = max(224, round(w * scale)), max(224, round(h * scale))
            image = image.resize((w, h), Image.Resampling.BICUBIC)
            left, top = round((w - 224) / 2), round((h - 224) / 2)
            image = image.crop((left, top, left + 224, top + 224))
            mean, std = [0.5248, 0.5372, 0.5086], [0.2135, 0.2103, 0.2622]
        else:
            image = image.resize((224, 224), Image.Resampling.BILINEAR)
            mean, std = [0.485, 0.456, 0.406], [0.229, 0.224, 0.225]
        arr = np.asarray(image, dtype=np.float32) / 255
        arr = ((arr - np.asarray(mean)) / np.asarray(std)).transpose(2, 0, 1)
        output = self.session.run(None, {self.input: arr[None].astype(np.float32)})[0]
        logits = np.asarray(output, dtype=np.float32).reshape(-1)
        if logits.size != len(self.labels) or not np.isfinite(logits).all():
            raise ValueError("Invalid classification output")
        probabilities = np.exp(np.clip(logits - logits.max(), -80, 0))
        probabilities /= probabilities.sum()
        if self.name == BINOCULAR:
            grouped = defaultdict(float)
            for label, score in zip(self.labels, probabilities):
                grouped[label] += float(score)
            return [
                {"label": label, "score": min(1.0, score)}
                for label, score in sorted(grouped.items(), key=lambda x: -x[1])[:5]
            ]
        return [
            {"label": self.labels[i], "score": float(probabilities[i])}
            for i in np.argsort(probabilities)[::-1][:5]
        ]


def crop_frame(data, box):
    """Reject visibly corrupt green decoder output, not monochrome night frames."""
    import numpy as np
    from PIL import Image

    if not valid_box(box):
        return None, "invalid_box"
    try:
        with Image.open(BytesIO(data)) as source:
            if source.width * source.height > 20_000_000:
                return None, "oversized_frame"
            source.load()
            x, y, w, h = box
            bounds = (
                max(0, int((x - 0.15 * w) * source.width)),
                max(0, int((y - 0.15 * h) * source.height)),
                min(source.width, int((x + 1.15 * w) * source.width + 0.999)),
                min(source.height, int((y + 1.15 * h) * source.height + 0.999)),
            )
            crop = source.crop(bounds).convert("RGB")
    except (OSError, ValueError, Image.DecompressionBombError):
        return None, "decode_error"
    if min(crop.size) < 8:
        return None, "tiny_crop"
    rgb = np.asarray(crop.resize((96, 96)), dtype=np.int16)
    green = rgb[:, :, 1] - np.maximum(rgb[:, :, 0], rgb[:, :, 2])
    if float(np.mean(green > 25)) > 0.9:
        return None, "extreme_green"
    return crop, None


def choose_samples(track, snapshot_at, limit):
    """Best saved snapshot first, then time-separated measured evidence."""
    if track.origin is None:
        return []
    candidates = [s for s in track.samples if not s.estimated and valid_box(s.box)]
    if not candidates:
        return []
    first = (
        min(candidates, key=lambda s: abs(track.origin + s.offset - snapshot_at))
        if (
            snapshot_at is not None
            and any(abs(track.origin + s.offset - snapshot_at) < 0.01 for s in candidates)
        )
        else max(candidates, key=lambda s: s.box[2] * s.box[3])
    )
    chosen = [first]
    while len(chosen) < limit:
        remaining = [s for s in candidates if min(abs(s.offset - t.offset) for t in chosen) >= 0.4]
        if not remaining:
            break
        chosen.append(
            max(
                remaining,
                key=lambda s: (min(abs(s.offset - t.offset) for t in chosen), s.box[2] * s.box[3]),
            )
        )
    return chosen


class Consensus:
    def __init__(self, rope, binocular, taxonomy, excluded_species=()):
        self.rope, self.binocular, self.taxonomy = rope, binocular, taxonomy
        self.excluded_species = frozenset(
            normalized(name) for name in excluded_species if name.strip()
        )

    def frame(self, crop):
        rope = self.rope.predict(crop)
        evidence = {"rope": rope, "binocular": None}
        if not rope or rope[0]["score"] < ROPE_MIN:
            return None, evidence
        common = self.taxonomy.get(normalized(rope[0]["label"]))
        if not common:
            return None, evidence
        if normalized(common) in self.excluded_species:
            evidence["regional_exclusion"] = common
            return None, evidence
        binocular = self.binocular.predict(crop)
        evidence["binocular"] = binocular
        if (
            binocular
            and binocular[0]["score"] >= BINOCULAR_MIN
            and normalized(binocular[0]["label"]) == normalized(common)
        ):
            return {
                "species": common,
                "score": min(rope[0]["score"], binocular[0]["score"]),
            }, evidence
        return None, evidence


def load_models(directory, threads, max_frames, excluded_species=()):
    root = Path(directory)
    fingerprints = {}
    for name, expected in ARTIFACTS.items():
        actual = file_digest(root / name)
        if actual != expected:
            raise ValueError(f"Model artifact checksum mismatch: {name}")
        fingerprints[name] = actual
    path = root / "mobilenet-labels.txt"
    fingerprints[path.name] = file_digest(path)
    taxonomy = crosswalk(path)
    excluded = sorted({normalized(name) for name in excluded_species if name.strip()})
    unknown = set(excluded) - {normalized(name) for name in taxonomy.values()}
    if unknown:
        raise ValueError(f"Excluded species absent from taxonomy: {sorted(unknown)}")
    metadata = {
        "policy": POLICY,
        "artifacts": fingerprints,
        "max_frames": max_frames,
        "rope_min": ROPE_MIN,
        "binocular_min": BINOCULAR_MIN,
    }
    # A change to the regional gate must never publish results from an earlier run.
    if excluded:
        metadata["excluded_species"] = excluded
    run_key = sha256(canonical(metadata).encode()).hexdigest()
    return (
        Consensus(
            OnnxClassifier(root, ROPE, threads),
            OnnxClassifier(root, BINOCULAR, threads),
            taxonomy,
            excluded,
        ),
        run_key,
        metadata,
    )
