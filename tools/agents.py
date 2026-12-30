"""Сборщик данных о ролях-агентах AI-Hub для рабочей панели.

Источники (только репозиторий и журнал, без сети):
  agents/office.json    — реестр агентов: id, имя, комната, короткая роль, профиль;
  agents/<profile>.md   — миссия, «Что делает», «Чего не делает»;
  skills/*/SKILL.md     — навыки; привязка по явным ссылкам и релевантности роли;
  knowledge/INDEX.md    — знания; привязка по релевантности роли;
  tasks/*.md            — задачи в зоне агента (по статусу и исполнителю);
  storage/journal.jsonl — история шагов; шаг относится к роли, которая его ведёт;
  config/autotasks.yaml — машинный реестр автодействий и их привязка к агентам;
  storage/*.json        — живой статус автодействий (без вызова schtasks).

Результат — storage/agents.json по образцу tools/balances.py; панель читает только его.
Уровень данных L1: секреты, .env и содержимое storage/ сверх перечисленных JSON не читаются.

Запуск:
    py -3 -B tools/agents.py
    py -3 -B tools/agents.py --out storage/agents.json
    py -3 -B tools/agents.py --json
"""

from __future__ import annotations

import argparse
import shutil
import json
import math
import os
import re
import sys
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

import hubio

HUB = Path(__file__).resolve().parent.parent

ROOM_LABELS = {
    "management": "управление",
    "work": "работа",
    "control": "контроль",
}

OPEN_STATUSES = (
    "BLOCKED", "WAITING_APPROVAL", "REVIEW", "RUNNING", "QUEUED", "PLANNING", "DEFERRED",
)

# Задачи, которые сейчас в зоне агента. Пересечения нормальны: координатор отвечает
# за весь конвейер, профильные агенты — за свой этап.
TASK_ZONES = {
    "conductor": lambda item: item["status"] in OPEN_STATUSES,
    "analyst": lambda item: item["status"] in ("PLANNING", "WAITING_APPROVAL"),
    "developer": lambda item: item["status"] == "RUNNING",
    "auditor": lambda item: item["status"] == "REVIEW",
    "creative-producer": lambda item: (
        item.get("assignee") == "creative-producer" and item["status"] in OPEN_STATUSES
    ),
}

# Карта «шаг журнала → роль, которая его ведёт». Проверяется по порядку:
# первое совпадение выигрывает. Это смысловая привязка, а не догадка о человеке:
# журнал пишет только действие, поэтому роль определяется по типу шага.
HISTORY_RULES = (
    ("task.статус → RUNNING", "developer"),
    ("commit.", "developer"),
    ("task.статус → REVIEW", "auditor"),
    ("task.статус → BLOCKED", "auditor"),
    ("task.статус → WAITING_APPROVAL", "auditor"),
    ("task.статус → PLANNING", "analyst"),
    ("task.new", "analyst"),
    ("task.set-type", "analyst"),
    ("plan.new", "analyst"),
    ("task.постановка согласована", "conductor"),
    ("task.назначен исполнитель", "conductor"),
    ("task.завершена", "conductor"),
    ("task.статус → COMPLETED", "conductor"),
    ("task.статус → QUEUED", "conductor"),
    ("plan.link", "conductor"),
    ("p.статус", "conductor"),
    ("doctor", "technician"),
    ("template.export", "technician"),
    ("project.new", "technician"),
    ("backup.", "backup"),
    ("watch.", "model-watch"),
)

HISTORY_DAYS = 30
HISTORY_LIMIT = 12
TASKS_LIMIT = 5
SKILLS_LIMIT = 6
KNOWLEDGE_LIMIT = 4

TOKEN_RE = re.compile(r"[a-zа-яё0-9][a-zа-яё0-9_-]{3,}", re.IGNORECASE)
STOPWORDS = {
    "этого", "этой", "этот", "чтобы", "когда", "только", "через", "также", "может",
    "нужно", "надо", "если", "есть", "быть", "всех", "всё", "или", "для", "при",
    "чем", "как", "что", "кто", "где", "когда", "зачем", "почему", "свой", "свои",
    "это", "она", "они", "оно", "его", "её", "их", "без", "над", "под", "про",
    "the", "and", "for", "with", "from", "this", "that", "into", "when", "what",
}

STATUS_LABELS = {
    "ok": "ок",
    "attention": "внимание",
    "stale": "устарело",
    "unknown": "нет данных",
    "disabled": "Отключено",
    "planned": "Запланировано",
    "running": "В работе",
}


# --------------------------------------------------------------- мелочи

def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return ""


def read_json(path: Path) -> dict:
    data = read_json_value(path)
    return data if isinstance(data, dict) else {}


def read_json_value(path: Path):
    try:
        return json.loads(read_text(path))
    except (json.JSONDecodeError, ValueError):
        return None


def _tokens(text: str) -> set[str]:
    return {match.group(0).lower() for match in TOKEN_RE.finditer(text or "")} - STOPWORDS


def parse_dt(value) -> datetime | None:
    """ISO-время из JSON/журнала в локальное naive-время панели."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        try:
            moment = datetime.strptime(text[:16], "%Y-%m-%d %H:%M")
        except ValueError:
            return None
    if moment.tzinfo is not None:
        moment = moment.astimezone().replace(tzinfo=None)
    return moment


def iso(moment: datetime | None) -> str:
    return moment.isoformat(timespec="seconds") if moment else ""


def next_daily(at: str, now: datetime) -> datetime | None:
    match = re.match(r"^(\d{1,2}):(\d{2})$", (at or "").strip())
    if not match:
        return None
    target = now.replace(hour=int(match.group(1)), minute=int(match.group(2)),
                         second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return target


WEEKDAYS = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}


def next_weekly(spec: str, now: datetime) -> datetime | None:
    match = re.match(r"^([A-Za-z]{2})\s+(\d{1,2}):(\d{2})$", (spec or "").strip())
    if not match or match.group(1).upper() not in WEEKDAYS:
        return None
    target = now.replace(hour=int(match.group(2)), minute=int(match.group(3)),
                         second=0, microsecond=0)
    days = (WEEKDAYS[match.group(1).upper()] - now.weekday()) % 7
    target += timedelta(days=days)
    if target <= now:
        target += timedelta(days=7)
    return target


def next_monthly(spec: str, now: datetime) -> datetime | None:
    match = re.match(r"^(\d{1,2})\s+(\d{1,2}):(\d{2})$", (spec or "").strip())
    if not match:
        return None
    day, hour, minute = int(match.group(1)), int(match.group(2)), int(match.group(3))
    for month_offset in range(0, 14):
        year = now.year + (now.month - 1 + month_offset) // 12
        month = (now.month - 1 + month_offset) % 12 + 1
        try:
            target = datetime(year, month, day, hour, minute)
        except ValueError:
            continue
        if target > now:
            return target
    return None


def next_run_for(job: dict, last: datetime | None, now: datetime) -> datetime | None:
    if job.get("every_minutes"):
        base = last or now
        return base + timedelta(minutes=int(job["every_minutes"]))
    if job.get("daily_at"):
        return next_daily(str(job["daily_at"]), now)
    if job.get("weekly"):
        return next_weekly(str(job["weekly"]), now)
    if job.get("monthly"):
        return next_monthly(str(job["monthly"]), now)
    return None


# --------------------------------------------------------------- профили

def section_items(text: str, headings: tuple[str, ...]) -> list[str]:
    """Пункты первого найденного раздела «## heading»; продолжения склеиваются."""
    lines = text.splitlines()
    start = None
    for index, line in enumerate(lines):
        stripped = line.strip()
        for heading in headings:
            if stripped == f"## {heading}":
                start = index + 1
                break
        if start is not None:
            break
    if start is None:
        return []
    items: list[str] = []
    bullet = re.compile(r"^\s*(?:\d+[.)]|[-*+])\s+(.*)$")
    for raw in lines[start:]:
        if raw.strip().startswith("## "):
            break
        match = bullet.match(raw)
        if match:
            items.append(match.group(1).strip())
        elif raw.strip() and items and raw.startswith((" ", "\t")):
            items[-1] = f"{items[-1]} {raw.strip()}"
    return items


def parse_profile(text: str) -> dict:
    title = ""
    for line in text.splitlines():
        if line.startswith("# "):
            title = re.sub(r"^#\s+Роль:\s*", "", line).strip()
            break
    mission = ""
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if line.strip().startswith("Миссия:"):
            parts = [line.split("Миссия:", 1)[1].strip()]
            for follow in lines[index + 1:]:
                if not follow.strip():
                    break
                parts.append(follow.strip())
            mission = " ".join(part for part in parts if part)
            break
    return {
        "title": title,
        "mission": mission,
        "does": section_items(text, ("Что делает", "Цикл", "Ритм")),
        "does_not": section_items(text, ("Чего не делает", "Чего не делать")),
    }


def load_agents(hub: Path) -> list[dict]:
    office = read_json_value(hub / "agents" / "office.json")
    if isinstance(office, dict):
        office = office.get("agents") or []
    if not isinstance(office, list):
        office = []
    from role_execution import merged_technician, MERGED_CAPABILITIES, MERGED_LEGACY
    merged = merged_technician(office)
    agents = []
    for entry in office:
        if not isinstance(entry, dict) or not entry.get("id"):
            continue
        profile_path = hub / "agents" / str(entry.get("profile") or f"{entry['id']}.md")
        text = read_text(profile_path)
        parsed = parse_profile(text)
        agents.append({
            "id": str(entry["id"]),
            "name": str(entry.get("name") or entry["id"]),
            "role": str(entry.get("role") or ""),
            "title": parsed["title"] or str(entry.get("role") or ""),
            "room": str(entry.get("room") or ""),
            "room_label": ROOM_LABELS.get(str(entry.get("room") or ""), ""),
            "mission": parsed["mission"],
            "does": parsed["does"],
            "does_not": parsed["does_not"],
            "profile": f"agents/{profile_path.name}",
            "open": f"agents/{profile_path.name}",
            "_text": " ".join([
                str(entry.get("name") or ""), str(entry.get("role") or ""),
                parsed["title"], parsed["mission"], *parsed["does"], *parsed["does_not"],
            ]),
            "_source": text,
        })
        if merged and entry["id"]=="technician":
            agents[-1].update(legacy_roles=list(MERGED_LEGACY),capabilities=list(MERGED_CAPABILITIES))
    return agents


# --------------------------------------------------------------- навыки и знания

def rank_docs(docs: list[dict], text: str, limit: int, min_score: float = 0.8) -> list[dict]:
    """Ранжирование по IDF: редкие для репозитория слова весят больше общих."""
    haystack = _tokens(text)
    if not haystack or not docs:
        return []
    frequency: Counter = Counter()
    for doc in docs:
        frequency.update(doc["_tokens"])
    total = max(len(docs), 1)
    scored = []
    for doc in docs:
        score = 0.0
        for token in doc["_tokens"] & haystack:
            idf = math.log((total + 1) / (frequency[token] + 1))
            if idf > 0:
                score += idf
        if score >= min_score:
            scored.append((score, doc))
    scored.sort(key=lambda pair: (-pair[0], pair[1].get("name") or pair[1].get("path") or ""))
    return [doc for _, doc in scored[:limit]]


def load_skill_docs(hub: Path) -> list[dict]:
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import skills as skills_lib  # локальный реестр навыков
        skills = skills_lib.load_skills(hub / "skills")
    except Exception:  # noqa: BLE001 — реестр навыков не должен ломать панель
        return []
    docs = []
    cards = skills_lib.card_defaults(hub / "skills")
    for skill in skills:
        text = " ".join([
            skill["name"], skill.get("title", ""), skill["description"],
            " ".join(skill.get("when", [])), " ".join(skill.get("tags", [])),
        ])
        # Явная привязка к ролям — поле agents во frontmatter навыка. Это не
        # дублирование ролей, а метаданные самого навыка: кто его применяет.
        meta, _ = skills_lib.parse_frontmatter(read_text(hub / "skills" / skill["rel"]))
        owners = meta.get("agents") or []
        if isinstance(owners, str):
            owners = [part.strip() for part in owners.strip("[]").split(",") if part.strip()]
        opts = cards.get(skill["name"], {})
        opts = opts if isinstance(opts, dict) else {}

        def field(key, fallback=""):
            value = meta.get(key) or opts.get(key)
            return value.strip() if isinstance(value, str) and value.strip() else fallback

        projects = meta.get("projects", opts.get("projects", []))
        if isinstance(projects, str):
            projects = projects.strip("[]").split(",")
        card = {
            "label": field("label", skill["title"] or skill["name"]),
            "category": field("category", "Другие"),
            "inputs": field("inputs", "Опишите цель и приложите исходные материалы."),
            "prompt": skill["prompt"],
            "setup": field("setup"), "blocked": field("blocked"),
            "added": field("added"), "example": field("example"),
            "projects": [s.strip() for s in projects if isinstance(s, str) and s.strip()]
                        if isinstance(projects, list) else [],
            "keywords": skill["when"] + skill["tags"] + skill.get("aliases", []),
            "requires": skill["requires"],
            "revision": skill["revision"],
        }
        docs.append({
            "card": card,
            "name": skill["name"],
            "title": skill.get("title", ""),
            "description": skill["description"],
            "level": skill["level"],
            "cost": skill["cost"],
            "path": "skills/" + skill["rel"].replace("\\", "/"),
            "agents": [str(owner) for owner in owners],
            "_tokens": _tokens(text),
        })
    return docs


INDEX_ENTRY_RE = re.compile(r"^-\s+\[([^\]]+)\]\(([^)]+)\)\s+—\s+(.*)$")
KNOWLEDGE_REF_RE = re.compile(r"knowledge/[A-Za-z0-9_./-]+\.md")


def load_knowledge_docs(hub: Path) -> list[dict]:
    text = read_text(hub / "knowledge" / "INDEX.md")
    docs = []
    for line in text.splitlines():
        match = INDEX_ENTRY_RE.match(line.strip())
        if not match:
            continue
        slug, rel, description = match.group(1), match.group(2), match.group(3)
        path = hub / "knowledge" / rel
        meta = hubio.parse_frontmatter(read_text(path))[0] if path.is_file() else {}
        docs.append({
            "name": slug,
            "title": str(meta.get("title") or slug),
            "type": str(meta.get("type") or ("howto" if str(rel).startswith("howto/") else "fact")),
            "updated": str(meta.get("updated") or ""),
            "description": description.strip(),
            "path": f"knowledge/{rel}",
            "_tokens": _tokens(f"{slug} {description} {meta.get('title', '')}"),
        })
    return docs


def pick_docs(agent: dict, docs: list[dict], explicit: list[str], limit: int) -> list[dict]:
    chosen: list[dict] = []
    wanted = set(explicit)
    for doc in docs:
        if doc["path"] in wanted or doc.get("name") in wanted:
            chosen.append(doc)
    for doc in rank_docs(docs, agent["_text"], limit):
        if doc not in chosen:
            chosen.append(doc)
    return chosen[:limit]


# --------------------------------------------------------------- задачи и журнал

def load_tasks(hub: Path) -> list[dict]:
    tasks = []
    directory = hub / "tasks"
    if not directory.is_dir():
        return tasks
    for path in directory.glob("T-*.md"):
        raw = read_text(path)
        meta = hubio.parse_frontmatter(raw)[0]
        if not meta.get("id"):
            continue
        tasks.append({
            "id": str(meta["id"]),
            "title": str(meta.get("title") or ""),
            "status": str(meta.get("status") or ""),
            "project": str(meta.get("project") or ""),
            "assignee": str(meta.get("assignee") or ""),
            "_verified": re.findall(r"(?m)^- Проверен навык ([a-z0-9-]+)@([0-9a-f]{12}) *$",
                                    re.split(r"(?m)^## ", raw.split("## Результат\n", 1)[-1], maxsplit=1)[0])
                         if "## Результат\n" in raw and meta.get("status") == "COMPLETED" else [],
            # Уровень нужен потребителям (офис Habblaud), чтобы скрывать названия
            # карточек L2+ так же, как доска задач. Панель поле не использует.
            "level": str(meta.get("level") or ""),
            "created": str(meta.get("created") or ""),
            "path": f"tasks/{path.name}",
            "open": f"task context {meta['id']}",
        })
    tasks.sort(key=lambda item: (item.get("created") or "", item.get("id") or ""), reverse=True)
    return tasks


def load_journal(path: Path) -> list[dict]:
    records = []
    if not path.is_file():
        return records
    for line in read_text(path).splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict) and record.get("action"):
            records.append(record)
    return records


def history_label(action: str) -> str:
    if action == "task.new":
        return "создана"
    if "RUNNING" in action:
        return "в работу"
    if "REVIEW" in action:
        return "на проверку"
    if "COMPLETED" in action or action == "task.завершена":
        return "закрыта"
    if "постановка согласована" in action:
        return "согласована"
    if "назначен исполнитель" in action:
        return "назначен исполнитель"
    if action.startswith("commit."):
        return "коммит"
    if action.startswith("plan.") or action.startswith("p."):
        return "план"
    if action == "doctor":
        return "проверка среды"
    if action.startswith("template."):
        return "экспорт шаблона"
    if action.startswith("backup."):
        return "бэкап"
    if action.startswith("watch."):
        return "наблюдение"
    return action


def build_history(journal: list[dict], tasks: list[dict], now: datetime, *, merged=False) -> dict[str, list[dict]]:
    titles = {task["id"]: task["title"] for task in tasks}
    cutoff = now - timedelta(days=HISTORY_DAYS)
    histories: dict[str, list[dict]] = {}
    for record in journal:
        action = str(record.get("action") or "")
        when = parse_dt(str(record.get("ts") or ""))
        if when is None or when < cutoff:
            continue
        owner = ""
        for pattern, agent_id in HISTORY_RULES:
            if pattern in action:
                owner = agent_id
                break
        if not owner:
            continue
        task = str(record.get("task") or "")
        source_role=owner
        if merged and owner in ("backup","model-watch"):
            owner="technician"
        histories.setdefault(owner, []).append({
            "ts": str(record.get("ts") or ""),
            "at": iso(when),
            "action": action,
            "label": history_label(action),
            "task": task,
            "title": titles.get(task, ""),
            "detail": str(record.get("detail") or ""),
            "user": str(record.get("user") or ""),
            **({"source_role": source_role} if merged and owner=="technician" else {}),
        })
    for items in histories.values():
        items.sort(key=lambda item: item["ts"], reverse=True)
        del items[HISTORY_LIMIT:]
    return histories


# --------------------------------------------------------------- автодействия

def parse_autotasks(text: str) -> list[dict]:
    """Плоский список YAML без внешних зависимостей (как parse_subscriptions)."""
    items: list[dict] = []
    current: dict | None = None
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].rstrip()
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("- "):
            current = {}
            items.append(current)
            stripped = stripped[2:]
        if current is None or ":" not in stripped:
            continue
        key, value = stripped.split(":", 1)
        value = value.strip().strip('"').strip("'")
        current[key.strip()] = value
    return items


def windows_inventory_status(job: dict, hub: Path, now: datetime) -> tuple[str, datetime | None, datetime | None, str, str]:
    # Используем уже имеющийся снимок Admin, без запросов к Планировщику из панели.
    # Совпадение только с точным именем задачи в корне Планировщика этого ПК.
    def task_time(value) -> datetime | None:
        value_dt = parse_dt(value)
        if value_dt is None and isinstance(value, str):
            try:
                value_dt = datetime.strptime(value, "%m/%d/%Y %H:%M:%S")
            except ValueError:
                pass
        return value_dt if value_dt and value_dt.year >= 2000 else None

    try:
        from signal_io import bounded
        snapshot = json.loads(bounded(hub, hub / "storage" / "windows-inventory.json", 1024 * 1024))
        hosts = snapshot.get("hosts") if isinstance(snapshot, dict) else None
    except (OSError, ValueError, TypeError):
        hosts = None
    hosts = hosts if isinstance(hosts, dict) else {}
    machine = os.environ.get("COMPUTERNAME", "").strip().casefold()
    entry = next((v for k, v in hosts.items() if machine and k.casefold() == machine and isinstance(v, dict)), {})
    checked = parse_dt(entry.get("checkedAt"))
    if entry.get("ok") is not True or not checked or not (-2 <= (now - checked).total_seconds() / 60 <= 40):
        return "unknown", None, None, "нет свежего снимка", "Состояние Планировщика на этом ПК пока не подтверждено."

    tasks = entry.get("tasks")
    tasks = tasks if isinstance(tasks, list) else []
    hits = [x for x in tasks if isinstance(x, dict) and x.get("name") == job.get("name") and x.get("path") == chr(92)]
    if len(hits) != 1:
        return "unknown", None, None, "задание не найдено в снимке", "Отсутствие в снимке не означает отключение."
    row = hits[0]
    state = str(row.get("state") or "").casefold()
    last, following = task_time(row.get("lastRun")), task_time(row.get("nextRun"))
    following = following if following and following >= now else None
    evidence = f"Снимок Планировщика на этом ПК: {checked:%d.%m.%Y %H:%M}."
    if state == "disabled":
        return "disabled", last, None, "отключено", evidence
    if state == "running":
        return "unknown", last, following, "выполняется", evidence
    rc = row.get("lastResult")
    if state not in {"ready", "queued"} or last is None or type(rc) is not int or rc in {267009, 267011, 267013, 267014}:
        return "unknown", last, following, "нет завершённого запуска", evidence
    if rc == 0:
        return "ok", last, following, "Планировщик: код 0", evidence
    return "attention", last, following, f"Планировщик: код {rc}", evidence


def autotask_status(job: dict, hub: Path, now: datetime) -> dict:
    """Живой статус из артефактов; нет источника — честное «нет данных»."""
    state = str(job.get("state") or "")
    last: datetime | None = None
    last_text = ""
    detail = ""
    status = "unknown"

    if state == "panel-health":
        data = read_json(hub / "storage" / "panel-health.json")
        last = parse_dt(data.get("generated_at"))
        sources = data.get("sources") or {}
        errors = data.get("errors") or []
        if last:
            last_text = f"источников {len(sources)}" + (f", ошибок {len(errors)}" if errors else "")
            status = "attention" if errors else "ok"
            if (now - last).total_seconds() / 60 > float(job.get("stale_minutes") or 5):
                status = "stale"
            detail = "; ".join(str(item.get("error") or "") for item in errors[:3] if isinstance(item, dict))
        else:
            last_text = "нет panel-health.json"

    elif state == "tasks-json":
        data = read_json(hub / "storage" / "tasks.json")
        last = parse_dt(data.get("generated_at"))
        total = (data.get("tasks") or {}).get("total")
        if last:
            last_text = f"карточек {total}" if total is not None else "карточки обновлены"
            status = "ok"
            if (now - last).total_seconds() / 60 > float(job.get("stale_minutes") or 4):
                status = "stale"
        else:
            last_text = "нет storage/tasks.json"

    elif state == "backup-status":
        data = read_json(hub / "storage" / "backup-status.json")
        last = parse_dt(data.get("last_ok") or data.get("last_run") or data.get("updated"))
        result = str(data.get("last_result") or "")
        if last:
            last_text = {"ok": "копии обновлены", "no-changes": "изменений нет"}.get(result, f"результат: {result or '?'}")
            status = "ok" if result in {"ok", "no-changes"} else "attention"
            max_age = float(job.get("max_age_hours") or 40)
            if (now - last).total_seconds() / 3600 > max_age:
                status = "attention"
        else:
            last_text = "нет backup-status.json"

    elif state == "codex-1c-backup":
        data = read_json(hub / "storage" / "codex-1c-backup.json")
        last = parse_dt(data.get("last_run"))
        if last:
            recent = (now - last).total_seconds() / 3600 <= float(job.get("max_age_hours") or 40)
            status = "ok" if recent and data.get("last_result") == "ok" else "attention"
            last_text = last.strftime("%d.%m %H:%M")

    elif state == "full-backup":
        entry = read_json(hub / "storage" / "office-events" / "full-backup.json").get("last") or {}
        finished = entry.get("finished")
        if isinstance(finished, (int, float)) and finished > 0:
            last = datetime.fromtimestamp(finished / 1000)
            recent = (now - last).total_seconds() / 3600 <= float(job.get("max_age_hours") or 40)
            status = "ok" if recent and entry.get("status") == "done" else "attention"
            last_text = "полная копия готова" if entry.get("status") == "done" else "ошибка полной копии"
            detail = str(entry.get("error") or "")

    elif state == "github-snapshot":
        data = read_json(hub / "storage" / "github-release.json")
        valid = False
        recent = False
        last = parse_dt(data.get("created"))
        candidate_at = last
        if last:
            recent = (now - last).total_seconds() / 3600 <= float(job.get("max_age_hours") or 192)
            scan = data.get("scan")
            valid = (data.get("schema") == 2 and data.get("candidate_ready") is True
                     and data.get("pushed") is False and isinstance(scan, dict)
                     and scan.get("critical") == 0 and scan.get("problems") == 0
                     and data.get("deleted") == 0 and data.get("renamed") == 0
                     and bool(re.fullmatch(r"[0-9a-f]{64}", str(data.get("candidate_sha256") or "")))
                     and bool(re.fullmatch(r"[0-9a-f]{40,64}", str(data.get("published_commit") or ""))))
            status = "ok" if recent and valid else "attention"
            last_text = ("снимок совпадает с выпуском" if valid and data.get("ready") is True else
                         "локальный кандидат; требуется приёмка" if valid else "снимок не подтверждён")

    elif state == "release-state":
        data = read_json(hub / "storage" / "release-state.json")
        last = parse_dt(data.get("created"))
        if last:
            last_text = f"{data.get('files', '?')} файлов · {data.get('zip') or 'архив'}"
            status = "ok"
            if (now - last).total_seconds() / 3600 > float(job.get("max_age_hours") or 40):
                status = "attention"
        else:
            last_text = "нет release-state.json"

    elif state == "model-watch":
        path = hub / "storage" / "model-watch.json"
        data = read_json(path)
        checked = [parse_dt(value) for value in (data.get("last_checked") or {}).values()]
        checked = [moment for moment in checked if moment]
        last = max(checked) if checked else (parse_dt(data.get("updated")) or None)
        if not last and path.is_file():
            last = datetime.fromtimestamp(path.stat().st_mtime)
        if last:
            last_text = f"проверено источников {len(checked)}"
            status = "ok"
            if (now - last).total_seconds() / 3600 > float(job.get("max_age_hours") or 192):
                status = "attention"
        else:
            last_text = "ещё не запускался"

    elif state == "doc-audit":
        data = read_json(hub / "storage" / "doc-audit.json")
        last = parse_dt(data.get("checked_at"))
        findings = data.get("findings")
        if last and isinstance(findings, list):
            status = "attention" if findings else "ok"
            last_text = f"находок: {len(findings)}" if findings else "расхождений не обнаружено"
            detail = "; ".join(str(item) for item in findings[:3])
            if not findings and (now - last).total_seconds() / 3600 > float(job.get("max_age_hours") or 40):
                status = "stale"
        else:
            last_text = "нет результата проверки документации"

    elif state == "audit-log":
        path = hub / str(job.get("log_path") or "docs/AUDIT-LOG.md")
        if path.is_file():
            last = datetime.fromtimestamp(path.stat().st_mtime)
            last_text = "отчёт обновлён"
            status = "ok"
            if (now - last).total_seconds() / 3600 > float(job.get("max_age_hours") or 800):
                status = "attention"
        else:
            last_text = "нет docs/AUDIT-LOG.md"

    elif state == "habblaud-health":
        data = read_json(hub / "storage" / "habblaud-home" / "guard.json")
        last = parse_dt(data.get("updated"))
        healthy = bool(data.get("healthy"))
        action = str(data.get("action") or "")
        error = str(data.get("last_error") or "")
        if last:
            last_text = "офис отвечает" if healthy else "офис не отвечает"
            if action and action != "none":
                last_text += f" · {action}"
            status = "ok" if healthy else "attention"
            if (now - last).total_seconds() / 60 > float(job.get("stale_minutes") or 8):
                status = "stale"
            detail = error
        else:
            last_text = "нет guard.json"

    elif state == "version-check":
        data = read_json(hub / "storage" / "version.json")
        last = parse_dt(data.get("checked_at"))
        current = str(data.get("current") or "")
        latest = str(data.get("latest") or "")
        error = str(data.get("error") or "")
        if last:
            if error:
                last_text = "проверка не удалась"
                status = "attention"
                detail = error
            elif data.get("update_available"):
                last_text = f"доступно обновление {latest or '?'}"
                status = "attention"
            else:
                last_text = f"обновлений нет · {current}" if current else "обновлений нет"
                status = "ok"
            if status == "ok" and (now - last).total_seconds() / 3600 > float(job.get("max_age_hours") or 18):
                status = "stale"
        else:
            last_text = "нет storage/version.json"

    elif state == "run-log":
        path = hub / str(job.get("log_path") or "")
        # Строка с датой и итогом подтверждает запуск; время изменения файла — нет.
        reports = []
        for line in read_text(path).splitlines():
            match = re.match(r"^\|\s*(\d{4}-\d{2}-\d{2} \d{2}:\d{2})\s*\|\s*([^|]+?)\s*\|", line)
            if match:
                stamp = parse_dt(match[1].replace(" ", "T") + ":00+03:00")
                if stamp and stamp <= now + timedelta(minutes=5):
                    reports.append((stamp, match[2]))
        if reports:
            last, outcome = max(reports, key=lambda row: row[0])
            last_text = outcome[:110]
            if re.search(r"ошибк|сбой|не запуст|прерван|не выполн|в процессе", outcome, re.I):
                status = "attention"
            elif re.search(r"обработан|изменени[йя]", outcome, re.I):
                status = "ok"
            else:
                status = "unknown"
            if status == "ok" and (now - last).total_seconds() / 3600 > float(job.get("max_age_hours") or 30):
                status = "stale"
        else:
            last_text = "нет строки с итогом запуска"
    elif state == "log-mtime":
        path = hub / str(job.get("log_path") or "")
        if path.is_file():
            last = datetime.fromtimestamp(path.stat().st_mtime)
            last_text = str(job.get("log_label") or "журнал обновлён")
            status = "ok"
            limit = job.get("stale_minutes")
            if limit and (now - last).total_seconds() / 60 > float(limit):
                status = "stale"
            elif not limit and job.get("max_age_hours") and (
                    now - last).total_seconds() / 3600 > float(job["max_age_hours"]):
                status = "attention"
        else:
            last_text = "нет журнала запуска"

    since = parse_dt(job.get("since"))
    if since and (last is None or last < since):
        status = "planned" if now < since else "unknown"
        last = None
        last_text = (f"первый запуск {since:%d.%m.%Y %H:%M}"
                     if now < since else "нет результата после первого ожидаемого запуска")
        detail = ""
        if state == "model-watch" and now >= since + timedelta(hours=6):
            status = "attention"
            detail = "Не записан итог обзора. Проверьте доставку и отметки источников; не считать доставку выполнением."
    if job.get("cycle_runner") == "true":
        import automation_cycle
        cycle_id = str(job.get("id") or "")
        if cycle_id in automation_cycle.JOBS:
            receipt = automation_cycle.status(hub, cycle_id, now)
            if receipt:
                run_state = receipt.get("state")
                last = parse_dt(receipt.get("finished_at") or receipt.get("started_at"))
                status = {"completed": "ok", "partial": "attention", "failed": "attention", "running": "running"}.get(run_state, "unknown")
                last_text = {"completed": "результат подтверждён", "partial": "частичный результат", "failed": "ошибка запуска", "running": "запуск в работе"}.get(run_state, "нет результата")
                if receipt.get("rechecked") is True and status=="ok":
                    last_text = "повторная проверка подтверждена"
                detail = str(receipt.get("evidence") or "")
                if state == "github-snapshot" and run_state == "completed":
                    # A historical cycle receipt is evidence of that run, not an accepted release.
                    # Do not replace it with a claim of readiness, especially for old-format snapshots.
                    if data.get("schema") == 2 and valid and recent:
                        last_text = ("снимок совпадает с выпуском" if data.get("ready") is True else
                                     "локальный кандидат; требуется приёмка")
                    elif data.get("schema") == 2 and not valid and candidate_at and (not last or candidate_at >= last):
                        status, last_text = "attention", "снимок не подтверждён; прежняя квитанция сохранена"
                    else:
                        last_text += " · историческая квитанция; выпуск не подтверждён"
                if status == "running" and last and (now-last).total_seconds() > 45*60:
                    status, last_text = "attention", "запуск без итога; нужна проверка"
            elif not since or now >= since:
                status, last_text = "attention", "нет результата текущего периода"
                detail = "Независимый запуск ещё не подтвердил результат; прежний журнал сохранён."
    following = since if since and now < since else next_run_for(job, last, now)
    if job.get("scope") == "local" and job.get("source_kind") == "windows" and job.get("use_windows_inventory") == "true":
        status, last, following, last_text, detail = windows_inventory_status(job, hub, now)
    return {
        "id": str(job.get("id") or ""),
        "scope": job.get("scope", "common"),
        "name": str(job.get("name") or ""),
        "agent": str(job.get("agent") or ""),
        "what": str(job.get("what") or ""),
        "when_text": str(job.get("when_text") or ""),
        "schedule": {
            "kind": ("interval" if job.get("every_minutes") else
                     "daily" if job.get("daily_at") else
                     "weekly" if job.get("weekly") else
                     "monthly" if job.get("monthly") else "manual"),
            "text": str(job.get("when_text") or ""),
            "minutes": int(job["every_minutes"]) if job.get("every_minutes") else None,
        },
        "source": {
            "kind": str(job.get("source_kind") or ""),
            "script": str(job.get("source_script") or ""),
            "note": str(job.get("source_note") or ""),
        },
        "status": status,
        "status_label": STATUS_LABELS.get(status, status),
        "last_run": iso(last),
        "last_text": last_text,
        "next_run": iso(following),
        "next_text": str(job.get("when_text") or ""),
        "detail": detail,
        "check": str(job.get("check") or ""),
        "open": "docs/AUTOMATIONS.md",
    }


def load_autotasks(hub: Path) -> list[dict]:
    common = parse_autotasks(read_text(hub / "config" / "autotasks.yaml"))
    jobs = {job["id"]: dict(job, scope="common") for job in common}
    if len(jobs) != len(common):
        raise ValueError("Повтор id в config/autotasks.yaml")

    local_app_data = os.environ.get("LOCALAPPDATA")
    if not local_app_data:
        return list(jobs.values())
    local_path = Path(local_app_data) / "AI-Hub" / "automations" / "autotasks.yaml"
    if not local_path.is_file():
        return list(jobs.values())
    text = local_path.read_text(encoding="utf-8-sig")
    match = re.search(r"^hub: (.+)$", text, re.M)
    if not match:
        raise ValueError(f"Нет привязки hub в {local_path}")
    if Path(match[1]).resolve() != hub.resolve():
        return list(jobs.values())

    seen = set()
    for job in parse_autotasks(text):
        job_id = job["id"]
        if job_id in seen:
            raise ValueError(f"Повтор id {job_id} в {local_path}")
        seen.add(job_id)
        if job_id in jobs:
            allowed = {"id", "schedule_id", "since"}
            if job.get("cycle_runner") == "true" and job.get("source_kind") in ("windows", "dot"):
                allowed = {"id", "source_kind", "source_note", "source_script", "automation_id", "cycle_runner", "since"}
            if jobs[job_id].get("source_kind") != "dsh" or set(job) - allowed:
                raise ValueError(f"Недопустимая локальная привязка {job_id}")
            jobs[job_id].update(job)
        else:
            jobs[job_id] = dict(job, scope="local")
    return list(jobs.values())


# --------------------------------------------------------------- сборка

def capabilities(docs, tasks):
    result = []
    for doc in docs:
        item = {key: doc[key] for key in ("name", "description", "cost", "path")}
        item.update(doc["card"])
        uses = [{"id": t["id"], "project": t["project"], "revision": rev}
                for t in tasks for name, rev in t.get("_verified", []) if name == doc["name"]]
        item["history"] = uses[:5]
        item["projects"] = sorted(set(item["projects"]) | {u["project"] for u in uses if u["project"]})
        missing = [r for r in item["requires"] if r in {"node", "npm", "python", "ffmpeg", "opencode"}
                   and not shutil.which(r)]
        if item["blocked"]:
            item["status"], item["reason"] = "Недоступно", item["blocked"]
        elif missing:
            item["status"], item["reason"] = "Требует настройки", "Не найдены в PATH: " + ", ".join(missing)
        elif any(u["revision"] == item["revision"] for u in uses):
            item["status"], item["reason"] = "Готово", "Проверено на этой версии инструкции."
        elif item["setup"]:
            item["status"], item["reason"] = "Требует настройки", item["setup"]
        else:
            item["status"], item["reason"] = "Не проверено", "Для этой версии пока нет отметки о проверке."
        result.append(item)
    return result


def track_changes(items, previous, stamp):
    old = {row["name"]: row for row in previous or [] if isinstance(row, dict) and "name" in row}
    for item in items:
        before = old.get(item["name"])
        if not before:
            item["change"] = "Новое"
            item["changed"] = stamp if previous is not None else item["added"]
        elif any(before.get(k) != v for k, v in item.items() if k not in ("change", "changed")):
            item["change"], item["changed"] = "Обновлено", stamp
        else:
            item["change"], item["changed"] = before.get("change"), before.get("changed")


def dlp_projection(hub: Path) -> dict:
    """Configuration metadata only; no provider call and no dictionary terms in output."""
    mode = "unavailable"
    try:
        from gate import dictionary_status
        result = dictionary_status(Path(os.environ.get("DLP_DICTIONARY") or (hub / "security/dictionary-ru.txt")))
        if isinstance(result, dict) and result.get("dictionary") in {"configured", "paused", "unavailable"}:
            mode = result["dictionary"]
    except (ImportError, OSError, UnicodeError, ValueError, TypeError, AttributeError):
        pass
    return {"dictionary": mode, "runtime_verified": False, "direct_cli_covered": False}


def build(hub: Path | None = None, now: datetime | None = None) -> dict:
    hub = Path(hub) if hub else HUB
    moment = (now or datetime.now()).replace(microsecond=0)

    agents = load_agents(hub)
    skill_docs = load_skill_docs(hub)
    knowledge_docs = load_knowledge_docs(hub)
    tasks = load_tasks(hub)
    catalog = capabilities(skill_docs, tasks)
    for task in tasks:
        task.pop("_verified", None)
    journal = load_journal(hub / "storage" / "journal.jsonl")
    merged = any(a["id"]=="technician" and a.get("legacy_roles")==["model-watch","backup"] for a in agents)
    histories = build_history(journal, tasks, moment,merged=merged)
    tasks_by_id = {task["id"]: task for task in tasks}

    for agent in agents:
        source = agent.pop("_source", "")
        text = agent.pop("_text", "")
        explicit_skills = re.findall(r"skills/([a-z0-9][a-z0-9-]*)", source)
        explicit_knowledge = KNOWLEDGE_REF_RE.findall(source)
        selected_skills = [
            doc for doc in skill_docs
            if agent["id"] in doc.get("agents", []) or doc["name"] in explicit_skills
        ]
        agent["skills"] = [
            {key: doc[key] for key in ("name", "title", "description", "level", "cost", "path")}
            for doc in selected_skills[:SKILLS_LIMIT]
        ]
        agent["knowledge"] = [
            {key: doc[key] for key in ("name", "title", "type", "updated", "description", "path")}
            for doc in pick_docs({"_text": text}, knowledge_docs, explicit_knowledge, KNOWLEDGE_LIMIT)
        ]
        zone = TASK_ZONES.get(agent["id"])
        direct_ids={agent["id"],*agent.get("legacy_roles",[])}
        in_zone = [task for task in tasks if (zone and zone(task)) or
                   (agent["id"]=="technician" and task.get("assignee") in direct_ids
                    and task["status"] in OPEN_STATUSES)]
        # «Последние» — задачи, где агент реально был задействован: его зона
        # или явный исполнитель. Список шире открытых, чтобы в детали была
        # видна не только текущая очередь, но и недавняя работа.
        involved = [
            task for task in tasks
            if (zone and zone(task)) or task.get("assignee") in direct_ids
        ]
        agent["tasks"] = {
            "open": in_zone[:TASKS_LIMIT],
            "recent": involved[:TASKS_LIMIT],
            "total": len(in_zone),
        }
        agent["history"] = histories.get(agent["id"], [])

    autotasks = []
    jobs = load_autotasks(hub)
    groups: dict[str, list[dict]] = {}
    indexed = {job["id"]: job for job in jobs}
    # У локальной догоняющей проверки нет отдельного результата: она смотрит
    # тот же недельный журнал. Объединяем только явно связанные источники.
    for job in jobs:
        parent_id = str(job.get("monitor_with") or "")
        parent = indexed.get(parent_id, {})
        if (parent_id and parent_id != job["id"] and not parent.get("monitor_with")
                and job.get("scope") == parent.get("scope") == "local"
                and job.get("source_kind") == parent.get("source_kind") == "dsh"
                and job.get("state") == parent.get("state") == "log-mtime"
                and job.get("log_path") and job["log_path"] == parent.get("log_path")):
            groups.setdefault(parent_id, []).append(job)
    reserve_ids = {job["id"] for group in groups.values() for job in group}
    for job in jobs:
        if job["id"] in reserve_ids:
            continue
        if job.get("parent") == "backup" and any(j["id"] == "backup" for j in jobs):
            continue
        item = autotask_status(job, hub, moment)
        if job.get("disabled_since"):
            item.update(status="disabled", status_label="Отключено", next_run=None,
                        next_text="отключено", when_text="отключено с " + job["disabled_since"],
                        detail=job.get("source_note", ""))
            item["schedule"] = {"kind": "manual", "text": item["when_text"], "minutes": None}
        if job["id"] == "backup":
            parts = [j for j in jobs if j.get("parent") == "backup"]
            if parts:
                item["source"]["script"] = parts[0]["runner"]
                item["source"]["note"] = "AI-Hub backup · единый запуск"
                sections = [item["detail"]]
                for part in parts:
                    child = autotask_status(part, hub, moment)
                    item["what"] += " " + part["what"] + "."
                    sections.append(f"{child['name']} — {child['status_label']} {child['last_text']} {child['detail']}")
                    if child["status"] != "ok" and item["status"] == "ok":
                        item["status"] = "attention"
                        item["status_label"] = STATUS_LABELS["attention"]
                item["detail"] = " | ".join(filter(None, sections))
        if job["id"] in groups:
            extra = ("Резервная ежедневная сверка на паузе; основной результат — в недельном журнале."
                     if all(child.get("disabled_since") for child in groups[job["id"]]) else
                     "Резервная сверка использует тот же журнал; статус её доставки не выдаётся за отдельный результат.")
            item["detail"] = " | ".join(filter(None, [item.get("detail"), extra]))
        # Machine-local legacy schedules keep their raw attribution and stable ID;
        # the published roster attaches them to the single canonical role.
        if merged and item["agent"] in ("backup", "model-watch"):
            item["source_role"] = item["agent"]
            item["agent"] = "technician"
        agent = next((entry for entry in agents if entry["id"] == item["agent"]), None)
        item["agent_name"] = agent["name"] if agent else item["agent"]
        autotasks.append(item)
    for agent in agents:
        agent["auto"] = [item["id"] for item in autotasks if item["agent"] == agent["id"]]

    open_tasks = [task for task in tasks if task["status"] in OPEN_STATUSES]
    week_ago = moment - timedelta(days=7)
    events_7d = sum(1 for record in journal
                    if (parse_dt(str(record.get("ts") or "")) or datetime.min) >= week_ago)
    # «Нет данных» — не поломка: задание могло ещё ни разу не запускаться.
    # Внимание — только реальные проблемы (ошибки источников, устаревшие данные).
    attention = [item for item in autotasks if item["status"] in ("attention", "stale")]
    unknown = [item for item in autotasks if item["status"] == "unknown"]
    return {
        "generated_at": iso(moment),
        "schema": 1,
        "summary": {
            "agents": len(agents),
            "auto_total": len(autotasks),
            "auto_ok": sum(1 for item in autotasks if item["status"] == "ok"),
            "auto_attention": len(attention),
            "auto_unknown": len(unknown),
            "open_tasks": len(open_tasks),
            "events_7d": events_7d,
        },
        "agents": agents,
        "capabilities": catalog,
        "dlp": dlp_projection(hub),
        "autotasks": autotasks,
    }


def render_table(report: dict) -> str:
    summary = report["summary"]
    flags = " · ".join(part for part in (
        f"внимание: {summary['auto_attention']}" if summary.get("auto_attention") else "",
        f"нет данных: {summary.get('auto_unknown', 0)}" if summary.get("auto_unknown") else "",
    ) if part) or "все в норме"
    lines = [f"агентов: {summary['agents']} · "
             f"автодействий: {summary['auto_total']} ({flags})", ""]
    for agent in report["agents"]:
        lines.append(f"{agent['name']:<12} {agent['role'][:52]}")
        lines.append(f"  задачи: {agent['tasks']['total']} · навыки: {len(agent['skills'])}"
                     f" · знания: {len(agent['knowledge'])} · события: {len(agent['history'])}")
    lines.append("")
    for item in report["autotasks"]:
        lines.append(f"{item['status_label']:<10} {item['name']:<22} {item['agent_name']:<12}"
                     f" {item['when_text']} · последний: {item['last_run'] or '—'}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001 — консоль может не поддерживать reconfigure
        pass
    parser = argparse.ArgumentParser(description="Агенты, навыки и автодействия для панели")
    parser.add_argument("--json", action="store_true", help="вывести JSON вместо таблицы")
    parser.add_argument("--out", default=None,
                        help="записать JSON в файл (например, storage/agents.json)")
    args = parser.parse_args(argv)
    report = build()
    if args.out:
        target = Path(args.out)
        if not target.is_absolute():
            target = HUB / target
        try:
            previous = json.loads(target.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            previous = None
        prior = previous.get("capabilities") if isinstance(previous, dict) else None
        track_changes(report["capabilities"], prior if isinstance(prior, list) else None, report["generated_at"])
        hubio.write_json_atomic(target, report)
    print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else render_table(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
