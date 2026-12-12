"""Формат карточек: frontmatter, BOM, переводы строк (I-0013)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB / "tools"))
import hubtest  # noqa: E402,F401  — изоляция временных каталогов (I-0035)

import hub  # noqa: E402
import learn  # noqa: E402


class FrontmatterTests(unittest.TestCase):
    def test_plain_values_stay_unquoted(self):
        self.assertEqual(hub.front_value("T-0001"), "T-0001")
        self.assertEqual(hub.front_value(""), "")

    def test_problem_values_roundtrip(self):
        for value in ("delegate.py: запретить правку", "решётка # внутри", 'кавычки "x"',
                      "- начало с дефиса", "null"):
            text = f"---\ntitle: {hub.front_value(value)}\n---\n"
            meta, _ = hub.parse_task(text)
            self.assertEqual(meta["title"], value)

    def test_bom_card_is_readable(self):
        meta, body = hub.parse_task("\ufeff---\nid: T-0001\ntitle: Тест\n---\n\n## Цель\nx\n")
        self.assertEqual(meta["id"], "T-0001")
        self.assertIn("## Цель", body)

    def test_learn_reads_bom_card(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "T-0001.md"
            path.write_bytes("\ufeff---\nid: T-0001\ntype: code-change\n---\n".encode("utf-8"))
            meta, _ = learn.read_card(path)
        self.assertEqual(meta["type"], "code-change")


class WriteTests(unittest.TestCase):
    def test_write_uses_lf_without_bom(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "T-0001.md"
            hub.write_task(path, {"id": "T-0001", "title": "Заголовок: с двоеточием"},
                           "## Цель\nтекст\n")
            data = path.read_bytes()
        self.assertFalse(data.startswith(b"\xef\xbb\xbf"))
        self.assertNotIn(b"\r\n", data)
        self.assertIn("## Цель".encode("utf-8"), data)

    def test_frontmatter_roundtrip_via_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "T-0001.md"
            hub.write_task(path, {"id": "T-0001", "title": "a: b # c"}, "text")
            meta, body = hub.read_task(path)
        self.assertEqual(meta["title"], "a: b # c")
        self.assertEqual(body, "text")


if __name__ == "__main__":
    unittest.main(verbosity=2)
