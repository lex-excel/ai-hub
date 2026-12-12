# -*- coding: utf-8 -*-
"""Тесты версии и проверки обновлений (tools/version.py)."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import version  # noqa: E402


class VersionTests(unittest.TestCase):
    def test_parse_semver(self):
        self.assertEqual(version.parse_version("0.1.0"), (0, 1, 0))
        self.assertEqual(version.parse_version("v12.3.4"), (12, 3, 4))
        self.assertEqual(version.parse_version("1.2.3-beta.1"), (1, 2, 3))
        self.assertIsNone(version.parse_version("release"))

    def test_compare_newer(self):
        self.assertGreater(version.parse_version("0.2.0"), version.parse_version("0.1.9"))
        self.assertLess(version.parse_version("1.0.0"), version.parse_version("1.0.1"))

    def test_check_writes_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            version_file = tmp_path / "VERSION"
            state_file = tmp_path / "storage" / "version.json"
            config_file = tmp_path / "config" / "version.json"
            config_file.parent.mkdir(parents=True)
            version_file.write_text("0.1.0\n", encoding="utf-8")
            config_file.write_text(json.dumps({"repo": "owner/ai-hub"}), encoding="utf-8")
            with mock.patch.object(version, "VERSION_FILE", version_file), \
                    mock.patch.object(version, "STATE_FILE", state_file), \
                    mock.patch.object(version, "CONFIG_FILE", config_file), \
                    mock.patch.object(version, "latest_from_git", return_value=None), \
                    mock.patch.object(version, "latest_from_api", return_value={
                        "latest": "0.2.0", "tag": "v0.2.0", "source": "github",
                        "url": "https://example.invalid/v0.2.0", "notes": "notes",
                        "published_at": "2026-12-10T00:00:00Z"}):
                state = version.check()
            self.assertTrue(state["update_available"])
            self.assertEqual(state["latest"], "0.2.0")
            saved = json.loads(state_file.read_text(encoding="utf-8"))
            self.assertEqual(saved["current"], "0.1.0")
            self.assertTrue(saved["update_available"])

    def test_check_without_source_keeps_current(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            version_file = tmp_path / "VERSION"
            state_file = tmp_path / "storage" / "version.json"
            config_file = tmp_path / "config" / "version.json"
            config_file.parent.mkdir(parents=True)
            version_file.write_text("1.2.3\n", encoding="utf-8")
            config_file.write_text("{}", encoding="utf-8")
            with mock.patch.object(version, "VERSION_FILE", version_file), \
                    mock.patch.object(version, "STATE_FILE", state_file), \
                    mock.patch.object(version, "CONFIG_FILE", config_file), \
                    mock.patch.object(version, "latest_from_git", return_value=None), \
                    mock.patch.object(version, "latest_from_api", return_value=None):
                state = version.check()
            self.assertFalse(state["update_available"])
            self.assertEqual(state["current"], "1.2.3")
            self.assertTrue(state["error"])


if __name__ == "__main__":
    unittest.main()
