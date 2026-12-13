"""Provider-neutral discovery and presence of offline skill fixtures."""
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / "skills"


class PortableSkillsTests(unittest.TestCase):
    def find(self, phrase):
        result = subprocess.run(
            [sys.executable, "-B", "tools/skills.py", "find", phrase, "--limit", "1"],
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
            errors="replace", env=self.utf8_env(), timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    @staticmethod
    def utf8_env():
        import os
        return dict(os.environ, PYTHONUTF8="1")

    def test_realistic_triggers_find_expected_skill_first(self):
        for phrase, name in [
            ("дополни скрипт power query", "excel-power-query"),
            ("запрос для pbirs", "sql-server-2016-pbirs"),
            ("подготовь отчет в pdf", "pdf-report"),
            ("сделай крутой дизайн сайта", "web-design-studio"),
            ("проверь адаптивность сайта", "web-ui-audit"),
            ("аудит интерфейса веб панели", "web-ui-audit"),
            ("напиши сценарий ролика", "video-storyboard"),
            ("экспорт видео и субтитры", "video-edit-delivery"),
            ("оформи слайды для руководителя", "presentation-storytelling"),
            ("сделай креатив для соцсетей", "visual-creative-kit"),
        ]:
            with self.subTest(phrase=phrase):
                self.assertIn(name, self.find(phrase))

    def test_unrelated_request_does_not_route_to_new_skills(self):
        found = self.find("раздать подзадачи моделям")
        self.assertRegex(found, r"task-decomposition|delegation-brief")
        for name in ("excel-power-query", "sql-server-2016-pbirs", "pdf-report", "web-design-studio", "web-ui-audit"):
            self.assertNotIn(name, found)

    def test_representative_local_examples_are_present_and_linked(self):
        for name, relative, markers in [
            ("excel-power-query", "examples/weighted-cost.pq", ("#table", "A = 13", "B = null")),
            ("sql-server-2016-pbirs", "examples/year-rollup.sql", ("DECLARE @sales TABLE", "net_2025=13", "unit_2026 IS NULL")),
            ("pdf-report", "examples/report.html", ("Проверочный отчёт", "Примечания", "<td>25</td>")),
            ("web-design-studio", "examples/stock-atlas.html", ("Атлас запасов", 'href="#stock"', 'id="stock"')),
        ]:
            with self.subTest(skill=name):
                folder = SKILLS / name
                self.assertIn(f"]({relative})", (folder / "SKILL.md").read_text(encoding="utf-8"))
                body = (folder / relative).read_text(encoding="utf-8")
                for marker in markers:
                    self.assertIn(marker, body)
                self.assertNotIn("https://", body)
                self.assertNotIn("http://", body)
