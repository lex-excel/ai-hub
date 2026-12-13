"""Проверки каталога на изолированном реестре."""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import agents
import skills


class CatalogTests(unittest.TestCase):
    def test_registry(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "skills/demo/SKILL.md"
            path.parent.mkdir(parents=True)
            path.write_text("---\nname: demo\ncategory: Видео\n---\n# Тест", encoding="utf-8")
            def snapshot(previous, stamp):
                rows = agents.capabilities(agents.load_skill_docs(root), agents.load_tasks(root))
                agents.track_changes(rows, previous, stamp)
                return rows

            first = snapshot([], "day1")
            self.assertEqual(first[0]["change"], "Новое")
            self.assertEqual(first, snapshot(first, "day2"))
            self.assertEqual(first[0]["status"], "Не проверено")
            task = root / "tasks/T-0001-demo.md"
            task.parent.mkdir()
            task.write_text("---\nid: T-0001\nproject: demo\nstatus: COMPLETED\n---\n"
                            "## Результат\n- Проверен навык demo@" + first[0]["revision"], encoding="utf-8")
            ready = snapshot(first, "day3")
            self.assertEqual(ready[0]["status"], "Готово")
            self.assertIn("demo", ready[0]["projects"])
            path.write_text(path.read_text(encoding="utf-8") + " 2", encoding="utf-8")
            changed = snapshot(ready, "day4")
            self.assertEqual(changed[0]["change"], "Обновлено")
            self.assertEqual(changed[0]["status"], "Не проверено")
            self.assertEqual(changed[0]["history"][0]["id"], "T-0001")
            path.unlink()
            self.assertEqual(snapshot(changed, "day5"), [])

    def test_prompts(self):
        registry = skills.load_skills()
        for row in agents.capabilities(agents.load_skill_docs(ROOT), []):
            with self.subTest(skill=row["name"]):
                query = "Проект «video». " + row["prompt"] + " code-change"
                self.assertEqual(skills.find_skills(query, registry)[0]["name"], row["name"])

    def test_video_goal(self):
        found = skills.find_skills("Хочу красиво оформить видео")
        names = {skill["name"] for skill in found}
        self.assertIn("video-edit-delivery", names)
        # Optional skills must not appear unless installed in this instance.
        has_collage = (ROOT / "skills/montazh-kollazh/SKILL.md").is_file()
        self.assertEqual("montazh-kollazh" in names, has_collage)
