"""First-install configuration checks with synthetic data only."""
import hashlib,json,secrets,tempfile,unittest
from pathlib import Path
from unittest import mock
import configure_server as configure
class ServerConfigTests(unittest.TestCase):
    def payload(self,root):
        (root/"artifacts").mkdir()
        data=b"synthetic-test-engine"
        (root/"artifacts/vachacast-engine").write_bytes(data)
        (root/"Dockerfile.runtime").write_text("FROM scratch\n")
        (root/"starter-site").mkdir()
        (root/"starter-site/index.html").write_text("<!doctype html><title>Test</title>")
        (root/"licenses").mkdir()
        (root/"licenses/inventory.json").write_text("[]")
        (root/"release.json").write_text(json.dumps({"engine_version":"0.6.0","engine_sha256":hashlib.sha256(data).hexdigest()}))
    def test_new_config_has_closed_files_and_correct_audio_policy(self):
        with tempfile.TemporaryDirectory() as folder,mock.patch.object(configure.os,"chown",create=True):
            root=Path(folder);self.payload(root)
            value=secrets.token_urlsafe(24)+"$'\\Ж"
            report=configure.prepare(root,"radio.example.org",value,"172.30.240.0/28","caddy@sha256:"+"a"*64)
            self.assertTrue(report["configured"])
            config=json.loads((root/"compose.json").read_text(encoding="utf-8"))
            self.assertEqual(config["services"]["engine"]["ports"],["127.0.0.1:18880:18880"])
            self.assertEqual(config["services"]["engine"]["env_file"][0]["format"],"raw")
            self.assertIn("VACHACAST_HLS_SEGMENTS=120",(root/"private/runtime.env").read_text(encoding="utf-8"))
            self.assertIn(value,(root/"private/runtime.env").read_text(encoding="utf-8"))
            self.assertNotIn(value,(root/"compose.json").read_text(encoding="utf-8"))
            self.assertIn("VACHACAST_ADMIN_SECURE_COOKIE=true",(root/"private/runtime.env").read_text(encoding="utf-8"))
            self.assertIn("!licenses/**",(root/".dockerignore").read_text(encoding="utf-8"))
            self.assertNotIn("!private",(root/".dockerignore").read_text(encoding="utf-8"))
            self.assertEqual((root/"site/index.html").read_bytes(),(root/"starter-site/index.html").read_bytes())
    def test_existing_data_are_never_overwritten(self):
        with tempfile.TemporaryDirectory() as folder,mock.patch.object(configure.os,"chown",create=True):
            root=Path(folder);self.payload(root);(root/"data").mkdir()
            (root/"data/keep").write_bytes(b"retain")
            with self.assertRaisesRegex(ValueError,"перезаписываются"):
                configure.prepare(root,"radio.example.org",secrets.token_urlsafe(24),"172.30.240.0/28","caddy@sha256:"+"a"*64)
            self.assertEqual((root/"data/keep").read_bytes(),b"retain")
            self.assertFalse((root/"private").exists())
    def test_invalid_input_creates_no_configuration(self):
        for domain,network,image in [
            ("radio.example.org/unsafe","172.30.240.0/28","caddy@sha256:"+"a"*64),
            ("radio.example.org","0.0.0.0/0","caddy@sha256:"+"a"*64),
            ("radio.example.org","172.30.240.0/28","caddy:2")]:
            with self.subTest(domain=domain,network=network,image=image),tempfile.TemporaryDirectory() as folder:
                root=Path(folder);self.payload(root)
                with self.assertRaises(ValueError):
                    configure.prepare(root,domain,secrets.token_urlsafe(24),network,image)
                self.assertFalse((root/"private").exists())
if __name__=="__main__":unittest.main()
