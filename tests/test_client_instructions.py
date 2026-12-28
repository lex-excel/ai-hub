"""Единый блок правил AI-Hub в пользовательских файлах клиентов (D-036)."""

from __future__ import annotations

import sys
import tempfile
import unittest
import uuid
from unittest.mock import patch
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
import client_instructions as ci  # noqa: E402

HUB = Path("D:/Hub")


class ClientInstructionsTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.gettempdir()) / f"ai-hub-clients-{uuid.uuid4().hex[:12]}"
        self.root.mkdir()
        self.hub = HUB

    def tearDown(self):
        for item in self.root.rglob("*"):
            if item.is_file():
                item.unlink()
        for item in sorted(self.root.rglob("*"), reverse=True):
            if item.is_dir():
                item.rmdir()
        self.root.rmdir()

    def entry(self, name="dsh", header="", required=True, subdir=None):
        base = self.root / subdir if subdir else self.root
        return {
            "id": name,
            "title": name,
            "path": base / f"{name}.md",
            "header": header,
            "required": required,
        }

    def test_block_has_hub_path(self):
        text = ci.block_text(self.hub)
        self.assertIn("D:/Hub/AGENTS.md", text)
        self.assertIn("client_instructions.py", text)
        self.assertTrue(ci.marked_block(self.hub).startswith(ci.MARK_BEGIN))

    def test_missing_file_needs_client_dir(self):
        entry = self.entry(subdir="nope")
        self.assertEqual(ci.analyse(entry, self.hub)[0], ci.STATUS_NO_CLIENT)

    def test_apply_creates_file_with_header(self):
        entry = self.entry(header="---\nalwaysApply: true\n---")
        entry["path"].parent.mkdir(exist_ok=True)
        status, changed = ci.apply_entry(entry, self.hub)
        self.assertEqual(status, ci.STATUS_NO_FILE)
        self.assertTrue(changed)
        text = entry["path"].read_text(encoding="utf-8").replace("\r\n", "\n")
        self.assertTrue(text.startswith("---\nalwaysApply: true\n---\n"))
        self.assertIn(ci.MARK_BEGIN, text)
        self.assertEqual(ci.analyse(entry, self.hub)[0], ci.STATUS_OK)

    def test_apply_keeps_user_text_and_is_idempotent(self):
        path = self.entry()["path"]
        path.write_text("# Мои правила\n\nПиши коротко.\n", encoding="utf-8")
        entry = self.entry()
        self.assertEqual(ci.analyse(entry, self.hub)[0], ci.STATUS_NO_BLOCK)
        self.assertTrue(ci.apply_entry(entry, self.hub)[1])
        text = path.read_text(encoding="utf-8")
        self.assertIn("# Мои правила", text)
        self.assertIn("Пиши коротко.", text)
        self.assertIn(ci.MARK_END, text)
        self.assertEqual(ci.analyse(entry, self.hub)[0], ci.STATUS_OK)
        self.assertFalse(ci.apply_entry(entry, self.hub)[1])

    def test_stale_block_is_replaced(self):
        path = self.entry()["path"]
        path.write_text(
            "# Мои правила\n\n" + ci.marked_block(self.hub).replace("## Работа через AI-Hub", "## Старый текст").replace("--apply --client <id>", "--apply") + "\n",
            encoding="utf-8",
        )
        entry = self.entry()
        self.assertEqual(ci.analyse(entry, self.hub)[0], ci.STATUS_STALE)
        self.assertTrue(ci.apply_entry(entry, self.hub)[1])
        text = path.read_text(encoding="utf-8")
        self.assertIn("D:/Hub/AGENTS.md", text)
        self.assertNotIn("Старый текст", text)
        self.assertIn("# Мои правила", text)
        self.assertEqual(ci.analyse(entry, self.hub)[0], ci.STATUS_OK)

    def test_broken_markers_are_not_touched(self):
        path = self.entry()["path"]
        original = "%s\nчто-то без конца\n" % ci.MARK_BEGIN
        path.write_text(original, encoding="utf-8")
        entry = self.entry()
        self.assertEqual(ci.analyse(entry, self.hub)[0], ci.STATUS_BROKEN)
        status, changed = ci.apply_entry(entry, self.hub)
        self.assertEqual(status, ci.STATUS_BROKEN)
        self.assertFalse(changed)
        self.assertEqual(path.read_text(encoding="utf-8"), original)

    def test_newlines_and_bom_are_preserved(self):
        path = self.entry()["path"]
        path.write_bytes(b"\xef\xbb\xbf# \xd0\x9f\xd1\x80\xd0\xb0\xd0\xb2\xd0\xb8\xd0\xbb\xd0\xb0\r\n")
        entry = self.entry()
        ci.apply_entry(entry, self.hub)
        data = path.read_bytes()
        self.assertTrue(data.startswith(b"\xef\xbb\xbf"))
        self.assertIn(b"\r\n", data)
        self.assertEqual(data.count(b"\n") - data.count(b"\r\n"), 0)
        self.assertEqual(ci.analyse(entry, self.hub)[0], ci.STATUS_OK)

    def test_problems_ignore_absent_client_and_optional(self):
        present = self.entry("dsh")
        present["path"].write_text("# без блока\n", encoding="utf-8")
        absent = self.entry("zcode", subdir="zcode-missing")
        optional = self.entry("cursor", required=False, subdir="cursor-missing")
        found = ci.problems(self.hub, [present, absent, optional])
        self.assertEqual(len(found), 1)
        self.assertIn("dsh", found[0])

    def test_foreign_requires_explicit_single_client_rebind(self):
        entry = self.entry("codex")
        second = self.entry("dsh")
        entry["path"].write_text("# user\n" + ci.marked_block("D:/Other") + "\n", encoding="utf-8")
        second["path"].write_text("# personal", encoding="utf-8")
        before = entry["path"].read_bytes(), second["path"].read_bytes()
        self.assertEqual(ci.analyse(entry, self.hub)[0], ci.STATUS_OTHER_HUB)
        with patch.object(ci, "load_registry", return_value=[entry, second]):
            self.assertEqual(ci.main(["--check", "--hub", str(self.hub)]), 1)
            self.assertEqual(ci.main(["--apply", "--hub", str(self.hub)]), 1)
            self.assertEqual(ci.main(["--apply", "--client", "codex", "--hub", str(self.hub)]), 1)
            self.assertEqual((entry["path"].read_bytes(), second["path"].read_bytes()), before)
            self.assertEqual(ci.main(["--apply", "--client", "codex", "--hub", str(self.hub), "--allow-rebind"]), 0)
            self.assertEqual(ci.main(["--apply", "--client", "codex", "--hub", str(self.hub)]), 0)
        self.assertIn("# user", entry["path"].read_text(encoding="utf-8"))
        self.assertEqual(ci.analyse(entry, self.hub)[0], ci.STATUS_OK)
        self.assertEqual(second["path"].read_bytes(), before[1])

    def test_duplicate_and_ambiguous_blocks_refused(self):
        entry = self.entry()
        for content in (ci.marked_block(self.hub) * 2, ci.MARK_END + ci.MARK_BEGIN,
                        ci.marked_block(self.hub).replace("D:/Hub/tools", "D:/Other/tools"),
                        ci.MARK_BEGIN + "\n## Неизвестный путь\n" + ci.MARK_END):
            entry["path"].write_text(content, encoding="utf-8")
            before = entry["path"].read_bytes()
            with patch.object(ci, "load_registry", return_value=[entry]):
                self.assertEqual(ci.analyse(entry, self.hub)[0], ci.STATUS_BROKEN)
                self.assertEqual(ci.main(["--apply", "--client", "dsh", "--hub", str(self.hub), "--allow-rebind"]), 1)
            self.assertEqual(entry["path"].read_bytes(), before)

    def test_invalid_client_selection_does_not_partially_apply(self):
        entry = self.entry()
        other = self.entry("codex")
        for item in (entry, other):
            item["path"].write_text("# personal", encoding="utf-8")
        before = [item["path"].read_bytes() for item in (entry, other)]
        with patch.object(ci, "load_registry", return_value=[entry, other]):
            for args in (["--apply"], ["--apply", "--allow-rebind"],
                         ["--apply", "--client", "dsh", "--client", "unknown"],
                         ["--apply", "--client", "dsh", "--client", "codex"],
                         ["--apply", "--client", "dsh", "--client", "dsh"]):
                self.assertEqual(ci.main(args), 1)
        self.assertEqual([item["path"].read_bytes() for item in (entry, other)], before)

    def test_same_hub_old_text_can_be_updated(self):
        entry = self.entry()
        entry["path"].write_text(ci.marked_block(self.hub).replace("--apply --client <id>", "--apply"), encoding="utf-8")
        self.assertEqual(ci.analyse(entry, self.hub)[0], ci.STATUS_STALE)
        self.assertTrue(ci.apply_entry(entry, self.hub)[1])
        self.assertFalse(ci.apply_entry(entry, self.hub)[1])

    def test_registry_shape(self):
        registry = ci.load_registry()
        ids = {entry["id"] for entry in registry}
        self.assertIn("dsh", ids)
        self.assertIn("codex", ids)
        self.assertIn("claude", ids)
        self.assertNotIn("zcode", ids)
        self.assertIn("opencode", ids)
        for entry in registry:
            self.assertIsInstance(entry["path"], Path)
            self.assertNotIn("%USERPROFILE%", str(entry["path"]))


if __name__ == "__main__":
    unittest.main()
