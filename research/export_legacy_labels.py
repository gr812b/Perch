"""Recover private pilot annotations from the old CPU spike without executing it."""
import argparse
import ast
import hashlib
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("script", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    tree = ast.parse(args.script.read_text(encoding="utf-8"))
    values = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name) and target.id in {"PILOT", "PILOT_RUN"}:
                values[target.id] = ast.literal_eval(node.value)
    if args.manifest.parent.name != values["PILOT_RUN"]:
        raise ValueError("Legacy labels belong to a different audit run")
    payload = {
        "source_manifest_sha256": hashlib.sha256(args.manifest.read_bytes()).hexdigest(),
        "boxes": values["PILOT"],
    }
    # Don't overwrite an existing annotation set.
    with args.output.open("x", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    print(f"Exported private pilot labels to {args.output}")


if __name__ == "__main__":
    main()
