"""Общие IO-примитивы: атомарная запись, BOM-карточки, повторы (I-0036)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB / "tools"))
import hubtest  # noqa: E402,F401  — изоляция временных каталогов (I-0035)

import hubio  # noqa: E402


class CardTests(unittest.TestCase):
    def test_bom_card_is_readable(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "T-0001.md"
            path.write_bytes(
                "\ufeff---\nid: T-0001\ntitle: Тест: с двоеточием\n---\n\n## Цель\nx\n"
                .encode("utf-8"))
            meta, body = hubio.read_card(path)
        self.assertEqual(meta["id"], "T-0001")
        self.assertEqual(meta["title"], "Тест: с двоеточием")
        self.assertIn("## Цель", body)

    def test_write_card_is_utf8_without_bom_and_lf(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "T-0001.md"
            hubio.write_card(path, {"id": "T-0001", "title": "Заголовок: #1"},
                             "## Цель\nтекст\n")
            data = path.read_bytes()
            meta, body = hubio.read_card(path)
        self.assertFalse(data.startswith(b"\xef\xbb\xbf"))
        self.assertNotIn(b"\r\n", data)
        self.assertEqual(meta["title"], "Заголовок: #1")
        self.assertEqual(body, "## Цель\nтекст\n")

    def test_problem_values_roundtrip_through_hubio_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "T-0002.md"
            for value in ("a: b", "# не комментарий", 'кавычки "x"', "null"):
                hubio.write_card(path, {"title": value}, "")
                meta, _ = hubio.read_card(path)
                self.assertEqual(meta["title"], value)


class JsonTests(unittest.TestCase):
    def test_json_roundtrip_and_no_temp_left(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            path = directory / "data.json"
            hubio.write_json_atomic(path, {"имя": "тест", "n": 1})
            text = path.read_text(encoding="utf-8")
            data = hubio.read_json(path)
            leftovers = list(directory.glob("*.tmp"))
        self.assertEqual(data, {"имя": "тест", "n": 1})
        self.assertIn("тест", text)  # ensure_ascii=False
        self.assertTrue(text.endswith("\n"))
        self.assertEqual(leftovers, [])

    def test_missing_json_returns_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "none.json"
            self.assertEqual(hubio.read_json(path, default={}), {})
            self.assertEqual(hubio.read_json_or(path, default=[]), [])

    def test_broken_json_raises_or_falls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "broken.json"
            path.write_text("{не json", encoding="utf-8")
            with self.assertRaises(json.JSONDecodeError):
                hubio.read_json(path)
            self.assertEqual(hubio.read_json_or(path, default={"ok": False}),
                             {"ok": False})


class AtomicWriteTests(unittest.TestCase):
    def test_rewrites_existing_file_without_temp_remains(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            path = directory / "file.txt"
            path.write_text("старое", encoding="utf-8")
            hubio.write_text_atomic(path, "новое")
            text = path.read_text(encoding="utf-8")
            leftovers = list(directory.glob("*.tmp"))
        self.assertEqual(text, "новое")
        self.assertEqual(leftovers, [])

    def test_retry_succeeds_after_windows_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "file.txt"
            real_replace = os.replace
            calls = []

            def flaky_replace(src, dst):
                calls.append((src, dst))
                if len(calls) < 3:
                    raise PermissionError(13, "файл занят")
                real_replace(src, dst)

            with mock.patch.object(hubio.os, "replace", side_effect=flaky_replace), \
                    mock.patch.object(hubio.time, "sleep"):
                hubio.write_text_atomic(path, "готово")

            text = path.read_text(encoding="utf-8")
            leftovers = list(Path(tmp).glob("*.tmp"))
        self.assertEqual(len(calls), 3)
        self.assertEqual(text, "готово")
        self.assertEqual(leftovers, [])

    def test_retry_gives_up_and_keeps_old_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "file.txt"
            path.write_text("старое", encoding="utf-8")
            calls = []

            def locked(*_args, **_kwargs):
                calls.append(1)
                raise PermissionError(13, "файл занят")

            with mock.patch.object(hubio.os, "replace", side_effect=locked), \
                    mock.patch.object(hubio.time, "sleep"):
                with self.assertRaises(PermissionError):
                    hubio.write_text_atomic(path, "новое")

            text = path.read_text(encoding="utf-8")
            leftovers = list(Path(tmp).glob("*.tmp"))
        self.assertEqual(len(calls), hubio._REPLACE_ATTEMPTS)
        self.assertEqual(text, "старое")
        self.assertEqual(leftovers, [])

    def test_non_retryable_os_error_is_not_swallowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src.tmp"
            dst = Path(tmp) / "dst.txt"
            src.write_text("x", encoding="utf-8")
            calls = []

            def broken(*_args, **_kwargs):
                calls.append(1)
                raise OSError(28, "нет места")

            with mock.patch.object(hubio.os, "replace", side_effect=broken), \
                    mock.patch.object(hubio.time, "sleep"):
                with self.assertRaises(OSError):
                    hubio.replace_with_retry(src, dst)
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
