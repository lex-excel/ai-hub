"""Рабочая панель: вкладка «Последние» в блоке планов (T-0150).

Сборщик отдаёт `plans.recent` со всеми планами, включая закрытые, свежими
сверху — по аналогии с «Последними» задачами. Закрытый план — архив, а не
очередь: от владельца он ничего не ждёт и следующий шаг не предлагает.
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB / "tools"))
import hubtest  # noqa: E402,F401  — изоляция временных каталогов (I-0035)

import balances  # noqa: E402


def plan_card(path: Path, number: str, status: str, created: str,
              extra: str = "") -> None:
    path.write_text(
        f"---\nid: P-{number}\ntitle: План {number}\nstatus: {status}\n"
        f"created: {created}\nproject: general\n---\n\n## Шаги\n\n- [ ] Шаг {number}\n"
        + extra,
        encoding="utf-8",
    )


class PlanRecentTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.plans = Path(root.name) / "plans"
        self.plans.mkdir()

    def test_recent_has_every_plan_newest_first(self):
        plan_card(self.plans / "P-0001-старый.md", "0001", "DONE", "2026-12-01 10:00")
        plan_card(self.plans / "P-0002-живой.md", "0002", "ACTIVE", "2026-12-03 10:00")
        plan_card(self.plans / "P-0003-отменённый.md", "0003", "CANCELLED", "2026-12-02 10:00")
        report = balances.open_plans(self.plans, limit=20, task_status={})

        self.assertEqual(report["status"], "ok")
        self.assertEqual(report["total"], 1)
        self.assertEqual([item["id"] for item in report["items"]], ["P-0002"])
        self.assertEqual(report["recent"]["total"], 3)
        self.assertEqual([item["id"] for item in report["recent"]["items"]],
                         ["P-0002", "P-0003", "P-0001"])

    def test_closed_plan_is_archive_not_queue(self):
        plan_card(self.plans / "P-0001-готовый.md", "0001", "DONE", "2026-12-01 10:00",
                  extra="\n## Нужно от владельца\n\n- выдать ключ\n")
        report = balances.open_plans(self.plans, limit=20, task_status={})
        item = report["recent"]["items"][0]

        self.assertEqual(item["waiting"], {"on": "", "text": ""})
        self.assertEqual(item["next_step"], "")
        self.assertEqual(report["owner_total"], 0)

    def test_missing_plans_dir_is_safe(self):
        report = balances.open_plans(self.plans / "missing", limit=20)
        self.assertEqual(report["status"], "unknown")
        self.assertEqual(report["recent"], {"items": [], "total": 0})


if __name__ == "__main__":
    unittest.main()
