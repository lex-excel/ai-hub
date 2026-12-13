"""Private release archives stay in the configured, local backup tree."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("build_release", ROOT / "scripts/build-release.py")
release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release)


class ReleaseDestinationTests(unittest.TestCase):
    def test_uses_external_backup_configuration(self):
        with tempfile.TemporaryDirectory() as directory:
            parent = Path(directory).resolve()
            hub = parent / "project"
            backup = parent / "safe-archive"
            cfg = parent / "backup.json"
            cfg.write_text(json.dumps({"destination": str(backup)}), encoding="utf8")
            with patch.object(release, "HUB", hub), patch.object(release, "BACKUP_CONFIG", cfg):
                dest, secrets = release.release_destinations()
                self.assertEqual(dest, backup / "AI-Hub-private-releases")
                self.assertEqual(secrets, backup / "AI-Hub-secrets")
                with self.assertRaises(RuntimeError):
                    release.release_destinations(str(parent / "other"))
                self.assertFalse(backup.exists())

    def test_refuses_project_relative_and_sync_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            parent = Path(directory).resolve()
            hub = parent / "project"
            for path in (parent, hub, hub / "archives", parent / "GoogleDrive" / "vault",
                         parent / "OneDrive - Tool" / "backup", Path("relative"), Path("")):
                with self.subTest(path=path), self.assertRaises(RuntimeError):
                    release._trusted_backup_root(str(path), hub)
