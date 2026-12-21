"""История расходов по задачам для рабочей панели Harness.

Читает только локальные журналы этого компьютера и складывает их в
`storage/spend.json`: по каждой задаче — деньги по API и модели, токены,
сколько процентных пунктов окна Codex израсходовано, даты создания и закрытия.
Сверху — общий свод за 7, 30, 90 дней и за всё время.

Источники:
  deepseek — снимки сессий DSH: ~/.dsh/storages/session_projcache/sessions/*.json;
  codex    — журналы Codex: ~/.codex/sessions/**/rollout-*.jsonl
             и названия сессий из ~/.codex/session_index.jsonl;
  zcode    — журналы ZCode: ~/.zcode/cli/rollout/model-io-*.jsonl.

Привязка сессии к задаче:
  1. storage/session-links.json — явная связь (id сессии → T-XXXX);
  2. номер T-XXXX в названии сессии;
  3. номер T-XXXX в первом сообщении пользователя;
  4. иначе проект — последняя папка рабочего каталога сессии.

Деньги считаются только для API-биллинга по прайсу config/prices.yaml.
Codex и ZCode идут по подписке: для них показываются токены и доля окна.
Ключи и содержимое сообщений не читаются: только заголовки и счётчики.

Запуск:
    py -3 -B tools/spend.py
    py -3 -B tools/spend.py --out storage/spend.json
    py -3 -B tools/spend.py --json --days 90
    py -3 -B tools/spend.py --since 2026-12-11  # не считать сессии старше даты
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB / "tools"))

from budget import MSK  # noqa: E402
from balances import (  # noqa: E402
    card_timestamp,
    closed_dates,
    parse_frontmatter,
    parse_subscriptions,
)
import hubio  # noqa: E402

TASKS_DIR = HUB / "tasks"
JOURNAL_FILE = HUB / "storage" / "journal.jsonl"
LINKS_FILE = HUB / "storage" / "session-links.json"
CACHE_FILE = HUB / "storage" / "spend-cache.json"
PRICES_FILE = HUB / "config" / "prices.yaml"

DSH_SESSIONS = Path.home() / ".dsh" / "storages" / "session_projcache" / "sessions"
CODEX_HOME = Path.home() / ".codex"
ZCODE_HOME = Path.home() / ".zcode" / "cli"

TASK_RE = re.compile(r"\bT-\d{4}\b")

# `resets_at` одного окна Codex приходит с джиттером в секунды. Отметки ближе
# этого считаем одним окном (соседние окна отстоят на дни, так что запас есть).
RESET_MERGE_SECONDS = 120

# Источники и способ оплаты. billing: api — деньги по прайсу, plan — окно подписки.
PROVIDERS = {
    "deepseek-account": {"label": "DeepSeek API", "billing": "api", "currency": "USD"},
    "deepseek": {"label": "DeepSeek API", "billing": "api", "currency": "USD"},
    "codex": {"label": "Codex (подписка)", "billing": "plan", "currency": None},
    "zcode": {"label": "ZCode (подписка)", "billing": "plan", "currency": None},
}

PERIODS = {"1": 1, "7": 7, "30": 30, "90": 90, "all": None}


class Cache:
    """Кэш разобранных журналов: файл перечитывается только при изменении."""

    VERSION = 5

    def __init__(self, path: Path | None, enabled: bool = True):
        self.path = path
        self.enabled = enabled and path is not None
        self.records: dict[str, dict] = {}
        self.seen: set[str] = set()
        if self.enabled and path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                data = {}
            files = data.get("files") if isinstance(data, dict) else None
            if isinstance(files, dict) and data.get("version") == self.VERSION:
                self.records = files

    def get(self, key: str, st) -> tuple[bool, dict | None]:
        self.seen.add(key)
        record = self.records.get(key)
        if not record:
            return False, None
        if record.get("mtime_ns") != st.st_mtime_ns or record.get("size") != st.st_size:
            return False, None
        return True, record.get("entry")

    def put(self, key: str, st, entry) -> None:
        self.seen.add(key)
        self.records[key] = {"mtime_ns": st.st_mtime_ns, "size": st.st_size, "entry": entry}

    def save(self) -> None:
        if not self.enabled:
            return
        keep = {key: value for key, value in self.records.items() if key in self.seen}
        hubio.write_json_atomic(self.path, {"version": self.VERSION, "files": keep})


# ---------------------------------------------------------------- утилиты

def num(value, default=0):
    return int(value) if isinstance(value, (int, float)) and value == value else default


def money(value) -> float | None:
    return round(float(value), 4) if isinstance(value, (int, float)) and value == value else None


def task_id_of(text) -> str | None:
    if not isinstance(text, str):
        return None
    match = TASK_RE.search(text)
    return match.group(0) if match else None


def project_of(cwd) -> str | None:
    if not isinstance(cwd, str) or not cwd.strip():
        return None
    name = re.split(r"[\\/]+", cwd.strip().rstrip("\\/"))[-1]
    return name or None


# Подтверждённые имена рабочих папок, отличающиеся от ID в каталоге.
PROJECT_FOLDER_ALIASES = {}


def entry_project(entry: dict, cards: dict) -> str:
    """Карточка определяет проект; рабочая папка — резервный признак."""
    card = cards.get(entry.get("task") or "") or {}
    name = str(card.get("project") or "").strip()
    if name:
        return name.casefold()
    folder = str(entry.get("project") or "").strip().casefold()
    return PROJECT_FOLDER_ALIASES.get(folder, folder) or "без проекта"


def task_from_cwd(cwd) -> str | None:
    """Номер задачи из рабочего каталога вида ...\\contour\\T-0090\\run2-review."""
    if not isinstance(cwd, str):
        return None
    match = re.search(r"[\\/](T-\d{4})(?:[\\/]|$)", cwd)
    return match.group(1) if match else None


def epoch_of(value) -> int | None:
    """Секунды из ISO-строки, миллисекунд или секунд."""
    if isinstance(value, (int, float)) and value > 0:
        return int(value / 1000) if value > 1e11 else int(value)
    if isinstance(value, str) and value.strip():
        text = value.strip().replace("Z", "+00:00")
        try:
            moment = datetime.fromisoformat(text)
        except ValueError:
            return None
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return int(moment.timestamp())
    return None


def provider_info(name: str | None) -> dict:
    key = (name or "").strip().lower()
    if key in PROVIDERS:
        return dict(PROVIDERS[key], id=key)
    if key.startswith("deepseek"):
        return dict(PROVIDERS["deepseek-account"], id="deepseek-account")
    label = name or "неизвестный API"
    return {"id": key or "unknown", "label": label, "billing": "other", "currency": None}


# ---------------------------------------------------------------- прайс

def load_prices(path: Path = PRICES_FILE) -> dict:
    """Прайс {model: {input, cache_read, output, currency}} из config/prices.yaml."""
    prices: dict[str, dict] = {}
    if not path.is_file():
        return prices
    for item in parse_subscriptions(path.read_text(encoding="utf-8")):
        model = (item.get("model") or "").strip().lower()
        if not model:
            continue
        try:
            prices[model] = {
                "input": float(item.get("input") or 0),
                "cache_read": float(item.get("cache_read") or 0),
                "output": float(item.get("output") or 0),
                "currency": item.get("currency") or "USD",
            }
        except ValueError:
            continue
    return prices


def price_key(model: str | None) -> str:
    return (model or "").strip().lower().replace(":", "").replace("@", "")


def cost_of(tokens_in: int, cache_read: int, tokens_out: int, model, prices: dict) -> float | None:
    """Стоимость в валюте прайса; None, если модели нет в прайсе."""
    if not model:
        return None
    table = prices.get(price_key(model))
    if not table:
        for key, value in prices.items():
            if key in price_key(model):
                table = value
                break
    if not table:
        return None
    total = (tokens_in / 1e6) * table["input"] \
        + (cache_read / 1e6) * table["cache_read"] \
        + (tokens_out / 1e6) * table["output"]
    return money(total)


# ---------------------------------------------------------------- задачи

def task_cards(tasks_dir: Path = TASKS_DIR, journal: Path = JOURNAL_FILE) -> dict:
    """Метаданные карточек: заголовок, проект, статус, создание и закрытие."""
    cards: dict[str, dict] = {}
    if not tasks_dir.is_dir():
        return cards
    closed = closed_dates(journal)
    for path in tasks_dir.glob("T-*.md"):
        try:
            meta = parse_frontmatter(path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        task = meta.get("id")
        if not task:
            continue
        created = card_timestamp(meta.get("created", ""))
        shut = (closed.get(task) or {}).get("ts")
        if shut is None:
            shut = panel_closed_from_body(meta, path)
        card = {
            "id": task,
            "title": meta.get("title", ""),
            "project": meta.get("project", ""),
            "status": meta.get("status", ""),
            "assignee": meta.get("assignee", ""),
            "created": meta.get("created", ""),
            "created_ts": created,
            "closed_ts": shut,
            "path": f"tasks/{path.name}",
        }
        cards[task] = card
    return cards


def panel_closed_from_body(meta: dict, path: Path) -> int | None:
    """Запасной путь: дата закрытия из строки «История», если журнала нет."""
    if meta.get("status") not in ("COMPLETED", "CANCELLED", "FAILED"):
        return None
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    latest = None
    for line in text.splitlines():
        if "— завершена" in line or "— отменена" in line:
            match = re.search(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2})", line)
            if match:
                latest = card_timestamp(match.group(1))
    return latest


# ---------------------------------------------------------------- связи

def load_links(path: Path = LINKS_FILE) -> dict:
    """Явные связи сессий с задачами: {session id: T-XXXX}."""
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    items = data.get("sessions") if isinstance(data, dict) else None
    if not isinstance(items, dict):
        items = data if isinstance(data, dict) else {}
    links = {}
    for key, value in items.items():
        task = task_id_of(str(value))
        if task:
            links[str(key).strip()] = task
    return links


def links_from_journal(journal: Path = JOURNAL_FILE) -> dict:
    """Связи из журнала команд: сессия, которая правила карточку, — её задача.

    Каждое изменение карточки через hub.py несёт DSH_SESSION_ID, поэтому связь
    появляется сама: берём задачу, к которой сессия обращалась чаще всего.
    """
    if not journal.is_file():
        return {}
    counts: dict[str, dict[str, list]] = {}
    for index, line in enumerate(journal.read_text(encoding="utf-8", errors="replace").splitlines()):
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        session = str(record.get("session") or "").strip()
        task = str(record.get("task") or "").strip()
        if not session or not task.startswith("T-"):
            continue
        per_task = counts.setdefault(session, {})
        bucket = per_task.setdefault(task, [0, index])
        bucket[0] += 1
    links = {}
    for session, tasks in counts.items():
        best = max(tasks.items(), key=lambda item: (item[1][0], -item[1][1]))
        links[session] = best[0]
    return links


def link_for(entry_id: str, links: dict) -> str | None:
    if not entry_id:
        return None
    candidates = [entry_id, entry_id.removeprefix("session-"), f"session-{entry_id}"]
    for key in candidates:
        if key in links:
            return links[key]
    return None


# ---------------------------------------------------------------- DSH

def parse_dsh_snapshot(raw, session_id: str, mtime: int) -> dict | None:
    """Сессия DSH из снимка session_projcache: токены, модель, название, каталог."""
    record = raw.get("record") if isinstance(raw, dict) else None
    if not isinstance(record, dict):
        return None
    rows = record.get("rows") if isinstance(record.get("rows"), dict) else {}

    def val(name):
        cell = rows.get(name)
        return cell.get("val") if isinstance(cell, dict) else None

    usage = ((val("tokenUsage") or {}).get("totals")) or {}
    tokens_in = num(usage.get("uncachedInputTokens"))
    cache_read = num(usage.get("cacheReadTokens"))
    tokens_out = num(usage.get("outputTokens"))
    if tokens_in + cache_read + tokens_out <= 0:
        return None

    selection = (val("modelSelection") or {}).get("lastUsed") or {}
    provider = provider_info(selection.get("provider") or "deepseek-account")
    model = selection.get("model")
    identity = record.get("identity") if isinstance(record.get("identity"), dict) else {}
    title = val("title")
    first = (((val("titleInput") or {}).get("first")) or {}).get("text")
    if not first:
        turns = ((val("turnOutline") or {}).get("turns")) or []
        first = turns[0].get("prompt") if turns and isinstance(turns[0], dict) else None

    task = task_id_of(title) or task_id_of(first) or task_from_cwd(identity.get("cwd"))
    created = epoch_of(identity.get("createdAt")) or mtime
    entry = {
        "id": session_id,
        "source": "dsh",
        "api": provider["id"],
        "billing": provider["billing"],
        "label": provider["label"],
        "model": model,
        "task": task,
        "project": project_of(identity.get("cwd")),
        "start": created,
        "at": mtime,
        "tokens_in": tokens_in,
        "cache_read": cache_read,
        "tokens_out": tokens_out,
        "money": None,
        "currency": provider["currency"],
    }
    return entry


def collect_dsh(directory: Path, cutoff: int, cache: Cache) -> list[dict]:
    if not directory.is_dir():
        return []
    entries = []
    for path in directory.glob("*.json"):
        try:
            st = path.stat()
        except OSError:
            continue
        mtime = int(st.st_mtime)
        if mtime < cutoff:
            continue
        key = str(path)
        hit, entry = cache.get(key, st)
        if not hit:
            name = path.stem
            session_id = name[8:] if name.startswith("session-") else name
            try:
                raw = json.loads(path.read_text(encoding="utf-8", errors="replace"))
            except (OSError, json.JSONDecodeError):
                entry = None
            else:
                entry = parse_dsh_snapshot(raw, session_id, mtime)
            cache.put(key, st, entry)
        if entry:
            entries.append(entry)
    return entries


# ---------------------------------------------------------------- Codex

def window_key(window) -> str | None:
    if not isinstance(window, dict):
        return None
    minutes = window.get("window_minutes")
    if minutes == 300:
        return "five"
    if minutes == 10080:
        return "week"
    return None


def used_percent(window) -> float | None:
    value = window.get("used_percent") if isinstance(window, dict) else None
    return float(value) if isinstance(value, (int, float)) else None


def reset_stamp(window) -> int | None:
    value = window.get("resets_at") if isinstance(window, dict) else None
    return epoch_of(value)


def window_consumption(marks: list[dict]) -> dict:
    """Сколько процентных пунктов окна израсходовала сессия.

    Дельты положительных приращений между соседними отметками; смена resets_at
    считается новым окном, поэтому падение процента не даёт минуса.
    """
    result = {"five": 0.0, "week": 0.0, "five_now": None, "week_now": None,
              "five_reset": None, "week_reset": None, "week_comparable": False}
    for key, name in (("five", "five"), ("week", "week")):
        previous = None
        previous_reset = None
        total = 0.0
        for mark in marks:
            value = mark.get(f"{name}_used")
            if value is None:
                continue
            reset = mark.get(f"{name}_reset")
            if previous is not None and (reset is None or previous_reset is None or reset == previous_reset):
                if name == "week":
                    result["week_comparable"] = True
                if value >= previous:
                    total += value - previous
            previous = value
            previous_reset = reset if reset is not None else previous_reset
            result[f"{name}_now"] = value
            result[f"{name}_reset"] = reset
        result[key] = round(total, 1)
    return result


def codex_title(path: Path, titles: dict) -> str | None:
    match = re.search(r"-([0-9a-f-]{36})\.jsonl$", path.name)
    return titles.get(match.group(1)) if match else None


def load_codex_titles(home: Path) -> dict:
    titles = {}
    index = home / "session_index.jsonl"
    if not index.is_file():
        return titles
    for line in index.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if record.get("id") and record.get("thread_name"):
            titles[str(record["id"])] = str(record["thread_name"])
    return titles


def parse_codex_rollout(text: str, path: Path, mtime: int, titles: dict) -> dict | None:
    """Сессия Codex: итоговые токены, модель, первое сообщение и окна лимита."""
    meta = {}
    first_message = None
    task_message = None
    model = None
    total_in = total_cached = total_out = 0
    marks = []
    for line in text.splitlines():
        if not line.strip():
            continue
        if '"session_meta"' in line and not meta:
            try:
                payload = json.loads(line).get("payload") or {}
            except json.JSONDecodeError:
                continue
            meta = {
                "thread": payload.get("id"),
                "cwd": payload.get("cwd"),
                "started": epoch_of(payload.get("timestamp")),
            }
            continue
        if (first_message is None or task_message is None) and ('user_message' in line or 'UserMessage' in line or '"role"' in line):
            text = codex_user_prompt(line)
            if text:
                if task_message is None and task_id_of(text):
                    task_message = text
                if first_message is None:
                    first_message = text
        if '"model"' in line:
            match = re.search(r'"model"\s*:\s*"([^"]+)"', line)
            if match:
                model = match.group(1)
        if 'total_token_usage' not in line:
            continue
        try:
            payload = json.loads(line).get("payload") or {}
        except json.JSONDecodeError:
            continue
        usage = (payload.get("info") or {}).get("total_token_usage") or {}
        total_in = num(usage.get("input_tokens"), total_in)
        total_cached = num(usage.get("cached_input_tokens"), total_cached)
        total_out = num(usage.get("output_tokens"), total_out)
        limits = payload.get("rate_limits") or {}
        mark = {
            "five_used": used_percent(limits.get("primary")),
            "five_reset": reset_stamp(limits.get("primary")),
            "week_used": used_percent(limits.get("secondary")),
            "week_reset": reset_stamp(limits.get("secondary")),
        }
        if mark["five_used"] is not None or mark["week_used"] is not None:
            marks.append(mark)

    if total_in + total_out <= 0:
        return None
    thread = meta.get("thread")
    session_title = titles.get(thread) if thread else None
    prompt_text = task_message or first_message
    windows = window_consumption(marks)
    # Уровень каждого недельного окна: окно обнуляется, поэтому «сколько
    # потрачено за окно» — это максимальный процент, а не сумма приращений.
    levels: dict[int, float] = {}
    for mark in marks:
        value = mark.get("week_used")
        reset = mark.get("week_reset")
        if value is None or reset is None:
            continue
        if reset not in levels or value > levels[reset]:
            levels[reset] = value
    return {
        "id": thread or path.name,
        "source": "codex",
        "api": "codex",
        "billing": "plan",
        "label": PROVIDERS["codex"]["label"],
        "model": model,
        "task": task_id_of(session_title) or task_id_of(prompt_text) or task_from_cwd(meta.get("cwd")),
        "project": project_of(meta.get("cwd")),
        "start": meta.get("started") or mtime,
        "at": mtime,
        "tokens_in": total_in,
        "cache_read": total_cached,
        "tokens_out": total_out,
        "money": None,
        "currency": None,
        "codex_5h": windows["five"],
        "codex_week": windows["week"],
        "codex_5h_now": windows["five_now"],
        "codex_week_now": windows["week_now"],
        "codex_week_missing": not windows["week_comparable"],
        "codex_windows": [
            {"reset": reset, "used_percent": round(value, 1)}
            for reset, value in sorted(levels.items())
        ],
    }


def codex_user_prompt(line: str) -> str | None:
    """Сообщение пользователя из строки rollout Codex.

    Настоящий ввод приходит событием `user_message` или `item_completed` с
    UserMessage; role=user встречается и у служебных инструкций (AGENTS.md),
    поэтому такие сообщения отбрасываем.
    """
    try:
        record = json.loads(line)
    except json.JSONDecodeError:
        return None
    payload = record.get("payload") or {}
    kind = payload.get("type")
    if kind == "user_message":
        return clean_prompt(str(payload.get("message") or "")) or None
    if kind == "item_completed":
        item = payload.get("item") or {}
        if item.get("type") != "UserMessage":
            return None
        return clean_prompt(content_text(item.get("content"))) or None
    if payload.get("role") != "user":
        return None
    text = clean_prompt(content_text(payload.get("content")))
    if not text or instruction_like(text):
        return None
    return text


def content_text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                parts.append(part["text"])
        return " ".join(parts)
    return ""


def instruction_like(text: str) -> bool:
    head = text.lstrip()[:40].lower()
    return head.startswith(("#", "<", "you are", "the following is"))


def clean_prompt(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def collect_codex(home: Path, cutoff: int, titles: dict, cache: Cache) -> list[dict]:
    sessions = home / "sessions"
    if not sessions.is_dir():
        return []
    entries = []
    for path in sessions.rglob("rollout-*.jsonl"):
        try:
            st = path.stat()
        except OSError:
            continue
        mtime = int(st.st_mtime)
        if mtime < cutoff:
            continue
        key = str(path)
        hit, entry = cache.get(key, st)
        if not hit:
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                entry = None
            else:
                entry = parse_codex_rollout(text, path, mtime, titles)
            cache.put(key, st, entry)
        if entry:
            entries.append(entry)
    return entries


# ---------------------------------------------------------------- ZCode

def collect_zcode(home: Path, cutoff: int, cache: Cache) -> list[dict]:
    """Сессии ZCode: один файл — одна сессия, каждая строка — запрос с usage."""
    directory = home / "rollout"
    if not directory.is_dir():
        return []
    entries = []
    for path in directory.glob("model-io-*.jsonl"):
        try:
            st = path.stat()
        except OSError:
            continue
        mtime = int(st.st_mtime)
        if mtime < cutoff:
            continue
        key = str(path)
        hit, entry = cache.get(key, st)
        if not hit:
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                entry = None
            else:
                entry = parse_zcode_session(text, path, mtime)
            cache.put(key, st, entry)
        if entry:
            entries.append(entry)
    return entries


def parse_zcode_session(text: str, path: Path, mtime: int) -> dict | None:
    tokens_in = cache_read = tokens_out = 0
    model = None
    title = None
    session_id = None
    started = None
    for line in text.splitlines():
        if '"usage"' not in line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        model = model or (record.get("model") or {}).get("modelId")
        started = started or epoch_of(record.get("completedAt"))
        headers = ((record.get("request") or {}).get("headers")) or {}
        session_id = session_id or headers.get("x-session-id")
        usage = record.get("usage") or {}
        tokens_in += num(usage.get("input_tokens"))
        cache_read += num(usage.get("cache_read_input_tokens"))
        tokens_out += num(usage.get("output_tokens"))
        if title is None:
            title = zcode_first_message(record)
    if tokens_in + cache_read + tokens_out <= 0:
        return None
    return {
        "id": session_id or path.stem,
        "source": "zcode",
        "api": "zcode",
        "billing": "plan",
        "label": PROVIDERS["zcode"]["label"],
        "model": model,
        "task": task_id_of(title),
        "project": None,
        "start": started or mtime,
        "at": mtime,
        "tokens_in": tokens_in,
        "cache_read": cache_read,
        "tokens_out": tokens_out,
        "money": None,
        "currency": None,
    }


def zcode_first_message(record: dict) -> str | None:
    messages = (((record.get("request") or {}).get("body")) or {}).get("messages")
    if not isinstance(messages, list):
        return None
    for message in messages:
        if not isinstance(message, dict) or message.get("role") != "user":
            continue
        content = message.get("content")
        text = content if isinstance(content, str) else ""
        if isinstance(content, list):
            text = " ".join(part.get("text", "") for part in content
                            if isinstance(part, dict) and isinstance(part.get("text"), str))
        text = re.sub(r"<system-reminder>.*?</system-reminder>", " ", text, flags=re.S)
        text = clean_prompt(text)
        if text:
            return text
    return None


# ---------------------------------------------------------------- свод

def entry_tokens(entry: dict) -> int:
    return entry["tokens_in"] + entry["cache_read"] + entry["tokens_out"]


def empty_bucket() -> dict:
    return {"money": {}, "tokens_in": 0, "cache_read": 0, "tokens_out": 0,
            "sessions": 0, "tasks": set(), "codex_5h": 0.0, "codex_week": 0.0,
            "by_day": {}}


def add_entry(bucket: dict, entry: dict) -> None:
    amount = entry.get("money")
    if isinstance(amount, (int, float)):
        currency = entry.get("currency") or "USD"
        bucket["money"][currency] = round(bucket["money"].get(currency, 0) + amount, 4)
    bucket["tokens_in"] += entry["tokens_in"]
    bucket["cache_read"] += entry["cache_read"]
    bucket["tokens_out"] += entry["tokens_out"]
    bucket["sessions"] += 1
    if entry.get("unpriced"):
        bucket["unknown_price"] = bucket.get("unknown_price", 0) + 1
    if entry.get("source") == "codex" and entry.get("billing") == "plan" and entry.get("codex_week_missing"):
        bucket["missing_week"] = bucket.get("missing_week", 0) + 1
    if entry.get("task"):
        bucket["tasks"].add(entry["task"])
    if entry.get("codex_5h"):
        bucket["codex_5h"] = round(bucket["codex_5h"] + entry["codex_5h"], 1)
    if entry.get("codex_week"):
        bucket["codex_week"] = round(bucket["codex_week"] + entry["codex_week"], 1)


def add_day_entry(bucket: dict, entry: dict, day: str) -> None:
    """Записать трату и её вклад в дату: панель считает рубли по курсу дня."""
    days = bucket.setdefault("by_day", {})
    day_bucket = days.setdefault(day, {
        "money": {}, "sessions": 0, "codex_5h": 0.0, "codex_week": 0.0,
    })
    amount = entry.get("money")
    if isinstance(amount, (int, float)):
        currency = entry.get("currency") or "USD"
        day_bucket["money"][currency] = round(
            day_bucket["money"].get(currency, 0) + amount, 4)
    day_bucket["sessions"] += 1
    if entry.get("codex_5h"):
        day_bucket["codex_5h"] = round(day_bucket["codex_5h"] + entry["codex_5h"], 1)
    if entry.get("codex_week"):
        day_bucket["codex_week"] = round(day_bucket["codex_week"] + entry["codex_week"], 1)


def add_dated(bucket: dict, entry: dict, day: str) -> None:
    add_entry(bucket, entry)
    add_day_entry(bucket, entry, day)


def finish_bucket(bucket: dict) -> dict:
    days = bucket.pop("by_day", None) or {}
    result = {
        "money": bucket["money"],
        "tokens_in": bucket["tokens_in"],
        "cache_read": bucket["cache_read"],
        "tokens_out": bucket["tokens_out"],
        "sessions": bucket["sessions"],
        "tasks": len(bucket["tasks"]),
        "codex_5h": bucket["codex_5h"],
        "codex_week": bucket["codex_week"],
        "estimate_gaps": {"unknown_price": bucket.get("unknown_price", 0),
                          "missing_week": bucket.get("missing_week", 0)},
    }
    if days:
        result["by_day"] = [
            {"day": day, **row}
            for day, row in sorted(days.items())
            if row.get("money") or row.get("sessions")
        ]
    return result


def api_model_key(entry: dict) -> str:
    return f"{entry['api']}|{entry.get('model') or '—'}"


def aggregate_entries(entries: list[dict], cards: dict) -> dict:
    """Общий свод: по API и моделям, по проектам, по статусам, по дням, по задачам."""
    by_api: dict[str, dict] = {}
    by_project: dict[str, dict] = {}
    by_status: dict[str, dict] = {}
    by_day: dict[str, dict] = {}
    by_task: dict[str, dict] = {}
    totals = empty_bucket()

    for entry in entries:
        day = datetime.fromtimestamp(entry["at"], MSK).date().isoformat()
        add_entry(totals, entry)
        key = api_model_key(entry)
        bucket = by_api.setdefault(key, {
            "api": entry["api"], "label": entry["label"], "billing": entry["billing"],
            "model": entry.get("model"), "currency": entry.get("currency"),
            **empty_bucket(),
        })
        add_dated(bucket, entry, day)
        project = entry_project(entry, cards)
        add_dated(by_project.setdefault(project, {"project": project, **empty_bucket()}),
                  entry, day)
        status = (cards.get(entry.get("task") or "", {}).get("status")) or "без задачи"
        add_dated(by_status.setdefault(status, {"status": status, **empty_bucket()}), entry, day)
        day_bucket = by_day.setdefault(day, {"day": day, "unpriced_sessions": 0, **empty_bucket()})
        add_entry(day_bucket, entry)
        day_bucket["unpriced_sessions"] += bool(entry.get("unpriced"))
        if entry.get("task"):
            add_dated(by_task.setdefault(entry["task"], {"task": entry["task"], **empty_bucket()}),
                      entry, day)

    def sort_bucket(items):
        return sorted(items, key=lambda item: (
            -sum(item["money"].values()), -(item["tokens_in"] + item["cache_read"] + item["tokens_out"])))

    by_api_rows = []
    for item in sort_bucket(by_api.values()):
        row = {key: item[key] for key in ("api", "label", "billing", "model", "currency")}
        row.update(finish_bucket(item))
        by_api_rows.append(row)

    by_project_rows = []
    for item in sort_bucket(by_project.values()):
        row = {"project": item["project"]}
        row.update(finish_bucket(item))
        by_project_rows.append(row)

    by_status_rows = []
    for item in sort_bucket(by_status.values()):
        row = {"status": item["status"]}
        row.update(finish_bucket(item))
        by_status_rows.append(row)

    by_task_rows = []
    for item in sort_bucket(by_task.values()):
        card = cards.get(item["task"], {})
        row = {"task": item["task"], "title": card.get("title", ""), "status": card.get("status", "")}
        row.update(finish_bucket(item))
        by_task_rows.append(row)

    days = []
    for item in sorted(by_day.values(), key=lambda x: x["day"]):
        row = {"day": item["day"], "unpriced_sessions": item["unpriced_sessions"]}
        row.update(finish_bucket(item))
        days.append(row)

    return {
        "totals": finish_bucket(totals),
        "by_api_model": by_api_rows,
        "by_project": by_project_rows,
        "by_status": by_status_rows,
        "by_day": days,
        "by_task": by_task_rows,
    }


def task_details(entries: list[dict], cards: dict) -> dict:
    """Детализация по задачам: суммы, модели и список сессий."""
    result: dict[str, dict] = {}
    for entry in entries:
        task = entry.get("task")
        if not task:
            continue
        card = cards.get(task, {})
        item = result.setdefault(task, {
            "id": task,
            "title": card.get("title", ""),
            "project": card.get("project", ""),
            "status": card.get("status", ""),
            "created": card.get("created", ""),
            "created_ts": card.get("created_ts"),
            "closed_ts": card.get("closed_ts"),
            "money": {}, "tokens_in": 0, "cache_read": 0, "tokens_out": 0,
            "sessions": 0, "codex_5h": 0.0, "codex_week": 0.0, "tasks": set(),
            "by_api": {}, "list": [],
        })
        day = datetime.fromtimestamp(entry["at"], MSK).date().isoformat()
        add_dated(item, entry, day)
        key = api_model_key(entry)
        api = item["by_api"].setdefault(key, {
            "api": entry["api"], "label": entry["label"], "billing": entry["billing"],
            "model": entry.get("model"), "currency": entry.get("currency"),
            **empty_bucket(),
        })
        add_dated(api, entry, day)
        item["list"].append(compact_entry(dict(entry, project=entry_project(entry, cards))))
        item["at"] = max(item.get("at") or 0, entry["at"])

    for item in result.values():
        money_map = item["money"]
        item["by_api"] = sorted(
            ({key: row[key] for key in ("api", "label", "billing", "model", "currency")}
             | finish_bucket(row) for row in item["by_api"].values()),
            key=lambda row: (-sum(row["money"].values()), -entry_tokens(row)),
        )
        item["list"].sort(key=lambda row: row["at"], reverse=True)
        item["list"] = item["list"][:20]
        item["money"] = money_map
        item["billing"] = "api" if money_map else "plan"
        item_totals = finish_bucket(item)
        item["by_day"] = item_totals.pop("by_day", [])
        item["totals"] = item_totals
        item.pop("tasks", None)
        item["tokens"] = item["tokens_in"] + item["cache_read"] + item["tokens_out"]
        item["open"] = f"task context {item['id']}"
        item["path"] = cards.get(item["id"], {}).get("path", "")
    return result


def compact_entry(entry: dict) -> dict:
    return {
        "id": entry.get("id"),
        "source": entry.get("source"),
        "api": entry.get("api"),
        "label": entry.get("label"),
        "model": entry.get("model"),
        "at": entry.get("at"),
        "start": entry.get("start"),
        "tokens_in": entry["tokens_in"],
        "cache_read": entry["cache_read"],
        "tokens_out": entry["tokens_out"],
        "money": entry.get("money"),
        "currency": entry.get("currency"),
        "codex_5h": entry.get("codex_5h"),
        "codex_week": entry.get("codex_week"),
    }


def period_report(entries: list[dict], cards: dict, start: int) -> dict:
    report = aggregate_entries(entries, cards)
    report["created"] = sum(1 for card in cards.values()
                            if card.get("created_ts") and card["created_ts"] >= start)
    report["closed"] = sum(1 for card in cards.values()
                           if card.get("closed_ts") and card["closed_ts"] >= start)
    report["window_days"] = None if start == 0 else int(
        (datetime.now(timezone.utc).timestamp() - start) // 86400)
    return report


def confirmed_local_sessions(path: Path) -> set[str]:
    """Подтверждённые владельцем локальные сессии, без удаления истории."""
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return set()
    rows = data.get("confirmed_local_sessions") if isinstance(data, dict) else None
    if not isinstance(rows, dict):
        return set()
    return {key for key, value in rows.items() if isinstance(value, dict)
            and value.get("provider") == "ollama" and value.get("confirmed") is True}


def attribute_entries(entries: list[dict], links: dict, prices: dict,
                      local_sessions: set[str] | None = None) -> None:
    """Явная связь имеет приоритет над номером, найденным при разборе сессии."""
    for entry in entries:
        entry["task"] = link_for(entry.get("id") or "", links) or entry.get("task")
        if (entry.get("source") == "dsh" and entry.get("api") == "ollama"
                and entry.get("id") in (local_sessions or set())):
            entry.update(billing="free", currency=None, money=None, unpriced=False)
            continue
        price = prices.get(price_key(entry.get("model") or ""))
        if entry.get("billing") == "other" and price:
            entry["billing"] = "api"
            entry["currency"] = price.get("currency") or entry.get("currency")
        if entry.get("billing") == "api":
            entry["money"] = cost_of(entry["tokens_in"], entry["cache_read"],
                                     entry["tokens_out"], entry.get("model"), prices)
            if entry["money"] is None:
                entry["unpriced"] = True
        elif entry.get("billing") not in ("plan", "free"):
            entry["unpriced"] = True


def build(now: int | None = None, *, dsh_dir: Path = DSH_SESSIONS, codex_home: Path = CODEX_HOME,
          zcode_home: Path = ZCODE_HOME, tasks_dir: Path = TASKS_DIR,
          journal: Path = JOURNAL_FILE, links_file: Path = LINKS_FILE,
          prices_file: Path = PRICES_FILE, cache_file: Path | None = CACHE_FILE,
          days: int = 180, since: int | None = None) -> dict:
    now = int(now or datetime.now(timezone.utc).timestamp())
    cutoff = now - days * 86400
    if since is not None:
        # Отсечка по дате: старые сессии остаются на диске, но не попадают в
        # свод. Так после чистой установки панель начинается с нулевого дня,
        # а история журналов не удаляется.
        cutoff = max(cutoff, int(since))
    prices = load_prices(prices_file)
    links = links_from_journal(journal)
    links.update(load_links(links_file))
    cards = task_cards(tasks_dir, journal)
    titles = load_codex_titles(codex_home)
    cache = Cache(cache_file, enabled=cache_file is not None)

    entries = []
    entries += collect_dsh(dsh_dir, cutoff, cache)
    entries += collect_codex(codex_home, cutoff, titles, cache)
    entries += collect_zcode(zcode_home, cutoff, cache)
    cache.save()
    attribute_entries(entries, links, prices, confirmed_local_sessions(links_file))
    entries.sort(key=lambda item: item["at"])

    periods = {}
    for name, span in PERIODS.items():
        start = 0 if span is None else now - span * 86400
        subset = [entry for entry in entries if entry["at"] >= start]
        periods[name] = period_report(subset, cards, start)
        periods[name]["days"] = span
        # Панели достаточно верхушки: полный список задач приходит из tasks.json.
        # Проекты не обрезаем: вкладка «Проекты» показывает весь портфель, а по
        # строкам by_project панель считает деньги проекта.
        periods[name]["by_task"] = periods[name]["by_task"][:15]

    attributed = [entry for entry in entries if entry.get("task")]
    unattributed = [entry for entry in entries if not entry.get("task")]
    unattributed.sort(key=lambda item: (item.get("money") or 0,
                                        item["tokens_in"] + item["cache_read"] + item["tokens_out"]),
                      reverse=True)
    unpriced = sorted({str(entry.get("model") or "?") for entry in entries
                       if entry.get("unpriced")})
    warnings = ([{"code": "unpriced-models", "severity": "warn",
                  "message": "нет цены в config/prices.yaml: " + ", ".join(unpriced[:8])}]
                if unpriced else [])
    return {
        "generated_at": datetime.fromtimestamp(now, timezone.utc).isoformat(),
        "days": days,
        "currency": "USD",
        "prices_file": "config/prices.yaml",
        "warnings": warnings,
        "sources": {
            "dsh": {"available": dsh_dir.is_dir(), "sessions": sum(1 for e in entries if e["source"] == "dsh")},
            "codex": {"available": (codex_home / "sessions").is_dir(),
                      "sessions": sum(1 for e in entries if e["source"] == "codex")},
            "zcode": {"available": zcode_home.is_dir(),
                      "sessions": sum(1 for e in entries if e["source"] == "zcode")},
        },
        "periods": periods,
        "codex_windows": codex_window_levels(entries),
        "tasks": task_details(attributed, cards),
        "unattributed": {
            "sessions": len(unattributed),
            "money": aggregate_entries(unattributed, cards)["totals"]["money"],
            "entries": [compact_entry(entry) for entry in unattributed[:8]],
        },
    }


def codex_window_levels(entries: list[dict]) -> list[dict]:
    """Уровень каждого недельного окна Codex: сколько процентов успели потратить.

    Окно обнуляется по расписанию, поэтому «израсходовано за окно» — это
    максимальный процент, который встречался до сброса. Окно опознаётся по
    `resets_at`: у него одно и то же значение внутри цикла.

    API отдаёт `resets_at` с джиттером в несколько секунд, поэтому отметки
    одного окна склеиваются по времени, а не сравниваются побитово: иначе
    одно окно попадает в список 2–4 раза и расход задваивается.
    """
    marks: list[tuple[int, float]] = []
    for entry in entries:
        if entry.get("source") != "codex":
            continue
        for window in entry.get("codex_windows") or []:
            reset = window.get("reset")
            used = window.get("used_percent")
            if not isinstance(reset, int) or not isinstance(used, (int, float)):
                continue
            marks.append((reset, float(used)))
    merged: list[list[float]] = []
    for reset, used in sorted(marks):
        if merged and reset - merged[-1][0] <= RESET_MERGE_SECONDS:
            if used > merged[-1][1]:
                merged[-1][1] = used
        else:
            merged.append([reset, used])
    return [
        {"reset_at": datetime.fromtimestamp(reset, timezone.utc).isoformat(),
         "used_percent": round(used, 1)}
        for reset, used in merged
    ]


def render_table(report: dict) -> str:
    totals = report["periods"]["all"]["totals"]
    money = ", ".join(f"{value} {currency}" for currency, value in totals["money"].items()) or "—"
    lines = [f"собрано: {report['generated_at']}",
             f"за всё время: {money}; сессий {totals['sessions']}; задач {totals['tasks']}"]
    for row in report["periods"]["all"]["by_api_model"][:10]:
        amount = ", ".join(f"{value} {currency}" for currency, value in row["money"].items()) or "по подписке"
        lines.append(f"  {row['label']} · {row['model'] or '—'}: {amount}; "
                     f"вход {row['tokens_in'] + row['cache_read']}, выход {row['tokens_out']}")
    if report["unattributed"]["sessions"]:
        lines.append(f"  без номера задачи: {report['unattributed']['sessions']} сессий")
    return "\n".join(lines)


def save_link(session_id: str, task: str, path: Path = LINKS_FILE) -> dict:
    """Явная связь сессии с задачей: дописывает storage/session-links.json."""
    session_id = session_id.strip()
    task = task.strip().upper()
    if not session_id:
        raise ValueError("Укажите идентификатор сессии.")
    if not re.fullmatch(r"T-\d{4}", task):
        raise ValueError(f"Задача должна быть вида T-XXXX, получено {task!r}")
    data = {"sessions": {}}
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ValueError(f"файл связей не читается: {error}") from error
        if isinstance(loaded, dict):
            sessions = loaded.get("sessions")
            data = {"sessions": dict(sessions) if isinstance(sessions, dict) else {}}
    data["sessions"][session_id] = task
    hubio.write_json_atomic(path, data)
    return {"session": session_id, "task": task, "file": str(path)}


def since_epoch(value: str) -> int:
    """Дата отсечки из CLI (YYYY-MM-DD или ISO) — epoch, наивное время локальное."""
    try:
        moment = datetime.fromisoformat(value.strip())
    except ValueError as error:
        raise argparse.ArgumentTypeError(
            f"ожидается дата YYYY-MM-DD или ISO-время: {value}") from error
    if moment.tzinfo is None:
        moment = moment.astimezone()
    return int(moment.timestamp())


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    argv = list(sys.argv[1:] if argv is None else argv)

    if argv and argv[0] == "link":
        parser = argparse.ArgumentParser(prog="spend.py link", description="Связать сессию с задачей")
        parser.add_argument("session_id")
        parser.add_argument("task")
        parser.add_argument("--links", default=None)
        link_args = parser.parse_args(argv[1:])
        try:
            result = save_link(link_args.session_id, link_args.task,
                               Path(link_args.links) if link_args.links else LINKS_FILE)
        except ValueError as error:
            print(str(error), file=sys.stderr)
            return 3
        print(json.dumps(result, ensure_ascii=False))
        return 0

    parser = argparse.ArgumentParser(description="История расходов по задачам")
    parser.add_argument("--json", action="store_true", help="вывести JSON вместо таблицы")
    parser.add_argument("--out", default=None, help="записать JSON (например, storage/spend.json)")
    parser.add_argument("--days", type=int, default=180, help="глубина истории в днях")
    parser.add_argument("--since", type=since_epoch, default=None,
                        help="не учитывать сессии старше даты (YYYY-MM-DD, локальное время)")
    parser.add_argument("--dsh-dir", default=None, help="каталог снимков сессий DSH")
    parser.add_argument("--codex-home", default=None, help="каталог CODEX_HOME")
    parser.add_argument("--zcode-home", default=None, help="каталог ~/.zcode/cli")
    parser.add_argument("--tasks", default=None, help="каталог карточек задач")
    parser.add_argument("--journal", default=None, help="журнал команд hub.py")
    parser.add_argument("--links", default=None, help="файл явных связей сессия → задача")
    parser.add_argument("--prices", default=None, help="прайс config/prices.yaml")
    parser.add_argument("--no-cache", action="store_true", help="перечитать все журналы заново")
    args = parser.parse_args(argv)

    report = build(
        dsh_dir=Path(args.dsh_dir) if args.dsh_dir else DSH_SESSIONS,
        codex_home=Path(args.codex_home) if args.codex_home else CODEX_HOME,
        zcode_home=Path(args.zcode_home) if args.zcode_home else ZCODE_HOME,
        tasks_dir=Path(args.tasks) if args.tasks else TASKS_DIR,
        journal=Path(args.journal) if args.journal else JOURNAL_FILE,
        links_file=Path(args.links) if args.links else LINKS_FILE,
        prices_file=Path(args.prices) if args.prices else PRICES_FILE,
        cache_file=None if args.no_cache else CACHE_FILE,
        days=args.days,
        since=args.since,
    )
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        target = Path(args.out)
        if not target.is_absolute():
            target = HUB / target
        target.parent.mkdir(parents=True, exist_ok=True)
        # Атомарная замена: панель читает файл каждые 15 секунд. На SMB-папке
        # замена иногда запрещена — тогда пишем поверх и убираем временный файл.
        pending = target.with_name(target.name + ".tmp")
        pending.write_text(text, encoding="utf-8")
        try:
            pending.replace(target)
        except OSError:
            target.write_text(text, encoding="utf-8")
            pending.unlink(missing_ok=True)
    print(text if args.json else render_table(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
