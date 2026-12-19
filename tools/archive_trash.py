"""Inventory old VachaCast trash. Optional offline move, never delete files."""
import argparse
import json
from pathlib import Path
import re
import sqlite3
import time


def inventory(root, days, destination=None):
    if days < 1:
        raise ValueError("Choose at least one full day")
    root = root.resolve(strict=True)
    databases = [root / n for n in ("vachacast.sqlite3", "pomexa.sqlite3")
                 if (root / n).exists()]
    trash = root / "trash"
    if len(databases) != 1 or databases[0].is_symlink() or trash.is_symlink():
        raise ValueError("Expected one station database and a local trash directory")
    cutoff = time.time() - days * 86400
    total = count = 0
    if destination:
        destination = destination.resolve()
        if destination.is_relative_to(root) or destination.exists():
            raise ValueError("Choose a new archive outside station data")
    db = sqlite3.connect(databases[0].as_uri() + "?mode=ro", uri=True)
    try:
        db.execute("BEGIN")
        for folder in sorted(trash.iterdir()) if trash.exists() else ():
            if (folder.is_symlink() or not folder.is_dir()
                    or not re.fullmatch("[a-f0-9]{32}", folder.name)
                    or folder.stat().st_mtime >= cutoff):
                continue
            files = list(folder.iterdir())
            if any(f.is_symlink() or not f.is_file() or f.stat().st_mtime >= cutoff for f in files):
                continue
            if {f.name for f in files} == {"audio.mp3", "id"}:
                if (folder / "id").stat().st_size != 64:
                    continue
                track = (folder / "id").read_bytes()
                if not re.fullmatch(b"[a-f0-9]{64}", track):
                    continue
                row = db.execute(
                    "SELECT enabled FROM tracks WHERE id=? AND NOT EXISTS "
                    "(SELECT 1 FROM folder_intros WHERE track_id=tracks.id)",
                    (track.decode("ascii"),)).fetchone()
                if row not in ((-1,), (-2,)):
                    continue
            elif len(files) == 1 and re.fullmatch(r"[a-f0-9]{64}\.webp", files[0].name):
                if db.execute("SELECT 1 FROM tracks WHERE art=? LIMIT 1",
                              ("/covers/" + files[0].name,)).fetchone():
                    continue
            else:
                continue
            total += sum(f.stat().st_size for f in files)
            if destination:
                if not count:
                    destination.mkdir(mode=0o700)
                folder.rename(destination / folder.name)
            count += 1
    finally:
        db.close()
    return {"folders": count, "bytes": total, "moved": count if destination else 0}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("--days", type=int, required=True)
    parser.add_argument("--offline-archive", type=Path, help="Only with engine stopped, same filesystem")
    args = parser.parse_args()
    print(json.dumps(inventory(args.data, args.days, args.offline_archive)))
