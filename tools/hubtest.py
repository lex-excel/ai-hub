#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Поддержка тестов: изолированные временные каталоги (I-0035).

Зачем отдельный модуль: `tempfile.mkdtemp` создаёт каталог с режимом 0700,
а песочница Windows (DSH, антивирус, индексатор) переписывает ACL так, что
внутрь уже нельзя писать — `mkdir src` падает с WinError 5, а уборка
`TemporaryDirectory` оставляет мусор. Поэтому тесты создают каталоги обычным
`mkdir` (режим по умолчанию, ACL наследуется) в системном TEMP, а если он
закрыт — в `.tmp/tests/` рабочего дерева (каталог исключён из Git и архивов).

Модуль активируется при импорте: подменяет `tempfile.mkdtemp`, направляет
`tempfile.tempdir` и `TMP/TEMP/TMPDIR` в один прогон и удаляет его при выходе.
Каталог уникален для процесса, поэтому параллельные прогоны не мешают друг другу.

Переопределение базы: переменная окружения `AI_HUB_TEST_TMP`.
"""
from __future__ import annotations

import atexit
import os
import secrets
import shutil
import stat
import tempfile
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent


def _base_dir() -> Path:
    """База прогона: системный TEMP, а если он закрыт — `.tmp/tests` хаба.

    Проверяем запись обычным `mkdir`: сама `gettempdir()` может существовать,
    но запрещать создание каталогов (ACL песочницы).
    """
    override = os.environ.get("AI_HUB_TEST_TMP")
    candidates = [Path(override)] if override else [
        Path(tempfile.gettempdir()), HUB / ".tmp" / "tests"]
    for parent in candidates:
        try:
            parent.mkdir(parents=True, exist_ok=True)
            probe = parent / f".write-probe-{secrets.token_hex(4)}"
            probe.mkdir()
            probe.rmdir()
        except OSError:
            continue
        return parent / f"ai-hub-tests-{os.getpid()}-{secrets.token_hex(3)}"
    # Все кандидаты закрыты: пусть падение будет явным в первом же тесте.
    return HUB / ".tmp" / "tests" / f"ai-hub-tests-{os.getpid()}-{secrets.token_hex(3)}"


RUN_DIR = _base_dir()


def _mkdtemp(suffix: str | None = None, prefix: str | None = None,
             dir: str | None = None) -> str:
    """Аналог `tempfile.mkdtemp`, но без режима 0700 и без системного TEMP."""
    suffix = suffix or ""
    prefix = prefix or "tmp"
    parent = Path(dir) if dir else RUN_DIR
    parent.mkdir(parents=True, exist_ok=True)
    for _ in range(128):
        candidate = parent / f"{prefix}{secrets.token_hex(8)}{suffix}"
        try:
            candidate.mkdir()
            return str(candidate)
        except FileExistsError:
            continue
    raise FileExistsError(f"не удалось создать временный каталог в {parent}")


def isolate_temp() -> Path:
    """Направить все временные каталоги процесса в изолированный RUN_DIR."""
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    tempfile.mkdtemp = _mkdtemp
    tempfile.tempdir = str(RUN_DIR)
    for name in ("TMP", "TEMP", "TMPDIR"):
        os.environ[name] = str(RUN_DIR)
    return RUN_DIR


def force_rmtree(path: Path | str) -> None:
    """Удалить каталог, сняв ReadOnly: git-объекты и robocopy ставят его на файлах."""
    path = Path(path)
    if not path.exists():
        return
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                os.chmod(os.path.join(root, name), stat.S_IWRITE)
            except OSError:
                pass
    shutil.rmtree(path, ignore_errors=True)


def cleanup() -> None:
    """Убрать каталог прогона целиком (TemporaryDirectory обычно уже пусто)."""
    force_rmtree(RUN_DIR)


isolate_temp()
atexit.register(cleanup)
