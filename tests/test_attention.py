"""Очередь внимания: ранжирование, зависшие задачи, деньги (T-0139)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB / "tools"))
import hubtest  # noqa: E402,F401  — изоляция временных каталогов

import attention  # noqa: E402


def write_card(tasks_dir: Path, task_id: str, status: str,
               priority: str = "normal", title: str = "проверка",
               age_days: float = 0.0) -> Path:
    path = tasks_dir / f"{task_id}-test.md"
    path.write_text(
        f"---\nid: {task_id}\nstatus: {status}\npriority: {priority}\ntitle: {title}\n---\n",
        encoding="utf-8",
    )
    if age_days:
        stamp = (datetime.now() - timedelta(days=age_days)).timestamp()
        os.utime(path, (stamp, stamp))
    return path


class CollectTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.now = datetime(2026, 12, 11, 12, 0)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def collect(self, **kwargs):
        return attention.collect(
            tasks_dir=self.dir,
            economy_file=self.dir / "none.json",
            routes_file=self.dir / "none.yaml",
            now=self.now,
            **kwargs,
        )

    def test_panel_receipts_lower_levels_and_allowlisted_fields_only(self):
        artifacts = self.dir / "runs"
        for name, level in (("T-0901", "L1"), ("T-0902", "L2")):
            (self.dir / (name + "-demo.md")).write_text(
                f"---\nid: {name}\nlevel: {level}\n---\n", encoding="utf-8")
            for dirname, executed in (("run-started", True), ("run-not-started", False)):
                path = artifacts / name / dirname
                path.mkdir(parents=True)
                (path / "run.json").write_text(json.dumps({
                    "task": name, "executed": executed, "route": "fast", "worker": "opencode",
                    "model": "deepseek/flash", "prompt": "secret", "command": ["secret"],
                    "ok": True, "budget": {"actual_rub": 0.125, "status": "settled", "id": "secret"},
                    "model_selection": {"why": "для проверки"}}), encoding="utf-8")
        rows = attention.panel_receipts(tasks_dir=self.dir, artifacts_dir=artifacts)
        self.assertEqual(list(rows), ["T-0901"])
        self.assertEqual(rows["T-0901"]["runs"], [{
            "id": "run-started", "route": "fast", "worker": "opencode", "model": "deepseek/flash",
            "ok": True, "actual_rub": 0.125, "accounting": "settled", "why": "для проверки"}])

    def test_dashboard(self):
        for level in ("L1", "L2"):
            p = write_card(self.dir, "T-0001", "RUNNING")
            body = p.read_text(encoding="utf-8").replace("id:", f"level: {level}\nproject: demo\nid:")
            p.write_text(body + "## Цель\nКнопка\n## Критерии готовности\n- Видна\n", encoding="utf-8")
            row = self.collect(dashboard=True)[0]
            self.assertEqual(row.get("goal"), "Кнопка" if level == "L1" else None)
            self.assertEqual(row.get("checks"), "- Видна" if level == "L1" else None)
            self.assertFalse(self.collect())

    def test_statuses_are_ranked_and_finished_are_skipped(self):
        write_card(self.dir, "T-0001", "COMPLETED")
        write_card(self.dir, "T-0002", "REVIEW")
        write_card(self.dir, "T-0003", "WAITING_APPROVAL", "critical")
        write_card(self.dir, "T-0004", "BLOCKED", "normal", age_days=2)
        ids = [item["id"] for item in self.collect()]
        self.assertEqual(ids[0], "T-0003")
        self.assertNotIn("T-0001", ids)
        self.assertIn("T-0002", ids)
        self.assertIn("T-0004", ids)

    def test_stale_running_is_reported(self):
        # mtime задаём от self.now: иначе тест зависит от текущего времени суток.
        for task_id, hours in (("T-0010", 72), ("T-0011", 0)):
            path = write_card(self.dir, task_id, "RUNNING")
            stamp = (self.now - timedelta(hours=hours)).timestamp()
            os.utime(path, (stamp, stamp))
        items = self.collect(stale_hours=24)
        ids = [item["id"] for item in items]
        self.assertEqual(ids, ["T-0010"])
        self.assertEqual(items[0]["kind"], "stale")
        self.assertIn("ч", items[0]["reason"])

    def test_queued_only_with_all(self):
        write_card(self.dir, "T-0020", "QUEUED", "high")
        self.assertEqual(self.collect(), [])
        ids = [item["id"] for item in self.collect(include_all=True)]
        self.assertEqual(ids, ["T-0020"])

    def test_event_wait_not_stale_until_explicit_due(self):
        for ident, due in (("T-0030", "2026-12-12 09:00"), ("T-0031", ""), ("T-0032", "2026-12-11 11:30")):
            path = write_card(self.dir, ident, "RUNNING")
            text = path.read_text(encoding="utf-8").replace("status:", f"wait_reason: ночная проверка\nwait_due: {due}\nstatus:")
            path.write_text(text, encoding="utf-8")
            old=(self.now-timedelta(days=2)).timestamp()
            os.utime(path,(old,old))
        for dashboard in (False,True):
            rows=self.collect(dashboard=dashboard)
            self.assertEqual([(r["id"],r["kind"]) for r in rows],[("T-0032","wait_due")])
            self.assertIn("срок ожидания",rows[0]["reason"])

    def test_plan_attention_matches_pult_without_paused_or_review_duplicates(self):
        plans=self.dir/"plans";plans.mkdir()
        def plan(id,status,body="",tasks=""):
            (plans/f"{id}-demo.md").write_text(f"---\nid: {id}\nstatus: {status}\ntasks: {tasks}\nlevel: L1\nproject: demo\n---\n{body}",encoding="utf-8")
        plan("P-0001","DRAFT")
        plan("P-0002","PAUSED","## Нужно от владельца\nЯнварь")
        plan("P-0003","CANCELLED","## Нужно от владельца\nСтарый текст")
        plan("P-0004","ACTIVE","## Нужно от владельца\nРешить")
        write_card(self.dir,"T-0033","REVIEW")
        plan("P-0005","DRAFT",tasks="T-0033")
        write_card(self.dir,"T-0034","RUNNING")
        plan("P-0006","DRAFT","## Нужно от владельца\nСтарое",tasks="T-0034")
        items=self.collect(plans_dir=plans)
        self.assertEqual({i["id"] for i in items},{"T-0033","P-0001","P-0004"})
        self.assertTrue(all(i["action"].startswith("python tools/hub.py plan show") for i in items if i["kind"]=="plan_approval"))
        self.assertFalse(any(i["kind"]=="plan_approval" for i in self.collect(plans_dir=plans,dashboard=True)))

    def test_queued_action_can_open_without_approval_reference(self):
        write_card(self.dir,"T-0035","QUEUED","high")
        self.assertEqual(self.collect(include_all=True)[0]["action"],"python tools/hub.py task context T-0035")

    def test_subscription_due_is_not_duplicated(self):
        economy = self.dir / "economy.json"
        economy.write_text(json.dumps({"warnings": [
            {"code": "subscription-due", "severity": "warn", "message": "x"},
            {"code": "provider-unavailable", "severity": "warn", "message": "y"},
        ]}), encoding="utf-8")
        items = attention.collect(tasks_dir=self.dir, economy_file=economy,
                                  routes_file=self.dir / "none.yaml", now=self.now)
        economy_items = [i for i in items if i["id"] == "ECONOMY"]
        self.assertEqual(len(economy_items), 1)
        self.assertIn("provider-unavailable", economy_items[0]["reason"])
        self.assertNotIn("subscription-due", economy_items[0]["reason"])

    def test_codex_deadline_becomes_item(self):
        routes = self.dir / "routes.yaml"
        routes.write_text('codex_paid_until: "2026-12-16"\n', encoding="utf-8")
        items = attention.collect(tasks_dir=self.dir, economy_file=self.dir / "none.json",
                                  routes_file=routes, now=self.now)
        self.assertEqual([i["id"] for i in items], ["CODEX"])
        self.assertIn("5 дн", items[0]["reason"])


class RenderTests(unittest.TestCase):
    def test_empty_queue_has_clear_text(self):
        text = attention.render([], datetime(2026, 12, 11, 12, 0))
        self.assertIn("Ничего не требует человека", text)

    def test_item_has_reason_and_action(self):
        item = {"id": "T-0100", "title": "x", "status": "REVIEW", "priority": "normal",
                "reason": "готово", "recommendation": "проверить", "action": "cmd"}
        text = attention.render([item], datetime(2026, 12, 11, 12, 0))
        self.assertIn("T-0100", text)
        self.assertIn("Почему: готово", text)
        self.assertIn("Действие: cmd", text)


if __name__ == "__main__":
    unittest.main()
