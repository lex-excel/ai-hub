"""Единый реестр планов: номера, статусы DRAFT/ACTIVE, связи, отклонение с причиной, индексы."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


CLI = Path(__file__).resolve().parents[1] / "tools" / "hub.py"
import hubtest  # noqa: E402,F401  — изоляция временных каталогов (I-0035)


class PlansTest(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)

    def cli(self, *args, ok=True):
        result = subprocess.run([sys.executable, str(CLI), *args],
                                env={**os.environ, "AI_HUB_ROOT": str(self.root)},
                                capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result.stdout

    def card(self, folder, number):
        return next((self.root / folder).glob(f"{number}-*.md"))

    def test_idea_command_is_gone(self):
        self.cli("idea", "list", ok=False)
        self.assertFalse((self.root / "ideas").exists())

    def test_plan_lifecycle_and_reject_reason(self):
        self.cli("plan", "add", "Первый план", "--why", "Нужен для проверки")
        self.cli("plan", "add", "Второй план")
        self.assertTrue(self.card("plans", "P-0001").exists())
        self.assertTrue(self.card("plans", "P-0002").exists())
        draft = self.card("plans", "P-0001").read_text(encoding="utf-8")
        self.assertIn("status: DRAFT", draft)
        self.assertIn("Нужен для проверки", draft)

        listing = self.cli("plan", "list")
        self.assertIn("P-0001", listing)
        self.assertIn("P-0002", listing)
        index = (self.root / "plans" / "INDEX.md").read_text(encoding="utf-8")
        self.assertIn("Первый план", index)
        self.assertIn("всего: 2", index)

        self.cli("plan", "status", "P-0001", "ACTIVE", "--note", "согласовано владельцем")
        text = self.card("plans", "P-0001").read_text(encoding="utf-8")
        self.assertIn("status: ACTIVE", text)
        self.assertIn("согласовано владельцем", text)
        snapshot = (self.root / "storage" / "tasks.json").read_text(encoding="utf-8")
        self.assertIn('"id": "P-0001"', snapshot)
        self.assertIn('"status": "ACTIVE"', snapshot)

        self.cli("plan", "status", "P-0002", "REJECTED", ok=False)
        self.assertIn("status: DRAFT", self.card("plans", "P-0002").read_text(encoding="utf-8"))
        self.cli("plan", "status", "P-0002", "REJECTED", "--note", "дубль P-0001")
        text = self.card("plans", "P-0002").read_text(encoding="utf-8")
        self.assertIn("status: REJECTED", text)
        self.assertIn("дубль P-0001", text)

        self.cli("plan", "index")
        self.assertIn("REJECTED: 1", (self.root / "plans" / "INDEX.md").read_text(encoding="utf-8"))

    def test_status_transitions_are_checked(self):
        self.cli("plan", "add", "План переходов")
        self.cli("plan", "status", "P-0001", "DONE", ok=False)
        self.cli("plan", "status", "P-0001", "ACTIVE")
        self.cli("plan", "status", "P-0001", "PAUSED", ok=False)
        self.cli("plan", "status", "P-0001", "PAUSED", "--note", "ждёт владельца")
        self.cli("plan", "status", "P-0001", "ACTIVE")
        self.cli("plan", "status", "P-0001", "DONE", "--note", "результат получен")
        self.cli("plan", "status", "P-0001", "ACTIVE", ok=False)
        self.assertIn("status: DONE", self.card("plans", "P-0001").read_text(encoding="utf-8"))

    def test_plan_add_with_steps_and_task_link(self):
        self.cli("task", "new", "Задача плана", "--level", "L0")
        self.cli("plan", "add", "Крупный результат", "--goal", "Получить результат",
                 "--step", "Первый шаг", "--step", "Второй шаг",
                 "--constraints", "Без L2", "--level", "L1")
        card = self.card("plans", "P-0001")
        text = card.read_text(encoding="utf-8")
        self.assertIn("status: DRAFT", text)
        self.assertIn("level: L1", text)
        self.assertIn("- [ ] Первый шаг", text)
        self.assertIn("- [ ] Второй шаг", text)
        self.assertIn("Без L2", text)

        self.cli("plan", "link", "P-0001", "T-0001")
        text = card.read_text(encoding="utf-8")
        self.assertIn("tasks: T-0001", text)
        self.assertIn("Связь с задачами", text)
        self.assertIn("T-0001", text)

        self.cli("plan", "unlink", "P-0001", "T-0001")
        text = card.read_text(encoding="utf-8")
        self.assertNotIn("tasks: T-0001", text)
        self.assertNotIn("- T-0001 —", text)

    def test_unlink_preserves_historical_description(self):
        self.cli("task", "new", "Текущая задача")
        self.cli("plan", "add", "План со старой связью")
        self.cli("plan", "link", "P-0001", "T-0001")
        card = self.card("plans", "P-0001")
        before = card.read_text(encoding="utf-8")
        card.write_text(before + "\n## Исторические задачи\n\n- T-0001 — Другая работа\n",
                        encoding="utf-8")

        self.cli("plan", "unlink", "P-0001", "T-0001")
        after = card.read_text(encoding="utf-8")
        self.assertIn("- T-0001 — Другая работа", after)
        self.assertNotIn("- T-0001 — «Текущая задача»", after)

    def test_search_and_similar(self):
        self.cli("plan", "add", "Секретная метка альфа для поиска")
        output = self.cli("search", "Секретная метка")
        self.assertIn("plans/P-0001", output)
        self.assertRegex(output, r"plans/P-0001[^:]*:\d+:")
        self.cli("search", "совсем-нет-такого-слова", ok=False)
        second = self.cli("plan", "add", "Секретная метка альфа для поиска дубля")
        self.assertIn("Похожие записи", second)
        self.assertIn("P-0001", second)

    def test_task_number_respects_historical_plan_references(self):
        self.cli("plan", "add", "Импортированный план")
        plan = self.card("plans", "P-0001")
        text = plan.read_text(encoding="utf-8")
        lines = text.splitlines()
        lines.insert(lines.index("---", 1), "historical_tasks: T-0128")
        plan.write_text("\n".join(lines) + "\n", encoding="utf-8")

        self.cli("task", "new", "Задача после восстановления")
        self.assertTrue(self.card("tasks", "T-0129").exists())

    def test_numbering_never_reuses_numbers(self):
        self.cli("plan", "add", "Первый")
        (self.root / "plans" / "P-0007-ручная.md").write_text(
            "---\nid: P-0007\ntitle: Ручная\nstatus: DRAFT\n---\n", encoding="utf-8")
        self.cli("plan", "add", "После ручной")
        self.assertTrue(self.card("plans", "P-0008").exists())

    def test_bad_ids_are_rejected(self):
        self.cli("plan", "show", "P-1", ok=False)
        self.cli("plan", "status", "P-0001", "ACTIVE", ok=False)

    def test_project_case_is_normalized(self):
        passport = self.root / "projects" / "VPS" / "PROJECT.md"
        passport.parent.mkdir(parents=True)
        passport.write_text("# VPS\n", encoding="utf-8")

        self.cli("task", "new", "Задача VPS", "--project", "VPS", "--level", "L0")
        self.assertIn("project: VPS",
                      self.card("tasks", "T-0001").read_text(encoding="utf-8"))
        self.cli("plan", "add", "План VPS", "--project", "vps")
        self.assertIn("project: VPS",
                      self.card("plans", "P-0001").read_text(encoding="utf-8"))

        for name in ("VPS", "vps"):
            listing = self.cli("plan", "list", "--project", name)
            self.assertIn("P-0001", listing)

        self.cli("plan", "add", "Неизвестный проект", "--project", "nope", ok=False)

    def test_task_context_points_to_plans(self):
        self.cli("task", "new", "Задача с контекстом", "--level", "L0",
                 "--goal", "Проверить вход в работу", "--criteria", "Ссылки существуют")
        output = self.cli("task", "context", "T-0001")
        for dead in ("WORK.md", "RULES.md", "PROJECTS.md"):
            self.assertNotIn(dead, output)
        self.assertIn("AGENT_PROTOCOL.md", output)
        self.assertIn("MEMORY_STANDARD.md", output)
        self.assertIn("plans", output)
        self.assertNotIn("ideas", output)


if __name__ == "__main__":
    unittest.main()
