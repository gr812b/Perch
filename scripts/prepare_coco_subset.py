"""Download a reproducible small COCO validation subset, using existing annotations."""

import argparse
import json
from pathlib import Path
from urllib.request import urlretrieve

from app.features.benchmark import read_coco


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("annotations", type=Path, help="Official instances_val2017.json")
    parser.add_argument("output", type=Path)
    parser.add_argument("--positive", type=int, default=40)
    parser.add_argument("--negative", type=int, default=40)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    if min(args.positive, args.negative) < 0:
        parser.error("Counts must be nonnegative")
    samples = read_coco(args.annotations, args.positive, args.negative, args.seed)
    ids = {image["id"] for image, _ in samples}
    original = json.loads(args.annotations.read_text())
    images = [image for image, _ in samples]
    args.output.mkdir(parents=True, exist_ok=False)
    folder = args.output / "images"
    folder.mkdir()
    for image in images:
        filename = image["file_name"]
        if Path(filename).name != filename:
            raise ValueError("Unexpected COCO filename")
        urlretrieve(f"https://images.cocodataset.org/val2017/{filename}", folder / filename)
    original["images"] = images
    original["annotations"] = [
        ann for ann in original["annotations"] if ann["image_id"] in ids
    ]
    (args.output / "instances.json").write_text(json.dumps(original))
    print(f"Downloaded {len(images)} images. Review individual image licenses before reuse.")


if __name__ == "__main__":
    main()
