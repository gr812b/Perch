"""Read-only inventory of local, private research data; no models or production services."""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path


def sha256(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def audit_inventory(root: Path) -> dict:
    root = root.resolve()
    manifest = root / "manifest.json"
    rows = json.loads(manifest.read_text(encoding="utf-8"))
    if not isinstance(rows, list):
        raise ValueError("Audit manifest must be a list")
    counts: Counter[str] = Counter()
    size = 0
    for row in rows:
        if not row.get("source"):
            counts["not_exported"] += 1
            continue
        path = (root / row["source"]).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            counts["missing_or_outside_root"] += 1
            continue
        if not row.get("sha256"):
            counts["unverified"] += 1
        elif sha256(path) != row["sha256"]:
            counts["hash_mismatch"] += 1
            continue
        else:
            counts["verified"] += 1
        size += path.stat().st_size
    return {
        "entries": len(rows),
        "manifest_sha256": sha256(manifest),
        "clips": dict(counts),
        "valid_clip_bytes": size,
    }


def corpus_inventory(root: Path) -> dict:
    rows = []
    with (root / "events.jsonl").open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    fields: dict[str, Counter[str]] = {}
    for row in rows:
        for key, value in row.items():
            fields.setdefault(key, Counter())[type(value).__name__] += 1
    recordings = root / "recordings"
    if not recordings.is_dir():
        raise FileNotFoundError("Frozen recordings directory is missing")
    files = list(recordings.rglob("*.mp4"))
    depths = Counter(len(p.relative_to(recordings).parts) for p in files)
    return {
        "events": len(rows),
        "event_fields_and_types": {k: dict(v) for k, v in sorted(fields.items())},
        "recording_segments": len(files),
        "recording_bytes": sum(p.stat().st_size for p in files),
        "recording_relative_path_depths": dict(sorted(depths.items())),
    }


def spike_inventory(root: Path) -> dict:
    summary = json.loads((root / "summary.json").read_text(encoding="utf-8"))
    return {
        "completed_clips_per_model": {
            phase: {
                name: len(result.get("completed", []))
                for name, result in summary.get(phase, {}).items()
            }
            for phase in ("screen", "adaptive", "tracking")
        },
        "cached_screen_files": len(list(root.glob("screen-*.jsonl"))),
        "cached_adaptive_files": len(list(root.glob("adaptive-*.jsonl"))),
        "cached_tracking_files": len(list(root.glob("tracks-*.jsonl"))),
        "legacy_annotations_source_present": (root / "spike.py").is_file(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", required=True, type=Path)
    parser.add_argument("--corpus", required=True, type=Path)
    parser.add_argument("--spike", required=True, type=Path)
    args = parser.parse_args()
    result = {
        "audit": audit_inventory(args.audit),
        "frozen_corpus": corpus_inventory(args.corpus),
        "previous_spike": spike_inventory(args.spike),
    }
    print(json.dumps(result, indent=2))
    errors = result["audit"]["clips"]
    if errors.get("hash_mismatch") or errors.get("missing_or_outside_root"):
        raise SystemExit("Audit verification failed; check the transfer before benchmarking")


if __name__ == "__main__":
    main()
