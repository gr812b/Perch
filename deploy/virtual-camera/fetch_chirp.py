"""Fetch one CHIRP validation session with HTTP ranges; never fetch the entire ZIP."""
import argparse
import io
import json
import re
import shutil
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path, PurePosixPath
from urllib.request import Request, urlopen

BASE = "https://edmond.mpg.de/api/access/datafile/"
ARCHIVE = BASE + "338641"
LICENSE = BASE + "345213"
README = BASE + "338642"
CHUNK = 4 * 1024 * 1024


class RangeZip(io.RawIOBase):
    def __init__(self, url):
        super().__init__()
        self.url = url
        self.pos = 0
        self.size = None
        self.etag = None
        self._range(0, 1)

    def _range(self, start, count):
        end = start + count - 1
        for attempt in range(3):
            try:
                request = Request(self.url, headers={
                    "Range": f"bytes={start}-{end}", "Accept-Encoding": "identity"})
                with urlopen(request, timeout=90) as response:
                    match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)",
                                         response.headers.get("Content-Range", ""))
                    if response.status != 206 or not match:
                        raise ValueError("Server did not honor Range; refusing full ZIP download")
                    a, b, total = map(int, match.groups())
                    if (a, b) != (start, end) or (self.size is not None and total != self.size):
                        raise ValueError("Unexpected archive range or changed size")
                    tag = response.headers.get("ETag")
                    if self.etag is not None and tag != self.etag:
                        raise ValueError("Remote archive changed")
                    data = response.read(count + 1)
                    if len(data) != count:
                        raise OSError("Short range response")
                    self.size, self.etag = total, tag
                    # Keep the signed redirect URL in memory only, never in logs or files.
                    self.url = response.geturl()
                    return data
            except OSError:
                if attempt == 2:
                    raise RuntimeError("Archive range request failed after three attempts") from None
                time.sleep(2 ** attempt)

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=0):
        pos = offset + {0: 0, 1: self.pos, 2: self.size}[whence]
        if pos < 0:
            raise OSError("Negative ZIP offset")
        self.pos = pos
        return pos

    def read(self, n=-1):
        remaining = max(0, self.size - self.pos)
        n = remaining if n is None or n < 0 else min(n, remaining)
        if n > 128 * 1024 * 1024:
            raise ValueError("Refusing unusually large single archive read")
        pieces = []
        while n:
            count = min(CHUNK, n)
            pieces.append(self._range(self.pos, count))
            self.pos += count
            n -= count
        return b"".join(pieces)


def sessions(z):
    members = [i for i in z.infolist() if not i.is_dir()]
    def in_dir(i, name):
        return name.casefold() in [p.casefold() for p in PurePosixPath(i.filename).parts[:-1]]
    def named(name):
        return [i for i in members if in_dir(i, "GroundTruth")
                and PurePosixPath(i.filename).name.casefold() == name.casefold()]
    result = {}
    for video in members:
        path = PurePosixPath(video.filename)
        if not in_dir(video, "Videos") or path.suffix.lower() not in {".mp4", ".avi", ".mov", ".mkv", ".mts", ".m4v"}:
            continue
        boxes = named(path.stem + "_BBox.csv")
        pecks = named(path.stem + "_PeckEvents.csv")
        if len(boxes) == len(pecks) == 1:
            if path.stem in result:
                raise ValueError("Ambiguous duplicate session name")
            result[path.stem] = (video, boxes[0], pecks[0])
    if not result:
        raise ValueError("No matching videos/ground truth found; inspect archive member names")
    return result


def small_download(url, target):
    with urlopen(url, timeout=60) as response:
        data = response.read(2 * 1024 * 1024 + 1)
    if len(data) > 2 * 1024 * 1024:
        raise ValueError("Unexpectedly large documentation file")
    target.write_bytes(data)


def data_root():
    config = json.loads(subprocess.check_output(
        ["docker", "compose", "--profile", "tools", "config", "--format", "json"], text=True))
    volumes = config["services"]["publisher"]["volumes"]
    return Path(next(v["source"] for v in volumes if v["target"] == "/data")).resolve()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--list", action="store_true", help="List available paired sessions without downloading footage")
    p.add_argument("--session", help="Exact session name; default is smallest compressed complete video")
    p.add_argument("--profile", default="chirp")
    p.add_argument("--accept-license", action="store_true",
                   help="Accept CHIRP terms and confirm private, sole-user non-commercial research use")
    args = p.parse_args()
    if not args.accept_license:
        p.error(f"Read {LICENSE} and explicitly pass --accept-license, including for archive inspection")
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", args.profile):
        p.error("Invalid profile name")
    with RangeZip(ARCHIVE) as remote, zipfile.ZipFile(remote) as z:
        options = sessions(z)
        for key, (video, _, _) in sorted(options.items()):
            print(f"{key}: {video.compress_size / 1024**2:.1f} MiB download", flush=True)
        if args.list:
            return
        key = args.session or min(options, key=lambda k: (options[k][0].compress_size, k))
        if key not in options:
            p.error("Unknown session; use --list")
        selected = list(options[key])
        metadata = [i for i in z.infolist() if not i.is_dir()
                    and PurePosixPath(i.filename).name in {"MetaData.csv", "MetaData_Neighbour.csv"}
                    and len(PurePosixPath(i.filename).parts) <= 2]
        selected.extend(metadata)
        root = data_root()
        prepared = root / "replay" / args.profile
        if prepared.exists():
            raise ValueError(f"Profile {args.profile} exists; use camera.sh switch or a different --profile")
        parent = root / "datasets" / "chirp"
        parent.mkdir(parents=True, exist_ok=True)
        dest = parent / args.profile
        expected = {"session": key, "archive": ARCHIVE, "archive_size": remote.size,
                    "members": [{"name": i.filename, "crc32": i.CRC, "size": i.file_size}
                                for i in selected]}
        # Store safe fixed filenames instead of trusting archive paths.
        filenames = ["video" + PurePosixPath(selected[0].filename).suffix.lower(),
                     "BBox.csv", "PeckEvents.csv"] + [
                         PurePosixPath(i.filename).name for i in metadata]
        if dest.exists():
            if json.loads((dest / "source.json").read_text()) != expected:
                raise ValueError("Existing cache differs; choose a new profile")
            import zlib
            for i, name in zip(selected, filenames):
                crc = 0
                with (dest / name).open("rb") as f:
                    for chunk in iter(lambda: f.read(CHUNK), b""):
                        crc = zlib.crc32(chunk, crc)
                if crc != i.CRC or (dest / name).stat().st_size != i.file_size:
                    raise ValueError("Cached source failed CRC/size validation")
            print("Reusing verified downloaded session", flush=True)
        else:
            needed = sum(i.file_size for i in selected)
            if shutil.disk_usage(parent).free < needed * 3 + 1024**3:
                raise ValueError("Insufficient space for source plus preparation (conservative estimate)")
            with tempfile.TemporaryDirectory(dir=parent) as tmp:
                stage = Path(tmp) / "ready"
                stage.mkdir()
                for i, name in zip(selected, filenames):
                    print(f"Downloading {i.filename} ({i.compress_size / 1024**2:.1f} MiB)", flush=True)
                    with z.open(i) as src, (stage / name).open("wb") as out:
                        shutil.copyfileobj(src, out, CHUNK)
                small_download(LICENSE, stage / "License.txt")
                small_download(README, stage / "readme.md")
                (stage / "source.json").write_text(json.dumps(expected, indent=2) + "\n")
                stage.rename(dest)
        print(f"Selected {key}; preparing full session without trimming", flush=True)
        relative = dest.relative_to(root)
        # Preserve the original source and labels. The camera importer records the
        # rescaling and frame-rate changes; ground truth is not normalized yet.
        subprocess.run(["docker", "compose", "run", "--rm", "prepare", "import",
                        args.profile, "--dataset", "chirp", "--video", str(relative / filenames[0]),
                        "--annotation", *[str(relative / n) for n in filenames[1:]],
                        str(relative / "source.json"), str(relative / "License.txt"),
                        "--license", "CHIRP single-user non-commercial research license; no redistribution",
                        "--notes", f"Full CHIRP validation recording {key}; source annotations retained",
                        "--width", "1920", "--height", "1080", "--fps", "25", "--allow-silence"],
                       check=True)


if __name__ == "__main__":
    main()
