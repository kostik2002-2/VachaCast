"""Offline checks for the station transfer boundary."""
import hashlib
import json
from pathlib import Path
import sqlite3
import tarfile
import tempfile
import unittest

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

    def pack(self):
        hashes = []
        with self.archive.open("wb") as target:
            for name, body in self.files.items():
                hashes.append(hashlib.sha256(name.encode() + b"\0" + body).hexdigest())
                self.record(target, name, body)
            manifest = dict(format=1, version="test", sha256=hashes)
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
