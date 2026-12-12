"""Сквозная проверка постановки и передачи задачи между процессами CLI."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[1] / "tools" / "hub.py"
import hubtest  # noqa: E402,F401  — изоляция временных каталогов (I-0035)


class TaskIntakeTest(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.cli("new", "Идея", "--goal", "Устранить повторный ввод", "--criteria", "Данные доступны",
                 "--rationale", "При смене ИИ терялось решение. Сохраним его в карточке.")
        self.card = next((self.root / "tasks").glob("*.md"))

    def cli(self, *args, ok=True):
        if args[0] in {"approve", "status", "note", "complete", "start"} and "--ref" not in args:
            args = (*args, "--ref", self.cli("show", args[1], "--ref-only").strip())
        result = subprocess.run([sys.executable, str(CLI), "task", *args],
                                env={**os.environ, "AI_HUB_ROOT": str(self.root)},
                                capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result.stdout

    def test_handoff_and_reapproval(self):
        for status in ("RUNNING", "QUEUED", "REVIEW", "COMPLETED"):
            self.cli("status", "T-0001", status, ok=False)
        self.cli("complete", "T-0001", "--result", "готово", ok=False)
        self.cli("approve", "T-0001", "--note", " ", ok=False)
        self.cli("approve", "T-0001", "--note", "Владелец согласовал цель и критерий")
        self.assertIn("status: QUEUED", self.cli("show", "T-0001"))
        self.cli("status", "T-0001", "WAITING_APPROVAL")
        self.cli("status", "T-0001", "RUNNING", ok=False)
        self.cli("approve", "T-0001", "--note", "Владелец разрешил продолжить")
        self.cli("note", "T-0001", "Передано второму агенту")
        self.cli("status", "T-0001", "RUNNING")
        self.card.write_text(self.card.read_text(encoding="utf-8").replace(
            "Данные доступны", "Данные обновляются"), encoding="utf-8")
        self.cli("status", "T-0001", "REVIEW", ok=False)
        self.cli("status", "T-0001", "PLANNING")
        self.cli("status", "T-0001", "WAITING_APPROVAL")
        self.cli("approve", "T-0001", "--note", "Владелец подтвердил новый критерий")
        self.cli("status", "T-0001", "RUNNING")
        self.cli("status", "T-0001", "REVIEW")
        self.cli("complete", "T-0001", "--criteria-checked", "--force", "--result", "проверено")

    def test_context_recovers_latest_next_step_without_changing_scope(self):
        self.cli("approve", "T-0001", "--note", "Согласовано")
        ref = self.cli("show", "T-0001", "--ref-only").strip()
        self.cli("note", "T-0001", "Следующий шаг: проверить гипотезу", "--ref", ref)
        self.cli("note", "T-0001", "Следующий шаг: вернуться к исходной проверке", "--ref", ref)
        context = self.cli("context", "T-0001")
        self.assertIn("Устранить повторный ввод", context)
        self.assertIn("вернуться к исходной проверке", context)
        self.assertNotIn("проверить гипотезу", context)
        self.cli("status", "T-0001", "RUNNING", "--ref", ref)

    def test_incomplete_brief(self):
        self.cli("new", "Нужно разобраться")
        self.cli("approve", "T-0002", "--note", "согласие", ok=False)

    def test_missing_rationale(self):
        self.cli("new", "Идея", "--goal", "Цель", "--criteria", "Критерий")
        self.cli("approve", "T-0002", "--note", "согласие", ok=False)

    def test_approval_requires_unambiguous_goal_and_real_criteria(self):
        original = self.card.read_text(encoding="utf-8")
        for source, replacement in (("Устранить повторный ввод", "- (уточнить)"),
                                    ("Устранить повторный ввод", "Одна цель\n## Цель\nДругая"),
                                    ("Данные доступны", "[ ]"),
                                    ("Данные доступны", "Проверяемое условие 1")):
            self.card.write_text(original.replace(source, replacement), encoding="utf-8")
            self.cli("approve", "T-0001", "--note", "согласие", ok=False)

    def test_legacy_cards(self):
        original = self.card.read_text(encoding="utf-8")
        for status, target, allowed in (("QUEUED", "RUNNING", False), ("RUNNING", "REVIEW", True)):
            text = original.replace("approved_scope: \n", "").replace("status: PLANNING", "status: " + status)
            self.card.write_text(text, encoding="utf-8")
            self.cli("status", "T-0001", target, ok=allowed)

    def test_start_after_pause_marks_running(self):
        """Взятие в работу после паузы: работа видна статусом, а не только заметкой."""
        self.cli("approve", "T-0001", "--note", "Согласовано")
        self.cli("start", "T-0001")
        self.assertIn("status: RUNNING", self.cli("show", "T-0001"))
        self.cli("start", "T-0001", ok=False)  # уже в работе
        self.cli("status", "T-0001", "WAITING_APPROVAL")
        self.cli("start", "T-0001", ok=False)  # после паузы нужна заметка
        self.cli("start", "T-0001", "--note", "Владелец: числа не сходятся — правлю расчёт")
        card = self.cli("show", "T-0001")
        self.assertIn("status: RUNNING", card)
        self.assertIn("взята в работу", card)

    def test_start_requires_unchanged_scope(self):
        """Изменённая постановка не берётся в работу без task approve."""
        self.cli("approve", "T-0001", "--note", "Согласовано")
        self.card.write_text(self.card.read_text(encoding="utf-8").replace(
            "Данные доступны", "Данные обновляются"), encoding="utf-8")
        self.cli("start", "T-0001", ok=False)

    def test_start_refuses_unapproved(self):
        """PLANNING в работу не берётся: сначала согласование владельца."""
        self.cli("start", "T-0001", "--note", "начинаю", ok=False)

    def test_waiting_is_not_approval(self):
        self.cli("status", "T-0001", "WAITING_APPROVAL")
        self.cli("start", "T-0001", "--note", "возобновить", ok=False)
        self.cli("approve", "T-0001", "--note", "Согласовано")
        self.cli("start", "T-0001")
        self.cli("status", "T-0001", "WAITING_APPROVAL")
        self.card.write_text(self.card.read_text(encoding="utf-8").replace(
            "Устранить повторный ввод", "Изменить процесс"), encoding="utf-8")
        self.cli("start", "T-0001", "--note", "другая цель", ok=False)

    def test_route_change_invalidates_resume(self):
        self.cli("approve", "T-0001", "--note", "Согласовано")
        self.cli("start", "T-0001")
        ref = self.cli("show", "T-0001", "--ref-only").strip()
        for status, command, value in (("WAITING_APPROVAL", "set-weight", "heavy"),
                                       ("BLOCKED", "set-type", "summary")):
            self.cli("status", "T-0001", status)
            ref = self.cli("show", "T-0001", "--ref-only").strip()
            self.cli(command, "T-0001", value, "--ref", ref)
            self.cli("start", "T-0001", "--note", "новый маршрут", ok=False)
            self.cli("status", "T-0001", "PLANNING")
            self.cli("approve", "T-0001", "--note", "Согласовано")
            self.cli("start", "T-0001")

    def test_checkpoint_is_atomic_and_visible_after_handoff(self):
        ref = self.cli("show", "T-0001", "--ref-only").strip()
        checkpoint = ("checkpoint", "T-0001", "--ref", ref, "--done", "Реализовано\n## Изменение",
                      "--checked", "Проверили CLI", "--next")
        self.cli(*checkpoint, "проверить интерфейс", ok=False)
        self.cli("approve", "T-0001", "--note", "Согласовано")
        self.cli("start", "T-0001", "--note", "начали сверку")
        self.cli(*checkpoint, " ", ok=False)
        self.cli(*checkpoint, "проверить интерфейс")
        self.cli("assign", "T-0001", "local", "--ref", ref)
        self.cli("assign", "T-0001", "codex", "--handoff", "передача тестов", "--ref", ref)
        context = self.cli("context", "T-0001")
        for detail in ("Реализовано ## Изменение", "Проверили CLI", "проверить интерфейс",
                       "передача тестов", "начали сверку", "При смене ИИ"):
            self.assertIn(detail, context)
        self.assertEqual(ref, self.cli("show", "T-0001", "--ref-only").strip())

    def test_manual_route_edit_invalidates_old_checkpoint(self):
        self.cli("approve", "T-0001", "--note", "Согласовано")
        self.cli("start", "T-0001")
        ref = self.cli("show", "T-0001", "--ref-only").strip()
        self.cli("checkpoint", "T-0001", "--ref", ref, "--done", "план", "--checked", "цель",
                 "--next", "проверить старый маршрут")
        self.cli("status", "T-0001", "WAITING_APPROVAL")
        self.card.write_text(self.card.read_text(encoding="utf-8").replace(
            "priority:", "weight: light\npriority:", 1), encoding="utf-8")
        self.cli("start", "T-0001", "--note", "старый маршрут", ok=False)
        self.cli("approve", "T-0001", "--note", "Новый объём согласован")
        self.assertNotEqual(ref, self.cli("show", "T-0001", "--ref-only").strip())
        self.assertNotIn("## Следующий шаг", self.cli("context", "T-0001"))

    def test_delegated_child_cannot_mutate(self):
        ref = self.cli("show", "T-0001", "--ref-only").strip()
        env = {**os.environ, "AI_HUB_ROOT": str(self.root), "AI_HUB_DELEGATED": "1"}
        for command in (("status", "T-0001", "RUNNING"), ("start", "T-0001"),
                        ("set-weight", "T-0001", "light"), ("launch", "T-0001"),
                        ("checkpoint", "T-0001", "--done", "а", "--checked", "б", "--next", "в")):
            result = subprocess.run(
                [sys.executable, str(CLI), "task", *command, "--ref", ref],
                env=env, capture_output=True, encoding="utf-8",
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Дочерний", result.stdout + result.stderr)
