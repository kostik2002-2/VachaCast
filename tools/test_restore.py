"""Offline checks for the station transfer boundary."""
import hashlib
import json
from pathlib import Path
import sqlite3
import tarfile
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

import restore


class Transfer(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.archive = self.root / "station.tar"
        self.stage = self.root / "stage"
        self.stage.mkdir()
        with sqlite3.connect(":memory:") as db:
            db.execute("CREATE TABLE tracks(path,art,enabled)")
            db.execute("INSERT INTO tracks VALUES ('library/test.mp3','/covers/test.webp',1)")
            db.commit()
            db.execute("VACUUM INTO ?", (str(self.root / restore.DB),))
        db.close()
        self.files = {restore.DB: (self.root / restore.DB).read_bytes(),
                      "library/test.mp3": b"audio", "covers/test.webp": b"art"}

    def pack(self, version=1):
        hashes = []
        with self.archive.open("wb") as target:
            for name, body in self.files.items():
                hashes.append(hashlib.sha256(name.encode() + b"\0" + body).hexdigest())
                self.record(target, name, body)
            manifest = dict(format=version, version="test", sha256=hashes)
            self.record(target, "VachaCast.json", json.dumps(manifest).encode())
            target.write(bytes(1024))

    @staticmethod
    def record(target, name, body):
        item = tarfile.TarInfo(name)
        item.size = len(body)
        target.write(item.tobuf(tarfile.USTAR_FORMAT))
        target.write(body + bytes(-len(body) % 512))

    def test_valid(self):
        self.pack()
        self.assertEqual(restore.unpack(self.archive, self.stage), "test")
        self.assertEqual((self.stage / "data/library/test.mp3").read_bytes(), b"audio")

    def test_helpers_stay_outside_station(self):
        for name in restore.HELPERS:
            self.files[name] = b"example"
        self.pack()
        restore.unpack(self.archive, self.stage)
        for name in restore.HELPERS:
            self.assertEqual((self.stage / name).read_bytes(), b"example")
            for folder in ("data", "site"):
                self.assertFalse((self.stage / folder / name).exists())

    def test_complete_runtime(self):
        for name in restore.RUNTIME:
            self.files[name] = b"fixture"
        self.pack(2)
        restore.unpack(self.archive, self.stage)
        self.assertTrue((self.stage / "runtime/vachacast-engine").is_file())
        self.assertFalse((self.stage / "data/runtime").exists())

    def test_incomplete_runtime(self):
        self.files["runtime/system.tar"] = b"partial"
        self.pack(2)
        with self.assertRaisesRegex(ValueError, "комплект"):
            restore.unpack(self.archive, self.stage)

    def test_refuse_existing_installation(self):
        with self.assertRaisesRegex(ValueError, "новый каталог"):
            restore.bootstrap(self.root, self.stage, "0.8.33")

    def test_local_ports(self):
        config = restore.station_config("example", "vachacast")
        for service in config["services"].values():
            self.assertTrue(service["ports"][0].startswith("127.0.0.1:"))
            self.assertEqual(service["user"], "10001:10001")
            self.assertTrue(service["read_only"])
            self.assertEqual(service["cap_drop"], ["ALL"])

    def simulate(self, healthy):
        for name in restore.RUNTIME:
            self.files[name] = b"fixture"
        self.pack(2)
        restore.unpack(self.archive, self.stage)
        target = self.root / "station"
        result = SimpleNamespace(returncode=0, stdout=json.dumps(dict(version="0.8.33", healthy=healthy)))
        with patch.object(restore, "ensure_docker"), patch.object(restore.shutil, "which", return_value=None), \
                patch.object(restore.os, "chown"), patch.object(restore.time, "sleep"), \
                patch.object(restore.subprocess, "check_output", return_value=b""), \
                patch.object(restore.subprocess, "run", return_value=result) as run:
            if healthy:
                restore.bootstrap(target, self.stage, "0.8.33")
                self.assertTrue((target / "data/library/test.mp3").is_file())
                self.assertFalse((target / "runtime").exists())
                self.assertIn("FROM scratch", (self.stage / "runtime/Dockerfile").read_text())
                self.assertTrue(any("--pull=false" in c.args[0] for c in run.call_args_list))
                self.assertTrue(any("never" in c.args[0] for c in run.call_args_list))
            else:
                with self.assertRaises(RuntimeError):
                    restore.bootstrap(target, self.stage, "0.8.33")
                self.assertFalse(target.exists())
                self.assertEqual(run.call_args.args[0][-1], "down")

    def test_mock_boot(self):
        self.simulate(True)

    def test_mock_rollback(self):
        self.simulate(False)

    def test_escape(self):
        self.files["site/../../outside"] = b"blocked"
        self.pack()
        with self.assertRaises(ValueError):
            restore.unpack(self.archive, self.stage)
        self.assertFalse((self.root / "outside").exists())

    def test_missing_audio(self):
        del self.files["library/test.mp3"]
        self.pack()
        with self.assertRaises(ValueError):
            restore.unpack(self.archive, self.stage)

    def test_corruption(self):
        self.pack()
        with self.archive.open("r+b") as output:
            output.seek(512)
            output.write(b"X")
        with self.assertRaisesRegex(ValueError, "суммы"):
            restore.unpack(self.archive, self.stage)


if __name__ == "__main__":
    unittest.main()
