# -*- coding: utf-8 -*-
"""DLP-guardrail для LiteLLM Proxy (Этап 4 Lite).

Блокирует исходящие к модели запросы, содержащие термины из словаря
конфиденциальных фраз security/dictionary-ru.txt. Guardrail зарегистрирован
в config/models.yaml с default_on: true — применяется ко ВСЕМ запросам через
шлюз, клиент не может его обойти.

Правила безопасности:
- Тексты запросов не логируются и не сохраняются (ни в файл, ни в сообщение об ошибке).
- В локальный аудит (storage/gateway-dlp-events.jsonl) пишется только факт
  блокировки, модель и номер строки словаря — но не содержимое.
- Словарь перечитывается при старте процесса шлюза.
- Fail-closed: если словарь отсутствует, нечитаем или не содержит активных правил,
  шлюз ОТКАЗЫВАЕТ запросы (event dlp_fail_closed в аудите), а не пропускает
  трафик с пустым набором правил (п.1 обзора Codex 2026-11-28, T-0011).

Пауза проверки (T-0024, решение владельца 2026-11-29): если активных терминов
нет, но в словаре есть строка-маркер "# DLP-PAUSED", guardrail пропускает
трафик без словарной проверки (разовое событие dlp_paused в аудите при старте).
Это осознанная пауза владельца, а не аварийное состояние; fail-closed для
отсутствующего/нечитаемого/пустого-без-маркера словаря сохраняется. Возврат:
раскомментировать термины в словаре (проверка включается независимо от маркера,
пока есть активные термины) и перезапустить шлюз.

Формат словаря: одна фраза на строку, # — комментарий (см. сам файл).
Сравнение — по границам слов, без учёта регистра (поддержка кириллицы).
Ограничение: точное совпадение формы слова («договор поставки» найдётся,
«договору поставки» — нет). Это сознательный компромисс Lite-версии (D-012).

Проверено на litellm 1.108.20 (apply_guardrail, docs.litellm.ai custom_guardrail).
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Optional

from litellm.integrations.custom_guardrail import CustomGuardrail
from litellm.types.utils import GenericGuardrailAPIInputs

HUB_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DICTIONARY = HUB_ROOT / "security" / "dictionary-ru.txt"
AUDIT_LOG = HUB_ROOT / "storage" / "gateway-dlp-events.jsonl"

# Маркер осознанной паузы (решение владельца, T-0024): пустой словарь с этим
# маркером пропускает трафик, без маркера — fail-closed.
PAUSE_MARKER = "# DLP-PAUSED"


class DictionaryUnavailable(Exception):
    """Словарь DLP отсутствует/нечитаем/пуст — шлюз отказывает (fail-closed)."""


def load_patterns() -> tuple[list[re.Pattern], Optional[str], bool]:
    """Словарь -> (регэкспы с границами слов, причина отказа или None, пауза).

    Отсутствие, нечитаемость или пустота словаря без маркера паузы — причина
    отказа (fail-closed). Пустой словарь С маркером "# DLP-PAUSED" — осознанная
    пауза проверки (решение владельца), трафик пропускается.
    """
    path = Path(os.environ.get("DLP_DICTIONARY", str(DEFAULT_DICTIONARY)))
    if not path.exists():
        return [], f"dictionary not found: {path.name}", False
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError, ValueError) as e:
        return [], f"dictionary unreadable: {type(e).__name__}", False
    patterns: list[re.Pattern] = []
    for raw in text.splitlines():
        term = raw.strip()
        if term and not term.startswith("#"):
            patterns.append(
                re.compile(r"\b" + re.escape(term) + r"\b", re.IGNORECASE)
            )
    if not patterns:
        if PAUSE_MARKER in text:
            return [], None, True
        return [], "dictionary is empty (no active rules)", False
    return patterns, None, False


class DLPGuardrail(CustomGuardrail):
    """Блокирует запросы с конфиденциальными терминами из словаря хаба.

    При недоступном словаре — fail-closed: каждый запрос отклоняется
    (DictionaryUnavailable), трафик без проверки не проходит.
    """

    def __init__(self, **kwargs):
        # litellm инстанцирует класс с kwargs (guardrail_name, event_id, ...)
        super().__init__(**kwargs)
        self.patterns, self.dictionary_error, self.paused = load_patterns()
        if self.dictionary_error:
            print(f"[DLP] WARNING: fail-closed mode — {self.dictionary_error}")
        elif self.paused:
            print(
                "[DLP] PAUSED: no active rules + # DLP-PAUSED marker "
                "(owner decision, T-0024) — content checking is disabled. "
                "Возврат: раскомментируйте термины в security/dictionary-ru.txt "
                "и перезапустите шлюз (scripts/gateway-start.cmd)."
            )
            self._audit("gateway-start", None, event="dlp_paused")

    def _audit(self, model: str, rule_index: Optional[int],
               event: str = "dlp_block") -> None:
        """Факт блокировки/отказа — в локальный журнал. Содержимое запроса НЕ пишется."""
        record = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "event": event,
            "model": model,
            "rule_index": rule_index,
            "action": "blocked",
        }
        try:
            AUDIT_LOG.parent.mkdir(parents=True, exist_ok=True)
            with AUDIT_LOG.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError:
            print(f"[DLP] audit log unavailable, blocked model={model} rule={rule_index}")

    async def apply_guardrail(
        self,
        inputs: GenericGuardrailAPIInputs,
        request_data: dict,
        input_type: str,
        logging_obj=None,
    ):
        if input_type != "request":
            return inputs
        texts = inputs.get("texts") or []
        model = str(request_data.get("model", "unknown"))
        if not self.patterns:
            if self.paused:
                # Осознанная пауза (решение владельца, T-0024): пропускаем
                # без словарной проверки; событие dlp_paused — при старте.
                return inputs
            # Fail-closed: без рабочего словаря проверка невозможна — запрос отклоняется.
            self._audit(model, None, event="dlp_fail_closed")
            raise DictionaryUnavailable(
                "DLP fail-closed: confidential dictionary is missing, unreadable or "
                "empty — request REJECTED without check (security/dictionary-ru.txt). "
                "Request content was not logged. Исправьте словарь и перезапустите "
                "шлюз — scripts/gateway-start.cmd."
            )
        for text in texts:
            if not isinstance(text, str):
                continue
            for i, pattern in enumerate(self.patterns):
                if pattern.search(text):
                    self._audit(model, i)
                    # Сам термин в сообщение НЕ включаем — он не должен попасть
                    # в логи прокси и в ответ клиенту.
                    raise Exception(
                        "DLP block: request contains a confidential-dictionary term "
                        "(security/dictionary-ru.txt, entry #%d). Request content was not "
                        "logged. Перепишите запрос без конфиденциальных данных, "
                        "используйте tools/tokenize.py или локальную модель — "
                        "см. docs/MODEL_ROUTING.md." % (i + 1)
                    )
        return inputs
