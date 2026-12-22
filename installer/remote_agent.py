"""First installation only. Runs over authenticated SSH; never upgrades an existing station."""
import hashlib
import ipaddress
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import time
import urllib.request
import urllib.error
import urllib.parse
import site_support
import setup_helpers

ROOT = Path("/opt/vachacast")
PROJECT = "vachacast"
MIN_RAM = 1536 * 1024 * 1024
MIN_DISK = 12 * 1024**3
SUPPORTED = {"ubuntu": {"22.04", "24.04", "26.04"}, "debian": {"12", "13"}}
# Docker's official repository signing key, not a project credential.
DOCKER_KEY = "9DC858229FC7DD38854AE2D88D81803C0EBFCD88"

class InstallError(Exception):
    pass

def run(args, *, cwd=None, timeout=1800, env=None):
    result = subprocess.run(args, cwd=cwd, env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, timeout=timeout, text=True)
    if result.returncode:
        raise InstallError("Команда завершилась с ошибкой: " + args[0] +
                           ". Код " + str(result.returncode) + ". Секреты и полный вывод скрыты.")
    return result.stdout

def emit(kind, **values):
    try:
        print(json.dumps({"type": kind, **values}, ensure_ascii=False), flush=True)
    except BrokenPipeError:
        pass

def write(path, text, mode=0o600):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)

def domain_name(value):
    if not value:
        return ""
    try:
        name = value.strip().encode("idna").decode("ascii").lower()
    except UnicodeError:
        raise InstallError("Некорректный домен")
    if len(name) > 253 or "." not in name or any(
        not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", p) for p in name.split(".")
    ):
        raise InstallError("Нужен домен без протокола, порта и пути")
    try:
        ipaddress.ip_address(name)
    except ValueError:
        return name
    raise InstallError("Для HTTPS нужен домен, а не IP-адрес")

def validate_password(value):
    if not isinstance(value, str) or not 24 <= len(value.encode("utf-8")) <= 256:
        raise InstallError("Пароль администратора: от 24 до 256 байт UTF-8")
    if any(ord(ch) < 32 or 127 <= ord(ch) < 160 for ch in value):
        raise InstallError("Пароль не должен содержать управляющие символы")
    return value

def os_release():
    result = {}
    for line in Path("/etc/os-release").read_text().splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            result[k] = v.strip('"')
    return result

def free_port(port):
    try:
        with socket.socket() as s:
            s.bind(("0.0.0.0", port))
        if socket.has_ipv6:
            try:
                with socket.socket(socket.AF_INET6) as s:
                    s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
                    s.bind(("::", port))
            except OSError as error:
                import errno
                if error.errno not in (errno.EAFNOSUPPORT, errno.EPROTONOSUPPORT, errno.EADDRNOTAVAIL):
                    return False
        return True
    except OSError:
        return False

def compose_version():
    try:
        text = run(["docker", "compose", "version", "--short"], timeout=10)
        numbers = re.search(r"(\d+)\.(\d+)\.(\d+)", text)
        return tuple(map(int, numbers.groups())) if numbers else (0, 0, 0)
    except (InstallError, OSError):
        return (0, 0, 0)

def server_addresses(config):
    """SSH target plus public addresses actually assigned to this authenticated host."""
    addresses = set(config.get("server_ips", []))
    try:
        rows = json.loads(run(["ip", "-j", "address", "show", "scope", "global"], timeout=5))
        for interface in rows:
            for entry in interface.get("addr_info", []):
                value = ipaddress.ip_address(entry["local"])
                if value.is_global:
                    addresses.add(str(value))
    except (InstallError, OSError, ValueError, KeyError, TypeError):
        pass
    return sorted(addresses)

def preflight(config):
    errors, warnings = [], []
    system = os_release()
    if os.geteuid() != 0:
        errors.append("Нужен root или sudo без запроса пароля")
    if system.get("VERSION_ID") not in SUPPORTED.get(system.get("ID"), set()):
        errors.append("Поддерживаются Ubuntu 22.04/24.04/26.04 и Debian 12/13")
    if platform.machine() not in ("x86_64", "amd64"):
        errors.append("Этот выпуск содержит только Linux x86-64")
    if not Path("/run/systemd/system").is_dir():
        errors.append("Нужен сервер с systemd, не ограниченный контейнер")
    memory = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        k, v = line.split(":", 1)
        memory[k] = int(v.strip().split()[0]) * 1024
    available = memory.get("MemAvailable", 0)
    disk = shutil.disk_usage("/opt").free
    if available < MIN_RAM:
        errors.append("Доступно меньше 1,5 ГиБ RAM; освободите память или увеличьте сервер")
    if disk < MIN_DISK:
        errors.append("Свободно меньше 12 ГиБ диска, без учёта будущей музыки")
    if ROOT.exists() or ROOT.is_symlink():
        errors.append("/opt/vachacast уже существует: повторная установка и перезапись запрещены")
    target = site_support.configuration(config)
    domain = target["domain"]
    proxy_hash = None
    if target["site_url"]:
        try:
            proxy_hash = site_support.check_proxy(target["site_url"], config.get("caddyfile_sha256"))["caddyfile_sha256"]
        except Exception as error:
            errors.append(str(error) if isinstance(error, site_support.SiteError) else "Не подтверждены существующий Caddy и его HTTPS")
        warnings.append("После подтверждения плана будет добавлен только путь " + target["site_prefix"] + " в существующий Caddyfile; reload без restart. Админка останется через SSH.")
    for port in ([18880, 18881, 80, 443] if domain or config.get("require_public_ports") else [18880, 18881]):
        if not free_port(port):
            errors.append("Порт " + str(port) + " занят; существующие службы не будут остановлены")
    docker = bool(shutil.which("docker"))
    if docker:
        try:
            run(["docker", "info", "--format", "{{.ServerVersion}}"], timeout=15)
            if compose_version() < (2, 30, 0):
                errors.append("Установленному Docker нужен Compose >= 2.30; автоматическая замена запрещена")
            if run(["docker", "ps", "-aq", "--filter",
                    "label=com.docker.compose.project=" + PROJECT], timeout=10).strip():
                errors.append("Compose project vachacast уже используется")
        except InstallError:
            errors.append("Docker установлен, но демон недоступен; мастер его не переустанавливает")
    else:
        conflicting = []
        for package in ["docker.io", "docker-compose", "docker-compose-v2", "podman-docker", "containerd", "runc"]:
            result = subprocess.run(["dpkg-query", "-W", "-f=${Status}", package],
                                    capture_output=True, text=True, timeout=10)
            if result.returncode == 0 and "install ok installed" in result.stdout:
                conflicting.append(package)
        if conflicting:
            errors.append("Конфликтующие пакеты Docker: " + ", ".join(conflicting) +
                          ". Их удаление автоматически не выполняется")
        warnings.append("Docker и Compose будут установлены из официального репозитория")
    for url in ["https://download.docker.com/", "https://deb.debian.org/debian/"]:
        try:
            with urllib.request.urlopen(url, timeout=8) as response:
                response.read(1)
        except Exception:
            errors.append("Нет проверенного HTTPS-доступа к " + url + "; проверьте сеть, DNS и CA")
    if domain or target["site_url"]:
        public_host = domain or urllib.parse.urlsplit(target["site_url"]).hostname
        try:
            resolved = sorted({a[4][0] for a in setup_helpers.resolve_addresses(public_host)})
        except OSError:
            resolved = []
            errors.append("Домен не разрешается через DNS")
        expected = set(server_addresses(config))
        if not expected or not set(resolved).issubset(expected):
            errors.append("A/AAAA домена не совпадают с IP SSH-сервера. Исправьте DNS, отключите CDN-прокси")
        warnings.append("Внешние firewall должны пропускать TCP 80/443; мастер правила не меняет")
    if (os.cpu_count() or 1) < 2:
        warnings.append("Одно ядро: обработка загрузок и переходы ещё не проверены под полной нагрузкой")
    return {"ok": not errors, "errors": errors, "warnings": warnings,
            "os": system.get("PRETTY_NAME", ""), "arch": platform.machine(),
            "available_ram_mib": available // 1024**2, "free_disk_gib": disk // 1024**3,
            "cpus": os.cpu_count(), "docker_present": docker, "domain": domain,
            "site_url": target["site_url"], "site_prefix": target["site_prefix"], "caddyfile_sha256": proxy_hash}

def install_docker(system):
    emit("stage", message="Установка Docker из официального репозитория")
    env = {**os.environ, "DEBIAN_FRONTEND": "noninteractive"}
    run(["apt-get", "update"], env=env)
    run(["apt-get", "install", "-y", "--no-install-recommends", "ca-certificates", "curl", "gnupg", "openssl"], env=env)
    keydir = Path("/etc/apt/keyrings")
    keydir.mkdir(mode=0o755, exist_ok=True)
    key = keydir / "vachacast-docker.asc"
    source = Path("/etc/apt/sources.list.d/vachacast-docker.sources")
    if key.exists() or source.exists():
        raise InstallError("Файлы репозитория уже существуют; перезапись запрещена")
    downloaded = urllib.request.urlopen(
        "https://download.docker.com/linux/" + system["ID"] + "/gpg", timeout=30).read(65536)
    proc = subprocess.run(["gpg", "--batch", "--with-colons", "--show-keys"],
                          input=downloaded, capture_output=True, timeout=20)
    if proc.returncode or ("fpr:::::::::" + DOCKER_KEY + ":") not in proc.stdout.decode():
        raise InstallError("Не совпал отпечаток официального ключа Docker")
    write(key, downloaded.decode("ascii"), 0o644)
    codename = system.get("VERSION_CODENAME", "")
    if not re.fullmatch("[a-z]+", codename):
        raise InstallError("Не определено кодовое имя ОС")
    write(source, "Types: deb\nURIs: https://download.docker.com/linux/" + system["ID"] +
          "\nSuites: " + codename + "\nComponents: stable\nArchitectures: amd64\nSigned-By: " +
          str(key) + "\n", 0o644)
    run(["apt-get", "update"], env=env)
    run(["apt-get", "install", "-y", "--no-install-recommends", "docker-ce", "docker-ce-cli",
         "containerd.io", "docker-buildx-plugin", "docker-compose-plugin"], env=env)
    run(["systemctl", "enable", "--now", "docker"], timeout=60)
    if compose_version() < (2, 30, 0):
        raise InstallError("Нужен Compose >= 2.30")

def extract_runtime(archive, dest, expected):
    if hashlib.sha256(archive.read_bytes()).hexdigest() != expected:
        raise InstallError("Контрольная сумма пакета не совпала")
    with tarfile.open(archive) as tar:
        members = tar.getmembers()
        names = [m.name for m in members]
        if len(names) != len(set(names)) or len(members) > 3000 or sum(m.size for m in members) > 100 * 1024**2:
            raise InstallError("Недопустимый размер или состав пакета")
        for m in members:
            p = PurePosixPath(m.name)
            if not m.isfile() or p.is_absolute() or ".." in p.parts or "\\" in m.name:
                raise InstallError("Небезопасный путь или ссылка в архиве")
            if p.parts[0] not in {"artifacts", "admin", "licenses", "starter-site"} and m.name not in {"Dockerfile.runtime", "LICENSE", "NOTICE", "updater/agent.py", "updater/install.py", "updater/release-public.pem"}:
                raise InstallError("Пакет содержит посторонние файлы")
        for m in members:
            target = dest.joinpath(*PurePosixPath(m.name).parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as f:
                shutil.copyfileobj(tar.extractfile(m), f)
            target.chmod(0o755 if m.name == "artifacts/vachacast-engine" else 0o644)
    binary = dest / "artifacts/vachacast-engine"
    head = binary.read_bytes()[:20]
    if len(head) < 20 or head[:5] != b"\x7fELF\x02" or head[18:20] != b"\x3e\x00":
        raise InstallError("Бинарник не является Linux x86-64 ELF")

def subnet():
    used = []
    # Kernel route table and Docker networks; never allocate over another project.
    for line in Path("/proc/net/route").read_text().splitlines()[1:]:
        fields = line.split()
        if len(fields) >= 8 and fields[7] != "00000000":
            addr = socket.inet_ntoa(bytes.fromhex(fields[1])[::-1])
            mask = socket.inet_ntoa(bytes.fromhex(fields[7])[::-1])
            used.append(ipaddress.ip_network(addr + "/" + mask, strict=False))
    ids = run(["docker", "network", "ls", "-q"], timeout=10).split()
    if ids:
        for network in json.loads(run(["docker", "network", "inspect", *ids], timeout=20)):
            for item in network.get("IPAM", {}).get("Config", []) or []:
                if item.get("Subnet"):
                    used.append(ipaddress.ip_network(item["Subnet"]))
    for block in ["172.30", "172.29", "10.207"]:
        for n in range(240, 255):
            candidate = ipaddress.ip_network(block + "." + str(n) + ".0/28")
            if all(candidate.version != x.version or not candidate.overlaps(x) for x in used):
                return candidate
    raise InstallError("Не найдена свободная подсеть Docker")

def compose_config(domain, net, caddy_image="caddy:2", existing_proxy=False):
    base = {"user": "10001:10001", "restart": "unless-stopped", "read_only": True,
            "cap_drop": ["ALL"], "security_opt": ["no-new-privileges:true"],
            "logging": {"driver": "json-file", "options": {"max-size": "5m", "max-file": "3"}}}
    def service(name, **values):
        return {**base, "networks": {"radio": {"ipv4_address": str(net.network_address + name)}}, **values}
    image = "vachacast:0.8.24"
    engine = service(2, image=image, build={"context": ".", "dockerfile": "Dockerfile.runtime"},
        mem_limit="512m", cpus=1.0, pids_limit=96,
        ports=["127.0.0.1:18880:18880"],
        env_file=[{"path": "private/runtime.env", "format": "raw"}],
        environment={"VACHACAST_BIND": "0.0.0.0:18880", "VACHACAST_DATA": "/data", "VACHACAST_SITE": "/site",
                     "VACHACAST_ICECAST": "icecast:8000", "VACHACAST_TRUSTED_PROXIES": str(net.network_address + 4) if domain else (str(net.network_address + 1) if existing_proxy else ""),
                     "RUST_LOG": "info"},
        volumes=["./data:/data", "./site:/site:ro"], tmpfs=["/tmp:size=192m,noexec,nosuid"],
        depends_on={"icecast": {"condition": "service_healthy"}},
        # Empty library is intentionally offline, /healthz is an audio health check.
        healthcheck={"test": ["CMD", "curl", "-fsS", "--max-time", "3", "http://127.0.0.1:18880/api/status"],
                     "interval": "15s", "timeout": "4s", "retries": 3, "start_period": "30s"})
    ice = service(3, image=image, command=["icecast2", "-c", "/config/icecast.xml"],
        mem_limit="128m", cpus=0.5, pids_limit=32, ports=["127.0.0.1:18881:8000"],
        volumes=["./private/icecast.xml:/config/icecast.xml:ro"], tmpfs=["/tmp:size=8m,noexec,nosuid"],
        healthcheck={"test": ["CMD", "curl", "-fsS", "--max-time", "3", "http://127.0.0.1:8000/status-json.xsl"],
                     "interval": "10s", "timeout": "4s", "retries": 3})
    services = {"engine": engine, "icecast": ice}
    if domain:
        services["https"] = service(4, image=caddy_image, mem_limit="128m", cpus=0.5, pids_limit=64,
            sysctls={"net.ipv4.ip_unprivileged_port_start": "0"}, ports=["80:80", "443:443"],
            volumes=["./Caddyfile:/etc/caddy/Caddyfile:ro", "./tls-data:/data", "./tls-config:/config"],
            tmpfs=["/tmp:size=16m,noexec,nosuid"], depends_on=["engine"])
    return {"name": PROJECT, "services": services,
            "networks": {"radio": {"ipam": {"config": [{"subnet": str(net)}]}}}}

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

def dc(*args):
    return run(["docker", "compose", "--project-name", PROJECT, "--file", str(ROOT / "compose.json"), *args],
               cwd=ROOT)

def save_result(value):
    p = ROOT / "install-result.json"
    temp = ROOT / ".install-result.tmp"
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.chmod(0o600)
    temp.replace(p)

def connect_updates():
    """Enable compatible signed releases for this installation only."""
    run(["openssl", "version"], timeout=10)
    run([sys.executable, str(ROOT / "updater/install.py"), "--root", str(ROOT),
         "--public-key", str(ROOT / "updater/release-public.pem"),
         "--current-version", "0.8.24", "--project", PROJECT, "--enable-timer"], timeout=60)

def install(config):
    password = validate_password(config.get("admin_password"))
    report = preflight(config)
    if not report["ok"]:
        raise InstallError("; ".join(report["errors"]))
    if config.get("confirmed") is not True or config.get("install_docker") is not True and not report["docker_present"]:
        raise InstallError("Нет подтверждения плана установки")
    archive = Path(config["archive"])
    # Only a private upload directory owned by the authenticated SSH user.
    if archive.name != "runtime.tar.gz" or not archive.is_file() or archive.is_symlink():
        raise InstallError("Неверный загруженный пакет")
    expected = config.get("sha256", "")
    if not re.fullmatch("[0-9a-f]{64}", expected):
        raise InstallError("Не указана контрольная сумма")
    ROOT.mkdir(mode=0o755)  # exclusive first-install lock
    started = False
    proxy = None
    try:
        save_result({"status": "installing"})
        emit("stage", message="Проверка и распаковка сборки")
        extract_runtime(archive, ROOT, expected)
        write(ROOT / ".dockerignore", "\n".join([
            "**", "!Dockerfile.runtime", "!LICENSE", "!NOTICE", "!artifacts/",
            "!artifacts/vachacast-engine", "!admin/", "!admin/vendor/",
            "!admin/vendor/*.LICENSE", "!licenses/", "!licenses/**", ""
        ]), 0o644)
        if not report["docker_present"]:
            install_docker(os_release())
        net = subnet()
        domain = report["domain"]
        for folder in ["data", "site", "tls-data", "tls-config"]:
            p = ROOT / folder
            p.mkdir(mode=0o755)
            os.chown(p, 10001, 10001)
        private = ROOT / "private"
        private.mkdir(mode=0o700)
        os.chown(private, 0, 10001)
        private.chmod(0o710)
        source = secrets.token_hex(32)
        write(private / "runtime.env", "VACHACAST_SOURCE_PASSWORD=" + source +
              "\nVACHACAST_ADMIN_PASSWORD=" + password +
              "\nVACHACAST_ADMIN_SECURE_COOKIE=" + str(bool(domain)).lower() + "\nVACHACAST_HLS_SEGMENTS=120\n")
        write(private / "icecast.xml", icecast_config(source), 0o640)
        os.chown(private / "icecast.xml", 0, 10001)
        site_zip = config.get("site_archive")
        if site_zip:
            site_zip = Path(site_zip)
            site_hash = config.get("site_sha256", "")
            if site_zip.parent != archive.parent or site_zip.name != "site.zip" or not re.fullmatch("[0-9a-f]{64}", site_hash):
                raise InstallError("Неверный загруженный ZIP сайта")
            site_support.extract_site(site_zip, ROOT / "site", site_hash, adapt=bool(report["site_url"]), public_url=report["site_url"])
        else:
            template = ROOT / "starter-site"
            if not (template / "index.html").is_file():
                raise InstallError("В пакете отсутствует готовый сайт с плеером")
            shutil.copytree(template, ROOT / "site", dirs_exist_ok=True)
            for page in (ROOT / "site").rglob("*"):
                if page.is_file():
                    page.chmod(0o644)
        caddy_image = "caddy:2"
        if domain:
            emit("stage", message="Подготовка HTTPS")
            run(["docker", "pull", caddy_image])
            caddy_image = json.loads(run(["docker", "image", "inspect", caddy_image]))[0]["RepoDigests"][0]
            write(ROOT / "Caddyfile", domain + " {\n encode zstd gzip\n reverse_proxy engine:18880 {\n  flush_interval -1\n }\n}\n", 0o644)
        write(ROOT / "compose.json", json.dumps(compose_config(domain, net, caddy_image, existing_proxy=bool(report["site_url"])), indent=2) + "\n")
        dc("config", "--quiet")
        emit("stage", message="Сборка серверного окружения — это может занять несколько минут")
        dc("build", "--pull", "engine")
        started = True
        dc("up", "-d", "--wait", "--wait-timeout", "180")
        emit("stage", message="Проверка админки и резервной копии")
        # curl within the engine container avoids trusting a conflicting local process.
        status = json.loads(dc("exec", "-T", "engine", "curl", "-fsS", "http://127.0.0.1:18880/api/status"))
        # Validate actual owner login without writing a password into process arguments.
        payload = json.dumps({"password": password})
        proc = subprocess.run(["docker", "compose", "-p", PROJECT, "-f", str(ROOT / "compose.json"),
                               "exec", "-T", "engine", "curl", "-fsS",
                               "--header", "Content-Type: application/json", "--data-binary", "@-",
                               "http://127.0.0.1:18880/admin/api/login"],
                              input=payload, text=True, capture_output=True, timeout=30, cwd=ROOT)
        if proc.returncode or "csrf" not in json.loads(proc.stdout):
            raise InstallError("Контрольный вход в админку не прошёл")
        dc("exec", "-T", "engine", "vachacast-engine", "backup", "/data/install-baseline.sqlite3")
        # CLI backup performs integrity_check; restore proof belongs to the isolated integration test.
        dc("exec", "-T", "engine", "ffmpeg", "-version")
        if report["site_url"]:
            emit("stage", message="Подключение отдельного пути сайта к существующему Caddy")
            expected_proxy_hash = config.get("caddyfile_sha256", "")
            if not re.fullmatch("[0-9a-f]{64}", expected_proxy_hash):
                raise InstallError("Не подтверждена исходная конфигурация Caddy")
            proxy = site_support.ProxyChange(report["site_url"], expected_proxy_hash, private)
            proxy.apply()
            url = report["site_url"]
            with urllib.request.urlopen(url + "/api/status", timeout=10) as response:
                if json.load(response) != status:
                    raise InstallError("Путь сайта ведёт к другому движку")
            with urllib.request.urlopen(url + "/", timeout=10) as response:
                if response.status != 200:
                    raise InstallError("Сайт не открылся")
            try:
                urllib.request.urlopen(url + "/admin/", timeout=10)
            except urllib.error.HTTPError as error:
                if error.code != 404:
                    raise InstallError("Не подтверждено закрытие публичной админки")
            else:
                raise InstallError("Админка не должна быть доступна через общий домен")
        if domain:
            for _ in range(60):
                try:
                    with urllib.request.urlopen("https://" + domain + "/api/status", timeout=5) as response:
                        json.load(response)
                    break
                except Exception:
                    time.sleep(2)
            else:
                raise InstallError("Контейнеры запущены, но HTTPS не подтверждён. Проверьте DNS и внешний firewall")
        emit("stage", message="Подключение подписанных обновлений")
        connect_updates()
        result = {"status": "ready", "updates_enabled": True, "domain": domain, "directory": str(ROOT),
                  "admin_url": "https://" + domain + "/admin/" if domain else "http://127.0.0.1:18880/admin/",
                  "empty_library": not bool(status.get("is_online")), "public_https": bool(domain or report["site_url"]),
                  "baseline_backup_checked": True, "caddy_image": caddy_image if domain else None,
                  "site_imported": bool(site_zip), "site_url": report["site_url"] or ("https://" + domain if domain else ""),
                  "shared_proxy": bool(report["site_url"])}
        save_result(result)
        return result
    except Exception:
        rollback_failed = False
        if proxy is not None:
            try:
                proxy.rollback()
            except Exception:
                rollback_failed = True
                emit("stage", message="Автоматический откат Caddy не подтверждён. Проверьте private/Caddyfile.before; чужие последующие изменения не перезаписываются.")
        # No deletion of data. Stop only this new installation, retaining diagnostics.
        if started:
            try:
                dc("stop", "--timeout", "10")
            except Exception:
                pass
        save_result({"status": "failed", "directory": str(ROOT),
                     "message": "Установка не завершена. Данные сохранены; автоматическая перезапись запрещена.",
                     "proxy_rollback_failed": rollback_failed})
        raise

def main():
    action = sys.argv[1]
    config = json.load(sys.stdin)
    if hasattr(signal, "SIGHUP"):
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
    try:
        if action == "check":
            result = preflight(config)
        elif action == "dns":
            result = setup_helpers.dns_report(config.get("domain", ""), server_addresses(config))
        elif action == "install":
            result = install(config)
        elif action == "status":
            result = json.loads((ROOT / "install-result.json").read_text())
            if result.get("status") == "ready":
                json.loads(dc("exec", "-T", "engine", "curl", "-fsS", "http://127.0.0.1:18880/api/status"))
                result["running"] = True
        else:
            raise InstallError("Неизвестная операция")
        emit("result", result=result)
    except Exception as error:
        # Never print raw subprocess output, traceback or configuration.
        message = str(error) if isinstance(error, (InstallError, site_support.SiteError)) else "Операция не выполнена: " + type(error).__name__
        emit("error", message=message)
        return 1
    return 0

if __name__ == "__main__":
    sys.exit(main())
