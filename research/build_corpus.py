"""Index preserved audit clips and original recording segments without recoding video."""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import math
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path


def digest(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def segment_clock(path: Path):
    """Frigate UTC path: YYYY-MM-DD/HH/camera/MM.SS.mp4."""
    try:
        date, hour, camera, name = path.parts[-4:]
        t = datetime.strptime(f"{date} {hour}:{Path(name).stem}", "%Y-%m-%d %H:%M.%S")
        return camera, t.replace(tzinfo=timezone.utc).timestamp()
    except (ValueError, IndexError):
        return None, None


def legacy_labels(script: Path, audit: Path) -> dict:
    values = {}
    for node in ast.parse(script.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name) and target.id in ("PILOT", "PILOT_RUN"):
                values[target.id] = ast.literal_eval(node.value)
    if values.get("PILOT_RUN") != audit.name:
        raise ValueError("Pilot was annotated against a different audit")
    return values["PILOT"]


def build(audit: Path, archive: Path, spike: Path, output: Path):
    audit, archive, spike, output = [p.resolve() for p in (audit, archive, spike, output)]
    base = output.parent
    clips = []
    def relative(path):
        resolved = path.resolve()
        if not resolved.is_relative_to(base) or not resolved.is_file():
            raise ValueError(f"Source missing or outside data directory: {path}")
        return resolved.relative_to(base).as_posix()
    audit_manifest = audit / "manifest.json"
    labels = legacy_labels(spike / "spike.py", audit)
    for r in json.loads(audit_manifest.read_text(encoding="utf-8")):
        if not r.get("source"):
            continue
        path = (audit / r["source"]).resolve()
        if not path.is_relative_to(audit):
            raise ValueError("Audit clip escapes the audit directory")
        checksum = digest(path)
        if checksum != r.get("sha256"):
            raise ValueError(f"Audit clip hash mismatch: {path}")
        # Keep regression labels tied to the exact original audited video and frame index.
        clips.append({
            "id": f"audit-{r['id']}", "dataset": "audit",
            "source": relative(path), "sha256": checksum,
            "camera": r.get("camera"), "clock": r.get("requested_start"),
            "clock_quality": "requested_clip_start_not_verified_pts",
            "event_id": r.get("event_id"), "pilot": labels.get(int(r["id"]), {}),
        })
    events = [json.loads(line) for line in (archive / "events.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    relevant = []
    for row in events:
        start, end = float(row["start"]), float(row["end"])
        if not (math.isfinite(start) and math.isfinite(end) and end >= start):
            raise ValueError("Invalid archived event interval")
        relevant.append({"event_id": str(row["event_id"]), "camera": row["camera"], "start": start, "end": end})
    recordings = archive / "recordings"
    files = sorted(recordings.rglob("*.mp4"))
    if not files:
        raise ValueError("No preserved recording segments")
    for idx, path in enumerate(files):
        camera, clock = segment_clock(path.relative_to(recordings))
        clips.append({
            "id": f"archive-{idx:04d}", "dataset": "archive",
            "source": relative(path), "sha256": digest(path),
            "camera": camera, "clock": clock,
            "clock_quality": "utc_filename" if clock is not None else "unknown",
            "pilot": {},
        })
    # All event IDs and original media paths stay in the local ignored dataset.
    result = {"schema": 1, "audit_manifest_sha256": digest(audit_manifest),
              "events": relevant, "clips": clips,
              "notes": ["Audit and archive may overlap in time. They are not independent held-out datasets.",
                        "Archive segments are preserved whole and indexed once, with original resolution.",
                        "Unlabelled footage and footage outside known events are not verified negatives.",
                        "Pilot labels are approximate 640x360 coordinates; only exact labelled frame indices count."]}
    encoded = json.dumps(result, indent=2, ensure_ascii=True) + "\n"
    if output.exists():
        if output.read_text(encoding="utf-8") != encoded:
            raise FileExistsError(f"Existing corpus has different contents; choose another output: {output}")
    else:
        with output.open("x", encoding="utf-8") as f:
            f.write(encoded)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", required=True, type=Path)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--spike", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    result = build(args.audit, args.archive, args.spike, args.out)
    counts = Counter(row["dataset"] for row in result["clips"])
    print(json.dumps({"clips": counts, "events": len(result["events"]), "pilot_frames": sum(len(r["pilot"]) for r in result["clips"]),
                      "unparsed_archive_clocks": sum(r["dataset"] == "archive" and r["clock"] is None for r in result["clips"]),
                      "manifest": str(args.out)}, indent=2))


if __name__ == "__main__":
    main()
