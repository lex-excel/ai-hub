"""Проверки поиска Codex CLI (tools/codexbin.py, T-0135).

Запуск: py -3 -B tests/test_codexbin.py
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB / "tools"))
import hubtest  # noqa: E402,F401  — изоляция временных каталогов (I-0035)

import codexbin  # noqa: E402


def touch(path: Path, mtime: float | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("@echo off\r\n", encoding="utf-8")
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return path


class CandidatesTests(unittest.TestCase):
    def test_nothing_found_returns_none(self):
        with tempfile.TemporaryDirectory() as name:
            self.assertIsNone(codexbin.find_codex(localappdata=name, path_value=""))
            self.assertEqual(codexbin.candidates(localappdata=name, path_value=""), [])

    def test_shim_found_when_path_is_empty(self):
        """Сессия DSH стартовала до правки PATH: образец — шим на диске."""
        with tempfile.TemporaryDirectory() as name:
            shim = touch(Path(name) / "AI-Hub" / "bin" / "codex.cmd")
            found = codexbin.find_codex(localappdata=name, path_value="")
            self.assertEqual(found, str(shim))
            rows = codexbin.candidates(localappdata=name, path_value="")
            self.assertEqual([row["source"] for row in rows], ["shim"])

    def test_path_wins_over_shim_and_app(self):
        with tempfile.TemporaryDirectory() as hub_dir, \
                tempfile.TemporaryDirectory() as path_dir:
            on_path = touch(Path(path_dir) / "codex.cmd")
            touch(Path(hub_dir) / "AI-Hub" / "bin" / "codex.cmd")
            touch(Path(hub_dir) / "OpenAI" / "Codex" / "bin" / "hash" / "codex.exe")
            rows = codexbin.candidates(localappdata=hub_dir, path_value=path_dir)
            self.assertEqual(rows[0]["source"], "PATH")
            self.assertEqual(os.path.normcase(rows[0]["path"]), os.path.normcase(str(on_path)))

    def test_app_exe_newest_version_is_chosen(self):
        with tempfile.TemporaryDirectory() as name:
            old = touch(Path(name) / "OpenAI" / "Codex" / "bin" / "aaa" / "codex.exe",
                        mtime=1_700_000_000)
            new = touch(Path(name) / "OpenAI" / "Codex" / "bin" / "bbb" / "codex.exe",
                        mtime=1_800_000_000)
            rows = codexbin.candidates(localappdata=name, path_value="")
            self.assertEqual([row["source"] for row in rows], ["app"])
            self.assertEqual(rows[0]["path"], str(new))
            self.assertNotEqual(rows[0]["path"], str(old))

    def test_precedence_is_path_shim_app(self):
        with tempfile.TemporaryDirectory() as name, \
                tempfile.TemporaryDirectory() as path_dir:
            touch(Path(path_dir) / "codex.cmd")
            touch(Path(name) / "AI-Hub" / "bin" / "codex.cmd")
            touch(Path(name) / "OpenAI" / "Codex" / "bin" / "hash" / "codex.exe")
            rows = codexbin.candidates(localappdata=name, path_value=path_dir)
            self.assertEqual([row["source"] for row in rows], ["PATH", "shim", "app"])

    def test_duplicates_are_collapsed(self):
        with tempfile.TemporaryDirectory() as name:
            touch(Path(name) / "AI-Hub" / "bin" / "codex.cmd")
            rows = codexbin.candidates(localappdata=name, path_value="")
            self.assertEqual(len(rows), 1)


class ConfigTests(unittest.TestCase):
    def test_routes_priority_parsed(self):
        import route

        cfg = route.load_config()
        self.assertEqual(cfg["billing_priority"], ["plan", "free", "api"])

    def test_code_types_prefer_subscription(self):
        import route

        cfg = route.load_config()
        for task_type in ("code-change", "infra"):
            self.assertEqual(cfg["types"][task_type]["billing"], "plan")
            # Вторая ступень после подписки — платный API, а не free: с T-0151
            # это polza-sol, потому что подписка Codex кончается 2026-12-16.
            fallback = cfg["types"][task_type]["fallback"]
            self.assertEqual(fallback, "polza-sol")
            self.assertIn(fallback, cfg["routes"])
            self.assertNotEqual(cfg["routes"][fallback]["billing"], "free")


if __name__ == "__main__":
    unittest.main(verbosity=2)
