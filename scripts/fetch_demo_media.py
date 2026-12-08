"""Download two attributed Commons clips for qualitative, not accuracy, smoke tests."""

import argparse
import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path
from urllib.request import Request, urlopen

CLIPS = [
    {
        "file": "cardinal.webm",
        "title": "Northern cardinal (Cardinalis cardinalis) singing.webm",
        "author": "Robert Nunnally",
        "source": "https://commons.wikimedia.org/wiki/File:Northern_cardinal_(Cardinalis_cardinalis)_singing.webm",
        "url": "https://upload.wikimedia.org/wikipedia/commons/e/ed/Northern_cardinal_%28Cardinalis_cardinalis%29_singing.webm",
        "license": "https://creativecommons.org/licenses/by/2.0/",
        "expected_visual_species": ["Northern Cardinal"],
    },
    {
        "file": "blue-jay.webm",
        "title": "Blue Jay at bird feeder, video (3675639120).webm",
        "author": "Matt MacGillivray",
        "source": "https://commons.wikimedia.org/wiki/File:Blue_Jay_at_bird_feeder,_video_(3675639120).webm",
        "url": "https://upload.wikimedia.org/wikipedia/commons/b/bf/Blue_Jay_at_bird_feeder%2C_video_%283675639120%29.webm",
        "license": "https://creativecommons.org/licenses/by/2.0/",
        "expected_visual_species": ["Blue Jay"],
    },
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    records = []
    for clip in CLIPS:
        request = Request(
            clip["url"],
            headers={"User-Agent": "Perch-development/0.1 (https://github.com/gr812b/Perch)"},
        )
        with tempfile.NamedTemporaryFile(dir=args.output, delete=False) as temp:
            name = Path(temp.name)
            try:
                with urlopen(request, timeout=60) as response:
                    shutil.copyfileobj(response, temp)
                temp.close()
                with name.open("rb") as media:
                    digest = hashlib.file_digest(media, "sha256").hexdigest()
                os.replace(name, args.output / clip["file"])
            finally:
                name.unlink(missing_ok=True)
        records.append({**clip, "sha256": digest, "changes": "none to downloaded file"})
    (args.output / "sources.json").write_text(json.dumps(records, indent=2) + "\n")
    print(f"Downloaded {len(records)} clips with attribution and SHA-256 digests.")


if __name__ == "__main__":
    main()
