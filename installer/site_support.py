"""Static-site import and an opt-in route on an existing, native Caddy server."""
import copy
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import tempfile
import urllib.parse
import urllib.request
import zipfile

class SiteError(ValueError):
    pass

CADDYFILE = Path("/etc/caddy/Caddyfile")
ADMIN = "http://127.0.0.1:2019/config/"
MAX_ZIP = 64 * 1024**2
EXTENSIONS = {".html", ".htm", ".js", ".css", ".json", ".txt", ".svg", ".png",
              ".jpg", ".jpeg", ".webp", ".ico", ".gif", ".woff", ".woff2", ".ttf", ".otf", ".map", ".xml", ".webmanifest", ".md", ".license"}

def hostname(value):
    try:
        name = value.strip().encode("idna").decode("ascii").lower()
    except (UnicodeError, AttributeError):
        raise SiteError("Некорректный домен")
    if len(name) > 253 or "." not in name or all(p.isdigit() for p in name.split(".")) or any(
        not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", p) for p in name.split(".")
    ):
        raise SiteError("Нужен домен без порта, IP и управляющих символов")
    return name

def address(value):
    """An empty address is SSH-only; bare DNS uses a new HTTPS container."""
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise SiteError("Адрес содержит управляющие символы")
    value = value.strip()
    if not value:
        return {"domain": "", "site_url": "", "site_prefix": ""}
    if "://" not in value:
        return {"domain": hostname(value), "site_url": "", "site_prefix": ""}
    url = urllib.parse.urlsplit(value)
    if url.scheme != "https" or not url.hostname or url.netloc != url.hostname or url.query or url.fragment:
        raise SiteError("Для существующего Caddy нужен HTTPS-адрес без порта, логина, query и fragment")
    host = hostname(url.hostname)
    prefix = url.path.rstrip("/")
    if not re.fullmatch(r"/[a-zA-Z0-9_-]{1,48}", prefix) or prefix.lower() in {
        "/api", "/admin", "/listen", "/public", "/hls", "/covers", "/assets", "/.well-known"
    }:
        raise SiteError("Нужен отдельный путь, например https://radio.example/radio")
    return {"domain": "", "site_url": "https://" + host + prefix, "site_prefix": prefix}

def configuration(config):
    result = address(config.get("site_url") or config.get("domain", ""))
    if config.get("site_url") and config.get("domain"):
        raise SiteError("Нельзя одновременно создавать новый HTTPS и использовать существующий Caddy")
    return result

def site_members(archive, expected=None):
    archive = Path(archive)
    if archive.is_symlink() or not archive.is_file() or archive.stat().st_size > MAX_ZIP:
        raise SiteError("ZIP сайта отсутствует, является ссылкой или превышает 64 МиБ")
    if expected and hashlib.sha256(archive.read_bytes()).hexdigest() != expected:
        raise SiteError("Контрольная сумма ZIP сайта не совпала")
    try:
        with zipfile.ZipFile(archive) as z:
            entries = z.infolist()
            if len(entries) > 2048 or sum(x.file_size for x in entries) > MAX_ZIP:
                raise SiteError("В ZIP слишком много файлов или больше 64 МиБ после распаковки")
            names, files = set(), []
            for item in entries:
                raw = item.orig_filename.rstrip("/")
                p = PurePosixPath(raw)
                mode = (item.external_attr >> 16) & 0xffff
                if (not raw or p.is_absolute() or "\\" in raw or ":" in raw or
                    any(part in ("", ".", "..") or part.startswith(".") for part in raw.split("/")) or
                    any(ord(c) < 32 or ord(c) == 127 for c in raw) or
                    mode and stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR)):
                    raise SiteError("Небезопасный путь или ссылка в ZIP сайта")
                key = raw.casefold()
                if key in names:
                    raise SiteError("Повторяющийся путь в ZIP сайта")
                names.add(key)
                if item.flag_bits & 1 or item.file_size > 16 * 1024**2:
                    raise SiteError("Зашифрованный или слишком большой файл сайта")
                if not item.is_dir():
                    if p.parts[0] == "downloads":
                        continue  # preserve locally; do not publish old technical checkpoints
                    if p.suffix.lower() not in EXTENSIONS:
                        raise SiteError("ZIP должен содержать только статический сайт, без БД, ключей и серверных программ")
                    files.append(raw)
            if "index.html" not in files:
                raise SiteError("В корне ZIP сайта нужен index.html")
            # Reject file/directory collisions before creating anything.
            leaves = set(files)
            for name in files:
                if any(str(parent) in leaves for parent in PurePosixPath(name).parents if str(parent) != "."):
                    raise SiteError("Конфликт файлов и каталогов в ZIP")
            return files
    except (zipfile.BadZipFile, RuntimeError) as error:
        raise SiteError("Повреждён ZIP сайта") from error

BASE_JS = """(function () {
  'use strict';
  const script = document.currentScript;
  const suffix = '/js/vachacast-site-base.js';
  const source = new URL(script.src, location.href);
  const base = source.pathname.endsWith(suffix) ? source.pathname.slice(0, -suffix.length) : '';
  window.VachaCastSiteURL = function (path) {
    if (typeof path !== 'string' || !path.startsWith('/') || path.startsWith('//')) return path;
    if (base && (path === base || path.startsWith(base + '/'))) return path;
    return base + path;
  };
}());
"""

def adapt_vachacast_site(dest, public_url=""):
    """Adapt our known player only; never rewrite arbitrary uploaded JS."""
    dest = Path(dest)
    files = {
        "js/app.js": [
            ("const API = '/api/nowplaying/pomexa';", "const API = window.VachaCastSiteURL('/api/nowplaying');"),
            ("const STREAM = '/listen/pomexa/radio.mp3';", "const STREAM = window.VachaCastSiteURL('/listen/vachacast/radio.mp3');"),
            ("fetch('/future.json'", "fetch(window.VachaCastSiteURL('/future.json')"),
            ("new URL(art, location.origin)", "new URL(window.VachaCastSiteURL(art), location.origin)"),
        ],
        "js/stream-playback.js": [
            ("fetch('/api/playback'", "fetch(window.VachaCastSiteURL('/api/playback')"),
            ("mp3:value.mp3", "mp3:window.VachaCastSiteURL(value.mp3)"),
            ("hls:value.hls", "hls:window.VachaCastSiteURL(value.hls)"),
        ],
        "js/segment-cache.js": [
            ("new URL('/hls/live.m3u8',", "new URL(window.VachaCastSiteURL('/hls/live.m3u8'),"),
            ("new URL('/hls/',", "new URL(window.VachaCastSiteURL('/hls/'),"),
        ],
        "js/playback-view.js": [
            ("fetch(path,", "fetch(window.VachaCastSiteURL(path),"),
            ("fetch('/api/playback/gallery'+", "fetch(window.VachaCastSiteURL('/api/playback/gallery')+"),
        ],
    }
    prepared = {}
    for name, edits in files.items():
        p = dest / name
        if not p.is_file():
            raise SiteError("Автоадаптация поддерживает только полный сайт VachaCast")
        text = p.read_text(encoding="utf-8")
        for before, after in edits:
            if text.count(before) != 1:
                raise SiteError("Неизвестная версия сайта: автоматическая адаптация остановлена (" + name + ")")
            text = text.replace(before, after)
        if name == "js/stream-playback.js":
            for route in ("/listen/vachacast/radio.mp3", "/listen/pomexa/radio.mp3"):
                check = "value.mp3!==" + repr(route)
                if text.count(check) > 1:
                    raise SiteError("Неоднозначная проверка адреса потока")
                text = text.replace(check, "!['/listen/vachacast/radio.mp3','/listen/pomexa/radio.mp3'].includes(value.mp3)")
        prepared[p] = text
    index = (dest / "index.html").read_text(encoding="utf-8")
    if index.count("</head>") != 1 or "vachacast-site-base.js" in index:
        raise SiteError("Неизвестная структура index.html")
    # Make local head assets and the PWA manifest relative to its deployment path.
    index = index.replace('href="/', 'href="').replace('src="/', 'src="')
    if public_url:
        # Replace only the declared site's own origin; preserve social/CDN links.
        canonical = re.search(r'<link\b(?=[^>]*\brel=["\']canonical["\'])[^>]*\bhref=["\'](https://[^"\']+)', index, re.I)
        if canonical:
            source = urllib.parse.urlsplit(canonical.group(1))
            index = index.replace(source.scheme + "://" + source.netloc + "/", public_url.rstrip("/") + "/")
    manifest = dest / "site.webmanifest"
    if manifest.is_file():
        value = json.loads(manifest.read_text(encoding="utf-8"))
        for key in ["id", "start_url", "scope"]:
            value[key] = "./"
        for icon in value.get("icons", []):
            icon["src"] = icon["src"].lstrip("/")
        prepared[manifest] = json.dumps(value, ensure_ascii=False, indent=2) + "\n"
    prepared[dest / "index.html"] = index.replace("</head>",
        '<script src="js/vachacast-site-base.js"></script>\n</head>')
    for p, text in prepared.items():
        p.write_text(text, encoding="utf-8")
    (dest / "js/vachacast-site-base.js").write_text(BASE_JS, encoding="utf-8")

def extract_site(archive, dest, expected, adapt=False, public_url=""):
    files = site_members(archive, expected)
    with zipfile.ZipFile(archive) as z:
        for name in files:
            p = Path(dest).joinpath(*PurePosixPath(name).parts)
            p.parent.mkdir(parents=True, exist_ok=True)
            with z.open(name) as source, p.open("xb") as output:
                shutil.copyfileobj(source, output)
            p.chmod(0o644)
    if adapt:
        adapt_vachacast_site(dest, public_url)
    return len(files)

def caddy(args, text=None):
    result = subprocess.run(["caddy", *args], input=text, capture_output=True, text=True, timeout=20)
    if result.returncode:
        raise SiteError("Caddy отклонил конфигурацию; полный вывод скрыт")
    return result.stdout

def adapted(text):
    with tempfile.TemporaryDirectory(prefix="vachacast-caddy-check-") as folder:
        path = Path(folder) / "Caddyfile"
        path.write_text(text, encoding="utf-8")
        path.chmod(0o600)
        result = json.loads(caddy(["adapt", "--config", str(path), "--adapter", "caddyfile"]))
        def canonical_hide(value):
            if isinstance(value, dict):
                if value.get("handler") == "file_server" and "hide" in value:
                    value["hide"] = [str(CADDYFILE) if x == str(path) else x for x in value["hide"]]
                for child in value.values():
                    canonical_hide(child)
            elif isinstance(value, list):
                for child in value:
                    canonical_hide(child)
        canonical_hide(result)
        return result

def live_config():
    with urllib.request.urlopen(ADMIN, timeout=5) as response:
        return json.load(response)

def normalize(value):
    """Generated matcher group names can change after insertion."""
    groups = {}
    def walk(v):
        if isinstance(v, dict):
            return {k: ("group" + str(groups.setdefault(x, len(groups))) if k == "group" and isinstance(x, str)
                        else walk(x)) for k, x in v.items()}
        if isinstance(v, list):
            return [walk(x) for x in v]
        return v
    return walk(value)

def candidate(original, url):
    target = address(url)
    host = urllib.parse.urlsplit(target["site_url"]).hostname
    prefix = target["site_prefix"]
    if not prefix:
        raise SiteError("Не указан отдельный путь сайта")
    # Imports, environment substitutions and snippet indirection are intentionally unsupported.
    if re.search(r"(?m)^\s*import\s|\{\$", original) or "BEGIN VACHACAST INSTALLER" in original:
        raise SiteError("Сложная или уже изменённая конфигурация Caddy требует ручного подключения")
    header = re.compile(r"(?m)^" + re.escape(host) + r"\s*\{[ \t]*$")
    matches = list(header.finditer(original))
    if len(matches) != 1:
        raise SiteError("Нужен единственный отдельный блок домена в /etc/caddy/Caddyfile")
    block = """
    # BEGIN VACHACAST INSTALLER
    @vachacastInstaller path PREFIX PREFIX/*
    route @vachacastInstaller {
        @vachacastSlash path PREFIX
        redir @vachacastSlash PREFIX/ 308
        uri strip_prefix PREFIX
        @vachacastPrivate path /admin*
        respond @vachacastPrivate 404
        reverse_proxy 127.0.0.1:18880 {
            flush_interval -1
        }
    }
    # END VACHACAST INSTALLER
""".replace("PREFIX", prefix)
    offset = matches[0].end()
    proposed = original[:offset] + block + original[offset:]
    before, after = adapted(original), adapted(proposed)
    pruned = copy.deepcopy(after)
    found = []
    def walk(v, hosts=()):
        if isinstance(v, dict):
            context = tuple(h for m in v.get("match", []) for h in m.get("host", [])) or hosts
            for k, child in list(v.items()):
                if k == "routes" and isinstance(child, list):
                    keep = []
                    for route in child:
                        if route.get("match") == [{"path": [prefix, prefix + "/*"]}]:
                            if host not in context or keep:
                                raise SiteError("Новый маршрут не оказался первым в заданном домене; требуется ручное подключение")
                            found.append(route)
                        else:
                            walk(route, context)
                            keep.append(route)
                    v[k] = keep
                else:
                    walk(child, context)
        elif isinstance(v, list):
            for child in v:
                walk(child, hosts)
    walk(pruned)
    if len(found) != 1 or normalize(pruned) != normalize(before):
        raise SiteError("Добавление маршрута затронуло существующую конфигурацию; установка запрещена")
    # A conflicting existing prefix route must not be silently shadowed.
    def conflicts(v):
        if isinstance(v, dict):
            for pattern in v.get("path", []):
                if pattern == prefix or pattern.startswith(prefix + "/"):
                    return True
            return any(conflicts(x) for x in v.values())
        if isinstance(v, list):
            return any(conflicts(x) for x in v)
        return False
    if conflicts(before):
        raise SiteError("Путь уже упоминается в конфигурации Caddy")
    return proposed, before, after

def check_proxy(url, expected_hash=None):
    if not shutil.which("caddy") or CADDYFILE.is_symlink() or not CADDYFILE.is_file():
        raise SiteError("Нужен установленный native Caddy и обычный /etc/caddy/Caddyfile")
    original = CADDYFILE.read_bytes().decode("utf-8")
    digest = hashlib.sha256(CADDYFILE.read_bytes()).hexdigest()
    if expected_hash and digest != expected_hash:
        raise SiteError("Caddyfile изменился после подтверждения плана; выполните проверку заново")
    proposed, before, after = candidate(original, url)
    if normalize(live_config()) != normalize(before):
        raise SiteError("Активная конфигурация Caddy отличается от файла; автоматическое изменение запрещено")
    # Verify the existing certificate without disabling TLS validation.
    with urllib.request.urlopen("https://" + urllib.parse.urlsplit(url).netloc + "/", timeout=10) as r:
        r.read(1)
    return {"caddyfile_sha256": digest, "original": original, "proposed": proposed, "before": before, "after": after}

def replace_config(text):
    info = CADDYFILE.stat()
    temp = CADDYFILE.with_name(".Caddyfile.vachacast-" + os.urandom(8).hex())
    try:
        with temp.open("x", encoding="utf-8", newline="\n") as output:
            output.write(text)
        shutil.copystat(CADDYFILE, temp)
        os.chown(temp, info.st_uid, info.st_gid)
        # Validation uses the same path/file permissions that will be installed.
        caddy(["validate", "--config", str(temp), "--adapter", "caddyfile"])
        temp.replace(CADDYFILE)
    finally:
        temp.unlink(missing_ok=True)

class ProxyChange:
    def __init__(self, url, expected_hash, private):
        self.url, self.expected_hash, self.private = url, expected_hash, Path(private)
        self.snapshot = None
        self.applied_hash = None
    def apply(self):
        self.snapshot = check_proxy(self.url, self.expected_hash)
        backup = self.private / "Caddyfile.before"
        fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as output:
            output.write(self.snapshot["original"])
        if hashlib.sha256(backup.read_bytes()).hexdigest() != self.expected_hash:
            raise SiteError("Не подтверждена резервная копия Caddyfile")
        # Recheck immediately before the atomic replace.
        if hashlib.sha256(CADDYFILE.read_bytes()).hexdigest() != self.expected_hash:
            raise SiteError("Caddyfile изменился во время установки")
        if normalize(live_config()) != normalize(self.snapshot["before"]):
            raise SiteError("Активная конфигурация Caddy изменилась во время установки")
        replace_config(self.snapshot["proposed"])
        self.applied_hash = hashlib.sha256(CADDYFILE.read_bytes()).hexdigest()
        caddy(["reload", "--config", str(CADDYFILE), "--adapter", "caddyfile"])
        if normalize(live_config()) != normalize(self.snapshot["after"]):
            raise SiteError("Не подтверждена новая активная конфигурация Caddy")
    def rollback(self):
        if self.applied_hash:
            if hashlib.sha256(CADDYFILE.read_bytes()).hexdigest() != self.applied_hash:
                raise SiteError("Caddyfile изменён другим процессом; автоматический откат запрещён")
            current = normalize(live_config())
            if current not in [normalize(self.snapshot["before"]), normalize(self.snapshot["after"])]:
                raise SiteError("Активная конфигурация Caddy изменена другим процессом; требуется ручной откат")
            replace_config(self.snapshot["original"])
            caddy(["reload", "--config", str(CADDYFILE), "--adapter", "caddyfile"])
