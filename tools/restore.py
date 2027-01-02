#!/usr/bin/env python3
"""Verify a trusted VachaCast archive or install it on a fresh Linux station."""
import argparse
from contextlib import closing
import hashlib
import json
import os
import re
import secrets
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile
import time

DB = "vachacast.sqlite3"
HELPERS = {"ВОССТАНОВЛЕНИЕ.txt", "restore.py"}
RUNTIME = {"runtime/" + name for name in (
    "vachacast-engine", "system.tar", "agent.py", "install.py", "release-public.pem")}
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
    runtime_files = set()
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
                require(info["format"] in (1, 2) and info["sha256"] == hashes,
                        "Контрольные суммы не совпадают")
                require(runtime_files == (RUNTIME if info["format"] == 2 else set()),
                        "Неполный комплект движка")
                break
            if name in RUNTIME:
                runtime_files.add(name)
            parts = name.split("/")
            require(all(p not in ("", ".", "..") for p in parts) and "\\" not in name
                    and (name == DB or name in RUNTIME or name in HELPERS or (len(parts) > 1 and parts[0] in FOLDERS | {"site"})),
                    "Недопустимый путь")
            # Verify helper bytes with the archive, but never execute or deploy them.
            dest = (stage if name in RUNTIME or name in HELPERS or parts[0] == "site" else data) / name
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


def ensure_docker():
    if not shutil.which("docker"):
        import platform
        host = platform.freedesktop_os_release()
        require(host["ID"] == "ubuntu" and host["VERSION_ID"] == "24.04",
                "Установите Docker и Compose v2 либо используйте Ubuntu 24.04")
        subprocess.run(["apt-get", "update"], check=True)
        subprocess.run(["apt-get", "install", "-y", "--no-install-recommends",
                        "docker.io", "docker-compose-v2", "openssl"], check=True)
        subprocess.run(["systemctl", "enable", "--now", "docker"], check=True)
    subprocess.run(["docker", "compose", "version"], check=True)
    arch = subprocess.check_output(["docker", "version", "--format",
                                    "{{.Server.Os}}/{{.Server.Arch}}"], text=True).strip()
    require(arch == "linux/amd64", "Требуется Docker Linux x86-64")


def icecast_config(source):
    return """<icecast><location>VachaCast</location><admin>owner@example.invalid</admin>
<hostname>localhost</hostname><limits><clients>200</clients><sources>2</sources>
<queue-size>131072</queue-size><burst-size>16384</burst-size></limits>
<authentication><source-password>""" + source + """</source-password><relay-password>""" + secrets.token_hex(24) + """</relay-password>
<admin-user>admin</admin-user><admin-password>""" + secrets.token_hex(24) + """</admin-password></authentication>
<listen-socket><port>8000</port></listen-socket><fileserve>1</fileserve>
<paths><basedir>/tmp</basedir><logdir>/tmp</logdir><webroot>/usr/share/icecast2/web</webroot>
<adminroot>/usr/share/icecast2/admin</adminroot><pidfile>/tmp/icecast.pid</pidfile></paths>
<logging><accesslog>-</accesslog><errorlog>-</errorlog><loglevel>2</loglevel></logging>
<security><chroot>0</chroot></security></icecast>"""


def station_config(image, project):
    common = dict(image=image, user="10001:10001", restart="unless-stopped",
                  read_only=True, cap_drop=["ALL"], security_opt=["no-new-privileges:true"],
                  logging=dict(driver="json-file", options={"max-size": "10m", "max-file": "3"}))
    ice = dict(common, command=["icecast2", "-c", "/config/icecast.xml"],
               volumes=["./private/icecast.xml:/config/icecast.xml:ro"],
               ports=["127.0.0.1:18881:8000"], tmpfs=["/tmp:size=8m,noexec,nosuid"],
               healthcheck=dict(test=["CMD", "curl", "-fsS", "--max-time", "3",
                                      "http://127.0.0.1:8000/status-json.xsl"],
                                interval="5s", timeout="4s", retries=8))
    engine = dict(common, command=["vachacast-engine", "serve"],
                  volumes=["./data:/data", "./site:/site:ro"],
                  ports=["127.0.0.1:18880:18880"], tmpfs=["/tmp:size=192m,noexec,nosuid"],
                  env_file=["private/runtime.env"],
                  environment=dict(VACHACAST_BIND="0.0.0.0:18880", VACHACAST_DATA="/data",
                                   VACHACAST_SITE="/site", VACHACAST_ICECAST="icecast:8000"),
                  depends_on={"icecast": {"condition": "service_healthy"}},
                  healthcheck=dict(test=["CMD", "curl", "-fsS", "--max-time", "3",
                                         "http://127.0.0.1:18880/api/status"],
                                   interval="10s", timeout="4s", retries=5))
    return dict(name=project, services=dict(engine=engine, icecast=ice))


def bootstrap(root, stage, version):
    require(not root.exists() and not root.is_symlink(), "Нужен новый каталог установки")
    require(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version), "Некорректная версия")
    runtime = stage / "runtime"
    require(runtime.is_dir(), "В этом архиве нет движка. Используйте --install на пустой станции")
    project = "vachacast"
    ensure_docker()
    for kind in ("container", "network", "volume"):
        existing = subprocess.check_output(["docker", kind, "ls", *(["-a"] if kind == "container" else []), "-q",
                                            "--filter", "label=com.docker.compose.project=" + project])
        require(not existing.strip(), "Проект VachaCast уже существует")
    image = "vachacast-engine:" + version + "-" + secrets.token_hex(6)
    (runtime / "vachacast-engine").chmod(0o755)
    (runtime / "Dockerfile").write_text(
        'FROM scratch\nADD system.tar /\nCOPY vachacast-engine /usr/local/bin/vachacast-engine\n'
        'ENV PATH=/usr/local/bin:/usr/bin:/bin\n'
        'USER 10001:10001\nENTRYPOINT ["/usr/bin/tini","--"]\nCMD ["vachacast-engine","serve"]\n')
    subprocess.run(["docker", "build", "--network=none", "--pull=false", "-t", image, str(runtime)],
                   check=True)
    for program, flag in (("ffmpeg", "-version"), ("ffprobe", "-version"), ("curl", "--version")):
        subprocess.run(["docker", "run", "--rm", "--network=none", "--read-only",
                        "--cap-drop=ALL", "--security-opt=no-new-privileges", image, program, flag],
                       check=True, stdout=subprocess.DEVNULL)
    source = secrets.token_hex(32)
    private = stage / "private"
    private.mkdir()
    (private / "runtime.env").write_text(
        "VACHACAST_SOURCE_PASSWORD=" + source + "\nVACHACAST_ADMIN_PASSWORD=" + secrets.token_hex(20)
        + "\nVACHACAST_ADMIN_SECURE_COOKIE=false\nVACHACAST_HLS_SEGMENTS=120\n")
    ice = private / "icecast.xml"
    ice.write_text(icecast_config(source))
    os.chown(ice, 0, 10001)
    ice.chmod(0o640)
    (stage / "compose.json").write_text(json.dumps(station_config(image, project), indent=2))
    for name in ("data", "site"):
        folder = stage / name
        os.chown(folder, 10001, 10001)
        for path in folder.rglob("*"):
            os.chown(path, 10001, 10001)
    root.mkdir(mode=0o700)
    dc = ["docker", "compose", "-p", project, "-f", str(root / "compose.json")]
    try:
        for name in ("data", "site", "private", "compose.json"):
            (stage / name).rename(root / name)
        subprocess.run(dc + ["up", "-d", "--pull", "never"], check=True, timeout=180)
        for _ in range(60):
            time.sleep(1)
            health = subprocess.run(dc + ["exec", "-T", "engine", "curl", "-sS", "--max-time",
                                          "3", "http://127.0.0.1:18880/healthz"], capture_output=True)
            if health.returncode == 0:
                status = json.loads(health.stdout)
                if status.get("version") == version and (status.get("healthy") or status.get("paused")):
                    break
        else:
            raise RuntimeError("Эфир не запустился. Проверьте медиатеку и настройки")
    except BaseException:
        if (root / "compose.json").is_file():
            subprocess.run(dc + ["down"], check=True)
        saved = root.with_name(root.name + "-failed-" + secrets.token_hex(6))
        root.rename(saved)
        print("Проверка запуска не прошла. Файлы сохранены в", saved)
        raise
    print("Станция запущена на 127.0.0.1:18880. Настройте домен и HTTPS.")
    print("Если пароль не был сохранён в базе, новый пароль находится в private/runtime.env")
    if shutil.which("openssl") and Path("/run/systemd/system").is_dir():
        subprocess.run(["python3", "-E", "-s", str(runtime / "install.py"), "--root", str(root),
                        "--public-key", str(runtime / "release-public.pem"),
                        "--current-version", version, "--project", project, "--enable-timer"],
                       check=True)
    else:
        print("Автообновления требуют systemd и OpenSSL")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--new", action="store_true", help="Create a new installation from this archive")
    mode.add_argument("--install", action="store_true", help="Restore on a fresh station only")
    parser.add_argument("--root", type=Path, default=Path("/opt/vachacast"))
    args = parser.parse_args()
    os.umask(0o077)
    require(not args.root.is_symlink(), "Ссылка вместо каталога установки")
    root = args.root.resolve()
    require(not (args.new or args.install) or os.geteuid() == 0, "Для установки нужен root")
    if args.new:
        require(not root.exists(), "Каталог уже занят. Не удаляйте существующую станцию")
        require(root.parent.is_dir() and root.parent.stat().st_uid == 0 and
                not (root.parent.stat().st_mode & 0o022), "Нужен защищённый каталог root")
    with tempfile.TemporaryDirectory(dir=root.parent if args.new else root if args.install else Path.cwd()) as temp:
        stage = Path(temp)
        version = unpack(args.archive, stage)
        if args.new:
            bootstrap(root, stage, version)
        elif args.install:
            install(root, stage, version)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        raise SystemExit("Ошибка восстановления — " + str(exc)) from exc
