#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Единый блок правил AI-Hub в пользовательских файлах клиентов.

Один текст правила живёт в этом модуле. Реестр клиентов и путей — `config/clients.json`.
Модуль проверяет и обновляет пользовательский файл инструкций каждого клиента
(DSH, Codex, Claude Code, OpenCode, Cursor), не затирая остальной текст
владельца: блок обёрнут маркерами, обновление идемпотентно.

Зачем: клиент загружает свой пользовательский файл автоматически, поэтому именно
он приводит агента к стандарту хаба при запуске из любой папки. Пока блоки у всех
клиентов совпадают с хабом, правило одно для всех.

Примеры:
  python tools/client_instructions.py --check          # состояние, код 1 при расхождении
  python tools/client_instructions.py --apply --client codex   # явно выбранный клиент
  python tools/client_instructions.py --apply --client dsh
  python tools/client_instructions.py --show           # канонический текст блока
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

HUB = Path(os.environ.get("AI_HUB_ROOT") or Path(__file__).resolve().parent.parent)
REGISTRY = HUB / "config" / "clients.json"

MARK_BEGIN = "<!-- AI-HUB:НАЧАЛО -->"
MARK_END = "<!-- AI-HUB:КОНЕЦ -->"

BLOCK = """## Работа через AI-Hub

AI-Hub — общая рабочая среда для задач, планов и знаний владельца.
Перед первым действием по задаче прочитай {hub}/AGENTS.md и применяй его вместе с инструкциями текущего проекта. Если стандарт уже загружен в контекст, повторно его не читай. Это действует и при запуске из папки другого проекта.
При делегировании укажи исполнителю путь к стандарту и правилам проекта. Если клиент не загружает их автоматически, включи применимые ограничения в поручение. Если хаб недоступен, сообщи об этом, когда отсутствие правил влияет на результат.
Текст этого блока — общий для всех клиентов; если он устарел, обнови его из хаба (`python {hub}/tools/client_instructions.py --apply --client <id>`), вручную не переписывай."""

STATUS_OK = "ok"
STATUS_NO_CLIENT = "no-client"
STATUS_NO_FILE = "no-file"
STATUS_NO_BLOCK = "no-block"
STATUS_STALE = "stale"
STATUS_BROKEN = "broken-markers"
STATUS_OTHER_HUB = "other-hub"

TITLES = {
    STATUS_OK: "совпадает",
    STATUS_NO_CLIENT: "клиент не установлен",
    STATUS_NO_FILE: "нет файла инструкций",
    STATUS_NO_BLOCK: "нет блока AI-Hub",
    STATUS_STALE: "блок устарел",
    STATUS_BROKEN: "маркеры повреждены",
    STATUS_OTHER_HUB: "привязан к другому хабу",
}


def hub_text(hub=None):
    """Путь хаба в виде, пригодном для инструкций (прямые слэши)."""
    return Path(hub or HUB).as_posix()


def block_text(hub=None):
    return BLOCK.format(hub=hub_text(hub))


def marked_block(hub=None):
    return "%s\n%s\n%s" % (MARK_BEGIN, block_text(hub), MARK_END)


def load_registry(path=None):
    """Записи реестра с абсолютными путями; пустой список, если файла нет."""
    path = Path(path or REGISTRY)
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return []
    entries = []
    for item in data.get("clients") or []:
        if not isinstance(item, dict) or not item.get("id") or not item.get("file"):
            continue
        entries.append({
            "id": str(item["id"]),
            "title": str(item.get("title") or item["id"]),
            "path": Path(os.path.expandvars(os.path.expanduser(str(item["file"])))),
            "header": str(item.get("header") or ""),
            "required": bool(item.get("required", True)),
        })
    return entries


def _newline_style(data):
    crlf = data.count(b"\r\n")
    lf = data.count(b"\n") - crlf
    return "\r\n" if crlf > lf else "\n"


def _read(path):
    data = path.read_bytes()
    text = data.decode("utf-8-sig")
    return text, data.startswith(b"\xef\xbb\xbf"), _newline_style(data)


def _write(path, text, bom, newline):
    body = text.replace("\r\n", "\n").replace("\r", "\n")
    body = body.replace("\n", newline)
    data = body.encode("utf-8")
    if bom:
        data = b"\xef\xbb\xbf" + data
    if not data.endswith(b"\n"):
        data += "\r\n".encode("utf-8") if newline == "\r\n" else b"\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def analyse(entry, hub=None):
    """(статус, пояснение) для записи реестра; файл не меняется."""
    path = entry["path"]
    if not path.exists():
        if not path.parent.is_dir():
            return STATUS_NO_CLIENT, str(path)
        return STATUS_NO_FILE, str(path)
    try:
        text, _, _ = _read(path)
    except (OSError, UnicodeDecodeError) as error:
        return STATUS_BROKEN, "%s: %s" % (path, error)
    normalized = text.replace("\r\n", "\n")
    counts = (normalized.count(MARK_BEGIN), normalized.count(MARK_END))
    if counts == (0, 0):
        return STATUS_NO_BLOCK, str(path)
    if counts != (1, 1):
        return STATUS_BROKEN, str(path)
    start = normalized.index(MARK_BEGIN) + len(MARK_BEGIN)
    end = normalized.index(MARK_END)
    if end < start:
        return STATUS_BROKEN, str(path)
    current = normalized[start:end].strip("\n")
    # Recognize both canonical references, including older instruction blocks.
    # Multiple different roots are ambiguous and must never be overwritten.
    roots = re.findall(r"(?im)^Перед первым действием по задаче прочитай (.+?)[/\\]AGENTS\.md\b", current)
    roots += re.findall(r"(?im)\(\`python (.+?)[/\\]tools[/\\]client_instructions\.py\b", current)
    normalized_roots = {os.path.normcase(os.path.normpath(root)) for root in roots}
    if len(normalized_roots) != 1:
        return STATUS_BROKEN, str(path)
    if os.path.normcase(os.path.normpath(hub_text(hub))) not in normalized_roots:
        return STATUS_OTHER_HUB, str(path)
    if current.strip() != block_text(hub).strip():
        return STATUS_STALE, str(path)
    return STATUS_OK, str(path)


def apply_entry(entry, hub=None, dry_run=False, allow_rebind=False):
    """Привести файл записи к канону. Возвращает (было, изменилось)."""
    status, _ = analyse(entry, hub)
    if status in (STATUS_OK, STATUS_NO_CLIENT, STATUS_BROKEN) or (status == STATUS_OTHER_HUB and not allow_rebind):
        return status, False
    path = entry["path"]
    block = marked_block(hub)
    if status == STATUS_NO_FILE:
        text = (entry["header"] + "\n" if entry["header"] else "") + block + "\n"
        if not dry_run:
            _write(path, text, False, "\r\n" if os.name == "nt" else "\n")
        return status, True
    text, bom, newline = _read(path)
    normalized = text.replace("\r\n", "\n")
    if status == STATUS_NO_BLOCK:
        body = normalized.rstrip("\n") + "\n\n" + block + "\n"
    elif status in (STATUS_STALE, STATUS_OTHER_HUB):
        start = normalized.index(MARK_BEGIN)
        end = normalized.index(MARK_END) + len(MARK_END)
        body = normalized[:start] + block + normalized[end:]
    else:  # повреждённые маркеры: файл не трогаем, нужно ручное решение
        return status, False
    if not dry_run:
        _write(path, body, bom, newline)
    return status, True


def check_all(hub=None, entries=None):
    entries = entries if entries is not None else load_registry()
    return [(entry, analyse(entry, hub)) for entry in entries]


def problems(hub=None, entries=None):
    """Замечания для doctor: установленный клиент без актуального блока."""
    result = []
    for entry, (status, detail) in check_all(hub, entries):
        if status == STATUS_OK or status == STATUS_NO_CLIENT:
            continue
        if not entry["required"] and status == STATUS_NO_FILE:
            continue
        result.append("%s (%s): %s" % (entry["title"], entry["id"], TITLES.get(status, status)))
    return result


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Единый блок правил AI-Hub в файлах клиентов")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", action="store_true", help="проверить, код 1 при расхождении")
    group.add_argument("--apply", action="store_true", help="добавить или обновить блок")
    group.add_argument("--show", action="store_true", help="показать канонический текст")
    parser.add_argument("--client", action="append", help="id клиента (один для записи, можно повторять только для проверки)")
    parser.add_argument("--hub", help="путь хаба для текста блока")
    parser.add_argument("--allow-rebind", action="store_true", help="явно заменить привязку одного выбранного клиента")
    args = parser.parse_args(argv)
    if args.apply and len(args.client or []) != 1:
        print("REFUSED: --apply requires exactly one --client <id>. No files changed.")
        return 1
    if args.allow_rebind and not args.apply:
        print("REFUSED: --allow-rebind requires --apply --client <id>. No files changed.")
        return 1

    if args.show:
        print(marked_block(args.hub))
        return 0

    entries = load_registry()
    if not entries:
        print("Реестр не найден или пуст: %s" % REGISTRY)
        return 1
    if args.client:
        wanted = {item.lower() for item in args.client}
        entries = [entry for entry in entries if entry["id"].lower() in wanted]
        if {entry["id"].lower() for entry in entries} != wanted:
            print("Нет таких клиентов: %s" % ", ".join(sorted(wanted - {entry["id"].lower() for entry in entries})))
            return 1

    if args.check:
        bad = 0
        for entry, (status, detail) in check_all(args.hub, entries):
            failed = status in (STATUS_BROKEN, STATUS_OTHER_HUB) or (
                status not in (STATUS_OK, STATUS_NO_CLIENT) and
                (entry["required"] or status != STATUS_NO_FILE)
            )
            bad += 1 if failed else 0
            mark = "!! " if failed else "OK "
            print("%s%-10s %-28s %s" % (mark, entry["id"], TITLES.get(status, status), detail))
        print()
        print("Итог: %s" % ("всё в порядке." if not bad else "%d расхождени(й)." % bad))
        return 0 if not bad else 1

    blocked = [(entry, status) for entry, (status, _) in check_all(args.hub, entries)
               if status == STATUS_BROKEN or
               (status == STATUS_OTHER_HUB and not args.allow_rebind) or
               (status == STATUS_NO_CLIENT and args.client)]
    if blocked:
        for entry, status in blocked:
            print("REFUSED %s: %s — %s" % (entry["id"], TITLES[status], entry["path"]))
        print("No files changed. Select the intended client; a foreign hub requires an explicit --allow-rebind.")
        return 1

    changed = 0
    for entry in entries:
        status, was_changed = apply_entry(entry, args.hub, allow_rebind=args.allow_rebind)
        changed += 1 if was_changed else 0
        action = "обновлён" if was_changed else "без изменений"
        print("%-10s %-28s %-10s %s" % (entry["id"], TITLES.get(status, status), action, entry["path"]))
    print("\nГотово: %d файл(ов) обновлено." % changed)
    return 0


if __name__ == "__main__":
    sys.exit(main())
