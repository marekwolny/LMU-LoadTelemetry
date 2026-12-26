"""Aktualizacje i start zainstalowanej aplikacji (bez sieci i bez Windows)."""

import hashlib
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import lmu_paths
import lmu_start
import lmu_update

SETUP = b"MZ installer"


class Updates(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.file = self.dir / "remote.exe"
        self.file.write_bytes(SETUP)
        self.feed = self.dir / "latest.json"
        for p in (mock.patch.object(lmu_update, "FOLDER", self.dir / "updates"),
                  mock.patch.dict("os.environ", LMU_UPDATE_FEED=self.feed.as_uri())):
            p.start()
            self.addCleanup(p.stop)

    def release(self, tag="v1.10.0", digest=None, name="LMU-LoadTelemetry-Setup-1.10.0.exe"):
        digest = "sha256:" + hashlib.sha256(SETUP).hexdigest() if digest is None else digest
        self.feed.write_text(json.dumps({"tag_name": tag, "assets": [
            {"name": "notes.txt", "digest": digest, "browser_download_url": "x"},
            {"name": name, "digest": digest, "browser_download_url": self.file.as_uri()}]}))

    def test_only_a_newer_version_counts(self):
        self.release()
        self.assertEqual(lmu_update.check("1.9.0")["version"], "1.10.0")
        self.assertIsNone(lmu_update.check("1.10.0"))
        self.assertIsNone(lmu_update.check("2.0.0"))

    def test_release_without_checksum_or_installer_is_refused(self):
        self.release(digest="")
        self.assertRaises(ValueError, lmu_update.check, "1.0.0")
        self.release(name="other.exe")
        self.assertRaises(ValueError, lmu_update.check, "1.0.0")

    def test_download_keeps_only_a_verified_file(self):
        self.release()
        new = lmu_update.check("1.0.0")
        path = lmu_update.download(new)
        self.assertEqual(path.read_bytes(), SETUP)
        self.file.unlink()                                  # drugi raz bez pobierania
        self.assertEqual(lmu_update.download(new), path)

    def test_changed_or_interrupted_file_is_removed(self):
        self.release(digest="sha256:" + "0" * 64)
        new = lmu_update.check("1.0.0")
        self.assertRaises(ValueError, lmu_update.download, new)
        self.assertRaises(lmu_update.Stopped, lmu_update.download, new, lambda: True)
        self.assertEqual(list(lmu_update.FOLDER.iterdir()), [])

    def test_old_installers_are_removed(self):
        lmu_update.FOLDER.mkdir()
        for v in ("1.0.0", "1.2.0", "1.10.0"):
            (lmu_update.FOLDER / f"LMU-LoadTelemetry-Setup-{v}.exe").touch()
        lmu_update.clean("1.2.0")
        self.assertEqual([p.name for p in lmu_update.FOLDER.iterdir()], ["LMU-LoadTelemetry-Setup-1.10.0.exe"])


class Start(unittest.TestCase):
    def test_background_work_uses_the_same_command_line_as_python(self):
        self.assertEqual(lmu_start.parse(["-u", r"C:\dane\record.py", "--out", "x"]), ("record", ["--out", "x"]))
        self.assertEqual(lmu_start.parse(["--updated"]), ("lmu_app", ["--updated"]))
        p = subprocess.run([sys.executable, str(ROOT / "lmu_start.py"), "-u", "nowhere/to_motec.py", "--help"],
                           capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("channel sampling rate", p.stdout)

    def test_data_folder(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.multiple(lmu_paths, FROZEN=True, HOME=Path(d, "home"), POINTER=Path(d, "home", "p.txt")):
            self.assertEqual(lmu_paths.data_dir(), Path(d, "home"))
            old = Path(d, "old", "records")
            old.mkdir(parents=True)
            lmu_paths.choose(lmu_paths.as_data_folder(old))
            self.assertEqual(lmu_paths.data_dir(), Path(d, "old"))
            lmu_paths.choose(Path(d, "unplugged"))
            self.assertEqual(lmu_paths.data_dir(), Path(d, "home"))

    def test_no_module_keeps_data_next_to_the_program(self):
        """W zainstalowanej aplikacji folder programu znika przy aktualizacji: dane tylko przez lmu_paths.DATA."""
        bad = [p.name for p in ROOT.glob("*.py") if p.name != "lmu_paths.py"
               and re.search(r"^\w+\s*=\s*Path\(__file__\)", p.read_text(encoding="utf-8"), re.M)]
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
