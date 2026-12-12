# -*- coding: utf-8 -*-
"""Рабочая панель рендерится целиком: plugins/balances-panel/client.js.

12.12.2026 панель стала белой: в CodexBlock использовалась несуществующая
переменная, node --check этого не видит. tests/panel_render.js обходит дерево
контрольными данными и падает на исключении компонента.
"""

import json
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
        rows = [{"id": "T-0420", "title": "Проверка очереди", "status": "RUNNING", "project": "demo"}]
        data = {"tasks": {"items": rows}, "open_tasks": {"items": rows},
                "plans": {"items": [{"id": "P-0070", "title": "План стенда", "status": "ACTIVE"}]}}
        (self.fixture / "tasks.json").write_text(json.dumps(data), encoding="utf-8")
        (self.fixture / "balances.json").write_text('{"sources":[]}', encoding="utf-8")

    def test_no_balances(self):
        (self.fixture / "balances.json").unlink()
        self.test_panel_renders_without_errors()

    def test_panel_renders_without_errors(self):
        result = subprocess.run(
            ["node", str(HUB / "tests" / "panel_render.js"),
             str(HUB / "plugins" / "balances-panel" / "client.js"), str(self.fixture), "Проверка очереди", "План стенда"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_harness_catches_a_broken_component(self):
        """Стенд должен падать, а не молчать: компонент с ReferenceError."""
        source = (HUB / "plugins" / "balances-panel" / "client.js").read_text(encoding="utf-8")
        broken = source.replace(
            "function CodexBlock(props) {", "function CodexBlock(props) {\n      void no_such_variable", 1)
        self.assertNotEqual(broken, source)
        with tempfile.TemporaryDirectory(prefix="panel-render-") as tmp:
            client = Path(tmp) / "client.js"
            client.write_text(broken, encoding="utf-8")
            result = subprocess.run(
                ["node", str(HUB / "tests" / "panel_render.js"), str(client), str(self.fixture), "Проверка очереди", "План стенда"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
            )
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
