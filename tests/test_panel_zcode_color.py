# -*- coding: utf-8 -*-
"""Правило окраски подписки ZCode в рабочей панели (T-0167).

12.12.2026 панель красила свежий остаток подарка «ZCODE WEEKEND BUILD» янтарным,
потому что цвет брался из общего флага stale (давность журнала запросов), хотя
остаток плана был свежим (plan_stale false). Правило вынесено в блок
zcode-colors внутри plugins/balances-panel/client.js и проверяется здесь.
"""

import shutil
import subprocess
import unittest
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent


@unittest.skipIf(shutil.which("node") is None, "node не установлен")
class PanelZCodeColorTests(unittest.TestCase):
    def test_fresh_plan_is_not_marked_stale(self):
        result = subprocess.run(
            ["node", str(HUB / "tests" / "panel_zcode_color.js"),
             str(HUB / "plugins" / "balances-panel" / "client.js")],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
