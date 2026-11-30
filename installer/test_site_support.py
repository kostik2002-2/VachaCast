"""Static ZIP boundaries and real Caddy route/reload checks; loopback only."""
import hashlib
import http.server
import json
import os
from pathlib import Path
import shutil
import socket
import stat
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock
import urllib.request
import urllib.error
import zipfile
import site_support as site

class SiteTests(unittest.TestCase):
    def test_addresses_are_unambiguous(self):
        self.assertEqual(site.address("https://radio.example/test/")["site_prefix"], "/test")
        self.assertEqual(site.address("радио.рф")["domain"], "xn--80aimyg.xn--p1ai")
        for url in ["http://radio.example/test", "https://u:p@radio.example/test",
                    "https://radio.example:443/test", "https://radio.example/test?x=1",
                    "https://radio.example/test#x", "https://radio.example/a/b",
                    "https://radio.example/admin", "https://radio.example/%74est",
                    "https://radio.example/../test", "https://127.0.0.1/test",
                    "https://radio.example/test\nheader", "https://radio.example/"]:
            with self.subTest(url=url), self.assertRaises(site.SiteError):
                site.address(url)

    def test_archive_paths_links_duplicates_and_secrets_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "site.zip"
            for name in ["../outside.html", "/tmp/outside.html", "a/../../b.js", "a\\b.js",
                         "a//b.js", "a/./b.js", ".env", "private/key.pem", "data.sqlite3"]:
                with self.subTest(name=name):
                    with zipfile.ZipFile(path, "w") as z:
                        z.writestr("index.html", "<html>ok</html>")
                        z.writestr(name, "blocked")
                    if "\\" in name:
                        continue  # zipfile on Windows canonicalizes separators while writing
                    with self.assertRaises(site.SiteError):
                        site.site_members(path)
            with zipfile.ZipFile(path, "w") as z:
                z.writestr("index.html", "ok")
                info = zipfile.ZipInfo("link.js")
                info.create_system = 3
                info.external_attr = (stat.S_IFLNK | 0o777) << 16
                z.writestr(info, "/etc/passwd")
            with self.assertRaises(site.SiteError):
                site.site_members(path)
            with zipfile.ZipFile(path, "w") as z:
                z.writestr("index.html", "ok")
                z.writestr("INDEX.HTML", "collision")
            with self.assertRaises(site.SiteError):
                site.site_members(path)

    def test_zip_hash_and_content_checked_before_output(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "site.zip"
            dest = Path(d) / "site"
            dest.mkdir()
            with zipfile.ZipFile(path, "w") as z:
                z.writestr("index.html", "ok")
                z.writestr("downloads/old-checkpoint.zip", b"retained in original only")
            with self.assertRaises(site.SiteError):
                site.extract_site(path, dest, "0" * 64)
            self.assertEqual(list(dest.iterdir()), [])
            sha = hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertEqual(site.extract_site(path, dest, sha), 1)
            self.assertFalse((dest / "downloads").exists())
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), sha)

    def test_known_site_uses_declared_origin_and_new_routes(self):
        for canonical in ['<link rel="canonical" href="https://old.example.org/">',
                          "<link href='https://old.example.org/' rel='canonical'>"]:
            with self.subTest(canonical=canonical), tempfile.TemporaryDirectory() as directory:
                root = Path(directory); (root / "js").mkdir()
                (root / "index.html").write_text("<head>" + canonical +
                    '<meta property="og:url" content="https://old.example.org/">' +
                    '<link href="https://cdn.example.org/theme.css"></head>', encoding="utf-8")
                sources = {
                    "app.js": "const API = '/api/nowplaying/pomexa';\nconst STREAM = '/listen/pomexa/radio.mp3';\nfetch('/future.json');\nnew URL(art, location.origin)",
                    "stream-playback.js": "fetch('/api/playback');\nconst value={mp3:value.mp3,hls:value.hls};\nif(value.mp3!=='/listen/pomexa/radio.mp3')throw new Error('invalid');",
                    "segment-cache.js": "new URL('/hls/live.m3u8', location.href);\nnew URL('/hls/', location.href)",
                    "playback-view.js": "fetch(path, {});\nfetch('/api/playback/gallery'+query)"
                }
                for name, content in sources.items():
                    (root / "js" / name).write_text(content, encoding="utf-8")
                site.adapt_vachacast_site(root, "https://new.example.org/radio")
                index = (root / "index.html").read_text(encoding="utf-8")
                self.assertNotIn("https://old.example.org/", index)
                self.assertIn("https://new.example.org/radio/", index)
                self.assertIn("https://cdn.example.org/theme.css", index)
                app = (root / "js/app.js").read_text(encoding="utf-8")
                self.assertIn("window.VachaCastSiteURL('/api/nowplaying')", app)
                self.assertIn("window.VachaCastSiteURL('/listen/vachacast/radio.mp3')", app)
                playback = (root / "js/stream-playback.js").read_text(encoding="utf-8")
                self.assertNotIn("value.mp3!==", playback)
                self.assertIn("!['/listen/vachacast/radio.mp3','/listen/pomexa/radio.mp3'].includes(value.mp3)", playback)

    def test_unknown_player_not_rewritten(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            (p / "index.html").write_text("<head></head>")
            (p / "js").mkdir()
            (p / "js/app.js").write_text("/* unknown */")
            with self.assertRaises(site.SiteError):
                site.adapt_vachacast_site(p)
            self.assertEqual((p / "js/app.js").read_text(), "/* unknown */")

@unittest.skipUnless(shutil.which("caddy"), "Native Caddy required for integration checks")
class CaddyTests(unittest.TestCase):
    def test_exact_route_addition_and_conflicts(self):
        original = 'radio.example {\n route {\n respond "old"\n }\n}\nother.example {\n respond "other"\n}\n'
        proposed, before, after = site.candidate(original, "https://radio.example/test")
        self.assertIn("uri strip_prefix /test", proposed)
        self.assertNotEqual(before, after)
        for text in [original.replace("respond", "import", 1),
                     original.replace('respond "old"', 'respond /test/* "busy"'),
                     original.replace("radio.example {", "radio.example, other.example {"),
                     original.replace("old", "{$SECRET}")]:
            with self.assertRaises(site.SiteError):
                site.candidate(text, "https://radio.example/test")

    def test_reload_keeps_existing_http_stream_and_routes(self):
        with tempfile.TemporaryDirectory(prefix="vachacast-prefix-test-") as d:
            d = Path(d)
            class Handler(http.server.BaseHTTPRequestHandler):
                protocol_version = "HTTP/1.1"
                def do_GET(self):
                    if self.path == "/stream":
                        self.send_response(200)
                        self.send_header("Content-Type", "audio/mpeg")
                        self.end_headers()
                        try:
                            for _ in range(200):
                                self.wfile.write(b"x" * 1024)
                                self.wfile.flush()
                                time.sleep(.025)
                        except (OSError, BrokenPipeError):
                            pass
                    else:
                        body = self.path.encode()
                        self.send_response(200)
                        self.send_header("Content-Length", str(len(body)))
                        self.end_headers()
                        self.wfile.write(body)
                def log_message(self, *args): pass
            upstream = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            upstream.daemon_threads = True
            threading.Thread(target=upstream.serve_forever, daemon=True).start()
            def unused():
                with socket.socket() as s:
                    s.bind(("127.0.0.1", 0))
                    return s.getsockname()[1]
            port, admin = unused(), unused()
            original = ("{\n admin 127.0.0.1:" + str(admin) + "\n local_certs\n skip_install_trust\n auto_https disable_redirects\n"
                        " https_port " + str(port) + "\n default_bind 127.0.0.1\n}\n"
                        "radio.example {\n route {\n handle /stream {\n reverse_proxy 127.0.0.1:" + str(upstream.server_port) +
                        '\n }\n handle {\n respond "original"\n }\n }\n}\n')
            # Keep the installer upstream loopback-only, on its reserved test port.
            with socket.socket() as check:
                try: check.bind(("127.0.0.1", 18880))
                except OSError: self.skipTest("Installer test port is occupied")
            target = http.server.ThreadingHTTPServer(("127.0.0.1", 18880), Handler)
            target.daemon_threads = True
            threading.Thread(target=target.serve_forever, daemon=True).start()
            path = d / "Caddyfile"
            path.write_text(original)
            env = {**os.environ, "XDG_DATA_HOME": str(d / "data"), "XDG_CONFIG_HOME": str(d / "config")}
            caddy_log = (d / "caddy.log").open("w")
            proc = subprocess.Popen(["caddy", "run", "--config", str(path), "--adapter", "caddyfile"],
                                    stdout=caddy_log, stderr=caddy_log, env=env)
            stream = None
            def request(p):
                return urllib.request.Request("https://radio.example:" + str(port) + p)
            original_open, original_dns = urllib.request.urlopen, socket.getaddrinfo
            ca = d / "data/caddy/pki/authorities/local/root.crt"
            def verified_open(u, **kw):
                if isinstance(u, str) and u == "https://radio.example/":
                    u = request("/")
                if (u.full_url if isinstance(u, urllib.request.Request) else u).startswith("https://"):
                    context = ssl.create_default_context(cafile=str(ca))
                    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=context))
                else:
                    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                return opener.open(u, **kw)
            dns_patch = mock.patch.object(socket, "getaddrinfo", side_effect=lambda host, *a, **kw:
                original_dns("127.0.0.1" if host == "radio.example" else host, *a, **kw))
            open_patch = mock.patch.object(urllib.request, "urlopen", side_effect=verified_open)
            env_patch = mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(d / "data"), "XDG_CONFIG_HOME": str(d / "config")})
            env_patch.start(); dns_patch.start(); open_patch.start()
            try:
                for _ in range(60):
                    try:
                        with urllib.request.urlopen(request("/"), timeout=1) as r:
                            self.assertEqual(r.read(), b"original")
                        break
                    except (OSError, ssl.SSLError) as error:
                        last_error = repr(error)
                        time.sleep(.05)
                else:
                    caddy_log.flush()
                    self.fail("Isolated Caddy did not start: " + last_error + "\n" + (d / "caddy.log").read_text()[-4000:])
                stream = urllib.request.urlopen(request("/stream"), timeout=4)
                self.assertEqual(len(stream.read(1024)), 1024)
                with mock.patch.object(site, "CADDYFILE", path), mock.patch.object(site, "ADMIN",
                        "http://127.0.0.1:" + str(admin) + "/config/"):
                    digest = hashlib.sha256(path.read_bytes()).hexdigest()
                    # The fixture CA is trusted only by this test; the OS store is unchanged.
                    change = site.ProxyChange("https://radio.example/test", digest, d)
                    change.apply()
                    self.assertEqual(len(stream.read(8192)), 8192)
                    with urllib.request.urlopen(request("/"), timeout=3) as r:
                        self.assertEqual(r.read(), b"original")
                    with urllib.request.urlopen(request("/test/api/status"), timeout=3) as r:
                        self.assertEqual(r.read(), b"/api/status")
                    for p in ["/test/admin", "/test/admin/", "/test/admin/api/login"]:
                        with self.assertRaises(urllib.error.HTTPError) as error:
                            urllib.request.urlopen(request(p), timeout=3)
                        self.assertEqual(error.exception.code, 404)
                        error.exception.close()
                    with self.assertRaises(site.SiteError):
                        site.check_proxy("https://radio.example/another", "0" * 64)
                    proposed = path.read_bytes()
                    path.write_bytes(proposed + b"\n# concurrent owner edit\n")
                    with self.assertRaises(site.SiteError):
                        change.rollback()
                    self.assertTrue(path.read_bytes().endswith(b"# concurrent owner edit\n"))
                    path.write_bytes(proposed)
                    with mock.patch.object(site, "live_config", return_value={"owner_changed_active_config": True}):
                        with self.assertRaises(site.SiteError):
                            change.rollback()
                    self.assertEqual(path.read_bytes(), proposed)
                    change.rollback()
                    self.assertEqual(path.read_text(), original)
                    self.assertEqual(len(stream.read(8192)), 8192)
                    with urllib.request.urlopen(request("/"), timeout=3) as r:
                        self.assertEqual(r.read(), b"original")
                    self.assertEqual(stat.S_IMODE((d / "Caddyfile.before").stat().st_mode), 0o600)
            finally:
                open_patch.stop(); dns_patch.stop(); env_patch.stop()
                if stream: stream.close()
                proc.terminate()
                proc.wait(timeout=10)
                caddy_log.close()
                upstream.shutdown(); upstream.server_close()
                target.shutdown(); target.server_close()

if __name__ == "__main__":
    unittest.main()
