"""Offline owner credential setup and atomic SQLite backup/restore."""
import argparse
import getpass
import os
import shutil
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from app.features.observation_store import Store
from app.features.owner_auth import password_hash


def validate(path):
    with closing(sqlite3.connect(path)) as db:
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Backup integrity check failed")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version not in (1, 2, 3, 4, 5, 6, 7):
            raise ValueError("Unsupported backup schema")
        required = {"observations", "revisions", "annotations", "frames", "clips", "state", "sessions"}
        if version >= 2:
            required.add("chosen_photos")
        if version >= 3:
            required.add("gallery_photos")
        if version >= 4:
            required.update({"sounds", "sound_revisions", "sound_annotations"})
        if version >= 5:
            required.update({"personal_observations", "personal_sounds", "personal_covers"})
        if version >= 6:
            required.add("review_frames")
        if version >= 7:
            required.add("classification_jobs")
        actual = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not required <= actual:
            raise ValueError("Not a Perch journal database")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["hash-password", "backup", "restore"])
    args = parser.parse_args()
    if args.command == "hash-password":
        password = getpass.getpass("Account password: ")
        if len(password) < 12 or len(password) > 1024:
            raise ValueError("Use a password of 12–1024 characters")
        if password != getpass.getpass("Repeat password: "):
            raise ValueError("Passwords differ")
        print(password_hash(password))
        return

    path = Path(os.getenv("PERCH_STATE_PATH", "/tmp/perch/perch.sqlite3"))
    if args.command == "backup":
        if not path.is_file():
            raise ValueError("State database does not exist")
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "backup.sqlite3"
            Store(path).backup(target)
            validate(target)
            with target.open("rb") as stream:
                shutil.copyfileobj(stream, sys.stdout.buffer)
    else:
        # Run only against a fresh volume, before starting the API.
        path.parent.mkdir(parents=True, exist_ok=True)
        if any(Path(str(path) + suffix).exists() for suffix in ("", "-wal", "-shm")):
            raise ValueError("Refusing to overwrite existing state; restore to a fresh volume")
        with tempfile.TemporaryDirectory(dir=path.parent) as directory:
            target = Path(directory) / "backup.sqlite3"
            with target.open("wb") as stream:
                shutil.copyfileobj(sys.stdin.buffer, stream)
            validate(target)
            with closing(sqlite3.connect(target)) as db:
                with db:
                    db.execute("DELETE FROM sessions")
                db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                db.execute("PRAGMA journal_mode=DELETE")
            os.chmod(target, 0o600)
            # Atomic create, refuses overwrite even if another process raced us.
            os.link(target, path)
        print("Restored validated database; previous login sessions revoked.", file=sys.stderr)


if __name__ == "__main__":
    main()
