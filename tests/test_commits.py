"""Автоматические коммиты после завершения задач (D-032)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "tools"
HUB_CLI = TOOLS / "hub.py"
COMMITS_CLI = TOOLS / "commits.py"

sys.path.insert(0, str(TOOLS))
import hubtest  # noqa: E402,F401  — изоляция временных каталогов (I-0035)
import commits as commit_module


class GitTestCase(unittest.TestCase):
    with_git = True

    def setUp(self):
        # Обычный mkdir, а не TemporaryDirectory: под песочницей DSH каталог
        # с режимом 0700 теряет доступ, и тест падает до начала проверки.
        self.root = Path(tempfile.gettempdir()) / f"ai-hub-commits-{uuid.uuid4().hex[:12]}"
        self.root.mkdir()
        self.addCleanup(hubtest.force_rmtree, self.root)
        self.env = {**os.environ, "AI_HUB_ROOT": str(self.root),
                    "PYTHONIOENCODING": "utf-8"}
        (self.root / "tasks").mkdir()
        (self.root / "config").mkdir()
        (self.root / "storage").mkdir()
        (self.root / ".gitignore").write_text("storage/\n__pycache__/\n", encoding="utf-8")
        (self.root / "notes.txt").write_text("старт\n", encoding="utf-8")
        if self.with_git:
            self.git("init", "-q")
            self.git("config", "user.name", "Тест")
            self.git("config", "user.email", "test@example.local")
            self.git("add", "-A")
            self.git("commit", "-q", "-m", "T-0000: начальный коммит")

    def git(self, *args, ok=True):
        result = subprocess.run(["git", "-C", str(self.root), *args],
                                capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result

    def run_cli(self, script, *args, ok=True):
        result = subprocess.run([sys.executable, str(script), *args], env=self.env,
                                capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result

    def hub(self, *args, ok=True):
        return self.run_cli(HUB_CLI, *args, ok=ok)

    def commits(self, *args, ok=True):
        return self.run_cli(COMMITS_CLI, *args, ok=ok)

    def task_ref(self, task_id="T-0001"):
        return self.hub("task", "show", task_id, "--ref-only").stdout.strip()

    def make_running_task(self, title="Тестовая задача"):
        self.hub("task", "new", title, "--level", "L1", "--type", "code-change", "--weight", "light",
                 "--goal", "Цель", "--rationale", "Основание", "--criteria", "Критерий")
        self.hub("task", "approve", "T-0001", "--ref", self.task_ref(), "--note", "согласовано")
        self.hub("task", "status", "T-0001", "RUNNING", "--ref", self.task_ref("T-0001"))
        return self.task_ref()

    def close_task(self, ref, *extra):
        card = next((self.root / "tasks").glob("T-0001-*.md"))
        card.write_bytes(card.read_bytes().replace(b"- [ ]", b"- [x]"))
        return self.hub("task", "complete", "T-0001", "--ref", ref, "--criteria-checked",
                        "--result", "Изменён notes.txt; проверено вручную.",
                        *extra)

    def commits_count(self):
        return int(self.git("rev-list", "--count", "HEAD").stdout.strip())


class CommitsTest(GitTestCase):
    def test_local_only_paths_are_hard_blocked_without_changing_index(self):
        names = ("input/T-fixture/advice.json", "config/auto-reserve.json",
                 "knowledge/facts/owner-format.md", "knowledge/facts/owner-format.lock",
                 "knowledge/facts/owner-format.fixture.tmp")
        # Actual ignore rules: only synthetic data in this repository.
        ignore = self.root / ".gitignore"
        ignore.write_text((TOOLS.parent / ".gitignore").read_text(encoding="utf-8"), encoding="utf-8")
        self.git("add", ".gitignore")
        self.git("commit", "-q", "-m", "T-0000: fixture ignore rules")
        config = self.root / "config/commits.json"
        config.write_text(json.dumps({"blocked_paths": [], "allow_paths": ["input/", "config/", "knowledge/"],
                                      "prefer_staged": False}), encoding="utf-8")
        files = [self.root / name for name in names]
        for path in files:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("fixture", encoding="utf-8")
        for name in names:
            self.git("check-ignore", name)
            self.assertIsNotNone(commit_module.blocked_reason(name, commit_module.load_config(self.root)))
        notes = self.root / "notes.txt"
        notes.write_text("staged", encoding="utf-8")
        self.git("add", "notes.txt")
        notes.write_text("unstaged", encoding="utf-8")
        before = self.commits_count()

        def assert_blocked(paths):
            index = self.git("ls-files", "--stage", "-z").stdout
            result = commit_module.auto_commit("T-0001", root=self.root, meta={"title": "fixture"},
                                               body="", paths=paths)
            self.assertEqual(result["status"], "blocked", result)
            self.assertEqual(self.git("ls-files", "--stage", "-z").stdout, index)
            self.assertEqual(self.commits_count(), before)
            self.assertEqual(notes.read_text(encoding="utf-8"), "unstaged")

        for name in names:
            assert_blocked([name, "notes.txt"])
        # Force-stage ignored paths, then try automatic and explicit selection.
        for name in names:
            self.git("add", "-f", "--", name)
            assert_blocked(None)
            assert_blocked(["notes.txt"])
            self.commits("check-staged", ok=False)
        # Simulate legacy tracked files (fixture-only commit, without hooks).
        self.git("commit", "-q", "-m", "T-0000: legacy tracked fixture")
        before = self.commits_count()
        for path in files:
            path.write_text("changed", encoding="utf-8")
        assert_blocked(["config"])
        assert_blocked(["input"])
        assert_blocked(["."])
        assert_blocked(None)
        # Even Git rename detection must not hide the protected old name.
        self.git("mv", "--", names[0], "moved-fixture.json")
        assert_blocked(["moved-fixture.json"])
        self.commits("check-staged", ok=False)

    def test_complete_creates_commit_from_card(self):
        ref = self.make_running_task("Автокоммит задачи")
        (self.root / "notes.txt").write_text("итог\n", encoding="utf-8")
        output = self.close_task(ref).stdout
        self.assertIn("Автокоммит:", output)

        subject = self.git("log", "-1", "--format=%s").stdout.strip()
        self.assertTrue(subject.startswith("T-0001:"), subject)
        message = self.git("log", "-1", "--format=%B").stdout
        self.assertIn("Изменён notes.txt", message)
        self.assertIn("Task: T-0001", message)
        self.assertIn("Files: 2", message)

        names = self.git("-c", "core.quotepath=false", "show", "--name-only",
                         "--format=", "HEAD").stdout.splitlines()
        self.assertIn("notes.txt", names)
        self.assertTrue(any(name.startswith("tasks/T-0001-") for name in names),
                        names)
        self.assertEqual(self.git("status", "--porcelain").stdout.strip(), "")

    def test_commit_paths_limits_scope(self):
        ref = self.make_running_task()
        (self.root / "notes.txt").write_text("итог\n", encoding="utf-8")
        (self.root / "unrelated.txt").write_text("чужая работа\n", encoding="utf-8")
        self.close_task(ref, "--commit-paths", "notes.txt")
        names = self.git("show", "--name-only", "--format=", "HEAD").stdout.splitlines()
        self.assertIn("notes.txt", names)
        self.assertNotIn("unrelated.txt", names)
        status = self.git("status", "--porcelain", "--untracked-files=all").stdout
        self.assertIn("unrelated.txt", status)

    def test_blocked_path_keeps_task_completed(self):
        ref = self.make_running_task()
        (self.root / "config" / "service.key").write_text("demo\n", encoding="utf-8")
        before = self.commits_count()
        result = self.close_task(ref)
        self.assertIn("НЕ создан", result.stderr)
        self.assertEqual(self.commits_count(), before)
        self.assertIn("status: COMPLETED", self.hub("task", "show", "T-0001").stdout)

    def test_secret_content_blocks_commit(self):
        ref = self.make_running_task()
        token = "sk-" + "A1b2C3d4" * 5
        (self.root / "notes.txt").write_text(f"ключ {token}\n", encoding="utf-8")
        before = self.commits_count()
        result = self.close_task(ref)
        self.assertIn("НЕ создан", result.stderr)
        self.assertIn("секрет", result.stderr.lower())
        self.assertNotIn(token, result.stderr)
        self.assertEqual(self.commits_count(), before)

    def test_no_commit_flag_then_auto_command(self):
        ref = self.make_running_task()
        (self.root / "notes.txt").write_text("итог\n", encoding="utf-8")
        before = self.commits_count()
        self.close_task(ref, "--no-commit")
        self.assertEqual(self.commits_count(), before)

        dry = self.commits("auto", "T-0001", "--dry-run").stdout
        self.assertIn("Пробный прогон", dry)
        self.assertIn("T-0001:", dry)
        self.assertEqual(self.commits_count(), before)

        self.commits("auto", "T-0001")
        self.assertEqual(self.commits_count(), before + 1)

    def test_no_changes_is_skipped(self):
        self.make_running_task()
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "T-0001: запись без изменений")
        result = self.commits("auto", "T-0001")
        self.assertIn("пропущено", result.stdout)

    def test_ignored_card_skips_commit_without_error(self):
        """Карточка в личном слое (tasks/ в .gitignore) не ломает закрытие."""
        ignore = self.root / ".gitignore"
        ignore.write_text(ignore.read_text(encoding="utf-8") + "tasks/T-0001-*.md\n",
                          encoding="utf-8")
        self.git("add", ".gitignore")
        self.git("commit", "-q", "-m", "T-0000: карточки в личном слое")
        ref = self.make_running_task("Карточка в личном слое")
        before = self.commits_count()
        result = self.close_task(ref)
        self.assertIn("пропущен", result.stdout)
        self.assertIn("личном слое", result.stdout)
        self.assertNotIn("НЕ создан", result.stderr)
        self.assertEqual(self.commits_count(), before)
        self.assertIn("status: COMPLETED", self.hub("task", "show", "T-0001").stdout)

    def test_config_can_disable(self):
        (self.root / "config" / "commits.json").write_text(
            json.dumps({"enabled": False}), encoding="utf-8")
        ref = self.make_running_task()
        (self.root / "notes.txt").write_text("итог\n", encoding="utf-8")
        before = self.commits_count()
        output = self.close_task(ref).stdout
        self.assertIn("выключены", output)
        self.assertEqual(self.commits_count(), before)

    def test_complete_works_with_hooks_installed(self):
        self.commits("install-hooks")
        ref = self.make_running_task()
        (self.root / "notes.txt").write_text("итог\n", encoding="utf-8")
        before = self.commits_count()
        result = self.close_task(ref)
        combined = result.stdout + result.stderr
        self.assertIn("Автокоммит:", combined)
        self.assertEqual(self.commits_count(), before + 1)

    def test_check_message_cli(self):
        message = self.root / "message.txt"
        message.write_text("T-0001: хорошее сообщение\n\nТело.\n\nTask: T-0001\n",
                           encoding="utf-8")
        self.commits("check-message", str(message))

        message.write_text("просто текст без номера\n", encoding="utf-8")
        bad = self.commits("check-message", str(message), ok=False)
        self.assertIn("T-XXXX", bad.stderr)

        message.write_text("T-0001: " + "очень длинный заголовок " * 10 + "\n",
                           encoding="utf-8")
        self.commits("check-message", str(message), ok=False)

    def test_check_ignores_history_before_rules(self):
        # История до внедрения правил (без трейлера Task:) не проверяется:
        # её нельзя исправить без перезаписи, а правила действуют вперёд.
        self.git("commit", "--allow-empty", "-q", "-m", "legacy: old style without task number")
        legacy = self.git("rev-parse", "--short=8", "HEAD").stdout.strip()
        self.git("commit", "--allow-empty", "-q", "-m",
                 "T-0001: start of rules\n\nTask: T-0001\nType: code-change\n")
        self.commits("check", "--count", "10")

        self.git("commit", "--allow-empty", "-q", "-m", "bad message after rules")
        bad_sha = self.git("rev-parse", "--short=8", "HEAD").stdout.strip()
        bad = self.commits("check", "--count", "10", ok=False)
        self.assertIn(bad_sha, bad.stdout)
        self.assertNotIn(legacy, bad.stdout)

    def test_hooks_install_and_enforce(self):
        output = self.commits("install-hooks").stdout
        self.assertIn("хуки установлены", output)
        self.assertTrue((self.root / ".git" / "hooks" / "commit-msg").exists())
        self.assertTrue((self.root / ".git" / "hooks" / "pre-commit").exists())

        bad = self.git("commit", "--allow-empty", "-m", "просто текст", ok=False)
        if "signal pipe" in (bad.stderr + bad.stdout).lower():
            self.skipTest("окружение не даёт git запускать sh-хуки")
        self.assertNotEqual(bad.returncode, 0)
        good = self.git("commit", "--allow-empty", "-m", "T-0001: проверка хука")
        self.assertEqual(good.returncode, 0, good.stderr)
        self.commits("check", "--count", "3")


class NoRepositoryTest(GitTestCase):
    with_git = False

    def test_skip_without_git_repository(self):
        ref = self.make_running_task()
        (self.root / "notes.txt").write_text("итог\n", encoding="utf-8")
        result = self.close_task(ref)
        self.assertEqual(result.returncode, 0)
        combined = result.stdout + result.stderr
        self.assertIn("git-репозиторием", combined)
        self.assertIn("status: COMPLETED", self.hub("task", "show", "T-0001").stdout)


if __name__ == "__main__":
    unittest.main()
