#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Очередь наблюдения за моделями, ценами и подписками.

Инструмент намеренно не ходит в сеть: источники открывает агент `model-watch`
через свои веб-инструменты, а сюда складывает проверенные предложения и отметки
о проверке. Состояние — `storage/model-watch.json` (runtime, в Git не входит).

Использование:
    py -3 -B tools/watch.py due
    py -3 -B tools/watch.py record --source openai-changelog \
        --summary "..." --action "..." --impact "..." --confidence medium --url "..."
    py -3 -B tools/watch.py list --status pending
    py -3 -B tools/watch.py review --id W-0001 --status rejected --note "дубль"

Код возврата: 0 — успех, 3 — ошибка входа или состояния.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB / "tools"))

import balances as balances_tool  # noqa: E402

CONFIG = HUB / "config" / "model-watch.yaml"
STATE = HUB / "storage" / "model-watch.json"
CONFIDENCE = ("low", "medium", "high")
PROPOSAL_STATUSES = ("pending", "accepted", "rejected")


class WatchError(RuntimeError):
    """Источники или состояние наблюдения не читаются."""


def load_sources(path: Path = CONFIG) -> list[dict]:
    if not path.is_file():
        raise WatchError(f"нет файла источников: {path}")
    items = balances_tool.parse_subscriptions(path.read_text(encoding="utf-8"))
    sources = []
    for item in items:
        source_id = str(item.get("id") or "").strip()
        if not source_id:
            continue
        try:
            cadence = int(item.get("cadence_days") or 14)
        except ValueError as error:
            raise WatchError(f"{source_id}: cadence_days не число") from error
        sources.append({
            "id": source_id,
            "name": str(item.get("name") or source_id),
            "url": str(item.get("url") or ""),
            "kind": str(item.get("kind") or "models"),
            "cadence_days": cadence,
            "trust": str(item.get("trust") or "unknown"),
        })
    if not sources:
        raise WatchError(f"в {path} нет источников")
    return sources


def _parse_time(value) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        moment = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


def load_state(path: Path = STATE) -> dict:
    if not path.is_file():
        return {"version": 1, "last_checked": {}, "proposals": []}
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise WatchError(f"состояние наблюдения не читается: {error}") from error
    if not isinstance(state, dict):
        raise WatchError("состояние наблюдения должно быть JSON-объектом")
    state.setdefault("version", 1)
    state.setdefault("last_checked", {})
    state.setdefault("proposals", [])
    return state


def save_state(state: dict, path: Path = STATE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False
    ) as pending:
        temp_path = Path(pending.name)
        try:
            pending.write(json.dumps(state, ensure_ascii=False, indent=2))
            pending.close()
            temp_path.replace(path)
        finally:
            pending.close()
            temp_path.unlink(missing_ok=True)


def due_sources(sources: list[dict], state: dict, now: datetime | None = None) -> list[dict]:
    moment = now or datetime.now(timezone.utc)
    result = []
    for source in sources:
        last = _parse_time(state.get("last_checked", {}).get(source["id"]))
        if last is None:
            result.append({**source, "due": True, "overdue_days": None,
                           "reason": "ещё не проверялся"})
            continue
        next_at = last + timedelta(days=source["cadence_days"])
        due = moment >= next_at
        result.append({
            **source,
            "due": due,
            "last_checked": last.isoformat(),
            "next_at": next_at.isoformat(),
            "overdue_days": max(0, (moment - next_at).days) if due else 0,
            "reason": "срок проверки прошёл" if due else "ещё не срок",
        })
    result.sort(key=lambda item: (not item["due"], item["id"]))
    return result


def _next_id(proposals: list[dict]) -> str:
    numbers = []
    for item in proposals:
        match = str(item.get("id") or "")
        if match.startswith("W-") and match[2:].isdigit():
            numbers.append(int(match[2:]))
    return f"W-{(max(numbers) if numbers else 0) + 1:04d}"


def record(source_id: str, summary: str, action: str, impact: str, *,
           confidence: str = "medium", url: str = "", note: str = "",
           sources: list[dict] | None = None, state: dict | None = None,
           now: datetime | None = None) -> dict:
    moment = now or datetime.now(timezone.utc)
    source_list = sources if sources is not None else load_sources()
    by_id = {source["id"]: source for source in source_list}
    if source_id not in by_id:
        raise WatchError(f"неизвестный источник {source_id!r}; см. tools/watch.py due")
    if not summary.strip():
        raise WatchError("summary пуст")
    if not action.strip():
        raise WatchError("action пуст — предложение без действия бесполезно")
    if confidence not in CONFIDENCE:
        raise WatchError(f"confidence={confidence!r}, допустимо {', '.join(CONFIDENCE)}")
    if url and not url.startswith(("http://", "https://")):
        raise WatchError("url должен начинаться с http:// или https://")

    data = state if state is not None else load_state()
    proposal = {
        "id": _next_id(data.get("proposals", [])),
        "source": source_id,
        "summary": summary.strip(),
        "action": action.strip(),
        "impact": impact.strip(),
        "confidence": confidence,
        "url": url.strip(),
        "note": note.strip(),
        "status": "pending",
        "created_at": moment.isoformat(),
    }
    data.setdefault("proposals", []).append(proposal)
    data.setdefault("last_checked", {})[source_id] = moment.isoformat()
    if state is None:
        save_state(data)
    return proposal


def review(proposal_id: str, status: str, note: str = "", *,
           state: dict | None = None, now: datetime | None = None) -> dict:
    if status not in ("accepted", "rejected"):
        raise WatchError("status должен быть accepted или rejected")
    data = state if state is not None else load_state()
    for proposal in data.get("proposals", []):
        if proposal.get("id") != proposal_id:
            continue
        if proposal.get("status") != "pending":
            raise WatchError(f"{proposal_id} уже рассмотрен: {proposal.get('status')}")
        proposal["status"] = status
        proposal["reviewed_at"] = (now or datetime.now(timezone.utc)).isoformat()
        proposal["review_note"] = note.strip()
        if state is None:
            save_state(data)
        return proposal
    raise WatchError(f"предложение {proposal_id} не найдено")


def progress(args):
    try:
        from automation_cycle import watch_progress
        watch_progress(HUB,args.period,args.attempt)
    except (ImportError,OSError,ValueError):
        print('model-watch: сигнал недоступен',file=sys.stderr)

def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    parser = argparse.ArgumentParser(description="ИИ-модели: модели, цены и подписки")
    sub = parser.add_subparsers(dest="command", required=True)

    due = sub.add_parser("due", help="какие источники пора проверить")
    due.add_argument("--json", action="store_true")
    due.add_argument("--all", action="store_true", help="показать и не просроченные")

    rec = sub.add_parser("record", help="записать проверенное предложение")
    rec.add_argument("--source", required=True)
    rec.add_argument("--summary", required=True)
    rec.add_argument("--action", required=True)
    rec.add_argument("--impact", default="")
    rec.add_argument("--confidence", default="medium", choices=CONFIDENCE)
    rec.add_argument("--url", default="")
    rec.add_argument("--note", default="")

    mark = sub.add_parser("mark", help="отметить источник проверенным без предложения")
    mark.add_argument("--source", required=True)
    mark.add_argument("--note", default="")
    for command in (mark,rec):
        command.add_argument("--period")
        command.add_argument("--attempt")

    lst = sub.add_parser("list", help="предложения")
    lst.add_argument("--status", default="pending", choices=("all", *PROPOSAL_STATUSES))
    lst.add_argument("--json", action="store_true")

    rev = sub.add_parser("review", help="принять или отклонить предложение")
    rev.add_argument("--id", required=True)
    rev.add_argument("--status", required=True, choices=("accepted", "rejected"))
    rev.add_argument("--note", default="")

    args = parser.parse_args(argv)

    try:
        if args.command == "due":
            rows = due_sources(load_sources(), load_state())
            if not args.all:
                rows = [row for row in rows if row["due"]]
            if args.json:
                print(json.dumps(rows, ensure_ascii=False, indent=2))
            elif not rows:
                print("Все источники проверены в срок.")
            else:
                for row in rows:
                    overdue = (f", просрочен на {row['overdue_days']} дн."
                               if row["overdue_days"] else "")
                    print(f"{row['id']:<22} {row['name']:<28} {row['reason']}{overdue}")
                    print(f"  {row['url']}")
            return 0

        if args.command == "record":
            proposal = record(args.source, args.summary, args.action, args.impact,
                              confidence=args.confidence, url=args.url, note=args.note)
            progress(args)
            print(json.dumps(proposal, ensure_ascii=False))
            return 0

        if args.command == "mark":
            state = load_state()
            sources = {source["id"] for source in load_sources()}
            if args.source not in sources:
                raise WatchError(f"неизвестный источник {args.source!r}")
            state["last_checked"][args.source] = datetime.now(timezone.utc).isoformat()
            save_state(state)
            progress(args)
            print(f"{args.source}: отмечен проверенным" + (f" — {args.note}" if args.note else ""))
            return 0

        if args.command == "list":
            proposals = load_state().get("proposals", [])
            if args.status != "all":
                proposals = [item for item in proposals if item.get("status") == args.status]
            if args.json:
                print(json.dumps(proposals, ensure_ascii=False, indent=2))
            elif not proposals:
                print(f"Предложений со статусом {args.status} нет.")
            else:
                for item in proposals:
                    print(f"{item['id']} [{item['status']}/{item['confidence']}] {item['summary']}")
                    print(f"  действие: {item['action']}")
                    if item.get("impact"):
                        print(f"  эффект: {item['impact']}")
                    if item.get("url"):
                        print(f"  источник: {item['url']}")
            return 0

        proposal = review(args.id, args.status, args.note)
        print(json.dumps(proposal, ensure_ascii=False))
        return 0
    except (WatchError, OSError) as error:
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False))
        return 3


if __name__ == "__main__":
    sys.exit(main())
