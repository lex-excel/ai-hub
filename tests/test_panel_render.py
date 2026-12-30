# -*- coding: utf-8 -*-
"""Рабочая панель рендерится целиком: integrations/web-panel/panel.js.

12.12.2026 панель стала белой: в CodexBlock использовалась несуществующая
переменная, node --check этого не видит. tests/panel_render.js обходит дерево
контрольными данными и падает на исключении компонента.
"""

import json
from datetime import datetime, timezone
import tempfile
import shutil
import subprocess
import unittest
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent


@unittest.skipIf(shutil.which("node") is None, "node не установлен")
class PanelRenderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.fixture = Path(tmp.name) / "storage"
        self.fixture.mkdir()
        rows = [{"id": "T-900420", "title": "Проверка очереди", "status": "RUNNING", "project": "demo"}]
        data = {"generated_at": datetime.now(timezone.utc).isoformat(), "tasks": {"items": rows}, "open_tasks": {"items": rows},
                "plans": {"items": [{"id": "P-900070", "title": "План стенда", "status": "ACTIVE", "tasks": ["T-900420"]}]}}
        (self.fixture / "tasks.json").write_text(json.dumps(data), encoding="utf-8")
        (self.fixture / "balances.json").write_text('{"sources":[{"source":"zcode-plan","status":"ok","windows":[],"plan_active":[{"plan":"Контроль старых данных","model":"glm","total_units":100,"remaining_units":100}]}]}', encoding="utf-8")

    def test_catalog(self):
        row = dict(name="montazh-kollazh", label="Коллаж", category="Видео", projects=["video"],
                   keywords=["рилс"], prompt="Сделай ролик", history=[], requires=[], description="Монтаж")
        rows = [row, dict(row, name="talk", label="Доклад", projects=[])]
        (self.fixture / "agents.json").write_text(json.dumps({"capabilities": rows}), encoding="utf-8")
        (self.fixture / "projects.json").write_text('{"projects":[{"id":"video"}]}', encoding="utf-8")
        result = subprocess.run(
            ["node", str(HUB / "tests/panel_render.js"), str(HUB / "integrations/web-panel/panel.js"),
             str(self.fixture), "--catalog", "Коллаж", "Как попросить"],
            capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_project_costs_show_amount_and_disclosure(self):
        files = {
            "projects": {
                "projects": [{"id": "demo", "title": "Стенд", "tasks": {}, "periods": {"30": {
                    "days": [{"day": "2026-12-16", "money": {"USD": 1}},
                             {"day": "2026-12-17", "money": {"USD": 1}}],
                    "money": {"USD": 2}, "codex_week": 5,
                    "estimate_gaps": {"missing_week": 1, "unknown_price": 0},
                }}}],
                "unattributed": {"periods": {"30": {
                    "days": [{"day": "2026-12-17", "money": {"RUB": 20}}], "money": {"RUB": 20},
                }}},
            },
            "economy": {"control": {
                "rates": {"USD": 70},
                "rates_daily": {"days": {"2026-12-16": {"USD": 100}, "2026-12-17": {"USD": 105}}},
                "codex": {"per_percent_rub": 4},
            }},
        }
        for name, data in files.items():
            (self.fixture / (name + ".json")).write_text(json.dumps(data), encoding="utf-8")
        result = subprocess.run(
            ["node", str(HUB / "tests/panel_render.js"), str(HUB / "integrations/web-panel/panel.js"),
             str(self.fixture), "--project-costs"], capture_output=True, encoding="utf-8", timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_no_balances(self):
        (self.fixture / "balances.json").unlink()
        self.test_panel_renders_without_errors()

    def test_panel_renders_without_errors(self):
        result = subprocess.run(
            ["node", str(HUB / "tests" / "panel_render.js"),
             str(HUB / "integrations" / "web-panel" / "panel.js"), str(self.fixture), "Проверка очереди", "План стенда"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_task_tabs_with_no_waiting_tasks(self):
        self._check_task_tabs("empty")

    def test_task_tabs_with_waiting_task(self):
        tasks_path = self.fixture / "tasks.json"
        data = json.loads(tasks_path.read_text(encoding="utf-8"))
        data["open_tasks"]["items"].append(
            {"id": "T-900421", "title": "Задача на приёмке", "status": "REVIEW"})
        tasks_path.write_text(json.dumps(data), encoding="utf-8")
        self._check_task_tabs("owner")

    def _check_task_tabs(self, waiting):
        tasks_path = self.fixture / "tasks.json"
        data = json.loads(tasks_path.read_text(encoding="utf-8"))
        data["tasks"]["items"].append(
            {"id": "T-900428", "title": "Закрытая задача стенда", "status": "COMPLETED"})
        tasks_path.write_text(json.dumps(data), encoding="utf-8")
        result = subprocess.run(
            ["node", str(HUB / "tests" / "panel_render.js"),
             str(HUB / "integrations" / "web-panel" / "panel.js"), str(self.fixture), "--task-tabs", waiting],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_working_panel_sections(self):
        tasks_path = self.fixture / "tasks.json"
        data = json.loads(tasks_path.read_text(encoding="utf-8"))
        plans = data["plans"]
        owner = {"id": "P-900071", "title": "План решения", "status": "DRAFT",
                 "waiting": {"on": "owner", "text": "Согласовать план"}}
        paused = {"id": "P-900072", "title": "План отложен", "status": "PAUSED"}
        archived = {"id": "P-900073", "title": "План из архива", "status": "DONE"}
        plans["items"].insert(0, owner)
        plans["items"].append({"id": "P-900075", "title": "План ждёт события", "status": "ACTIVE", "tasks": []})
        plans["paused"] = {"items": [paused], "total": 1}
        extra = {"id": "P-900074", "title": "План на паузе из полного списка", "status": "PAUSED"}
        plans["recent"] = {"items": [*plans["items"], paused, archived, extra], "total": 6}
        tasks_path.write_text(json.dumps(data), encoding="utf-8")
        economy = {"renewals": [
            {"name": "Codex тестовая подписка", "renewal": "cancelled", "paid_until": "2026-12-15"},
            {"name": "VPS · demo.example", "next_payment": "2026-12-19",
             "days_left": 1, "amount": 1234, "currency": "KZT"},
        ]}
        (self.fixture / "economy.json").write_text(json.dumps(economy), encoding="utf-8")
        result = subprocess.run(
            ["node", str(HUB / "tests" / "panel_render.js"),
             str(HUB / "integrations" / "web-panel" / "panel.js"), str(self.fixture), "--sections"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_task_receipt_queued_and_manual(self):
        tasks = [{"id": "T-900420", "title": "Ждет окно", "status": "QUEUED"},
                 {"id": "T-900421", "title": "Ручная работа", "status": "RUNNING", "assignee": "Тестовый исполнитель"}]
        (self.fixture / "tasks.json").write_text(json.dumps(
            {"generated_at": datetime.now(timezone.utc).isoformat(), "tasks": {"items": tasks}, "open_tasks": {"items": tasks}, "plans": {"items": []}}), encoding="utf-8")
        (self.fixture / "queue.json").write_text(json.dumps(
            {"waiting": [{"id": "T-900420", "reason": "Лимит 5 ч исчерпан"}]}), encoding="utf-8")
        (self.fixture / "attention.json").write_text(json.dumps({"receipts": {"T-900420": {"runs": [
            {"id": "1", "route": "fast", "model": "deepseek-flash", "why": "Подходит для проверки",
             "accounting": "settled", "actual_rub": 2.5},
            {"id": "2", "route": "standard", "worker": "codex", "model": "sol",
             "accounting": "pending_reconciliation", "reserved_rub": 10},
        ]}}}), encoding="utf-8")
        (self.fixture / "spend.json").write_text(json.dumps({"tasks": {"T-900420": {
            "by_api": [{"model": "deepseek-flash", "billing": "api"},
                       {"model": "sol", "billing": "plan", "label": "Codex"}],
            "totals": {"money": {"USD": 0.001}, "codex_week": 0.5},
        }}}), encoding="utf-8")
        for task_id, required in (
            ("T-900420", ["Лимит 5 ч исчерпан", "fast · без успешного результата",
                         "Подходит для проверки", "deepseek-flash · sol", "Сверено: 2,50 ₽",
                         "Неизвестно, ждёт сверки · в резерве 10,00 ₽",
                         "Codex · По журналу окон: 0.5 п.п. за неделю"]),
            ("T-900421", ["Тестовый исполнитель: продолжить работу", "Не подтверждена журналом сессий",
                         "Неизвестно: нет привязанной телеметрии"]),
        ):
            with self.subTest(task=task_id):
                result = subprocess.run(
                    ["node", str(HUB / "tests" / "panel_render.js"),
                     str(HUB / "integrations" / "web-panel" / "panel.js"), str(self.fixture),
                     "--receipt", task_id, *required],
                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_standalone_catches_a_broken_component(self):
        """Стенд должен падать, а не молчать: компонент с ReferenceError."""
        source = (HUB / "integrations" / "web-panel" / "panel.js").read_text(encoding="utf-8")
        broken = source.replace(
            "function CodexBlock(props) {", "function CodexBlock(props) {\n      void no_such_variable", 1)
        self.assertNotEqual(broken, source)
        with tempfile.TemporaryDirectory(prefix="panel-render-") as tmp:
            client = Path(tmp) / "client.js"
            client.write_text(broken, encoding="utf-8")
            shutil.copy2(HUB / "integrations/web-panel/coordination.js", Path(tmp) / "coordination.js")
            result = subprocess.run(
                ["node", str(HUB / "tests" / "panel_render.js"), str(client), str(self.fixture), "Проверка очереди", "План стенда"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
            )
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("no_such_variable", result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
