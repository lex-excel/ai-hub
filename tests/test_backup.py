"""Проверки движка локальных бэкапов (tools/backup.py)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB / "tools"))
import hubtest  # noqa: E402,F401  — изоляция временных каталогов (I-0035)

import backup  # noqa: E402


def write_config(root: Path, source: Path, destination: Path, *, mode: str = "tree",
                 retention: int = 10, exclude_dirs: list[str] | None = None,
                 fingerprint_exclude_dirs: list[str] | None = None) -> Path:
    payload = {
        "destination": str(destination),
        "retention": retention,
        "min_free_gb": 0,
        "status_file": None,
        "log_file": "_logs/backup.log",
        "state_file": "_state/state.json",
        "exclude_dirs": [".venv", "node_modules"],
        "exclude_files": ["*.pyc"],
        "projects": [
            {
                "name": "demo",
                "source": str(source),
                "mode": mode,
                "exclude_dirs": exclude_dirs or [],
                "fingerprint_exclude_dirs": fingerprint_exclude_dirs or [],
            }
        ],
    }
    path = root / "backup.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


class BackupTests(unittest.TestCase):
    def setUp(self):
        # Каталог прогона даёт hubtest: он лежит в .tmp/tests хаба, где запись
        # доступна и в песочнице (системный TEMP закрыт ACL, I-0035).
        base = hubtest.RUN_DIR
        base.mkdir(parents=True, exist_ok=True)
        self.root = base / f"backup-test-{os.getpid()}-{time.time_ns()}"
        self.root.mkdir()
        self.addCleanup(lambda: __import__("shutil").rmtree(self.root, ignore_errors=True))
        hub = patch.object(backup, "HUB", self.root / "hub")
        hub.start()
        self.addCleanup(hub.stop)
        self.source = self.root / "source"
        self.source.mkdir()
        (self.source / "a.txt").write_text("one", encoding="utf-8")
        (self.source / "sub").mkdir()
        (self.source / "sub" / "b.txt").write_text("two", encoding="utf-8")
        (self.source / "node_modules").mkdir()
        (self.source / "node_modules" / "ignored.txt").write_text("x", encoding="utf-8")
        self.dest = self.root / "dest"
        self.config_path = write_config(self.root, self.source, self.dest)
        self.config = backup.load_config(self.config_path)

    def snapshots(self) -> list[Path]:
        return backup.snapshot_dirs(self.dest / "demo")

    def test_copies_and_skips_unchanged(self):
        self.assertEqual(backup.run_backup(self.config, quiet=True), 0)
        self.assertEqual(len(self.snapshots()), 1)
        first = self.snapshots()[0]
        self.assertTrue((first / "tree" / "a.txt").is_file())
        self.assertFalse((first / "tree" / "node_modules").exists())
        meta = json.loads((first / "_meta.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["status"], "done")
        self.assertEqual(meta["project"], "demo")

        self.assertEqual(backup.run_backup(self.config, quiet=True), 0)
        self.assertEqual(len(self.snapshots()), 1)
        state = backup.load_state(self.config)
        self.assertEqual(state["projects"]["demo"]["status"], "no-changes")

    def test_new_snapshot_after_change(self):
        backup.run_backup(self.config, quiet=True)
        first = self.snapshots()[0].name
        (self.source / "a.txt").write_text("one changed", encoding="utf-8")
        backup.run_backup(self.config, quiet=True)
        self.assertEqual(len(self.snapshots()), 2)
        self.assertNotEqual(self.snapshots()[0].name, first)

    def test_retention_keeps_last_versions(self):
        self.config = backup.load_config(write_config(
            self.root, self.source, self.dest, retention=2))
        for _ in range(3):
            backup.run_backup(self.config, force=True, quiet=True)
            time.sleep(0.002)
        self.assertEqual(len(self.snapshots()), 2)

    def test_fingerprint_can_ignore_runtime_dir(self):
        (self.source / "storage").mkdir()
        runtime = self.source / "storage" / "state.json"
        runtime.write_text("1", encoding="utf-8")
        self.config = backup.load_config(write_config(
            self.root, self.source, self.dest, fingerprint_exclude_dirs=["storage"]))
        backup.run_backup(self.config, quiet=True)
        runtime.write_text("2", encoding="utf-8")
        backup.run_backup(self.config, quiet=True)
        self.assertEqual(len(self.snapshots()), 1)
        self.assertTrue((self.snapshots()[0] / "tree" / "storage" / "state.json").is_file())

    def test_check_reports_ok_then_missing(self):
        backup.run_backup(self.config, quiet=True)
        self.assertEqual(backup.command_check(self.config), 0)
        first = self.snapshots()[0]
        meta = first / "_meta.json"
        meta.write_text("{}", encoding="utf-8")
        self.assertEqual(backup.command_check(self.config), 1)

    def test_restore_tree(self):
        backup.run_backup(self.config, quiet=True)
        target = self.root / "restore"
        backup.command_restore(self.config, "demo", target)
        self.assertEqual((target / "a.txt").read_text(encoding="utf-8"), "one")
        self.assertTrue((target / "RESTORE-REPORT.txt").is_file())

    def test_restore_refuses_non_empty_without_force(self):
        backup.run_backup(self.config, quiet=True)
        target = self.root / "restore"
        target.mkdir()
        (target / "keep.txt").write_text("keep", encoding="utf-8")
        with self.assertRaises(backup.BackupError):
            backup.command_restore(self.config, "demo", target)
        with self.assertRaises(backup.BackupError):
            backup.command_restore(self.config, "demo", target, force=True)
        self.assertEqual((target / "keep.txt").read_text(encoding="utf-8"), "keep")

    def test_restore_refuses_other_project_and_sync_destinations(self):
        self.assertEqual(backup.run_backup(self.config, quiet=True), 0)
        other = self.root / "other"
        self.config["projects"].append({"name": "other", "source": other})
        for target in (other, other / "restored", self.root / "GoogleDrive" / "restore"):
            with self.subTest(target=target), self.assertRaises(backup.BackupError):
                backup.command_restore(self.config, "demo", target)
            self.assertFalse(target.exists())

    def test_restore_failure_does_not_publish_destination(self):
        self.assertEqual(backup.run_backup(self.config, quiet=True), 0)
        target = self.root / "restore"
        with patch.object(backup, "_restore_copy", side_effect=backup.BackupError("copy failed")):
            with self.assertRaises(backup.BackupError):
                backup.command_restore(self.config, "demo", target)
        self.assertFalse(target.exists())
        self.assertEqual(list(self.root.glob(".ai-hub-restore-*")), [])

    def test_write_json_retries_transient_lock(self):
        calls = {"n": 0}
        real_replace = backup.os.replace

        def flaky(src, dst):
            calls["n"] += 1
            if calls["n"] < 3:
                raise PermissionError(13, "file is locked", str(dst))
            return real_replace(src, dst)

        with patch.object(backup.os, "replace", side_effect=flaky):
            backup.write_json(self.root / "out.json", {"ok": True})
        self.assertGreaterEqual(calls["n"], 3)
        self.assertEqual(json.loads((self.root / "out.json").read_text(encoding="utf-8")),
                         {"ok": True})

    def test_fatal_scheduled_error_is_logged(self):
        self.config_path.write_text("{", encoding="utf-8")
        with patch.object(backup.os, "environ", {**os.environ, "LOCALAPPDATA": str(self.root)}):
            self.assertEqual(backup.main(["--config", str(self.config_path), "run", "--quiet"]), 1)
        self.assertIn("ERROR", (self.root / "AI-Hub" / "backup-errors.log").read_text(encoding="utf-8"))

    def test_git_mode_bundle_and_restore(self):
        if not shutil_which("git"):
            self.skipTest("git не установлен")
        repo = self.root / "repo"
        repo.mkdir()
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@example.com",
                        "-c", "user.name=T", "commit", "--allow-empty", "-qm", "init"], check=True)
        (repo / "file.txt").write_text("git", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
        subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@example.com",
                        "-c", "user.name=T", "commit", "-qm", "file"], check=True)
        config = backup.load_config(write_config(
            self.root, repo, self.root / "gitdest", mode="git"))
        backup.run_backup(config, quiet=True)
        snapshot = backup.snapshot_dirs(self.root / "gitdest" / "demo")[0]
        self.assertTrue((snapshot / "demo.bundle").is_file())
        self.assertTrue((snapshot / "worktree" / "file.txt").is_file())
        self.assertTrue((snapshot / "git-head.txt").is_file())
        target = self.root / "git-restore"
        backup.command_restore(config, "demo", target)
        self.assertEqual((target / "file.txt").read_text(encoding="utf-8"), "git")


def shutil_which(name: str) -> str | None:
    import shutil
    return shutil.which(name)


if __name__ == "__main__":
    unittest.main()
