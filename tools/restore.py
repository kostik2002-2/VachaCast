#!/usr/bin/env python3
"""Verify a trusted VachaCast archive or install it on a fresh Linux station."""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile
import time

DB = "vachacast.sqlite3"
HELPERS = {"ВОССТАНОВЛЕНИЕ.txt", "restore.py"}
FOLDERS = {"library", "covers", "trash", "extensions", "rao"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def check_db(data):
    with closing(sqlite3.connect((data / DB).as_uri() + "?immutable=1", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "Ошибка SQLite")
        count = 0
        for path, art in db.execute("SELECT path,art FROM tracks WHERE enabled<>-1"):
            require(Path(path).parent == Path("library") and (data / path).is_file()
                    and (data / path).stat().st_size, "Нет аудио " + path)
            if art.startswith("/covers/") and art != "/covers/fallback.svg":
                cover = art.split("?")[0][1:]
                require(Path(cover).parent == Path("covers") and (data / cover).is_file(),
                        "Нет обложки " + art)
            count += 1
        return count


def unpack(archive, stage):
    data = stage / "data"
    data.mkdir()
    (stage / "site").mkdir()
    hashes = []
    with archive.open("rb") as src:
        while True:
            # Read only plain USTAR records. No links, devices, PAX or extraction of permissions.
            item = tarfile.TarInfo.frombuf(src.read(512), "utf-8", "strict")
            name = item.name
            require(item.type == tarfile.REGTYPE and 0 <= item.size < 2**33, "Тип записи")
            if name == "VachaCast.json":
                require(item.size <= 64 * 1024**2, "Размер описания")
                info = json.loads(src.read(item.size))
                end = 1024 + (-item.size % 512)
                require(src.read(end + 1) == bytes(end), "Неполный архив")
                require(info["format"] == 1 and info["sha256"] == hashes,
                        "Контрольные суммы не совпадают")
                break
            parts = name.split("/")
            require(all(p not in ("", ".", "..") for p in parts) and "\\" not in name
                    and (name == DB or name in HELPERS or (len(parts) > 1 and parts[0] in FOLDERS | {"site"})),
                    "Недопустимый путь")
            # Verify helper bytes with the archive, but never execute or deploy them.
            dest = (stage if name in HELPERS or parts[0] == "site" else data) / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            digest = hashlib.sha256(name.encode() + b"\0")
            left = item.size
            with dest.open("xb") as out:
                while left:
                    block = src.read(min(left, 1024**2))
                    require(block, "Неполный файл")
                    digest.update(block)
                    out.write(block)
                    left -= len(block)
                out.flush()
                os.fsync(out.fileno())
            hashes.append(digest.hexdigest())
            pad = -item.size % 512
            require(src.read(pad) == bytes(pad), "Повреждён архив")
    count = check_db(data)
    for p in (data / "extensions").glob("*"):
        require(p.is_file() and p.stat().st_size <= 8 * 1024**2
                and hashlib.sha256(p.read_bytes()).hexdigest() == p.name, "Ошибка расширения")
        p.chmod(0o700)
    print("Проверено файлов", len(hashes), "аудиозаписей", count, "VachaCast", info["version"])
    return info["version"]


def fresh(root, version):
    data = root / "data"
    require(all(p.is_dir() and not p.is_symlink() for p in (data, root / "site")), "Каталоги станции")
    current = json.loads((data / "engine-install.json").read_text())
    require(current["version"] == version, "Установите ту же версию движка")
    with closing(sqlite3.connect((data / DB).as_uri() + "?mode=ro", uri=True)) as db:
        require(not db.execute("SELECT 1 FROM tracks LIMIT 1").fetchone(), "Станция уже содержит треки")
    for folder in ("library", "trash", "rao"):
        require(not any((data / folder).glob("*")), "Каталог уже содержит данные " + folder)


def install(root, stage, version):
    compose = root / "compose.json"
    cfg = json.loads(compose.read_text())
    volumes = cfg["services"]["engine"]["volumes"]
    require("./data:/data" in volumes and "./site:/site:ro" in volumes, "Нестандартные каталоги")
    fresh(root, version)
    for p in stage.rglob("*"):
        os.chown(p, 10001, 10001)
    def dc(*args):
        return subprocess.check_output(["docker", "compose", "-p", cfg.get("name", "vachacast"),
                                        "-f", str(compose), *args], timeout=120)
    require(dc("ps", "--status", "running", "-q", "engine").strip(), "Запустите пустую станцию")
    saved = Path(tempfile.mkdtemp(dir=root, prefix="before-restore-"))
    moved = []
    dc("stop", "engine")
    try:
        fresh(root, version)
        for name in ("data", "site"):
            (root / name).rename(saved / name)
            moved.append(name)
            (stage / name).rename(root / name)
        dc("start", "engine")
        for _ in range(45):
            time.sleep(1)
            try:
                status = json.loads(dc("exec", "-T", "engine", "curl", "-fsS", "--max-time", "3",
                                       "http://127.0.0.1:18880/healthz"))
                if status.get("version") == version and status.get("healthy"):
                    print("Станция запущена. Прежние каталоги сохранены в", saved)
                    return
            except (subprocess.CalledProcessError, ValueError):
                continue
        raise RuntimeError("Движок не прошёл проверку запуска")
    except BaseException:
        dc("stop", "engine")
        for name in reversed(moved):
            if (root / name).exists():
                (root / name).rename(stage / name)
            (saved / name).rename(root / name)
        dc("start", "engine")
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--install", action="store_true", help="Restore on a fresh station only")
    parser.add_argument("--root", type=Path, default=Path("/opt/vachacast"))
    args = parser.parse_args()
    os.umask(0o077)
    root = args.root.resolve()
    require(not args.install or os.geteuid() == 0, "Для установки нужен root")
    with tempfile.TemporaryDirectory(dir=root if args.install else Path.cwd()) as temp:
        stage = Path(temp)
        version = unpack(args.archive, stage)
        if args.install:
            install(root, stage, version)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        raise SystemExit("Ошибка восстановления — " + str(exc)) from exc
