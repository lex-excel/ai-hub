"""Управляемая политика по столбцам: проверка SQL до внешнего вызова.

Правило задаёт владелец в security/column-policy.yaml: он отмечает столбцы,
которые нельзя передавать. Всё неотмеченное разрешено, но только когда политика
включена (enabled: true). Пока выключена — внешние вызовы закрыты: пустой реестр
означает «не настроено», а не «всё можно» (fail-closed).

Разбор SQL — токенизатор, а не регулярные выражения по всему тексту: строки,
комментарии и имена в квадратных скобках не участвуют в поиске ключевых слов,
поэтому имя таблицы нельзя подменить текстом внутри них. Любая неоднозначность
(подзапрос, вторая инструкция, UNION, APPLY) — отказ, а не догадка.

Инструмент ничего не отправляет. Код возврата: 0 — можно, 3 — нельзя.

Использование:
    py -3 -B tools/columnpolicy.py status
    py -3 -B tools/columnpolicy.py check --sql "SELECT inn FROM dbo.clients" --database api_dpcc
    py -3 -B tools/columnpolicy.py mask  --sql "SELECT company_name, inn FROM dbo.clients"
    py -3 -B tools/columnpolicy.py tables
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
POLICY = HUB / "security" / "column-policy.yaml"

ENTRY_KEYS = {"database", "table", "note", "secret_columns", "substitutes"}
BANNED_KEYWORDS = {
    "UNION", "JOIN", "APPLY", "EXISTS", "HAVING", "EXCEPT", "INTERSECT",
    "INSERT", "UPDATE", "DELETE", "DROP", "ALTER", "EXEC", "EXECUTE",
    "CREATE", "MERGE", "TRUNCATE", "DECLARE", "SET", "OPENROWSET", "OPENQUERY",
}


def _is_word_char(char: str) -> bool:
    return char.isalnum() or char in "_$#@"


class PolicyError(RuntimeError):
    """Политику нельзя прочитать или разобрать."""


# ---------------------------------------------------------------- реестр

def _split_list(value: str) -> list[str]:
    value = value.strip()
    if not (value.startswith("[") and value.endswith("]")):
        return []
    return [item.strip().strip('"').strip("'") for item in value[1:-1].split(",") if item.strip()]


def load_policy(path: Path = POLICY) -> dict:
    """Читает column-policy.yaml минимальным разбором без PyYAML."""
    if not path.is_file():
        raise PolicyError(f"не найден файл политики: {path}")

    policy: dict = {"version": 1, "enabled": False, "mode": "explicit-deny", "tables": []}
    in_tables = False
    current: dict | None = None
    nested_key: str | None = None
    entry_indent: int | None = None

    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip(" "))
        text = line.strip()

        if indent == 0:
            in_tables = False
            current = None
            nested_key = None
            entry_indent = None
            if ":" not in text:
                continue
            key, value = text.split(":", 1)
            key, value = key.strip(), value.strip()
            if key == "tables":
                if value == "[]":
                    policy["tables"] = []
                else:
                    in_tables = True
                continue
            if key == "enabled":
                policy["enabled"] = value.lower() == "true"
            elif key == "mode":
                policy["mode"] = value.strip('"').strip("'")
            elif key == "version":
                try:
                    policy["version"] = int(value)
                except ValueError:
                    pass
            continue

        if not in_tables:
            continue

        if text.startswith("- ") and (entry_indent is None or indent == entry_indent):
            entry_indent = indent
            current = {}
            policy["tables"].append(current)
            nested_key = None
            text = text[2:]
            if ":" in text:
                key, value = text.split(":", 1)
                key, value = key.strip(), value.strip()
                if key not in ENTRY_KEYS:
                    raise PolicyError(f"неизвестное поле записи таблицы: {key!r}")
                current[key] = value.strip('"').strip("'")
            continue

        if current is not None and nested_key == "secret_columns" \
                and entry_indent is not None and indent == entry_indent + 4 and text.startswith("- "):
            current["secret_columns"].append(text[2:].strip().strip('"').strip("'"))
            continue

        if current is not None and entry_indent is not None and indent > entry_indent + 4:
            raise PolicyError(f"неожиданный отступ в записи таблицы: {indent} пробелов")

        if current is None or entry_indent is None or ":" not in text:
            continue

        key, value = text.split(":", 1)
        key, value = key.strip(), value.strip()

        if indent == entry_indent + 4 and nested_key == "substitutes":
            current[nested_key][key] = value.strip('"').strip("'")
        elif indent == entry_indent + 4 and nested_key == "secret_columns" and text.startswith("- "):
            current["secret_columns"].append(text[2:].strip().strip('"').strip("'"))
        elif indent == entry_indent + 2:
            nested_key = None
            if key not in ENTRY_KEYS:
                raise PolicyError(f"неизвестное поле записи таблицы: {key!r}")
            if key in ("secret_columns", "substitutes"):
                if value == "":
                    current[key] = {} if key == "substitutes" else []
                    nested_key = key
                    if key == "secret_columns":
                        current["_secret_block"] = True
                elif value.startswith("["):
                    if key == "secret_columns":
                        current[key] = _split_list(value)
                    else:
                        current[key] = {item: "" for item in _split_list(value)}
                else:
                    raise PolicyError(f"{key} должен быть списком или отображением")
                continue
            current[key] = value.strip('"').strip("'")
        elif indent > entry_indent + 4:
            raise PolicyError(f"неожиданный отступ в записи таблицы: {indent} пробелов")

    if policy["mode"] != "explicit-deny":
        raise PolicyError(f"неизвестный режим политики: {policy['mode']!r}")
    _validate(policy)
    return policy


def _validate(policy: dict) -> None:
    """Опечатка в реестре не должна молча открывать данные."""
    for entry in policy["tables"]:
        name = entry.get("table")
        if not isinstance(name, str) or not name.strip():
            raise PolicyError("у записи таблицы нет поля table")
        if not isinstance(entry.get("database"), str) or not entry["database"].strip():
            raise PolicyError(f"{name}: нет поля database")
        if "secret_columns" not in entry:
            raise PolicyError(f"{name}: нет поля secret_columns (пустой список — явно [])")
        columns = entry["secret_columns"]
        if not isinstance(columns, list) or any(not str(column).strip() for column in columns):
            raise PolicyError(f"{name}: secret_columns должен быть списком имён")
        block = entry.pop("_secret_block", False)
        if block and not columns:
            raise PolicyError(f"{name}: пустой список секретов задайте явно: secret_columns: []")
        substitutes = entry.get("substitutes", {})
        if not isinstance(substitutes, dict) or any(not str(value).strip() for value in substitutes.values()):
            raise PolicyError(f"{name}: substitutes должен быть отображением столбец -> подстановка")


def find_table(policy: dict, table: str, database: str | None) -> dict | None:
    """Ищет запись реестра по полному имени, имени со схемой или короткому имени."""
    wanted = _plain(table).strip().lower()
    short = wanted.split(".")[-1]
    for entry in policy.get("tables", []):
        name = _plain(str(entry.get("table", ""))).strip().lower()
        entry_db = str(entry.get("database", "")).strip()
        if database and entry_db and entry_db.lower() != database.lower():
            continue
        if name == wanted or name.split(".")[-1] == short:
            return entry
    return None


def _plain(name: str) -> str:
    return name.replace("[", "").replace("]", "").replace('"', "")


# ---------------------------------------------------------------- токенизатор

def tokenize(sql: str) -> list[dict]:
    """Токены SQL: ident, bracket, string, comment, punct, number, ws."""
    tokens: list[dict] = []
    index, length = 0, len(sql)
    while index < length:
        start = index
        char = sql[index]

        if char in " \t\r\n":
            index += 1
            while index < length and sql[index] in " \t\r\n":
                index += 1
            tokens.append({"kind": "ws", "text": sql[start:index], "start": start, "end": index})
            continue

        if sql.startswith("--", index):
            end = sql.find("\n", index)
            index = length if end < 0 else end
            tokens.append({"kind": "comment", "text": sql[start:index], "start": start, "end": index})
            continue

        if sql.startswith("/*", index):
            depth, index = 1, index + 2
            while index < length and depth:
                if sql.startswith("/*", index):
                    depth += 1
                    index += 2
                elif sql.startswith("*/", index):
                    depth -= 1
                    index += 2
                else:
                    index += 1
            tokens.append({"kind": "comment", "text": sql[start:index], "start": start, "end": index})
            continue

        if char == "'":
            index += 1
            while index < length:
                if sql[index] == "'":
                    if index + 1 < length and sql[index + 1] == "'":
                        index += 2
                        continue
                    index += 1
                    break
                index += 1
            tokens.append({"kind": "string", "text": sql[start:index], "start": start, "end": index})
            continue

        if char == "[":
            index += 1
            while index < length:
                if sql[index] == "]":
                    if index + 1 < length and sql[index + 1] == "]":
                        index += 2
                        continue
                    index += 1
                    break
                index += 1
            tokens.append({"kind": "bracket", "text": sql[start:index], "start": start, "end": index})
            continue

        if char == '"':
            index += 1
            while index < length and sql[index] != '"':
                index += 1
            index = min(index + 1, length)
            tokens.append({"kind": "bracket", "text": sql[start:index], "start": start, "end": index})
            continue

        if char.isalpha() or char in "_$#@":
            index += 1
            while index < length and _is_word_char(sql[index]):
                index += 1
            tokens.append({"kind": "ident", "text": sql[start:index], "start": start, "end": index})
            continue

        if char.isdigit():
            index += 1
            while index < length and (sql[index].isdigit() or sql[index] == "."):
                index += 1
            tokens.append({"kind": "number", "text": sql[start:index], "start": start, "end": index})
            continue

        index += 1
        tokens.append({"kind": "punct", "text": char, "start": start, "end": index})
    return tokens


def _meaningful(tokens: list[dict]) -> list[dict]:
    return [token for token in tokens if token["kind"] not in ("ws", "comment")]


def _structure(tokens: list[dict]) -> str:
    parts = []
    for token in tokens:
        if token["kind"] == "string":
            parts.append("''")
        elif token["kind"] == "comment":
            parts.append(" ")
        else:
            parts.append(token["text"])
    return "".join(parts)


def _ident_name(token: dict) -> str:
    """Имя идентификатора без кавычек/скобок, последняя часть через точку."""
    text = token["text"]
    if token["kind"] == "bracket":
        text = text[1:-1] if text.endswith("]") else text[1:]
        return text.replace("]]", "]").split(".")[-1].lower()
    return text.split(".")[-1].lower()


def _is_keyword(token: dict, *words: str) -> bool:
    return token["kind"] == "ident" and token["text"].upper() in words


def _tail_identifiers(tokens: list[dict]) -> list[str]:
    """Имена после таблицы, кроме содержимого подсказок WITH (...)."""
    names: list[str] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token["kind"] == "ident" and token["text"].upper() == "WITH" \
                and index + 1 < len(tokens) and tokens[index + 1]["kind"] == "punct" \
                and tokens[index + 1]["text"] == "(":
            depth, index = 0, index + 1
            while index < len(tokens):
                item = tokens[index]
                if item["kind"] == "punct" and item["text"] in ("(", "["):
                    depth += 1
                elif item["kind"] == "punct" and item["text"] in (")", "]"):
                    depth -= 1
                index += 1
                if depth == 0:
                    break
            continue
        if token["kind"] in ("ident", "bracket"):
            names.append(_ident_name(token))
        index += 1
    return names


def _table_after(tokens: list[dict], position: int) -> tuple[str | None, int]:
    """Склеивает dbo.clients / [dbo].[clients] в имя таблицы.

    Возвращает (имя, индекс следующего значимого токена). Части имени соединяются
    только точкой, поэтому алиас или WHERE не приклеиваются к таблице.
    """
    meaningful = [token for token in tokens[position:] if token["kind"] not in ("ws", "comment")]
    parts: list[str] = []
    index = 0
    expect_part = True
    while index < len(meaningful):
        token = meaningful[index]
        if expect_part and token["kind"] in ("ident", "bracket"):
            parts.append(_plain(token["text"]))
            index += 1
            expect_part = False
            continue
        if token["kind"] == "punct" and token["text"] == "." and not expect_part:
            parts.append(".")
            index += 1
            expect_part = True
            continue
        if token["kind"] == "punct" and token["text"] == "." and expect_part \
                and parts and parts[-1] == ".":
            # api_dpcc..clients: схема по умолчанию
            parts.append(".")
            index += 1
            continue
        break
    name = "".join(parts).strip(".")
    return (name or None), index


WILDCARD_ITEM_RE = re.compile(r"^(?:(?:TOP\s+\d+|DISTINCT|ALL)\s+)*\*$", re.IGNORECASE)
DOTTED_STAR_RE = re.compile(r'^[\w\[\]"]+\s*\.\s*\*$')


def _split_items(tokens: list[dict]) -> list[list[dict]]:
    """Делит проекцию на элементы верхнего уровня (скобки не считаются)."""
    items: list[list[dict]] = [[]]
    depth = 0
    for token in tokens:
        text = token["text"]
        if token["kind"] == "punct" and text in ("(", "["):
            depth += 1
        elif token["kind"] == "punct" and text in (")", "]"):
            depth = max(0, depth - 1)
        if token["kind"] == "punct" and text == "," and depth == 0:
            items.append([])
            continue
        items[-1].append(token)
    return [item for item in items if item]


def _wildcard(tokens: list[dict], projection: list[dict]) -> bool:
    """* считается маской проекции, кроме COUNT(*) и арифметики (id * 2).

    Снимает модификаторы TOP / PERCENT / DISTINCT / ALL / WITH TIES. Маска —
    это последний токен `*`, перед которым пусто или точка: `*`, `t.*`,
    `[a b].*`, `dbo.clients.*`, `api_dpcc..clients.*`.
    """
    for item in _split_items(projection):
        index = 0
        while index < len(item):
            token = item[index]
            if token["kind"] == "ident" and token["text"].upper() == "TOP":
                index += 1
                if index < len(item) and item[index]["kind"] == "punct" and item[index]["text"] == "(":
                    depth = 0
                    while index < len(item):
                        if item[index]["kind"] == "punct" and item[index]["text"] == "(":
                            depth += 1
                        elif item[index]["kind"] == "punct" and item[index]["text"] == ")":
                            depth -= 1
                        index += 1
                        if depth == 0:
                            break
                elif index < len(item) and item[index]["kind"] == "number":
                    index += 1
                if index < len(item) and item[index]["kind"] == "ident" \
                        and item[index]["text"].upper() == "PERCENT":
                    index += 1
                continue
            if token["kind"] == "ident" and token["text"].upper() in ("DISTINCT", "ALL"):
                index += 1
                continue
            if token["kind"] == "ident" and token["text"].upper() == "WITH" \
                    and index + 1 < len(item) and item[index + 1]["kind"] == "ident" \
                    and item[index + 1]["text"].upper() == "TIES":
                index += 2
                continue
            break
        rest = item[index:]
        if not rest or rest[-1]["kind"] != "punct" or rest[-1]["text"] != "*":
            continue
        if len(rest) == 1:
            return True
        if rest[-2]["kind"] == "punct" and rest[-2]["text"] == ".":
            return True
    return False
    return False


# ---------------------------------------------------------------- проверка

def _prepare(sql: str) -> tuple[list[dict], str | None]:
    tokens = tokenize(sql)
    meaningful = _meaningful(tokens)

    semicolons = [index for index, token in enumerate(meaningful)
                  if token["kind"] == "punct" and token["text"] == ";"]
    if semicolons:
        segments, current = [], []
        for token in meaningful:
            if token["kind"] == "punct" and token["text"] == ";":
                if current:
                    segments.append(current)
                current = []
            else:
                current.append(token)
        if current:
            segments.append(current)
        if len(segments) > 1:
            return tokens, "несколько инструкций в одном запросе не проверяются"

    upper = [token["text"].upper() if token["kind"] == "ident" else "" for token in meaningful]
    for index, word in enumerate(upper):
        if word in BANNED_KEYWORDS:
            return tokens, f"ключевое слово {word} не проверяется: только простой SELECT"
        if word == "WITH":
            following = meaningful[index + 1] if index + 1 < len(meaningful) else None
            hint = following is not None and following["kind"] == "punct" and following["text"] == "("
            ties = following is not None and following["kind"] == "ident" \
                and following["text"].upper() == "TIES"
            if not (hint or ties):
                return tokens, "CTE (WITH ... AS) не проверяется: только простой SELECT"

    selects = [index for index, word in enumerate(upper) if word == "SELECT"]
    if not selects or selects[0] != 0:
        return tokens, "проверяются только простые SELECT с FROM"
    if len(selects) > 1:
        return tokens, "подзапрос не проверяется: перепишите запрос без вложенных выборок"

    froms = [index for index, word in enumerate(upper) if word == "FROM"]
    if not froms:
        return tokens, "в запросе не найдена таблица FROM"
    return tokens, None


def check(sql: str, *, database: str | None = None, policy: dict | None = None) -> dict:
    """Проверяет SQL против политики. Возвращает {allowed, reasons, table}."""
    rules = policy if policy is not None else load_policy()
    result = {"allowed": False, "reasons": [], "table": None, "masked_sql": None}
    reasons: list[str] = result["reasons"]

    if not rules.get("enabled"):
        reasons.append("политика столбцов не включена (enabled: false): внешние вызовы закрыты")
        return result

    tokens, problem = _prepare(sql)
    if problem:
        reasons.append(problem)
        return result

    meaningful = _meaningful(tokens)
    upper = [token["text"].upper() if token["kind"] == "ident" else "" for token in meaningful]
    select_at = upper.index("SELECT")
    from_at = upper.index("FROM")

    projection_tokens = meaningful[select_at + 1:from_at]
    table, consumed = _table_after(meaningful, from_at + 1)
    if not table:
        reasons.append("в запросе не найдена таблица FROM")
        return result
    result["table"] = table

    where_at = upper.index("WHERE") if "WHERE" in upper else None
    from_region = meaningful[from_at + 1:where_at if where_at is not None else len(meaningful)]
    depth = 0
    for token in from_region:
        if token["kind"] == "punct" and token["text"] in ("(", "["):
            depth += 1
        elif token["kind"] == "punct" and token["text"] in (")", "]"):
            depth = max(0, depth - 1)
        elif token["kind"] == "punct" and token["text"] == "," and depth == 0:
            reasons.append("несколько таблиц в FROM (через запятую) не проверяются: только одна таблица")
            return result
    if any(token["kind"] == "ident" and token["text"].upper() == "SELECT" for token in from_region):
        reasons.append("подзапрос в FROM не проверяется: перепишите запрос")
        return result

    entry = find_table(rules, table, None)
    explicit_db = table.split(".")[0] if len(table.split(".")) >= 3 else None
    if entry is not None:
        entry_db = str(entry.get("database", "")).strip()
        if explicit_db and entry_db and explicit_db.lower() != entry_db.lower():
            reasons.append(f"таблица {table} отмечена в базе {entry_db}, а в запросе база {explicit_db}")
            return result
        if database and entry_db and database.lower() != entry_db.lower():
            reasons.append(f"таблица {table} отмечена в базе {entry_db}, а проверка указала {database}")
            return result
    if entry is None:
        result["allowed"] = True
        reasons.append(f"таблица {table} не отмечена в реестре — разрешено явным режимом")
        return result

    secret = {str(column).lower() for column in entry.get("secret_columns", [])}

    if _wildcard(tokens, projection_tokens):
        if secret:
            reasons.append(f"SELECT * по таблице {table} с секретными столбцами: проекцию нельзя проверить")
            return result
        result["allowed"] = True
        reasons.append(f"таблица {table} без секретов — * разрешено")
        return result

    tail_tokens = meaningful[from_at + 1 + consumed:]
    projection_ids = [_ident_name(token) for token in projection_tokens if token["kind"] in ("ident", "bracket")]
    tail_ids = _tail_identifiers(tail_tokens)

    exposed = sorted({name for name in projection_ids if name in secret})
    filtered = sorted({name for name in tail_ids if name in secret})
    if exposed:
        reasons.append(f"секретные столбцы в проекции: {', '.join(exposed)}")
    if filtered:
        reasons.append(f"секретные столбцы в фильтре: {', '.join(filtered)}")
    if exposed or filtered:
        return result

    result["allowed"] = True
    reasons.append(f"таблица {table}: секретных столбцов в запросе нет")
    return result


def mask(sql: str, *, database: str | None = None, policy: dict | None = None) -> dict:
    """Заменяет секретные столбцы в проекции на подстановочные.

    Остальной текст (литералы, комментарии, фильтр) сохраняется как есть.
    Фильтр по секретному столбцу отклоняется: там остаётся само значение.
    """
    rules = policy if policy is not None else load_policy()
    result = {"allowed": False, "reasons": [], "masked_sql": None}
    reasons = result["reasons"]

    if not rules.get("enabled"):
        reasons.append("политика столбцов не включена (enabled: false): маскирование недоступно")
        return result

    tokens, problem = _prepare(sql)
    if problem:
        reasons.append(problem)
        return result

    meaningful = _meaningful(tokens)
    upper = [token["text"].upper() if token["kind"] == "ident" else "" for token in meaningful]
    select_at, from_at = upper.index("SELECT"), upper.index("FROM")
    projection_tokens = meaningful[select_at + 1:from_at]
    table, _consumed = _table_after(meaningful, from_at + 1)
    if not table:
        reasons.append("в запросе не найдена таблица FROM")
        return result

    where_at = upper.index("WHERE") if "WHERE" in upper else None
    from_region = meaningful[from_at + 1:where_at if where_at is not None else len(meaningful)]
    depth = 0
    for token in from_region:
        if token["kind"] == "punct" and token["text"] in ("(", "["):
            depth += 1
        elif token["kind"] == "punct" and token["text"] in (")", "]"):
            depth = max(0, depth - 1)
        elif token["kind"] == "punct" and token["text"] == "," and depth == 0:
            reasons.append("несколько таблиц в FROM (через запятую): маскирование не проверяет их все")
            return result

    entry = find_table(rules, table, None)
    explicit_db = table.split(".")[0] if len(table.split(".")) >= 3 else None
    if entry is not None:
        entry_db = str(entry.get("database", "")).strip()
        if explicit_db and entry_db and explicit_db.lower() != entry_db.lower():
            reasons.append(f"таблица {table} отмечена в базе {entry_db}, а в запросе база {explicit_db}")
            return result
        if database and entry_db and database.lower() != entry_db.lower():
            reasons.append(f"таблица {table} отмечена в базе {entry_db}, а проверка указала {database}")
            return result
    if entry is None:
        result["allowed"] = True
        result["masked_sql"] = sql
        reasons.append(f"таблица {table} не отмечена — маскирование не требуется")
        return result

    secret = {str(column).lower(): str(column) for column in entry.get("secret_columns", [])}
    substitutes = {str(key).lower(): str(value) for key, value in (entry.get("substitutes") or {}).items()}

    if _wildcard(tokens, projection_tokens):
        reasons.append("SELECT * нельзя маскировать: перечислите столбцы явно")
        return result

    where_at = upper.index("WHERE") if "WHERE" in upper else None
    if where_at is not None:
        filtered = sorted({_ident_name(token) for token in meaningful[where_at + 1:]
                           if token["kind"] in ("ident", "bracket") and _ident_name(token) in secret})
        if filtered:
            reasons.append("фильтр по секретному столбцу нельзя маскировать: "
                           + ", ".join(filtered) + "; уберите условие или используйте безопасный столбец")
            return result

    used = {_ident_name(token) for token in projection_tokens
            if token["kind"] in ("ident", "bracket") and _ident_name(token) in secret}
    missing = sorted(name for name in used if name not in substitutes)
    if missing:
        reasons.append("нет подстановочных столбцов для: " + ", ".join(missing))
        return result

    pieces, cursor = [], 0
    for token in projection_tokens:
        if token["kind"] not in ("ident", "bracket"):
            continue
        name = _ident_name(token)
        if name not in secret or name not in substitutes:
            continue
        text = token["text"]
        if token["kind"] == "bracket":
            text = text[1:-1] if text.endswith("]") else text[1:]
            text = text.replace("]]", "]")
        prefix = text[:len(text) - len(text.split(".")[-1])] if "." in text else ""
        pieces.append(sql[cursor:token["start"]])
        pieces.append(prefix + substitutes[name])
        cursor = token["end"]
    pieces.append(sql[cursor:])
    masked = "".join(pieces)

    verdict = check(masked, database=database, policy=rules)
    if not verdict["allowed"]:
        reasons.extend(verdict["reasons"])
        return result

    result["allowed"] = True
    result["masked_sql"] = masked
    reasons.append("секретные столбцы заменены подстановочными")
    return result


def describe(policy: dict) -> dict:
    tables = [{
        "database": entry.get("database"),
        "table": entry.get("table"),
        "secret_columns": entry.get("secret_columns", []),
        "substitutes": entry.get("substitutes", {}),
    } for entry in policy.get("tables", [])]
    return {"enabled": bool(policy.get("enabled")), "mode": policy.get("mode"),
            "tables": tables, "count": len(tables)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Политика по столбцам: проверка SQL")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status", help="состояние политики")
    sub.add_parser("tables", help="список отмеченных таблиц").add_argument("--json", action="store_true")

    for name in ("check", "mask"):
        command = sub.add_parser(name, help=f"{name}: проверка/маскирование SQL")
        command.add_argument("--sql", required=True)
        command.add_argument("--database", default=None)
        command.add_argument("--policy", default=None, help="путь к другому файлу политики")
        command.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)

    try:
        policy = load_policy(Path(args.policy) if getattr(args, "policy", None) else POLICY)
    except PolicyError as error:
        print(json.dumps({"allowed": False, "reasons": [str(error)]}, ensure_ascii=False))
        return 3

    if args.command == "status":
        print(json.dumps(describe(policy), ensure_ascii=False, indent=2))
        return 0

    if args.command == "tables":
        print(json.dumps(describe(policy)["tables"], ensure_ascii=False, indent=2))
        return 0

    action = check if args.command == "check" else mask
    verdict = action(args.sql, database=args.database, policy=policy)
    print(json.dumps(verdict, ensure_ascii=False))
    return 0 if verdict["allowed"] else 3


if __name__ == "__main__":
    sys.exit(main())
