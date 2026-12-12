"""Проверки сборщика проектов (tools/projects.py, вкладка «Проекты»)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB / "tools"))
import hubtest  # noqa: E402,F401  — изоляция временных каталогов (I-0035)

import projects  # noqa: E402


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class ProjectsTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name).resolve()
        write(self.root / "projects" / "alpha" / "PROJECT.md", "\n".join([
            "# PROJECT: alpha",
            "",
            "- Рабочая папка: `C:/Work/alpha`",
            "",
            "## Рабочие папки",
            "- Сборка: `C:/Work/alpha/build`",
            "",
            "## Назначение",
            "Тестовый проект.",
        ]))
        write(self.root / "projects" / "_TEMPLATE" / "PROJECT.md",
              "# PROJECT.md — <PROJECT_NAME>\n")
        write(self.root / "projects" / "alpha" / "STATE.md", "# Состояние\n")
        write(self.root / "tasks" / "T-0001-running.md", "\n".join([
            "---", "id: T-0001", "title: В работе", "project: alpha",
            "status: RUNNING", "created: 2026-12-10 10:00", "---",
            "## История", "- 2026-12-11 09:00 — в работу",
        ]))
        write(self.root / "tasks" / "T-0002-waiting.md", "\n".join([
            "---", "id: T-0002", "title: Ждёт владельца", "project: alpha",
            "status: WAITING_APPROVAL", "created: 2026-12-08 10:00", "---",
            "## История", "- 2026-12-09 10:00 — создана",
        ]))
        write(self.root / "tasks" / "T-0003-done.md", "\n".join([
            "---", "id: T-0003", "title: Закрыта", "project: alpha",
            "status: COMPLETED", "created: 2026-12-01 10:00", "---",
            "## История", "- 2026-12-03 12:00 — завершена",
        ]))
        write(self.root / "plans" / "P-0001-alpha.md", "\n".join([
            "---", "id: P-0001", "title: План alpha", "status: ACTIVE",
            "project: alpha", "updated: 2026-12-10 12:00", "tasks: T-0001",
            "---", "## Шаги", "- [x] Первый шаг", "- [ ] Второй шаг",
            "## Нужно от владельца", "- Подтвердить объём",
        ]))
        spend = {
            "periods": {
                key: {
                    "by_project": [
                        {"project": "alpha", "money": {"USD": 1.5}, "sessions": 2,
                         "codex_5h": 0.0, "codex_week": 2.0,
                         "by_day": [{"day": "2026-12-10", "money": {"USD": 1.5},
                                     "sessions": 2, "codex_5h": 0.0, "codex_week": 2.0}]},
                        {"project": "без проекта", "money": {"USD": 0.5}, "sessions": 1,
                         "codex_5h": 0.0, "codex_week": 0.0,
                         "by_day": [{"day": "2026-12-09", "money": {"USD": 0.5},
                                     "sessions": 1, "codex_5h": 0.0, "codex_week": 0.0}]},
                    ]
                }
                for key in ("7", "30", "90", "all")
            }
        }
        write(self.root / "storage" / "spend.json", json.dumps(spend, ensure_ascii=False))

    def build(self):
        return projects.build(self.root, datetime(2026, 12, 11, 12, 0))

    def test_portfolio_and_counts(self):
        report = self.build()
        self.assertEqual([item["id"] for item in report["projects"]], ["alpha"])
        project = report["projects"][0]
        self.assertEqual(project["workdir"], "C:/Work/alpha")
        self.assertEqual(project["environment"], ["Сборка: `C:/Work/alpha/build`"])
        self.assertEqual(project["tasks"], {"open": 2, "wip": 1, "waiting": 1, "blocked": 0})
        self.assertEqual(project["plans"], {"draft": 0, "active": 1})
        self.assertEqual(report["summary"]["wip"], 1)

    def test_queue_and_plan_epic(self):
        project = self.build()["projects"][0]
        self.assertEqual([item["id"] for item in project["queue"]["now"]], ["T-0001"])
        self.assertEqual([item["id"] for item in project["queue"]["owner"]], ["T-0002"])
        self.assertEqual([item["id"] for item in project["queue"]["recent"]], ["T-0003"])
        plan = project["plans_list"][0]
        self.assertEqual(plan["id"], "P-0001")
        self.assertEqual(plan["next_step"], "Второй шаг")
        self.assertEqual([step["done"] for step in plan["steps"]], [True, False])
        self.assertEqual(plan["waiting"], {"on": "owner", "text": "Подтвердить объём"})

    def test_money_periods_and_unattributed(self):
        report = self.build()
        project = report["projects"][0]
        block = project["periods"]["30"]
        self.assertEqual(block["money"], {"USD": 1.5})
        self.assertEqual(block["sessions"], 2)
        self.assertEqual(block["closed"], 1)
        self.assertEqual(block["lead_hours"], 50.0)
        self.assertEqual(report["unattributed"]["money"], {"USD": 0.5})
        self.assertEqual(report["unattributed"]["periods"]["7"]["sessions"], 1)

    def test_timeline_dynamics_and_attention(self):
        project = self.build()["projects"][0]
        self.assertEqual(len(project["timeline"]), 90)
        self.assertEqual(project["timeline"][-1]["day"], "2026-12-11")
        self.assertTrue(any(row["created"] for row in project["dynamics"]))
        codes = [reason["code"] for reason in project["attention"]]
        self.assertIn("owner", codes)
        self.assertNotIn("stale", codes)
        self.assertEqual(self.build()["attention"][0]["project"], "alpha")

    def test_empty_hub_has_no_projects(self):
        empty = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(empty, ignore_errors=True))
        report = projects.build(empty, datetime(2026, 12, 11, 12, 0))
        self.assertEqual(report["projects"], [])
        self.assertEqual(report["attention"], [])
        self.assertIn("periods", report["unattributed"])

    def test_cli_writes_json(self):
        target = self.root / "storage" / "projects.json"
        self.assertEqual(projects.main(["--hub", str(self.root), "--out", str(target),
                                        "--now", "2026-12-11T12:00:00"]), 0)
        data = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(data["schema"], 1)
        self.assertEqual(len(data["projects"]), 1)


if __name__ == "__main__":
    unittest.main()
