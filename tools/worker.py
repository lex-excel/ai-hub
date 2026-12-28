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
import uuid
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
    launch = brief.get("launch") or {}
    if launch.get("version") != 1 or launch.get("allow") is not True:
        return None, ". ".join(launch.get("blockers") or ["Бриф не разрешает запуск"])
    if launch.get("route") != "standard" or not launch.get("model") or not launch.get("effort"):
        return None, "Для очереди нужен маршрут standard с моделью и усилием"
    return launch, ""


def set_status(task_id, reference, status, note, attempt):
    previous = "QUEUED" if status == "RUNNING" else "RUNNING"
    result = run_cli("hub.py", "task", "status", task_id, status,
                     "--ref", reference, "--note", " ".join(note.split()),
                     "--expect-status", previous, "--worker-attempt", attempt)
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip() or f"код {result.returncode}"
        raise WorkerError(f"{task_id}: переход в {status} отклонён: {detail}")


def delegate_once(task, launch, active):
    try:
        result = run_cli("delegate.py", "run", task["id"], "--route", launch["route"],
                         "--type", task["type"], "--model", launch["model"],
                         "--effort", launch["effort"], "--worker-attempt", active["attempt"],
                         "--worker-scope", active["ref"].partition(":")[2],
                         "--execute", "--json", "--note-card")
    except (subprocess.TimeoutExpired, OSError) as error:
        return {"ok": False, "exit": None, "error": str(error)}
    try:
        return json_output(result.stdout)
    except ValueError:
        return {"ok": False, "error": f"delegate.py не вернул JSON (код {result.returncode})"}


def outcome(task, status, run_dir=None, error=None):
    return {"task": task, "status": status, "run_dir": run_dir, "error": error,
            "at": timestamp()}


def snapshot(waiting, last, locked, active=None, reasons=None):
    reasons = reasons or {}
    rows = []
    for task, reference in waiting:
        key = (task["id"], reference)
        row = dict(task)
        if key in reasons:
            row["reason"] = reasons[key]
            row["reason_ref"] = reference
        rows.append(row)
    return {"version": 1, "updated_at": timestamp(), "waiting": rows,
            "last": last, "lock": locked, "active": active}


def graph_blocker(task, reference):
    task_id = task["id"]
    try:
        meta, body = hub.read_task(hub.get_task_path(task_id))
    except (FileNotFoundError, SystemExit):
        return "Карточка больше не найдена"
    if hub.task_ref(meta, body) != reference:
        return "Карточка изменилась"
    scope = hub.scope_digest(meta, body)
    import safe_reserve
    if safe_reserve.has_marker(task_id,scope):
        return "Резерв уже запускался; требуется сверка этапа"
    if hub.stages_required(body, scope, hub.HUB / "artifacts" / task_id):
        return "Многоэтапная задача: следующий шаг выбирает Координатор через tools/steps.py"
    return ""


def choose_waiting(waiting, reasons, run):
    for task, reference in waiting:
        run["task"] = task["id"]
        key = (task["id"], reference)
        reason = graph_blocker(task, reference)
        launch = None
        if not reason:
            launch, reason = preflight(task)
            if launch is None:
                import safe_reserve
                reserve_launch=safe_reserve.preflight(task,reference)
                if reserve_launch is not None:launch,reason=reserve_launch,""
            if launch is None and not reason:
                reason = "Бриф не вернул разрешение запуска"
        if not reason:
            reason = graph_blocker(task, reference)
        if not reason and (task, reference) not in eligible_tasks():
            reason = "Карточка изменилась после preflight"
        if reason:
            reasons[key] = reason
            print(f"{task['id']} не запущена: {reason}")
            continue
        return task, reference, launch
    return None


def recover(active):
    task_id = active["task"]
    try:
        meta, body = hub.read_task(hub.get_task_path(task_id))
    except (FileNotFoundError, SystemExit):
        return None
    if (meta.get("status") != "RUNNING" or hub.task_ref(meta, body) != active["ref"]
            or meta.get("worker_attempt") != active.get("attempt") or not active.get("attempt")):
        return None
    if active.get("route")=="safe-reserve":
        import safe_reserve
        ok,folder=safe_reserve.recovered(active)
        status="REVIEW" if ok else "BLOCKED"
        set_status(task_id,active["ref"],status,"Восстановление резерва без повторного API-запроса",active["attempt"])
        return outcome(task_id,status,folder)
    for path in (hub.HUB / "artifacts" / task_id).glob("*/run.json"):
        result = hubio.read_json_or(path)
        if (isinstance(result, dict) and result.get("worker_attempt") == active["attempt"]
                and result.get("task") == task_id and result.get("scope") == hub.scope_digest(meta, body)
                and result.get("route") == "standard" and result.get("worker") == "codex"
                and result.get("executed") is True and result.get("ok") is True
                and type(result.get("exit")) is int and result["exit"] == 0):
            set_status(task_id, active["ref"], "REVIEW", f"Восстановлен результат Codex: {path}", active["attempt"])
            return outcome(task_id, "REVIEW", str(path.parent))
    reason = "Исход прерванного запуска неизвестен. Сверьте последствия перед новым запуском."
    set_status(task_id, active["ref"], "BLOCKED", reason, active["attempt"])
    return outcome(task_id, "BLOCKED", error=reason)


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
        active = saved.get("active")
        current = None
        waiting = []
        reasons = {}
        task_id = run_dir = None
        exit_code = 0
        try:
            if active:
                current = recover(active)
                active = None
                if current:
                    run.update(current)
                    hubio.write_json_atomic(queue_path, snapshot(eligible_tasks(), current, locked=False))
                    return 2 if current["status"] == "BLOCKED" else 0
            waiting = eligible_tasks()
            if not waiting:
                print("Очередь Codex пуста")
            else:
                selection = choose_waiting(waiting, reasons, run)
                if selection is None:
                    first, first_ref = waiting[0]
                    task_id = first["id"]
                    current = outcome(task_id, "QUEUED", error=reasons[(task_id, first_ref)])
                else:
                    task, reference, launch = selection
                    task_id = task["id"]
                    run["task"] = task_id
                    active = {"task": task_id, "ref": reference, "attempt": uuid.uuid4().hex}
                    if launch.get("route")=="safe-reserve":active["route"]="safe-reserve"
                    hubio.write_json_atomic(queue_path, snapshot(waiting, last, locked=True, active=active, reasons=reasons))
                    set_status(task_id, reference, "RUNNING", "Запуск ограниченного DeepSeek резерва" if active.get("route")=="safe-reserve" else "Запуск фонового worker Codex", active["attempt"])

                    if active.get("route")=="safe-reserve":
                        import safe_reserve
                        result=safe_reserve.execute(active,launch)
                    else:
                        result = delegate_once(task, launch, active)
                        # A documented no-launch result alone permits checking the
                        # same approved checkpoint against a fresh quota refusal.
                        # A started/unknown process is never automatically retried.
                        if result.get("executed") is False and result.get("ok") is False and not result.get("card_conflict"):
                            import safe_reserve
                            reserve_launch=safe_reserve.preflight(task,reference,expected_status="RUNNING",attempt=active["attempt"])
                            if reserve_launch is not None:
                                active["route"]="safe-reserve"
                                hubio.write_json_atomic(queue_path,snapshot(waiting,last,locked=True,active=active,reasons=reasons))
                                result=safe_reserve.execute(active,reserve_launch)
                    run_dir = result.get("run_dir")
                    if result.get("card_conflict"):
                        reason = result.get("error") or "Карточку изменили во время прогона. Сверьте состояние."
                        current = outcome(task_id, "CONFLICT", run_dir, reason)
                        exit_code = 2
                    elif result.get("executed") is True and result.get("ok") is True and result.get("exit") == 0:
                        note = f"Проверить рекомендацию DeepSeek: {run_dir}" if active.get("route")=="safe-reserve" else f"Прогон Codex: {Path(run_dir) / 'run.json'}" if run_dir else "Прогон Codex завершён"
                        set_status(task_id, reference, "REVIEW", note, active["attempt"])
                        current = outcome(task_id, "REVIEW", run_dir)
                    else:
                        reason = result.get("error") or f"Codex отказал (exit={result.get('exit')})"
                        if result.get("suspicious") and not result.get("error"):
                            reason = "delegate.py пометил вывод Codex как подозрительный"
                        set_status(task_id, reference, "BLOCKED", reason, active["attempt"])
                        current = outcome(task_id, "BLOCKED", run_dir, reason)
                        exit_code = 2
                    active = None
                    print(f"{task_id} → {current['status']}" +
                          (f": {current['error']}" if current["error"] else ""))
            waiting = eligible_tasks()
        except (WorkerError, OSError, ValueError, subprocess.SubprocessError) as error:
            current = outcome(task_id or run["task"], "ERROR", run_dir, str(error))
            print(f"Ошибка worker: {error}", file=sys.stderr)
            exit_code = 1
        if current:
            run.update(current)
        hubio.write_json_atomic(queue_path, snapshot(waiting, current or last, locked=False, active=active, reasons=reasons))
        return exit_code


def show_status(queue_path, lock_path, as_json):
    saved = hubio.read_json_or(queue_path) or {}
    waiting = eligible_tasks()
    cached = saved.get("waiting") or []
    saved_reasons = {(row["id"], row.get("reason_ref")): row["reason"] for row in cached
                     if isinstance(row, dict) and "id" in row and row.get("reason")}
    reasons = {}
    for task, ref in waiting:
        reason = graph_blocker(task, ref) or saved_reasons.get((task["id"], ref))
        if reason:
            reasons[(task["id"], ref)] = reason
    current = snapshot(waiting, saved.get("last"), lock_is_fresh(lock_stat(lock_path)),
                       active=saved.get("active"), reasons=reasons)
    current["updated_at"] = saved.get("updated_at")
    if as_json:
        print(json.dumps(current, ensure_ascii=False, indent=2))
        return
    print("ЗАДАЧА  ТИП          УРОВЕНЬ  СОЗДАНА                 НАЗВАНИЕ")
    for task in current["waiting"]:
        print("{id:7} {type:12} {level:8} {created:23} {title}".format(**task))
        if task.get("reason"):
            print(f"       Причина ожидания: {task['reason']}")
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
