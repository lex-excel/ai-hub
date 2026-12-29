"""Windows PowerShell 5.1 interprets non-ASCII scripts without BOM as ANSI."""
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class PowerShellEncodingTests(unittest.TestCase):
    def test_public_scripts_with_non_ascii_have_utf8_bom(self):
        # Public installation/update/backup/scheduling scripts, not private files.
        files = sorted((ROOT / "scripts").glob("*.ps1"))
        self.assertTrue(files)
        for path in files:
            with self.subTest(script=path.name):
                data = path.read_bytes()
                if any(byte > 127 for byte in data):
                    self.assertTrue(data.startswith(b"\xef\xbb\xbf"), path.name)
                data.decode("utf-8-sig")
