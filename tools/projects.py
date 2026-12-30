"""Проекты для рабочей панели Harness (вкладка «Проекты», T-9000).

Собирает storage/projects.json из локальных данных, без сети и без .env:

- паспорта ``projects/*/PROJECT.md`` — портфель, рабочая папка, ссылки, команды;
- карточки ``tasks/T-*.md`` — агрегаты, очередь, таймлайн и медиана закрытия;
- планы ``plans/P-*.md`` — эпики с шагами и «нужно от владельца»;
- ``storage/spend.json`` — деньги по проектам и дням (API + п.п. Codex).

Деньги панель пересчитывает в рубли сама по курсам ЦБ, поэтому здесь остаются
исходные суммы по валютам и дни трат. Если spend.json нет, поля пустые — панель
покажет «нет данных», а не ноль.

Запуск:
    py -3 -B tools/projects.py --out storage/projects.json
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from datetime import datetime, timedelta
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent

PERIODS = {"7": 7, "30": 30, "90": 90, "all": None}
WIP_STATUSES = {"RUNNING", "REVIEW"}
NEXT_STATUSES = {"QUEUED", "PLANNING"}
WAITING_STATUSES = {"WAITING_APPROVAL"}
BLOCKED_STATUSES = {"BLOCKED"}
FINAL_STATUSES = {"COMPLETED", "FAILED", "CANCELLED"}
OPEN_STATUSES = WIP_STATUSES | NEXT_STATUSES | WAITING_STATUSES | BLOCKED_STATUSES | {"DEFERRED"}

STALE_DAYS = 14
RECENT_DAYS = 14
HISTORY_LIMIT = 10
TIMELINE_DAYS = 90
DYNAMICS_WEEKS = 12

DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2})")
HISTORY_RE = re.compile(r"^\s*[-*]?\s*(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2})", re.M)
WORKDIR_RE = re.compile(r"Рабочая папка:\s*`([^`]+)`")

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hubio  # noqa: E402 — локальный модуль хаба
import spend  # noqa: E402 — карточки, закрытия, история


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return ""


def read_json(path: Path) -> dict:
    try:
        data = json.loads(read_text(path))
    except (json.JSONDecodeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def parse_dt(value) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    match = DATE_RE.match(text)
    if not match:
        return None
    try:
        return datetime.strptime(f"{match.group(1)} {match.group(2)}", "%Y-%m-%d %H:%M")
    except ValueError:
        return None


def epoch(moment: datetime | None) -> int | None:
    return int(moment.timestamp()) if moment else None


def day_of(stamp: int | None) -> str | None:
    if not stamp:
        return None
    return datetime.fromtimestamp(stamp).strftime("%Y-%m-%d")


def _int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _number(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _add_money(target: dict, source: dict) -> None:
    for currency, amount in (source or {}).items():
        target[currency] = round(target.get(currency, 0) + _number(amount), 4)


def _task_ids(value) -> list[str]:
    if isinstance(value, list):
        items = value
    else:
        items = re.findall(r"T-\d{4}", str(value or ""))
    return [str(item).strip() for item in items if str(item).strip()]


def _section(text: str, heading: str) -> str:
    match = re.search(rf"^## {re.escape(heading)}\s*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    return match.group(1).strip() if match else ""


def _bullets(block: str) -> list[str]:
    return [re.sub(r"^[-*]\s*", "", line).strip()
            for line in block.splitlines() if line.strip().startswith(("-", "*"))]


# --------------------------------------------------------------- паспорта

def parse_project(path: Path) -> dict | None:
    text = read_text(path)
    if not text:
        return None
    folder = path.parent.name
    heading = next((line.strip("# ").strip() for line in text.splitlines()
                    if line.startswith("# ")), "")
    project_id = folder
    match = re.search(r"PROJECT(?:\.md)?\s*[:\u2014-]\s*(\S+)", heading)
    if match:
        project_id = match.group(1).strip()
    project_id = project_id or folder

    workdir = ""
    found = WORKDIR_RE.search(text)
    if found:
        workdir = found.group(1).strip()

    links = []
    for name in ("PROJECT.md", "STATE.md", "DECISIONS.md", "ROADMAP.md"):
        candidate = path.parent / name
        if candidate.is_file():
            links.append({"label": name, "path": f"projects/{folder}/{name}"})

    environment = [line for line in _bullets(_section(text, "Рабочие папки"))
                   if line and not line.startswith("Рабочая папка:")]
    return {
        "id": project_id,
        "title": project_id,
        "workdir": workdir,
        "passport": f"projects/{folder}/PROJECT.md",
        "links": links,
        "environment": environment,
        "commands": {
            "list": f'py -3 -B tools/hub.py task list --project "{project_id}"',
            "create": f'py -3 -B tools/hub.py task new "<название>" --project "{project_id}"',
        },
        "_folder": folder,
    }


def load_projects(hub: Path) -> list[dict]:
    directory = hub / "projects"
    projects = []
    if not directory.is_dir():
        return projects
    for path in sorted(directory.glob("*/PROJECT.md")):
        if path.parent.name.startswith("_"):
            continue
        project = parse_project(path)
        if project:
            projects.append(project)
    projects.sort(key=lambda item: item["id"].lower())
    return projects


# ------------------------------------------------------------------ задачи

def load_tasks(hub: Path) -> list[dict]:
    """Карточки с датами создания/закрытия и последним событием истории."""
    cards = spend.task_cards(hub / "tasks", hub / "storage" / "journal.jsonl")
    directory = hub / "tasks"
    if not directory.is_dir():
        return []
    tasks = []
    for path in sorted(directory.glob("T-*.md")):
        text = read_text(path)
        meta, _body = hubio.parse_frontmatter(text)
        task_id = str(meta.get("id") or "")
        if not task_id:
            continue
        card = cards.get(task_id) or {}
        history = [parse_dt(f"{match.group(1)} {match.group(2)}")
                   for match in HISTORY_RE.finditer(text)]
        history = [moment for moment in history if moment]
        updated = max(history) if history else parse_dt(meta.get("created"))
        tasks.append({
            "id": task_id,
            "title": str(meta.get("title") or card.get("title") or ""),
            "status": str(meta.get("status") or card.get("status") or ""),
            "project": str(meta.get("project") or card.get("project") or ""),
            "assignee": str(meta.get("assignee") or card.get("assignee") or ""),
            "level": str(meta.get("level") or ""),
            "created": str(meta.get("created") or card.get("created") or ""),
            "created_ts": card.get("created_ts") or epoch(parse_dt(meta.get("created"))),
            "closed_ts": card.get("closed_ts"),
            "updated_ts": epoch(updated),
            "path": f"tasks/{path.name}",
            "open": f"task context {task_id}",
        })
    tasks.sort(key=lambda item: (item.get("created_ts") or 0, item["id"]), reverse=True)
    return tasks


def task_item(task: dict) -> dict:
    return {key: task.get(key) for key in (
        "id", "title", "status", "project", "assignee", "created", "created_ts",
        "closed_ts", "updated_ts", "path", "open")}


def _is_open(task: dict) -> bool:
    return task.get("status") in OPEN_STATUSES


def _recent(task: dict, now: int, days: int = RECENT_DAYS) -> bool:
    stamp = task.get("closed_ts") or 0
    return bool(stamp and now - stamp <= days * 86400)


# ------------------------------------------------------------------- планы

def parse_plan(path: Path) -> dict | None:
    text = read_text(path)
    meta, _body = hubio.parse_frontmatter(text)
    plan_id = str(meta.get("id") or "")
    if not plan_id:
        return None
    steps = []
    for index, line in enumerate(_section(text, "Шаги").splitlines(), start=1):
        match = re.match(r"^-\s*\[([ xX])\]\s*(.+)$", line.strip())
        if not match:
            continue
        done = match.group(1).lower() == "x"
        steps.append({
            "id": str(index),
            "title": match.group(2).strip(),
            "status": "DONE" if done else "TODO",
            "done": done,
        })
    next_step = next((step["title"] for step in steps if not step["done"]), "")
    owner = _bullets(_section(text, "Нужно от владельца"))
    waiting = {"on": "owner", "text": owner[0]} if owner else None
    return {
        "id": plan_id,
        "title": str(meta.get("title") or ""),
        "status": str(meta.get("status") or ""),
        "project": str(meta.get("project") or ""),
        "updated": str(meta.get("updated") or ""),
        "path": f"plans/{path.name}",
        "tasks": _task_ids(meta.get("tasks")),
        "steps": steps,
        "next_step": next_step,
        "waiting": waiting,
        "updated_ts": epoch(parse_dt(meta.get("updated")) or parse_dt(meta.get("created"))),
    }


def load_plans(hub: Path) -> list[dict]:
    directory = hub / "plans"
    plans = []
    if not directory.is_dir():
        return plans
    for path in sorted(directory.glob("P-*.md")):
        plan = parse_plan(path)
        if plan:
            plans.append(plan)
    return plans


# ------------------------------------------------------------------ деньги

def spend_by_project(hub: Path) -> dict:
    report = read_json(hub / "storage" / "spend.json")
    return report.get("periods") if isinstance(report.get("periods"), dict) else {}


def money_block(row: dict | None, start: int | None) -> dict:
    row = row or {}
    days = row.get("by_day") if isinstance(row.get("by_day"), list) else []
    return {
        "days": days,
        "money": row.get("money") if isinstance(row.get("money"), dict) else {},
        "codex_5h": row.get("codex_5h") or 0,
        "codex_week": row.get("codex_week") or 0,
        "sessions": row.get("sessions") or 0,
        "estimate_gaps": row.get("estimate_gaps"),
        "start": start,
    }


def period_block(rows: dict, project: str, key: str, tasks: list[dict], now: int) -> dict:
    span = PERIODS[key]
    start = None if span is None else now - span * 86400
    block_rows = (rows.get(key) or {}).get("by_project") or []
    row = next((item for item in block_rows
                if str(item.get("project") or "без проекта") == project), None)
    block = money_block(row, start)
    closed = [task for task in tasks if task.get("closed_ts")
              and (start is None or task["closed_ts"] >= start)]
    durations = [(task["closed_ts"] - task["created_ts"]) / 3600
                 for task in closed if task.get("created_ts")]
    block.update({
        "closed": len(closed),
        "lead_count": len(durations),
        "lead_hours": round(statistics.median(durations), 1) if durations else None,
    })
    return block


def merge_unattributed(periods: dict, known: set[str]) -> dict:
    """Строки spend.json без паспорта проекта не теряются — уходят в «без проекта»."""
    result = {"periods": {}, "folders": []}
    keys = list(PERIODS)
    all_money: dict = {}
    all_days: dict[str, dict] = {}
    all_sessions = 0
    all_codex_week = 0.0
    all_codex_5h = 0.0
    all_gaps = None
    for key in keys:
        block_rows = (periods.get(key) or {}).get("by_project") or []
        money: dict = {}
        days: dict[str, dict] = {}
        sessions = 0
        codex_week = 0.0
        codex_5h = 0.0
        gaps = None
        for row in block_rows:
            project = str(row.get("project") or "без проекта")
            if project in known:
                continue
            sessions += _int(row.get("sessions"))
            _add_money(money, row.get("money") or {})
            codex_week += _number(row.get("codex_week"))
            codex_5h += _number(row.get("codex_5h"))
            if isinstance(row.get("estimate_gaps"), dict):
                gaps = gaps if gaps is not None else {"unknown_price": 0, "missing_week": 0}
                for field in gaps:
                    gaps[field] += _int(row["estimate_gaps"].get(field))
            for day in row.get("by_day") or []:
                bucket = days.setdefault(str(day.get("day")), {
                    "money": {}, "sessions": 0, "codex_5h": 0.0, "codex_week": 0.0,
                })
                _add_money(bucket["money"], day.get("money") or {})
                bucket["sessions"] += _int(day.get("sessions"))
                bucket["codex_5h"] = round(bucket["codex_5h"] + _number(day.get("codex_5h")), 1)
                bucket["codex_week"] = round(bucket["codex_week"] + _number(day.get("codex_week")), 1)
        result["periods"][key] = {
            "days": [{"day": day, **row} for day, row in sorted(days.items())],
            "money": money,
            "sessions": sessions,
            "codex_week": round(codex_week, 1),
            "codex_5h": round(codex_5h, 1),
            "estimate_gaps": gaps,
        }
        if key == "all":
            all_money, all_days, all_gaps = money, days, gaps
            all_sessions, all_codex_week, all_codex_5h = sessions, codex_week, codex_5h
    result.update({
        "money": all_money,
        "days": [{"day": day, **row} for day, row in sorted(all_days.items())],
        "sessions": all_sessions,
        "codex_week": round(all_codex_week, 1),
        "codex_5h": round(all_codex_5h, 1),
        "estimate_gaps": all_gaps,
    })
    return result


def timeline(tasks: list[dict], now: int, days: int = TIMELINE_DAYS) -> list[dict]:
    today = datetime.fromtimestamp(now).date()
    start = today - timedelta(days=days - 1)
    rows = {}
    for task in tasks:
        for stamp, key in ((task.get("created_ts"), "created"), (task.get("closed_ts"), "closed")):
            if not stamp:
                continue
            day = datetime.fromtimestamp(stamp).date()
            if day < start:
                continue
            row = rows.setdefault(day.isoformat(), {"day": day.isoformat(), "created": 0, "closed": 0})
            row[key] += 1
    return [rows.get((start + timedelta(days=offset)).isoformat(),
                     {"day": (start + timedelta(days=offset)).isoformat(),
                      "created": 0, "closed": 0})
            for offset in range(days)]


def dynamics(tasks: list[dict], days_money: list[dict], now: int, weeks: int = DYNAMICS_WEEKS) -> list[dict]:
    today = datetime.fromtimestamp(now).date()
    monday = today - timedelta(days=today.weekday())
    starts = [monday - timedelta(days=7 * offset) for offset in range(weeks - 1, -1, -1)]
    rows = {start.isoformat(): {"week": start.isoformat(), "created": 0, "closed": 0,
                                "money": {}, "codex_week": 0.0} for start in starts}
    for task in tasks:
        for stamp, key in ((task.get("created_ts"), "created"), (task.get("closed_ts"), "closed")):
            if not stamp:
                continue
            day = datetime.fromtimestamp(stamp).date()
            week = day - timedelta(days=day.weekday())
            row = rows.get(week.isoformat())
            if row:
                row[key] += 1
    for day in days_money or []:
        moment = parse_dt(str(day.get("day")))
        if moment is None:
            continue
        week = moment.date() - timedelta(days=moment.date().weekday())
        row = rows.get(week.isoformat())
        if row is None:
            continue
        _add_money(row["money"], day.get("money") or {})
        row["codex_week"] = round(row["codex_week"] + _number(day.get("codex_week")), 1)
    return [rows[start.isoformat()] for start in starts]


# ------------------------------------------------------------------ очередь

def queue(tasks: list[dict], now: int) -> dict:
    def ordered(items, key, reverse=False):
        return [task_item(task) for task in sorted(items, key=key, reverse=reverse)][:HISTORY_LIMIT]

    return {
        "now": ordered([task for task in tasks if task["status"] in WIP_STATUSES],
                       key=lambda task: (task.get("updated_ts") or 0), reverse=True),
        "next": ordered([task for task in tasks if task["status"] in NEXT_STATUSES],
                        key=lambda task: (task.get("created_ts") or 0)),
        "owner": ordered([task for task in tasks if task["status"] in WAITING_STATUSES],
                         key=lambda task: (task.get("created_ts") or 0)),
        "blocked": ordered([task for task in tasks if task["status"] in BLOCKED_STATUSES],
                           key=lambda task: (task.get("updated_ts") or 0), reverse=True),
        "recent": ordered([task for task in tasks if _recent(task, now)],
                          key=lambda task: (task.get("closed_ts") or 0), reverse=True),
    }


def attention_for(tasks: list[dict], plans: list[dict], activity: dict, now: int) -> list[dict]:
    reasons = []
    blocked = sum(1 for task in tasks if task["status"] in BLOCKED_STATUSES)
    waiting = sum(1 for task in tasks if task["status"] in WAITING_STATUSES)
    drafts = sum(1 for plan in plans if plan["status"] == "DRAFT")
    if blocked:
        reasons.append({"code": "blocked", "text": f"блок: {blocked}"})
    if waiting or drafts:
        parts = []
        if waiting:
            parts.append(f"задачи {waiting}")
        if drafts:
            parts.append(f"планы {drafts}")
        reasons.append({"code": "owner", "text": "ждут вас: " + ", ".join(parts)})
    last = activity.get("last")
    if last and any(_is_open(task) and task.get("status") != "DEFERRED" for task in tasks) \
            and now - last > STALE_DAYS * 86400:
        days = (now - last) // 86400
        reasons.append({"code": "stale", "text": f"застой {days} дн."})
    return reasons


def spend_attention(periods_block: dict) -> dict | None:
    """Рост расхода: неделя больше двухнедельного темпа за 90 дней.

    Валюты не складываются: сравнение идёт по каждой валюте отдельно, потому
    что курсы считает панель, а не сборщик.
    """
    week = (periods_block.get("7") or {}).get("money") or {}
    long = (periods_block.get("90") or {}).get("money") or {}
    for currency, amount in week.items():
        baseline = _number(long.get(currency)) / 90 * 7
        if baseline > 0 and _number(amount) > baseline * 2:
            return {"code": "spend", "text": f"рост расхода: {currency} {_number(amount):.2f} за 7 дн."}
    return None


# ------------------------------------------------------------------- сборка

def build(hub: Path | None = None, now: datetime | None = None) -> dict:
    hub = Path(hub) if hub else HUB
    moment = (now or datetime.now()).replace(microsecond=0)
    stamp = int(moment.timestamp())

    projects = load_projects(hub)
    tasks = load_tasks(hub)
    plans = load_plans(hub)
    periods = spend_by_project(hub)
    tasks_by_project: dict[str, list[dict]] = {}
    for task in tasks:
        tasks_by_project.setdefault(task.get("project") or "", []).append(task)
    plans_by_project: dict[str, list[dict]] = {}
    for plan in plans:
        plans_by_project.setdefault(plan.get("project") or "", []).append(plan)

    result_projects = []
    attention = []
    for project in projects:
        own_tasks = tasks_by_project.get(project["id"], [])
        own_plans = plans_by_project.get(project["id"], [])
        open_tasks = [task for task in own_tasks if _is_open(task)]
        activity_stamps = [task.get("updated_ts") for task in own_tasks]
        activity_stamps += [plan.get("updated_ts") for plan in own_plans]
        activity_stamps = [value for value in activity_stamps if value]
        last = max(activity_stamps) if activity_stamps else None
        activity = {
            "last": last,
            "day": day_of(last),
            "text": _activity_text(own_tasks, own_plans, last),
        }
        block = {
            "open": len(open_tasks),
            "wip": sum(1 for task in own_tasks if task["status"] in WIP_STATUSES),
            "waiting": sum(1 for task in own_tasks if task["status"] in WAITING_STATUSES),
            "blocked": sum(1 for task in own_tasks if task["status"] in BLOCKED_STATUSES),
        }
        plans_block = {
            "draft": sum(1 for plan in own_plans if plan["status"] == "DRAFT"),
            "active": sum(1 for plan in own_plans if plan["status"] == "ACTIVE"),
        }
        periods_block = {key: period_block(periods, project["id"], key, own_tasks, stamp)
                         for key in PERIODS}
        reasons = attention_for(own_tasks, own_plans, activity, stamp)
        growth = spend_attention(periods_block)
        if growth:
            reasons.append(growth)
        all_days = (periods_block["all"].get("days") or [])
        item = {
            "id": project["id"],
            "title": project["title"],
            "workdir": project["workdir"],
            "passport": project["passport"],
            "links": project["links"],
            "environment": project["environment"],
            "commands": project["commands"],
            "tasks": block,
            "plans": plans_block,
            "activity": activity,
            "attention": reasons,
            "queue": queue(own_tasks, stamp),
            "plans_list": sorted(
                [{key: plan[key] for key in (
                    "id", "title", "status", "path", "steps", "next_step", "waiting")}
                 for plan in own_plans],
                key=lambda plan: (plan["status"] != "ACTIVE", plan["id"])),
            "timeline": timeline(own_tasks, stamp),
            "dynamics": dynamics(own_tasks, all_days, stamp),
            "periods": periods_block,
            "money": periods_block["all"],
        }
        result_projects.append(item)
        if reasons:
            attention.append({
                "project": project["id"],
                "title": project["title"],
                "reasons": reasons,
            })

    known = {project["id"] for project in projects}
    unattributed = merge_unattributed(periods, known)
    order = {"blocked": 0, "owner": 1, "stale": 2, "spend": 3}
    attention.sort(key=lambda item: (min(order.get(reason["code"], 9) for reason in item["reasons"]),
                                     item["project"]))
    return {
        "generated_at": moment.isoformat(timespec="seconds"),
        "schema": 1,
        "summary": {
            "projects": len(result_projects),
            "active": sum(1 for project in result_projects
                          if project["tasks"]["open"] or project["plans"]["draft"]
                          or project["plans"]["active"]),
            "wip": sum(project["tasks"]["wip"] for project in result_projects),
            "waiting": sum(project["tasks"]["waiting"] for project in result_projects),
            "attention": len(attention),
        },
        "projects": result_projects,
        "attention": attention,
        "unattributed": unattributed,
    }


def _activity_text(tasks: list[dict], plans: list[dict], last: int | None) -> str:
    if not last:
        return ""
    for task in tasks:
        if task.get("updated_ts") == last:
            return f"{task['id']}: {task.get('status') or '—'}"
    for plan in plans:
        if plan.get("updated_ts") == last:
            return f"{plan['id']}: {plan.get('status') or '—'}"
    return ""


def render_table(report: dict) -> str:
    lines = [f"Проекты: {report['summary']['projects']} (активных {report['summary']['active']})"]
    for project in report["projects"]:
        lines.append(
            f"  {project['id']}: открыто {project['tasks']['open']}, "
            f"в работе {project['tasks']['wip']}, ждут {project['tasks']['waiting']}, "
            f"блок {project['tasks']['blocked']}")
    if report["attention"]:
        lines.append("Требуют внимания:")
        for item in report["attention"]:
            lines.append(f"  {item['project']}: " + "; ".join(
                reason["text"] for reason in item["reasons"]))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001 — консоль может не поддерживать reconfigure
        pass
    parser = argparse.ArgumentParser(description="Проекты для рабочей панели")
    parser.add_argument("--hub", default=str(HUB), help="корень хаба (для тестов)")
    parser.add_argument("--out", default=None,
                        help="записать JSON в файл (например, storage/projects.json)")
    parser.add_argument("--json", action="store_true", help="вывести JSON вместо таблицы")
    parser.add_argument("--now", default=None, help="дата сборки YYYY-MM-DD (для тестов)")
    args = parser.parse_args(argv)
    moment = datetime.fromisoformat(args.now) if args.now else None
    report = build(Path(args.hub), moment)
    if args.out:
        target = Path(args.out)
        if not target.is_absolute():
            target = Path(args.hub) / target
        hubio.write_json_atomic(target, report)
    print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else render_table(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
