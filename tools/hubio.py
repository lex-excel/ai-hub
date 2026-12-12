#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Общие примитивы ввода-вывода хаба (I-0036).

Один writer и один reader для карточек и JSON: инструменты больше не держат
собственные копии парсера frontmatter и атомарной записи. Модуль зависит
только от стандартной библиотеки и не импортирует `hub.py`, поэтому его можно
подключать откуда угодно без циклов.

Правила:
- карточки читаются как UTF-8 с BOM (BOM не ломает frontmatter);
- запись атомарная: временный файл рядом с целевым, затем `os.replace`;
- `os.replace` повторяется на Windows: антивирус, индексатор или соседний
  процесс могут временно держать файл и отдавать WinError 5/32/33.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import time
from pathlib import Path

# Frontmatter карточки: первый блок между --- в самом начале файла.
FRONT_RE = re.compile(r"\A\ufeff?---\s*\n(.*?)\n---\s*\n?", re.DOTALL)
# Значение frontmatter, которое нельзя писать без кавычек.
FRONT_QUOTE_RE = re.compile(r':\s|\s#|^[\s#\-?:,\[\]{}&*!|>\'"%@`]|["\n\r\t]')
_REPLACE_ATTEMPTS = 6
_REPLACE_DELAY = 0.05


def front_value(value) -> str:
    """Значение frontmatter: обычные строки как есть, проблемные — в кавычках."""
    text = "" if value is None else str(value)
    if text == "":
        return ""
    if FRONT_QUOTE_RE.search(text) or text in ("null", "~"):
        return json.dumps(text, ensure_ascii=False)
    return text


def parse_front_value(value: str) -> str:
    """Обратное к `front_value`: снимает кавычки и раскрывает экранирование."""
    text = value.strip()
    if len(text) >= 2 and text.startswith('"') and text.endswith('"'):
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text[1:-1].replace('\\"', '"')
    return "" if text in ("", "null", "~") else text


def parse_frontmatter(text: str) -> tuple[dict, str]:
    """Возвращает (meta: dict, body: str). Поля — простые строки key: value."""
    body = text.lstrip("\ufeff")
    meta: dict[str, str] = {}
    match = FRONT_RE.match(body)
    if match:
        body = body[match.end():]
        for line in match.group(1).splitlines():
            if ":" in line:
                key, value = line.split(":", 1)
                meta[key.strip()] = parse_front_value(value)
    return meta, body


def read_card(path: Path) -> tuple[dict, str]:
    """Карточка Markdown: UTF-8 (с BOM) → (frontmatter, тело)."""
    path = Path(path)
    return parse_frontmatter(path.read_text(encoding="utf-8-sig"))


def format_card(meta: dict, body: str) -> str:
    """Текст карточки: frontmatter в порядке словаря, затем тело как есть."""
    lines = ["---"] + [f"{key}: {front_value(value)}" for key, value in meta.items()]
    lines += ["---", ""]
    return "\n".join(lines) + body


def replace_with_retry(src: Path, dst: Path, attempts: int = _REPLACE_ATTEMPTS,
                       delay: float = _REPLACE_DELAY) -> None:
    """`os.replace` с повторами: Windows временно блокирует файл (WinError 5/32)."""
    last: OSError | None = None
    for attempt in range(attempts):
        try:
            os.replace(src, dst)
            return
        except PermissionError as exc:
            last = exc
        except OSError as exc:
            if getattr(exc, "winerror", None) not in (5, 32, 33):
                raise
            last = exc
        time.sleep(delay * (attempt + 1))
    if last is not None:
        raise last


def write_text_atomic(path: Path, text: str, newline: str = "\n") -> None:
    """Атомарная запись текста: временный файл рядом, затем замена с повторами."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", newline=newline, dir=path.parent, suffix=".tmp",
        delete=False,
    ) as pending:
        temp_path = Path(pending.name)
        pending.write(text)
    try:
        replace_with_retry(temp_path, path)
    finally:
        temp_path.unlink(missing_ok=True)


def write_card(path: Path, meta: dict, body: str) -> None:
    """Атомарная запись карточки: UTF-8 без BOM, переводы строк LF."""
    write_text_atomic(path, format_card(meta, body))


def write_json_atomic(path: Path, data, indent: int = 2) -> None:
    """Атомарная запись JSON: UTF-8, без ASCII-экранирования, перевод строки в конце."""
    write_text_atomic(path, json.dumps(data, ensure_ascii=False, indent=indent) + "\n")


def read_json(path: Path, default=None):
    """JSON-файл; отсутствие файла — это `default`, битый JSON — исключение."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return default


def read_json_or(path: Path, default=None):
    """JSON-файл без исключений: нет файла, нет доступа или битый JSON → `default`."""
    try:
        return read_json(path, default)
    except (OSError, ValueError):
        return default
