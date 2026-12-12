"""Проверки шаблонного архива в сборщике выпуска (scripts/build-release.py)."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB / "tools"))
import hubtest  # noqa: E402,F401  — изоляция временных каталогов (I-0035)

_SPEC = importlib.util.spec_from_file_location(
    "build_release", HUB / "scripts" / "build-release.py")
build_release = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(build_release)  # noqa: E402


class ExportTemplateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "docs").mkdir()
        self.stage = self.root / "stage"
        self.stage.mkdir()
        patcher = mock.patch.object(build_release, "HUB", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_deployed_contour_skips_template(self):
        """Развёрнутый контур: манифеста шаблона нет (D-014) — шаг не падает и не зовёт экспорт."""
        with mock.patch.object(build_release.subprocess, "run") as run:
            result = build_release.export_template(self.stage, "2026-12-11", quiet=True)
        self.assertIsNone(result)
        run.assert_not_called()

    def test_manifest_with_template_export_produces_zip(self):
        (self.root / "docs" / "TEMPLATE.md").write_text("# манифест\n", encoding="utf-8")

        def fake_run(cmd, **kwargs):
            out = Path(cmd[cmd.index("--out") + 1])
            out.mkdir(parents=True, exist_ok=True)
            (out.parent / (out.name + ".zip")).write_bytes(b"zip")
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with mock.patch.object(build_release.subprocess, "run", side_effect=fake_run):
            path = build_release.export_template(self.stage, "2026-12-11", quiet=True)
        self.assertIsNotNone(path)
        self.assertEqual(path.name, "ai-hub-template-2026-12-11.zip")
        self.assertTrue(path.is_file())


if __name__ == "__main__":
    unittest.main()
