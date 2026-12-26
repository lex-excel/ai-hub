"""Очередь внимания: что требует решения человека прямо сейчас.

Паттерн взят у Archon (attention items) и compozy: агент и панель показывают
не список всех карточек, а короткий ранжированный список того, где без человека
не обойтись — согласование, проверка результата, блокировка, зависшая работа,
деньги. Инструмент ничего не меняет и не тратит: только читает карточки,
storage/economy.json и config/routes.yaml.

Использование:
    python tools/attention.py
    python tools/attention.py --json --limit 10
    python tools/attention.py --stale-hours 12 --all
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB / "tools"))

import hubio  # noqa: E402

TASKS_DIR = HUB / "tasks"
PLANS_DIR = HUB / "plans"
ECONOMY_FILE = HUB / "storage" / "economy.json"
ROUTES_FILE = HUB / "config" / "routes.yaml"

# Ранг важности статуса: чем выше, тем раньше в очереди.
STATUS_RANK = {
    "WAITING_APPROVAL": 90,
    "BLOCKED": 85,
    "FAILED": 70,
    "REVIEW": 60,
    "RUNNING": 40,
    "QUEUED": 20,
}
PRIORITY_RANK = {"critical": 40, "high": 30, "normal": 20, "low": 10}

# Правила: статус -> (тип, почему, что делать, как).
STATUS_RULES = {
    "WAITING_APPROVAL": (
        "approval",
        "постановка ждёт согласования владельца",
        "прочитать постановку и либо согласовать, либо вернуть в PLANNING",
        "python tools/hub.py task show {id}",
    ),
    "BLOCKED": (
        "blocked",
        "задача заблокирована и не двигается",
        "прочитать причину в карточке и снять блок или отменить задачу",
        "python tools/hub.py task context {id}",
    ),
    "FAILED": (
        "failed",
        "исполнение завершилось ошибкой",
        "решить: перезапуск в RUNNING или отмена",
        "python tools/hub.py task context {id}",
    ),
    "REVIEW": (
        "review",
        "результат готов к приёмке",
        "проверить артефакт по критериям готовности: закрыть или вернуть в RUNNING",
        "python tools/hub.py task context {id}",
    ),
}

PAID_UNTIL_RE = re.compile(r'^codex_paid_until:\s*"?([0-9]{4}-[0-9]{2}-[0-9]{2})"?', re.M)


def _age_days(mtime: float, now: datetime) -> float:
    return max(0.0, (now - datetime.fromtimestamp(mtime)).total_seconds() / 86400)


def _card_files(tasks_dir: Path):
    return sorted(Path(tasks_dir).glob("T-[0-9][0-9][0-9][0-9]*.md"))


def panel_receipts(*, tasks_dir: Path = TASKS_DIR,
                   artifacts_dir: Path | None = None, limit: int = 5) -> dict:
    """Индекс запусков L0/L1 для локального пульта; не выгружает полные артефакты."""
    import math

    artifacts_dir = Path(artifacts_dir) if artifacts_dir is not None else Path(tasks_dir).parent / "artifacts"
    result = {}
    for card in _card_files(tasks_dir):
        try:
            meta, _ = hubio.read_card(card)
        except (OSError, ValueError):
            continue
        task_id = str(meta.get("id") or "")
        if meta.get("level") not in ("L0", "L1") or not re.fullmatch(r"T-\d{4,}", task_id):
            continue
        task_path = artifacts_dir / task_id
        if task_path.is_symlink() or not task_path.is_dir():
            continue
        paths = sorted(task_path.glob("*/run.json"), reverse=True)
        entries = []
        for path in paths[:max(0, limit)]:
            if (path.is_symlink() or path.parent.is_symlink()
                    or not path.resolve().is_relative_to(artifacts_dir.resolve())):
                continue
            try:
                if path.stat().st_size > 1024 * 1024:
                    continue
                run = json.loads(path.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                continue
            if (not isinstance(run, dict) or run.get("task") != task_id
                    or run.get("executed") is not True):
                continue
            row = {}
            for key in ("route", "model", "worker", "effort", "part_id"):
                val = run.get(key)
                if isinstance(val, str) and re.fullmatch(r"[A-Za-z0-9_./:+-]{1,120}", val):
                    row[key] = val
            select = run.get("model_selection")
            why = select.get("why") if isinstance(select, dict) else None
            if isinstance(why, str):
                row["why"] = " ".join(why.split())[:250]
            accounting = run.get("budget")
            if isinstance(accounting, dict):
                status = accounting.get("status")
                if status in ("settled", "pending_reconciliation", "released"):
                    row["accounting"] = status
                for key in ("actual_rub", "reserved_rub"):
                    val = accounting.get(key)
                    if type(val) in (int, float) and 0 <= val <= 1e9 and math.isfinite(val):
                        row[key] = val
            row["ok"] = run.get("ok") is True
            row["id"] = path.parent.name
            entries.append(row)
        if entries:
            result[task_id] = {"runs": entries, "truncated": len(paths) > limit}
    return result


def _money_items(economy_file: Path, routes_file: Path, now: datetime) -> list[dict]:
    """Деньги: только сигнал и ссылка, без сумм (уровень L2 не уходит в чат)."""
    items: list[dict] = []
    if economy_file.exists():
        try:
            data = json.loads(economy_file.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            data = {}
        # subscription-due разворачивается отдельным пунктом с датой — не дублируем.
        warnings = [w for w in (data.get("warnings") or [])
                    if str(w.get("severity", "")).lower() in ("warn", "error", "critical")
                    and str(w.get("code", "")) != "subscription-due"]
        if warnings:
            codes = ", ".join(sorted({str(w.get("code", "warn")) for w in warnings}))
            items.append({
                "id": "ECONOMY",
                "kind": "money",
                "title": "Предупреждения экономики",
                "status": "WARN",
                "priority": "high",
                "reason": f"сигналов: {len(warnings)} ({codes})",
                "recommendation": "открыть экономический обзор локально и решить по деньгам",
                "action": "python tools/dispatch.py economy",
                "age_days": 0.0,
                "score": 65,
            })
    if routes_file.exists():
        try:
            text = routes_file.read_text(encoding="utf-8-sig")
        except OSError:
            text = ""
        match = PAID_UNTIL_RE.search(text)
        if match:
            try:
                until = datetime.strptime(match.group(1), "%Y-%m-%d")
            except ValueError:
                until = None
            if until is not None:
                left = (until.date() - now.date()).days
                if 0 <= left <= 7:
                    items.append({
                        "id": "CODEX",
                        "kind": "money",
                        "title": "Подписка Codex истекает",
                        "status": "WARN",
                        "priority": "high",
                        "reason": f"до {until.strftime('%d.%m')} осталось {left} дн.; "
                                  "маршрут standard (правки кода) без исполнителя",
                        "recommendation": "продлить подписку или заранее перевести правки "
                                          "кода на другой маршрут",
                        "action": "python tools/dispatch.py economy",
                        "age_days": 0.0,
                        "score": 88 - left,
                    })
    return items


def collect(*, tasks_dir: Path = TASKS_DIR, plans_dir: Path | None = None, economy_file: Path = ECONOMY_FILE,
            routes_file: Path = ROUTES_FILE, stale_hours: float = 24.0,
            include_all: bool = False, dashboard: bool = False, now: datetime | None = None) -> list[dict]:
    """Собрать и отсортировать очередь. Ничего не пишет."""
    now = now or datetime.now()
    items: list[dict] = []
    details = {}
    task_status = {}
    for path in _card_files(tasks_dir):
        try:
            meta, body = hubio.read_card(path)
            mtime = path.stat().st_mtime
        except (OSError, ValueError):
            continue
        task_id = str(meta.get("id") or path.name.split("-")[0])
        status = str(meta.get("status") or "").upper()
        priority = str(meta.get("priority") or "normal").lower()
        title = str(meta.get("title") or path.stem)
        age = _age_days(mtime, now)
        base = STATUS_RANK.get(status, 0)
        event_wait = status == "RUNNING" and bool(meta.get("wait_reason"))
        task_status[task_id] = "WAITING_EVENT" if event_wait else status

        if dashboard and meta.get("level") in ("L0", "L1"):
            def summary(name):
                found = re.search(rf"^## {name}[ \t]*\r?\n(.*?)(?=^## |\Z)", body, re.M | re.S)
                return " ".join(found[1].split())[:350] if found else ""
            details[task_id] = {"project": meta.get("project") or "general",
                                "goal": summary("Цель"), "checks": summary("Критерии готовности")}
            history = re.split(r"^## История[ \t]*$", body, flags=re.M)[-1] if "## История" in body else ""
            scope = meta.get("approved_scope") or meta.get("paused_scope")
            history = "\n".join(line.split(" [checkpoint:", 1)[0] for line in history.splitlines()
                                if "[checkpoint:" not in line or f"[checkpoint:{scope}]" in line)
            notes = re.findall(r"(?im)^- [^\n]*?следующий шаг\s*:\s*([^\r\n]+)", history)
            if notes and status in ("RUNNING", "BLOCKED"):
                details[task_id]["recommendation"] = notes[-1].split(" · Готово:", 1)[0][:240]
        if event_wait:
            # A declared event wait is not a hung executor. Alert only when its explicit local deadline arrives.
            due = meta.get("wait_due") or ""
            try:
                due_at = datetime.strptime(due, "%Y-%m-%d %H:%M") if due else None
            except ValueError:
                due_at = None
            if due_at is not None and due_at <= now:
                items.append({"id": task_id, "kind": "wait_due", "title": title, "status": status,
                              "priority": priority, "wait_due": due, "reason": f"срок ожидания события истёк: {due}",
                              "recommendation": "проверить наступление события; продолжить только после подтверждения",
                              "action": f"python tools/hub.py task context {task_id}",
                              "age_days": round(age, 1), "score": 75 + PRIORITY_RANK.get(priority, 20)})
            continue
        rule = STATUS_RULES.get(status)
        if dashboard and status == "RUNNING" and age * 24 < stale_hours:
            rule = ("running", "в работе", "открыть контекст и последний шаг",
                    "python tools/hub.py task context {id}")
        if dashboard and status == "QUEUED":
            rule = ("queued", "в очереди", "сверить постановку и доступность модели",
                    "python tools/dispatch.py brief {id}")
        if rule:
            kind, reason, advice, action = rule
            items.append({
                "id": task_id,
                "kind": kind,
                "title": title,
                "status": status,
                "priority": priority,
                "reason": reason,
                "recommendation": advice,
                "action": action.format(id=task_id),
                "age_days": round(age, 1),
                "score": base + PRIORITY_RANK.get(priority, 20) + min(age, 30),
            })
            continue

        if status == "RUNNING" and age * 24 >= stale_hours:
            items.append({
                "id": task_id,
                "kind": "stale",
                "title": title,
                "status": status,
                "priority": priority,
                "reason": f"в работе без обновлений {age * 24:.0f} ч",
                "recommendation": "проверить, жив ли исполнитель; при необходимости "
                                  "продолжить работу с заметкой",
                "action": f"python tools/hub.py task context {task_id}",
                "age_days": round(age, 1),
                "score": base + PRIORITY_RANK.get(priority, 20) + min(age, 30),
            })
            continue

        if include_all and status == "QUEUED" and priority in ("high", "critical"):
            items.append({
                "id": task_id,
                "kind": "queued",
                "title": title,
                "status": status,
                "priority": priority,
                "reason": "согласована, но не запущена",
                "recommendation": "запустить или снять с очереди",
                "action": f"python tools/hub.py task context {task_id}",
                "age_days": round(age, 1),
                "score": base + PRIORITY_RANK.get(priority, 20),
            })

    if dashboard:
        for item in items:
            item.update(details.get(item["id"], {}))
    # Pult already has a canonical dedicated owner-plans section. Only the standalone
    # attention CLI needs the plan rows, so dashboard task limits and counters are unchanged.
    if not dashboard:
        plan_root = Path(plans_dir) if plans_dir is not None else Path(tasks_dir).parent / "plans"
        if plan_root.is_dir():
            from balances import open_plans
            report = open_plans(plan_root, limit=len(list(plan_root.glob("P-*.md"))), task_status=task_status)
            task_ids = {item["id"] for item in items}
            for plan in report.get("items", []):
                if (plan.get("status") not in ("DRAFT", "ACTIVE", "PAUSED") or
                        (plan.get("waiting") or {}).get("on") != "owner"):
                    continue
                work = plan.get("work") or {}
                if work.get("state") == "review" and set(work.get("review") or []) <= task_ids:
                    continue  # already shown via its actual review tasks
                if plan.get("status") == "PAUSED":
                    continue  # deliberate deferral is not an urgent decision
                pid = plan.get("id") or ""
                if not re.fullmatch(r"P-\d{4,}", pid):
                    continue
                items.append({"id": pid, "kind": "plan_approval", "title": plan.get("title") or pid,
                              "status": plan["status"], "priority": "normal", "project": plan.get("project") or "general",
                              "reason": "план ожидает решения владельца",
                              "recommendation": "открыть план: согласовать, отложить или отказаться",
                              "action": f"python tools/hub.py plan show {pid}", "age_days": 0.0, "score": 55})
    items.extend(_money_items(economy_file, routes_file, now))
    items.sort(key=lambda item: (-item["score"], item["id"]))
    return items


def render(items: list[dict], now: datetime | None = None) -> str:
    now = now or datetime.now()
    lines = [f"Очередь внимания — {now.strftime('%Y-%m-%d %H:%M')} — {len(items)}"]
    if not items:
        lines.append("")
        lines.append("Ничего не требует человека: все карточки идут своим ходом.")
        return "\n".join(lines)
    for number, item in enumerate(items, 1):
        lines.append("")
        lines.append(f"{number}. [{item['priority']}] {item['id']} {item['title']} — {item['status']}")
        lines.append(f"   Почему: {item['reason']}")
        lines.append(f"   Что делать: {item['recommendation']}")
        lines.append(f"   Действие: {item['action']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    parser = argparse.ArgumentParser(description="Очередь внимания AI-Hub")
    parser.add_argument("--json", action="store_true", help="машинный вывод")
    parser.add_argument("--limit", type=int, default=20, help="сколько пунктов показать")
    parser.add_argument("--stale-hours", type=float, default=24.0,
                        help="через сколько часов RUNNING считается зависшей")
    parser.add_argument("--all", action="store_true", help="включая очередь QUEUED")
    args = parser.parse_args(argv)

    now = datetime.now()
    items = collect(stale_hours=args.stale_hours, include_all=args.all, now=now)
    if args.limit > 0:
        items = items[:args.limit]
    if args.json:
        payload = {
            "generated_at": now.strftime("%Y-%m-%d %H:%M"),
            "count": len(items),
            "items": items,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(render(items, now))
    return 0


if __name__ == "__main__":
    sys.exit(main())
