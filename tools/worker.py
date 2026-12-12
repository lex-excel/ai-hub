#!/usr/bin/env python3
"""Один проход фоновой очереди Codex."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import hub
import hubio

TOOLS = Path(__file__).resolve().parent
LOCK_MAX_AGE = 4 * 60 * 60
QUEUE_FIELDS = ("id", "title", "type", "level", "created")


class WorkerError(RuntimeError):
    pass


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def eligible_tasks():
    waiting = []
    for path in hub.TASKS_DIR.glob("T-*.md"):
        try:
            meta, body = hub.read_task(path)
        except FileNotFoundError:
            continue  # Карточку могли переместить после glob.
        if (meta.get("status") != "QUEUED" or meta.get("assignee") != "codex"
                or meta.get("type") not in ("code-change", "infra")
                or meta.get("level") not in ("L0", "L1")):
            continue
        scope = meta.get("approved_scope")
        if scope and scope == hub.scope_digest(meta, body):
            task_id = meta.get("id", "")
            if re.fullmatch(r"T-[0-9]{4,}", task_id) and (
                    path.stem == task_id or path.stem.startswith(task_id + "-")):
                waiting.append(({key: meta.get(key, "") for key in QUEUE_FIELDS},
                                hub.task_ref(meta, body)))
    return sorted(waiting, key=lambda item: (item[0]["created"], item[0]["id"]))


def lock_stat(path):
    try:
        return path.stat()
    except FileNotFoundError:
        return None


def lock_is_fresh(info):
    return info is not None and time.time() - info.st_mtime <= LOCK_MAX_AGE


@contextmanager
def worker_lock(path):
    if lock_is_fresh(lock_stat(path)):
        yield False
        return

    # Короткая блокировка хаба сериализует удаление протухшего lock и его замену.
    # Её нужно отпустить до вызова hub.py task status.
    owner = None
    with hub.task_write_lock():
        previous = lock_stat(path)
        if previous is not None and not lock_is_fresh(previous):
            path.unlink()
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
            owner = path.stat()
    try:
        yield owner is not None
    finally:
        if owner is not None:
            with hub.task_write_lock():
                current = lock_stat(path)
                if current is not None and os.path.samestat(owner, current):
                    path.unlink()


def run_cli(script, *args):
    executable = Path(sys.executable)
    creationflags = 0
    if os.name == "nt" and executable.name.lower() == "pythonw.exe":
        executable = executable.with_name("python.exe")
        creationflags = subprocess.CREATE_NO_WINDOW
    return subprocess.run(
        [str(executable), str(TOOLS / script), *args],
        cwd=hub.HUB, env={**os.environ, "AI_HUB_ROOT": str(hub.HUB),
                          "PYTHONIOENCODING": "utf-8"},
        capture_output=True, encoding="utf-8", errors="replace", check=False,
        creationflags=creationflags,
    )


def json_output(stdout):
    # delegate может предварить JSON строкой статуса от --note-card.
    lines = stdout.splitlines(keepends=True)
    start = next((i for i, line in enumerate(lines) if line.lstrip().startswith("{")), None)
    if start is not None:
        data = json.loads("".join(lines[start:]))
        if isinstance(data, dict):
            return data
    raise ValueError("ожидался объект JSON")


def preflight(task):
    result = run_cli("dispatch.py", "brief", task["id"], "--type", task["type"], "--json")
    brief = json_output(result.stdout)
    # brief возвращает 3 и при штатном отказе, и при ошибке самого CLI.
    if result.returncode not in (0, 3) or brief.get("ok") is False:
        detail = brief.get("error") or f"код {result.returncode}"
        raise WorkerError(f"dispatch brief: {detail}")
    route = brief.get("route") or {}
    quota = brief.get("quota") or {}
    check = brief.get("preflight") or {}
    if quota.get("blocked"):
        return f"Достигнут порог квоты Codex ({quota.get('threshold_percent') or 95}%)"
    if not quota.get("available"):
        return "Данные о квоте Codex недоступны"
    if brief.get("selected_route") != "standard":
        return f"Выбран маршрут {brief.get('selected_route') or '—'}. {brief.get('why') or ''}".strip()
    if not route.get("allow"):
        return route.get("reason") or "Маршрут standard запрещён"
    if not check.get("allow"):
        return "; ".join(check.get("reasons") or []) or "Preflight запретил запуск"
    return ""


def set_status(task_id, reference, status, note):
    result = run_cli("hub.py", "task", "status", task_id, status,
                     "--ref", reference, "--note", " ".join(note.split()))
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip() or f"код {result.returncode}"
        raise WorkerError(f"{task_id}: переход в {status} отклонён: {detail}")


def delegate_once(task):
    try:
        result = run_cli("delegate.py", "run", task["id"], "--route", "standard",
                         "--type", task["type"], "--execute", "--json", "--note-card")
    except (subprocess.TimeoutExpired, OSError) as error:
        return {"ok": False, "exit": None, "error": str(error)}
    try:
        return json_output(result.stdout)
    except ValueError:
        return {"ok": False, "error": f"delegate.py не вернул JSON (код {result.returncode})"}


def outcome(task, status, run_dir=None, error=None):
    return {"task": task, "status": status, "run_dir": run_dir, "error": error,
            "at": timestamp()}


def snapshot(waiting, last, locked):
    return {"version": 1, "updated_at": timestamp(), "waiting": [task for task, _ in waiting],
            "last": last, "lock": locked}


def append_run_log(path, status, task_id, error):
    summary = " ".join(str(error or "").split())[:240] or "-"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8", errors="replace", newline="\n") as log:
            log.write(f"{timestamp()} status={status} task={task_id or '-'} error={summary}\n")
    except OSError:
        pass  # Запись журнала не должна менять результат прохода.


def once(queue_path, lock_path):
    run = outcome(None, "EMPTY")
    try:
        return process_once(queue_path, lock_path, run)
    except Exception as error:
        run.update(status="ERROR", error=str(error))
        raise
    finally:
        append_run_log(queue_path.with_name("worker.log"), run["status"], run["task"], run["error"])


def process_once(queue_path, lock_path, run):
    with worker_lock(lock_path) as acquired:
        if not acquired:
            run["status"] = "LOCKED"
            print("Worker уже выполняется")
            return 0

        saved = hubio.read_json_or(queue_path) or {}
        last = saved.get("last")
        current = None
        waiting = []
        task_id = run_dir = None
        exit_code = 0
        try:
            waiting = eligible_tasks()
            if not waiting:
                print("Очередь Codex пуста")
            else:
                task, reference = waiting[0]
                task_id = task["id"]
                run["task"] = task_id
                reason = preflight(task)
                if reason:
                    current = outcome(task_id, "QUEUED", error=reason)
                    print(f"{task_id} остаётся в очереди: {reason}")
                elif (task, reference) not in eligible_tasks():
                    current = outcome(task_id, "SKIPPED", error="Карточка изменилась после preflight")
                    print(f"{task_id}: {current['error']}")
                else:
                    hubio.write_json_atomic(queue_path, snapshot(waiting, last, locked=True))
                    set_status(task_id, reference, "RUNNING", "Запуск фонового worker Codex")

                    result = delegate_once(task)
                    # CLI-отказ приходит без поля exit. Только явный null означает сбой запуска.
                    if "exit" in result and result["exit"] is None:
                        print(f"{task_id}: повтор после инфраструктурного сбоя")
                        result = delegate_once(task)
                    run_dir = result.get("run_dir")
                    if result.get("ok") is True and result.get("exit") == 0:
                        note = f"Прогон Codex: {Path(run_dir) / 'run.json'}" if run_dir else "Прогон Codex завершён"
                        set_status(task_id, reference, "REVIEW", note)
                        current = outcome(task_id, "REVIEW", run_dir)
                    else:
                        reason = result.get("error") or f"Codex отказал (exit={result.get('exit')})"
                        if result.get("suspicious") and not result.get("error"):
                            reason = "delegate.py пометил вывод Codex как подозрительный"
                        set_status(task_id, reference, "BLOCKED", reason)
                        current = outcome(task_id, "BLOCKED", run_dir, reason)
                        exit_code = 2
                    print(f"{task_id} → {current['status']}" +
                          (f": {current['error']}" if current["error"] else ""))
            waiting = eligible_tasks()
        except (WorkerError, OSError, ValueError, subprocess.SubprocessError) as error:
            current = outcome(task_id, "ERROR", run_dir, str(error))
            print(f"Ошибка worker: {error}", file=sys.stderr)
            exit_code = 1
        if current:
            run.update(current)
        hubio.write_json_atomic(queue_path, snapshot(waiting, current or last, locked=False))
        return exit_code


def show_status(queue_path, lock_path, as_json):
    saved = hubio.read_json_or(queue_path) or {}
    current = snapshot(eligible_tasks(), saved.get("last"), lock_is_fresh(lock_stat(lock_path)))
    current["updated_at"] = saved.get("updated_at")
    if as_json:
        print(json.dumps(current, ensure_ascii=False, indent=2))
        return
    print("ЗАДАЧА  ТИП          УРОВЕНЬ  СОЗДАНА                 НАЗВАНИЕ")
    for task in current["waiting"]:
        print("{id:7} {type:12} {level:8} {created:23} {title}".format(**task))
    if not current["waiting"]:
        print("Очередь Codex пуста")
    print(f"Блокировка: {'активна' if current['lock'] else 'свободна'}")
    if last := current["last"]:
        print(f"Последний результат: {last['task'] or '—'} {last['status']} ({last['at']})")
        if last["run_dir"]:
            print(f"Каталог прогона: {last['run_dir']}")
        if last["error"]:
            print(f"Причина: {last['error']}")


def main(argv=None):
    hub._utf8()
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("once", help="обработать не более одной задачи")
    commands.add_parser("status", help="показать очередь и последний результат").add_argument(
        "--json", action="store_true")
    args = parser.parse_args(argv)
    queue_path = hub.STORAGE_DIR / "queue.json"
    lock_path = hub.STORAGE_DIR / "worker.lock"
    try:
        if args.command == "once":
            return once(queue_path, lock_path)
        show_status(queue_path, lock_path, args.json)
        return 0
    except (OSError, ValueError) as error:
        print(f"Ошибка worker: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
