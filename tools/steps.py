"""План этапов из утверждённой карточки. По умолчанию только предпросмотр."""
import argparse
import hashlib
import json
import math
import re
import sys
import uuid
import budget
from pathlib import Path, PurePosixPath

import delegate
import dispatch
import hub
import hubio


def safe_path(value):
    name = str(value).replace("\\", "/")
    path = PurePosixPath(name)
    if (not path.parts or path.is_absolute() or ":" in name or
            any(p.casefold() in ("..", ".git", "storage", "backups", "security") or
                p.casefold().startswith(".env") or p.endswith((" ", ".")) for p in path.parts)):
        raise ValueError(f"Недопустимый путь {name}")
    return str(path)


def graph(body, kind, root=None):
    raw = dispatch._section(body, "Подзадачи")
    criteria = dispatch._criteria(body)
    if not criteria:
        raise ValueError("Нет критериев")
    parts = json.loads(raw) if raw else [
        {"id": "main", "type": kind, "goal": dispatch._section(body, "Цель"),
         "checks": list(range(1, len(criteria) + 1)), "after": [], "files": []}]
    if not isinstance(parts, list) or not parts:
        raise ValueError("Нужен список подзадач")
    if not raw and len(criteria) > 1 and kind in ("code-change", "infra"):
        parts.append({"id": "review", "type": "code-review", "goal": "Независимо проверить результат без правок",
                      "checks": list(range(1, len(criteria)+1)), "after": ["main"], "files": []})
    nodes = {}
    for item in parts:
        key = item["id"]
        if not re.fullmatch("[a-z][a-z0-9_-]{0,31}", key) or key in nodes:
            raise ValueError("Неверный или повторный id")
        if item["type"] not in hub.TASK_TYPES or not item["goal"].strip():
            raise ValueError("Не заданы тип или цель")
        if not all(isinstance(item[k], list) for k in ("files", "after", "checks")):
            raise ValueError("files, after и checks должны быть списками")
        if not item["checks"] or any(type(n) is not int or not 1 <= n <= len(criteria) for n in item["checks"]):
            raise ValueError("Неверная ссылка на критерий")
        if raw and len(parts) > 1 and item["type"] in ("code-change", "infra") and not item["files"]:
            raise ValueError("Для изменения нужны границы записи")
        item["files"] = [safe_path(p) for p in item["files"]]
        if root:
            for name in item["files"]:
                path = root.resolve() / name
                if path.resolve() != path:
                    raise ValueError("Ссылки и junction в области записи не разрешены")
        nodes[key] = item
    if {n for p in parts for n in p["checks"]} != set(range(1, len(criteria)+1)):
        raise ValueError("Не все критерии распределены")
    parents = {}
    while len(parents) < len(nodes):
        ready = [k for k, v in nodes.items() if k not in parents and set(v["after"]) <= parents.keys()]
        if not ready:
            raise ValueError("Цикл или отсутствующая зависимость")
        for k in ready:
            deps = nodes[k]["after"]
            parents[k] = set(deps).union(*(parents[d] for d in deps))
            for other in parents.keys() - parents[k] - {k}:
                for a in nodes[k]["files"]:
                    for b in nodes[other]["files"]:
                        x, y = a.casefold() + "/", b.casefold() + "/"
                        if x.startswith(y) or y.startswith(x):
                            raise ValueError(f"Пересечение записи {k} и {other}")
    return [nodes[k] for k in parents]


def digest(root, name):
    path = (root / safe_path(name)).resolve(strict=True)
    relative = path.relative_to(root.resolve())
    safe_path(relative.as_posix())
    if not path.is_file():
        raise ValueError("Нужен файл доказательства")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def versions(step, proofs):
    return {d: proofs[d].get("_version") for d in step["after"]}


WAIT_REVIEW = "ожидает проверки"
RECONCILE = "проверить запуск"
CONFIRMED_FAILURE = "подтверждённый сбой"


def run_state(result):
    if result.get("card_conflict"):
        return RECONCILE
    if result.get("ok") is True:
        return WAIT_REVIEW
    if result.get("executed") is False or (type(result.get("exit")) is int and result["exit"] != 0):
        return CONFIRMED_FAILURE
    return RECONCILE


def state(parts, proofs, root, runs=None):
    runs = runs or {}
    result = {}
    for step in parts:
        key = step["id"]
        evidence = proofs.get(key)
        if any(result[d] != "принято" for d in step["after"]):
            result[key] = "ожидает"
        elif evidence is not None:
            try:
                valid = all(evidence[str(n)]["sha256"] == digest(root, evidence[str(n)]["path"])
                            for n in step["checks"])
            except (KeyError, OSError, ValueError, TypeError):
                valid = False
            valid = valid and evidence.get("_parents", {}) == versions(step, proofs)
            result[key] = "принято" if valid else "перепроверить"
        else:
            outcome = runs.get(key)
            if outcome == WAIT_REVIEW:
                result[key] = WAIT_REVIEW
            elif outcome == CONFIRMED_FAILURE:
                result[key] = "остановлено"
            elif key in runs:
                # Старое "ошибка" могло означать таймаут или неизвестный исход.
                result[key] = RECONCILE
            else:
                result[key] = "готово к запуску"
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--run", help="явно запустить один готовый шаг")
    action.add_argument("--retry", help="одна повторная попытка после разбора сбоя")
    parser.add_argument("--reason", help="причина повторной попытки")
    action.add_argument("--verify", help="после ручной проверки привязать доказательства шага")
    parser.add_argument("--proof", action="append", default=[], help="номер=файл относительно проекта")
    args = parser.parse_args()
    if args.retry:
        if not (args.reason or "").strip():
            parser.error("Укажите --reason после проверки предыдущего запуска")
        args.run = args.retry
    if args.run or args.verify:
        if not re.fullmatch(r"T-\d{4,}", args.task):
            raise ValueError("Неверный номер карточки")
        with budget.budget_lock(delegate.ARTIFACTS / args.task / "steps", timeout=1):
            return process(args)
    return process(args)


def process(args):
    meta, body = hub.read_task(hub.get_task_path(args.task))
    scope = hub.scope_digest(meta, body)
    if scope != meta.get("approved_scope") or meta.get("id") != args.task:
        raise ValueError("Сначала согласуйте актуальную постановку")
    root = delegate.project_dir(meta)
    parts = graph(body, meta.get("type"), root)
    folder = delegate.ARTIFACTS / args.task
    files_by_step, proofs, runs = load_steps(parts, scope, folder)
    for key in files_by_step:
        if f"[steps:{scope}:{key}:" in body and key not in proofs:
            runs.setdefault(key, "проверить запуск")
    return operate(args, meta, body, scope, root, parts, folder, files_by_step, proofs, runs)


def load_steps(parts, scope, folder):
    files_by_step = {p["id"]: folder / ("step-" + scope + "-" + p["id"] + ".json") for p in parts}
    proofs, runs = {}, {}
    for key, path in files_by_step.items():
        marker = folder / ("started-" + scope + "-" + key)
        retry_started = marker.with_name(marker.name + "-retry").exists()
        if marker.exists() or retry_started:
            runs[key] = RECONCILE
        if path.exists():
            saved = json.loads(path.read_text(encoding="utf-8"))
            if "proof" in saved:
                proofs[key] = saved["proof"]
            if "run" in saved and (not retry_started or saved.get("attempt") == "retry"):
                runs[key] = saved["run"]
    return files_by_step, proofs, runs


def check_completion(meta, body, folder):
    scope = hub.scope_digest(meta, body)
    root = delegate.project_dir(meta)
    parts = graph(body, meta.get("type"), root)
    _, proofs, runs = load_steps(parts, scope, folder)
    incomplete = [k for k, v in state(parts, proofs, root, runs).items() if v != "принято"]
    if incomplete:
        raise ValueError("Нет актуальных доказательств для этапов " + ", ".join(incomplete))


def checkpoint(meta, body, scope, key, action, reason=""):
    with hub.task_write_lock():
        hub._mutate(meta["id"], "заметка", reference=hub.task_ref(meta, body),
                    expected_status="RUNNING",
                    note=f"[steps:{scope}:{key}:{action}] " + " ".join(reason.split())[:240])


def operate(args, meta, body, scope, root, parts, folder, files_by_step, proofs, runs):
    status = state(parts, proofs, root, runs)
    criteria = dispatch._criteria(body)
    if (args.run or args.verify) and meta.get("status") != "RUNNING":
        raise ValueError("Нужен статус RUNNING")
    target = args.run or args.verify
    if target and target not in status:
        raise ValueError("Нет такого шага")
    if target:
        file = files_by_step[target]
    if args.verify:
        if status[target] == "ожидает":
            raise ValueError("Сначала принять зависимости")
        step = next(p for p in parts if p["id"] == target)
        files = dict(pair.split("=", 1) for pair in args.proof)
        if set(files) != {str(n) for n in step["checks"]}:
            raise ValueError("Для каждого критерия укажите --proof номер=файл")
        proofs[target] = {n: {"path": safe_path(name), "sha256": digest(root, name)}
                          for n, name in files.items()}
        folder.mkdir(parents=True, exist_ok=True)
        proofs[target].update(_parents=versions(step, proofs), _version=uuid.uuid4().hex)
        checkpoint(meta, body, scope, target, "verify")
        hubio.write_json_atomic(file, {"proof": proofs[target]})
        status = state(parts, proofs, root, runs)
    briefs = {}
    for step in parts:
        key = step["id"]
        price = step.get("rub")
        if price is not None and (type(price) not in (int, float) or not math.isfinite(price) or price <= 0):
            raise ValueError("Нужна положительная оценка в рублях")
        brief = dispatch.build_brief(args.task, task_type=step["type"], money=price)
        briefs[key] = brief
        route = brief["selected_route"]
        model = (brief.get("model") or {}).get("selected")
        print(key, status[key], step["goal"], route or "нет маршрута", model or "", step["after"])
        for n in step["checks"]:
            print(f"  {n}. {criteria[n-1]}")
    if args.run:
        key = args.run
        step = next(s for s in parts if s["id"] == key)
        price = step.get("rub")
        brief = briefs[key]
        route = brief["selected_route"]
        required = "остановлено" if args.retry else "готово к запуску"
        if args.retry and f"[steps:{scope}:{key}:retry]" in body:
            raise ValueError("Повтор уже использован. Нужно решение владельца")
        if status[key] == WAIT_REVIEW:
            raise ValueError("Этап уже выполнен. Примите результат через --verify; повтор не разрешён")
        if status[key] == RECONCILE:
            raise ValueError("Исход прогона не подтверждён. Сверьте артефакты и расход; повтор не разрешён")
        if status[key] != required or not brief["ready"] or not route:
            raise ValueError("Запуск остановлен. Проверьте зависимости и бриф")
        if delegate.ROUTES[route]["billing"] == "api" and not price:
            raise ValueError("Для API нужна согласованная оценка rub в карточке")
        part = json.dumps({**step, "criteria": [criteria[n-1] for n in step["checks"]]}, ensure_ascii=False)
        plan = delegate.build_plan(args.task, route_name=route, task_type=step["type"],
                                   part=part, part_id=key, money=price)
        if plan["scope"] != scope:
            raise ValueError("Постановка изменилась")
        folder.mkdir(parents=True, exist_ok=True)
        action = "retry" if args.retry else "run"
        lock = folder / ("started-" + scope + "-" + key + ("-retry" if args.retry else ""))
        checkpoint(meta, body, scope, key, action, args.reason or "")
        lock.touch(exist_ok=False)
        runs[key] = "проверить запуск"
        hubio.write_json_atomic(file, {"run": runs[key], "attempt": action})
        result = delegate.execute(plan, execute=True)
        runs[key] = run_state(result)
        hubio.write_json_atomic(file, {"run": runs[key], "attempt": action})
        print(runs[key])
        return 0 if result["ok"] else 3
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        raise SystemExit(main())
    except (ValueError, OSError, KeyError, TypeError, AttributeError, budget.BudgetError, delegate.DelegateError) as error:
        print(f"Остановлено. {error}")
        raise SystemExit(3)
