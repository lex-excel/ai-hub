#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Автопроверка документации: команды CLI и версии из фактов (I-0041).

Документация уже дважды отставала от кода: примеры команд ссылались на
несуществующие подкоманды, а версия LiteLLM в README расходилась с установленной.
`hub.py doctor --deep` вызывает этот модуль и получает список конкретных
расхождений вместо ручной сверки.

Проверяется:
- каждый `python tools/<скрипт>.py <команда>`: скрипт существует, а команда
  объявлена в его argparse (`add_parser`, в том числе в цикле по списку имён);
  для `hub.py` — домен и действие;
- ссылки на файлы `tools/`, `scripts/`, `tests/` в документах (кроме шаблонов
  вида `run-<agent>.cmd`);
- версия LiteLLM в тексте против установленного пакета (если пакет есть).

Модуль не импортирует инструменты хаба: только читает их исходники, поэтому
дорогие побочные эффекты исключены.
"""
from __future__ import annotations

import ast
import importlib.metadata
import re
from pathlib import Path

# Документы экземпляра. knowledge/facts/ не проверяем: там описаны чужие
# проекты и команды других машин, а не CLI хаба.
DOC_FILES = ("README.md", "AGENTS.md", "CLAUDE.md", "plans/README.md")
DOC_DIRS = ("docs", "agents", "knowledge/howto")
# История решений и аудитов: там намеренно упомянуты удалённые файлы и прежние
# версии, сверять их с текущим состоянием нельзя.
HISTORICAL = {"docs/DECISIONS.md", "docs/AUDIT-LOG.md"}
FENCE_RE = re.compile(r"^[ \t]*(```|~~~).*?^[ \t]*\1[^\n]*$", re.M | re.S)

# python|py -3 [-B] tools\hub.py [домен] [действие]
SCRIPT_RE = re.compile(
    r"(?i)(?<![\w.])"
    r"(?:py(?:\s+-3(?:\.\d+)?)?|python(?:3)?(?:\.\d+)?)"
    r"\s+(?:-B\s+)?"
    r"([A-Za-z0-9_.:\\/-]+\.py)"
    # Разделитель — только пробелы и табуляции внутри строки. `\s+` переходил
    # через перевод строки и склеивал команду с первым словом следующей строки
    # («doctor» + «python» из соседнего примера). См. тест
    # test_adjacent_lines_do_not_merge.
    r"(?:[ \t]+([a-z][a-z0-9-]*))?"
    r"(?:[ \t]+([a-z][a-z0-9-]*))?"
)
PARSER_RE = re.compile(r"""add_parser\(\s*["']([A-Za-z0-9_-]+)["']""")
NODE_RE = re.compile(r"(?<![\w./-])node\s+([A-Za-z0-9_.\\/-]+\.mjs)")
FILE_REF_RE = re.compile(
    r"(?<![\w./-])((?:scripts|tools|tests)[\\/][A-Za-z0-9_.\\/-]+\.(?:ps1|cmd|sh|mjs|py))")
# Адрес вида `127.0.0.1` рядом со словом LiteLLM — не версия: точка после
# третьего числа отсекается, иначе еженедельная проверка даёт ложное расхождение.
VERSION_RE = re.compile(
    r"(?i)\blitellm\b[^\n]{0,80}?(?<![\d.])v?(\d+\.\d+\.\d+)(?!\d|\.\d)")
CHECKED_VERSIONS = {"litellm": VERSION_RE}
_LOOKS_LIKE_COMMAND = re.compile(r"^[a-z][a-z0-9-]*$")
BROKEN_REF_CHARS = set("<>*$%{}")

# Ссылки на решения и планы сверяются с docs/DECISIONS.md и plans/ (T-9000).
# docs/DECISIONS.md и docs/AUDIT-LOG.md — исторические (HISTORICAL): там
# намеренно упомянуты утраченные номера. Раздел «История» документов и планов
# тоже не проверяется: это запись о том, что было, включая пропавшие карточки.
DECISION_RE = re.compile(r"(?<![\w-])(D-\d{3})(?![\w-])")
PLAN_RE = re.compile(r"(?<![\w-])(P-\d{4})(?![\w-])")
HISTORY_RE = re.compile(r"(?m)^## История\b")
XREF_FILES = ("README.md", "AGENTS.md", "CLAUDE.md", "plans/README.md")
XREF_DIRS = ("docs", "agents", "plans")


def documentation_problems(root: Path | str) -> list[str]:
    """Расхождения документации с кодом и установленными версиями."""
    root = Path(root)
    issues: list[str] = []
    for path in _doc_paths(root):
        rel = path.relative_to(root).as_posix()
        if rel in HISTORICAL:
            continue
        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        issues.extend(_command_problems(root, rel, text))
        issues.extend(_file_ref_problems(root, rel, _strip_fences(text)))
    issues.extend(_version_problems(root))
    issues.extend(_cross_ref_problems(root))
    return issues


def _strip_fences(text: str) -> str:
    """Убрать содержимое блоков кода: там примеры-заглушки вроде tools/example.py."""
    return FENCE_RE.sub(lambda match: "\n" * match.group(0).count("\n"), text)


def _doc_paths(root: Path):
    for name in DOC_FILES:
        path = root / name
        if path.is_file():
            yield path
    for name in DOC_DIRS:
        base = root / name
        if base.is_dir():
            yield from sorted(base.rglob("*.md"))


def _xref_paths(root: Path):
    for name in XREF_FILES:
        path = root / name
        if path.is_file():
            yield path
    for name in XREF_DIRS:
        base = root / name
        if base.is_dir():
            yield from sorted(base.rglob("*.md"))


def _defined_decisions(root: Path) -> set[str]:
    path = root / "docs" / "DECISIONS.md"
    if not path.is_file():
        return set()
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    return set(re.findall(r"^## (D-\d{3})", text, re.M))


def _defined_plans(root: Path) -> set[str]:
    base = root / "plans"
    if not base.is_dir():
        return set()
    return {path.name[:6] for path in base.glob("P-*.md")}


def _drop_history(text: str) -> str:
    match = HISTORY_RE.search(text)
    return text[: match.start()] if match else text


def _cross_ref_problems(root: Path) -> list[str]:
    """Ссылки D-XXX и P-XXXX на отсутствующие записи (T-9000)."""
    known = {
        "решение": (_defined_decisions(root), "docs/DECISIONS.md", DECISION_RE),
        "план": (_defined_plans(root), "plans/", PLAN_RE),
    }
    issues: list[str] = []
    for path in _xref_paths(root):
        rel = path.relative_to(root).as_posix()
        if rel in HISTORICAL:
            continue
        try:
            text = _drop_history(path.read_text(encoding="utf-8-sig",
                                                 errors="replace"))
        except OSError:
            continue
        for label, (values, where, pattern) in known.items():
            for match in pattern.finditer(text):
                found = match.group(1)
                if found in values:
                    continue
                line = text.count("\n", 0, match.start()) + 1
                issues.append(f"{rel}:{line}: {label} {found} не найден в {where}")
    return issues


def _source_parsers(path: Path) -> set[str] | None:
    """Объявленные команды argparse; None — у скрипта нет подкоманд."""
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return None
    names = set(PARSER_RE.findall(text))
    names |= _loop_parsers(text)
    return names or None


def _loop_parsers(text: str) -> set[str]:
    """Команды, зарегистрированные в цикле.

    Поддерживаются как перебор имён (`for name in ("check", "mask")`), так и
    перебор пар (`for name, help_text in [("show", "..."), ("check", "...")]`).
    """
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return set()
    names: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.For):
            continue
        values: dict[str, set[str]] = {}
        if isinstance(node.target, ast.Name):
            if isinstance(node.iter, (ast.Tuple, ast.List)):
                values[node.target.id] = {
                    item.value for item in node.iter.elts
                    if isinstance(item, ast.Constant)
                    and isinstance(item.value, str)}
        elif isinstance(node.target, (ast.Tuple, ast.List)):
            target_names = [item.id if isinstance(item, ast.Name) else None
                            for item in node.target.elts]
            if (all(target_names)
                    and isinstance(node.iter, (ast.Tuple, ast.List))):
                for row in node.iter.elts:
                    if not isinstance(row, (ast.Tuple, ast.List)):
                        continue
                    if len(row.elts) != len(target_names):
                        continue
                    for name, item in zip(target_names, row.elts):
                        if (isinstance(item, ast.Constant)
                                and isinstance(item.value, str)):
                            values.setdefault(name, set()).add(item.value)
        if not values:
            continue
        for call in ast.walk(node):
            if not (isinstance(call, ast.Call)
                    and isinstance(call.func, ast.Attribute)
                    and call.func.attr == "add_parser"
                    and call.args
                    and isinstance(call.args[0], ast.Name)):
                continue
            names.update(values.get(call.args[0].id, set()))
    return names


def _command_problems(root: Path, rel: str, text: str) -> list[str]:
    issues: list[str] = []
    for match in SCRIPT_RE.finditer(text):
        raw, first, second = match.group(1), match.group(2), match.group(3)
        script = raw.replace("\\", "/")
        if script.startswith("/") or ":" in script or not (
                script.startswith(("tools/", "scripts/", "tests/"))):
            continue
        target = root / script
        if not target.is_file():
            issues.append(f"{rel}: команда ссылается на отсутствующий скрипт {script}")
            continue
        parsers = _source_parsers(target)
        if not parsers or not first:
            continue
        if not _LOOKS_LIKE_COMMAND.match(first):
            continue
        if first not in parsers:
            issues.append(f"{rel}: у {script} нет команды «{first}»")
            continue
        if script == "tools/hub.py" and second and _LOOKS_LIKE_COMMAND.match(second):
            if second not in parsers:
                issues.append(f"{rel}: у {script} нет действия «{first} {second}»")
    return issues


def _file_ref_problems(root: Path, rel: str, text: str) -> list[str]:
    issues: list[str] = []
    for match in FILE_REF_RE.finditer(text):
        raw = match.group(1)
        if BROKEN_REF_CHARS & set(raw):
            continue
        target = raw.replace("\\", "/")
        if not (root / target).is_file():
            issues.append(f"{rel}: ссылка на отсутствующий файл {target}")
    for match in NODE_RE.finditer(text):
        target = match.group(1).replace("\\", "/")
        # `node_modules/...` — файл подпроекта (офис), а не хаба: проверять его
        # наличие от корня хаба нельзя, иначе проверка даёт ложное расхождение.
        if "node_modules/" in target.lower():
            continue
        if not (root / target).is_file():
            issues.append(f"{rel}: ссылка на отсутствующий файл {target}")
    return issues


def _version_problems(root: Path) -> list[str]:
    issues: list[str] = []
    for package, pattern in CHECKED_VERSIONS.items():
        try:
            installed = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            continue  # пакета нет — сверять не с чем, молчим
        except Exception:
            continue
        stated: dict[str, set[str]] = {}
        for path in _doc_paths(root):
            if path.relative_to(root).as_posix() in HISTORICAL:
                continue
            try:
                text = path.read_text(encoding="utf-8-sig", errors="replace")
            except OSError:
                continue
            for match in pattern.finditer(text):
                stated.setdefault(match.group(1), set()).add(
                    path.relative_to(root).as_posix())
        for version, files in sorted(stated.items()):
            if version != installed:
                where = ", ".join(sorted(files)[:3])
                issues.append(
                    f"документация: {package} {version} указан в {where}, "
                    f"а установлен {installed}")
    return issues
