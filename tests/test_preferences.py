"""Проверка изоляции предпочтений."""
import sys
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import hubtest
import preferences
import dispatch


class Preferences(unittest.TestCase):
    def test_scope(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            file = root / preferences.FILE
            file.parent.mkdir(parents=True)
            file.write_text("updated: 2026-01-01\n", encoding="utf-8")
            for ref in ("T-1000", "T-1001"):
                preferences.update(root, "a", "format", "table", "observe", ref)
            self.assertEqual(preferences.read(root, "a")["confirmed"], [])
            self.assertIn("T-1001", preferences.read(root, "a")["suggestions"][0])
            self.assertFalse(preferences.read(root, "b")["suggestions"])
            preferences.update(root, "a", "format", "table", "confirm", "T-1002")
            preferences.update(root, "a", "format", "list", "revoke", "T-1005")
            self.assertTrue(preferences.read(root, "a")["confirmed"])
            self.assertFalse(preferences.read(root, "b")["confirmed"])
            preferences.update(root, "a", "format", "table", "revoke", "T-1003")
            self.assertFalse(preferences.read(root, "a")["confirmed"])
            with self.assertRaises(ValueError):
                preferences.update(root, "a", "budget", "100", "confirm", "T-1004")

    def test_choice(self):
        card = (Path("fake"), dict(id="T-9000", title="Тест", type="plan",
                status="RUNNING", level="L1"), "## Цель\nПлан\n## Критерии готовности\n- Сроки")
        with patch.object(dispatch, "_read", return_value=card), \
                patch.object(dispatch, "_route_availability", return_value={}), \
                patch.object(dispatch.route_tool, "codex_status", return_value={}):
            with patch.object(preferences, "read", return_value={}):
                before = dispatch.build_brief("T-9000", include_economy=False)
            with patch.object(preferences, "read", return_value={"confirmed": ["Кратко"]}):
                after = dispatch.build_brief("T-9000", include_economy=False)
        self.assertIn("Кратко", dispatch.render_brief(after))
        for key in ("level", "criteria", "budget_left", "selected_route", "ready"):
            self.assertEqual(before[key], after[key])
