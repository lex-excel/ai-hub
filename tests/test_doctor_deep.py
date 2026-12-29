"""Самопроверка doctor --deep (I-0017)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB / "tools"))
import hubtest  # noqa: E402,F401  — изоляция временных каталогов (I-0035)

import hub  # noqa: E402
import hubdocs  # noqa: E402


class DocChecksTest(unittest.TestCase):
    """Проверка документации hubdocs: команды, файлы, версии (I-0041)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for name in ("docs", "tools"):
            (self.root / name).mkdir()

    def _write(self, rel: str, text: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_missing_script_is_reported(self):
        self._write("docs/a.md", "Запуск: python tools/missing.py doctor\n")
        issues = hubdocs.documentation_problems(self.root)
        self.assertTrue(any("отсутствующий скрипт" in issue for issue in issues),
                        issues)

    def test_unknown_command_and_action_are_reported(self):
        self._write("tools/hub.py",
                    'sub.add_parser("task")\nsub.add_parser("doctor")\n')
        self._write("docs/a.md", "python tools/hub.py nope\n")
        self._write("docs/b.md", "python tools/hub.py task nope\n")
        issues = hubdocs.documentation_problems(self.root)
        self.assertTrue(any("нет команды «nope»" in issue for issue in issues), issues)
        self.assertTrue(any("нет действия «task nope»" in issue for issue in issues),
                        issues)

    def test_adjacent_lines_do_not_merge(self):
        # T-0145: `\s+` переходил через перевод строки, и команда склеивалась
        # с первым словом следующей строки («doctor python»).
        self._write("tools/hub.py",
                    'sub.add_parser("task")\nsub.add_parser("doctor")\n'
                    'sub.add_parser("intake")\n')
        self._write("docs/a.md",
                    "python tools/hub.py doctor\npython tools/hub.py intake T-0001\n")
        self._write("docs/b.md",
                    "python tools/hub.py doctor --deep\n"
                    "python tools/hub.py intake T-0001\n")
        issues = hubdocs.documentation_problems(self.root)
        self.assertFalse(any("doctor python" in issue for issue in issues), issues)
        self.assertFalse(any("intake python" in issue for issue in issues), issues)
        self.assertEqual(hubdocs.documentation_problems(self.root), [])

    def test_loop_registered_command_is_known(self):
        # columnpolicy.py объявляет check/mask в цикле по кортежу имён.
        self._write("tools/loop.py",
                    'for name in ("check", "mask"):\n'
                    '    sub.add_parser(name)\n')
        self._write("docs/a.md", "python tools/loop.py mask --sql \"SELECT 1\"\n")
        issues = hubdocs.documentation_problems(self.root)
        self.assertFalse(any("нет команды" in issue for issue in issues), issues)

    def test_loop_tuple_registered_commands_are_known(self):
        # automation.py объявляет show/check в цикле по парам имя/подсказка.
        self._write("tools/automation.py",
                    'for name, help_text in [("show", "a"), ("check", "b")]:\n'
                    '    sub.add_parser(name, help=help_text)\n')
        self._write("docs/a.md",
                    "python tools/automation.py show backup\n"
                    "python tools/automation.py check backup\n")
        issues = hubdocs.documentation_problems(self.root)
        self.assertFalse(any("нет команды" in issue for issue in issues), issues)

    def test_version_mismatch_is_reported(self):
        self._write("README.md", "Установлен LiteLLM 9.9.9.\n")
        with mock.patch.object(hubdocs.importlib.metadata, "version",
                               return_value="1.2.3"):
            issues = hubdocs.documentation_problems(self.root)
        text = "\n".join(issues)
        self.assertIn("litellm 9.9.9", text)
        self.assertIn("установлен 1.2.3", text)

    def test_ip_address_is_not_a_version(self):
        # Адрес шлюза рядом со словом LiteLLM — не версия (T-0143).
        self._write("AGENTS.md",
                    "Шлюз LiteLLM — `http://127.0.0.1:4000/v1` (совместимый).\n")
        with mock.patch.object(hubdocs.importlib.metadata, "version",
                               return_value="1.108.20"):
            issues = hubdocs.documentation_problems(self.root)
        self.assertFalse(any("litellm" in issue.lower() for issue in issues), issues)

    def test_node_modules_path_is_not_a_hub_file(self):
        # Путь подпроекта офиса не обязан существовать в хабе (T-0143).
        self._write("knowledge/howto/office.md",
                    "Тесты: `node node_modules/vitest/vitest.mjs run --root .`\n")
        self.assertEqual(hubdocs.documentation_problems(self.root), [])

    def test_next_line_command_is_not_an_action(self):
        # `hub.py doctor` и следующая строка `python -m unittest` — две разные
        # команды: действие не должно тянуться через перевод строки (T-0143).
        self._write("tools/hub.py", 'sub.add_parser("doctor")\n')
        self._write("docs/a.md",
                    "python tools\\hub.py doctor\n"
                    "python -m unittest discover -s tests -t tests\n")
        issues = hubdocs.documentation_problems(self.root)
        self.assertFalse(any("doctor python" in issue for issue in issues), issues)
        self.assertEqual(issues, [])

    def test_clean_docs_have_no_issues(self):
        self._write("tools/hub.py", 'sub.add_parser("doctor")\n')
        self._write("README.md", "python tools/hub.py doctor\n")
        self.assertEqual(hubdocs.documentation_problems(self.root), [])


class CoreDoctorTest(unittest.TestCase):
    def test_core_checks_required_files_but_not_unselected_client(self):
        from argparse import Namespace
        from contextlib import ExitStack, redirect_stdout
        from io import StringIO
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            root = Path(tmp)
            (root / '.git').mkdir()
            for name in ('.env', 'AGENTS.md', 'CLAUDE.md', 'config/models.yaml',
                         'config/routing.yaml', 'security/DATA_CLASSIFICATION.md', 'docs/TEMPLATE.md',
                         'integrations/web-panel/server.py', 'integrations/web-panel/public/app.js'):
                p = root / name
                p.parent.mkdir(parents=True, exist_ok=True)
                p.touch()
            patches = {
                'HUB': root, 'route_registry_problems': mock.Mock(return_value=[]),
                'client_instruction_problems': mock.Mock(return_value=['fixture: other hub']),
                'card_format_problems': mock.Mock(return_value=[]),
                'automation_path_problems': mock.Mock(return_value=[]),
                'proxy_diagnostic': mock.Mock(return_value=(True, 'fixture proxy')),
                'dsh_profile_checks': mock.Mock(side_effect=AssertionError('optional profile must not run')),
                'log_action': mock.Mock(),
            }
            for name, replacement in patches.items():
                stack.enter_context(mock.patch.object(hub, name, replacement))
            stack.enter_context(mock.patch.object(hub.shutil, 'which', return_value='fixture-executable'))
            console = StringIO()
            with redirect_stdout(console):
                hub.cmd_doctor(Namespace(core=True, deep=False))
            self.assertIn('необязательная привязка клиента', console.getvalue())
            self.assertIn('Итог: всё в порядке.', console.getvalue())
            self.assertNotIn('!!', console.getvalue())
            patches['client_instruction_problems'].return_value = ['tools/client_instructions.py не импортируется: fixture']
            with redirect_stdout(StringIO()), self.assertRaises(SystemExit):
                hub.cmd_doctor(Namespace(core=True, deep=False))
            patches['client_instruction_problems'].return_value = ['fixture: other hub']
            with mock.patch.object(hub.shutil, 'which', return_value=None):
                with redirect_stdout(StringIO()), self.assertRaises(SystemExit) as failure:
                    hub.cmd_doctor(Namespace(core=True, deep=False))
                self.assertEqual(failure.exception.code, 1)
            for file in ('integrations/web-panel/server.py', 'integrations/web-panel/public/app.js'):
                path = root / file
                path.unlink()
                with redirect_stdout(StringIO()), self.assertRaises(SystemExit) as failure:
                    hub.cmd_doctor(Namespace(core=True, deep=False))
                self.assertEqual(failure.exception.code, 1)
                path.touch()
            (root / 'security/DATA_CLASSIFICATION.md').unlink()
            with redirect_stdout(StringIO()), self.assertRaises(SystemExit) as failure:
                hub.cmd_doctor(Namespace(core=True, deep=False))
            self.assertEqual(failure.exception.code, 1)


class DeepChecksTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for name in ("tasks", "plans", "projects", "docs", "knowledge", "agents", "tools"):
            (self.root / name).mkdir()
        self.patches = [
            mock.patch.object(hub, "HUB", self.root),
            mock.patch.object(hub, "TASKS_DIR", self.root / "tasks"),
            mock.patch.object(hub, "PLANS_DIR", self.root / "plans"),
            mock.patch.object(hub, "JOURNAL_FILE", self.root / "storage" / "journal.jsonl"),
        ]
        for patch in self.patches:
            patch.start()
            self.addCleanup(patch.stop)

    def test_clean_tree_has_no_issues(self):
        (self.root / "tasks" / "T-0001-a.md").write_text(
            "---\nid: T-0001\ntitle: A\n---\n", encoding="utf-8")
        self.assertEqual(hub.deep_checks(), [])

    def test_broken_references_are_reported(self):
        (self.root / "tasks" / "T-0001-a.md").write_text("no frontmatter", encoding="utf-8")
        (self.root / "tasks" / "T-0002-b.md").write_text(
            "---\nid: T-0001\ntitle: B\n---\n", encoding="utf-8")
        (self.root / "tasks" / "T-0003-c.md").write_text(
            "---\nid: T-0001\ntitle: C\n---\n", encoding="utf-8")
        (self.root / "docs" / "a.md").write_text("[битая](missing.md)\n", encoding="utf-8")
        project = self.root / "projects" / "demo"
        project.mkdir()
        (project / "PROJECT.md").write_text(
            "- Рабочая папка: `нет-такой-папки-для-теста`\n", encoding="utf-8")
        issues = hub.deep_checks()
        text = "\n".join(issues)
        self.assertIn("нет id", text)
        self.assertIn("номер повторяется", text)
        self.assertIn("битая ссылка", text)
        self.assertIn("рабочая папка не найдена", text)

    def test_missing_active_plan_links_are_reported(self):
        (self.root / "plans" / "P-0001-a.md").write_text(
            "---\nid: P-0001\ntasks: T-0002\nhistorical_tasks: T-0003\n---\n",
            encoding="utf-8")
        self.assertEqual(hub.deep_checks(), ["P-0001: отсутствует карточка T-0002"])

    def test_syntax_error_is_reported(self):
        (self.root / "tools" / "broken.py").write_text("def x(:\n", encoding="utf-8")
        issues = hub.deep_checks()
        self.assertTrue(any("синтаксис" in issue for issue in issues))


class XrefChecksTest(unittest.TestCase):
    """Ссылки на решения и планы: известные разрешаются, неизвестные — нет."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def _write(self, rel: str, text: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_unknown_references_are_reported(self):
        self._write("docs/DECISIONS.md", "# Решения\n\n## D-001: есть\n")
        self._write("plans/P-0001-a.md", "---\nid: P-0001\n---\n")
        self._write("docs/a.md", "См. D-001, D-999, P-0001 и P-9999.\n")
        issues = hubdocs.documentation_problems(self.root)
        self.assertTrue(any("docs/a.md:1: решение D-999" in i for i in issues), issues)
        self.assertTrue(any("план P-9999" in i for i in issues), issues)
        self.assertFalse(any("D-001" in i for i in issues), issues)
        self.assertFalse(any("P-0001" in i for i in issues), issues)

    def test_history_and_historical_files_are_not_checked(self):
        self._write("docs/DECISIONS.md",
                    "# Решения\n\n## D-001: есть\n\n- D-998 и P-9998 утрачены\n")
        self._write("docs/a.md", "## История\n- 2026-12-06 — создан P-9999\n")
        self.assertEqual(hubdocs.documentation_problems(self.root), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
