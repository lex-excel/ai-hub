# -*- coding: utf-8 -*-
"""Негативные тесты DLP-guardrail (T-0011, п.1 обзора Codex).

Проверяют fail-closed поведение: словарь отсутствует / нечитаем / пуст ->
запрос ОТКЛОНЯЕТСЯ, а не пропускается с пустым набором правил. Плюс
позитивные кейсы: блок по термину с аудитом, чистый запрос проходит,
non-string части и вложения не дают ни ложных блоков, ни обхода текста.

Тесты НЕ зависят от установленного litellm: если пакета нет, в sys.modules
подставляется минимальный stub (CustomGuardrail без логики). Аудит-лог
перенаправляется во временный каталог — рабочий storage/ не трогается.
Запуск из корня хаба: python -m unittest tests.test_dlp_hook -v
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path

HUB_ROOT = Path(__file__).resolve().parents[1]


def _ensure_litellm_stub() -> None:
    """Подставить stub litellm, только если пакет реально не установлен."""
    try:
        import litellm  # noqa: F401
        return
    except ImportError:
        pass
    mod = types.ModuleType("litellm")
    integ = types.ModuleType("litellm.integrations")
    cg = types.ModuleType("litellm.integrations.custom_guardrail")
    t = types.ModuleType("litellm.types")
    utils = types.ModuleType("litellm.types.utils")

    class CustomGuardrail:  # минимальный базовый класс, без логики
        def __init__(self, **kwargs):
            pass

    class GenericGuardrailAPIInputs(dict):
        pass

    cg.CustomGuardrail = CustomGuardrail
    utils.GenericGuardrailAPIInputs = GenericGuardrailAPIInputs
    sys.modules["litellm"] = mod
    sys.modules["litellm.integrations"] = integ
    sys.modules["litellm.integrations.custom_guardrail"] = cg
    sys.modules["litellm.types"] = t
    sys.modules["litellm.types.utils"] = utils


_ensure_litellm_stub()
sys.path.insert(0, str(HUB_ROOT))
sys.path.insert(0, str(HUB_ROOT / "tools"))
import hubtest  # noqa: E402,F401  — изоляция временных каталогов (I-0035)

from tools.gateway import dlp_hook  # noqa: E402


class DLPHookTestCase(unittest.TestCase):
    """Общая обвязка: временный словарь + временный аудит-лог."""

    TERM = "себестоимость проекта"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dict_path = Path(self.tmp.name) / "dictionary-ru.txt"
        self.audit_path = Path(self.tmp.name) / "audit.jsonl"
        self._orig_audit = dlp_hook.AUDIT_LOG
        dlp_hook.AUDIT_LOG = self.audit_path
        self.addCleanup(self._restore_audit)
        self._orig_env = os.environ.get("DLP_DICTIONARY")
        os.environ["DLP_DICTIONARY"] = str(self.dict_path)
        self.addCleanup(self._restore_env)

    def _restore_audit(self):
        dlp_hook.AUDIT_LOG = self._orig_audit

    def _restore_env(self):
        if self._orig_env is None:
            os.environ.pop("DLP_DICTIONARY", None)
        else:
            os.environ["DLP_DICTIONARY"] = self._orig_env

    # --- утилиты ---

    def write_dict(self, content: str) -> None:
        self.dict_path.write_text(content, encoding="utf-8")

    def make_guard(self) -> dlp_hook.DLPGuardrail:
        return dlp_hook.DLPGuardrail()

    async def apply(self, guard, texts, model="test-model", request_data=None):
        req = {"model": model}
        if request_data:
            req.update(request_data)
        return await guard.apply_guardrail(
            {"texts": texts}, req, "request", logging_obj=None
        )

    def apply_sync(self, guard, texts, **kw):
        return asyncio.run(self.apply(guard, texts, **kw))

    def audit_events(self) -> list[dict]:
        if not self.audit_path.exists():
            return []
        return [json.loads(ln) for ln in self.audit_path.read_text(
            encoding="utf-8").splitlines() if ln.strip()]

    # --- fail-closed: словарь сломан -> запрос отклоняется ---

    def test_dictionary_missing_rejects(self):
        # файл словаря вообще не создан
        guard = self.make_guard()
        with self.assertRaises(dlp_hook.DictionaryUnavailable) as cm:
            self.apply_sync(guard, ["безобидный запрос"])
        self.assertNotIn("безобидный", str(cm.exception))

    def test_dictionary_unreadable_rejects(self):
        # файл есть, но не является валидным utf-8
        self.dict_path.write_bytes(b"\xff\xfe\xff\x00\x81 invalid utf-8")
        guard = self.make_guard()
        with self.assertRaises(dlp_hook.DictionaryUnavailable):
            self.apply_sync(guard, ["чистый текст"])

    def test_dictionary_empty_rejects(self):
        # только комментарии и пустые строки — активных правил ноль
        self.write_dict("# комментарий\n\n# ещё комментарий\n   \n")
        guard = self.make_guard()
        with self.assertRaises(dlp_hook.DictionaryUnavailable):
            self.apply_sync(guard, ["чистый текст"])

    def test_fail_closed_audited(self):
        self.write_dict("# пусто")
        guard = self.make_guard()
        with self.assertRaises(dlp_hook.DictionaryUnavailable):
            self.apply_sync(guard, ["чистый текст"], model="fail-model")
        events = self.audit_events()
        self.assertTrue(events, "fail-closed отказ должен попадать в аудит")
        self.assertEqual(events[-1]["event"], "dlp_fail_closed")
        self.assertEqual(events[-1]["model"], "fail-model")

    # --- нормальная работа: словарь валиден ---

    def setUp_dict_valid(self):
        self.write_dict("# словарь\n" + self.TERM + "\n")

    def test_clean_request_passes(self):
        self.setUp_dict_valid()
        guard = self.make_guard()
        result = self.apply_sync(guard, ["привет, расскажи про Python"])
        self.assertEqual(result["texts"], ["привет, расскажи про Python"])
        self.assertEqual(self.audit_events(), [])

    def test_confidential_term_blocks_and_audits(self):
        self.setUp_dict_valid()
        guard = self.make_guard()
        with self.assertRaises(Exception) as cm:
            self.apply_sync(guard, [f"напиши отчёт по {self.TERM} за квартал"],
                            model="m1")
        msg = str(cm.exception)
        self.assertIn("DLP block", msg)
        # содержимое запроса не попадает ни в сообщение, ни в аудит
        self.assertNotIn("себестоимость", msg)
        self.assertNotIn("квартал", msg)
        events = self.audit_events()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["event"], "dlp_block")
        self.assertEqual(events[0]["model"], "m1")
        self.assertEqual(events[0]["rule_index"], 0)
        raw = self.audit_path.read_text(encoding="utf-8")
        self.assertNotIn("себестоимость", raw)
        self.assertNotIn("квартал", raw)

    def test_term_in_later_entry_audits_right_index(self):
        self.write_dict("первое правило\nвторое правило\n" + self.TERM + "\n")
        guard = self.make_guard()
        with self.assertRaises(Exception):
            self.apply_sync(guard, [f"текст с {self.TERM} внутри"])
        self.assertEqual(self.audit_events()[0]["rule_index"], 2)

    # --- нестандартные части запроса ---

    def test_nonstring_parts_do_not_crash_or_bypass_text(self):
        self.setUp_dict_valid()
        guard = self.make_guard()
        # non-string части не проверяются (ограничение Lite) — не должны ронять guardrail
        result = self.apply_sync(guard, [None, b"bytes", {"k": "v"}])
        self.assertEqual(result["texts"], [None, b"bytes", {"k": "v"}])

    def test_attachment_like_content_is_scanned_when_string(self):
        self.setUp_dict_valid()
        guard = self.make_guard()
        # вложение-строка (base64 в data-URI) — это str, значит ПРОВЕРЯЕТСЯ;
        # термин в такой строке не должен обходить блокировку
        payload = "data:text/plain;base64," + "x" * 64 + f" {self.TERM}"
        with self.assertRaises(Exception):
            self.apply_sync(guard, [payload])
        # чистое вложение-строка без терминов проходит
        clean = "data:image/png;base64," + "abc" * 40
        result = self.apply_sync(guard, [clean])
        self.assertEqual(result["texts"], [clean])

    def test_request_with_attachment_field_scans_text_parts(self):
        self.setUp_dict_valid()
        guard = self.make_guard()
        # многочастный запрос: текстовая часть + вложение как отдельное поле
        req = {"model": "m2", "messages": [
            {"role": "user", "content": [
                {"type": "text", "text": f"вопрос про {self.TERM}"},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}},
            ]}]}
        with self.assertRaises(Exception):
            self.apply_sync(guard, [f"вопрос про {self.TERM}"],
                            request_data=req)

    # --- каждый запрос при сломанном словаре отклоняется ---

    def test_fail_closed_rejects_every_request(self):
        guard = self.make_guard()  # словарь не создан
        for i in range(3):
            with self.assertRaises(dlp_hook.DictionaryUnavailable):
                self.apply_sync(guard, [f"запрос {i}"])
        self.assertEqual(len(self.audit_events()), 3)


if __name__ == "__main__":
    unittest.main()
