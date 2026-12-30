"""Public scanner source is not itself a credential file."""
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("check_layers", ROOT / "scripts/check-layers.py")
CHECK = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CHECK)


class PublicFilenameTest(unittest.TestCase):
    def test_exact_scanner_exception_only(self):
        self.assertIsNone(CHECK.secret_path_problem("tools/secret_scan.py"))
        for path in ("tools/secret_scan.json", "tools/secret_scan.py.pem",
                     "config/secret_scan.py", "tools/credentials.json",
                     "keys/key.pem"):
            self.assertIsNotNone(CHECK.secret_path_problem(path), path)

    def test_scanner_content_still_checked(self):
        self.assertNotEqual(CHECK.PUBLIC_SCANNER_SOURCE, CHECK.SELF)
        self.assertFalse(CHECK.SKIP_CONTENT.search(CHECK.PUBLIC_SCANNER_SOURCE))
