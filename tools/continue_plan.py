"""Состояние плана и проверка регрессий без изменения карточек или запуска моделей."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
import hub
import hubio


def check():
    root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONPATH": "", "PYTHONIOENCODING": "utf-8"}
    files = ["dispatch", "delegate", "learn", "steps", "preferences", "attention",
             "task_machine", "delegation_gate"]
    commands = [[sys.executable, "-c", "import sys,unittest,tokenize; sys.path.append('tools'); unittest.main(module=None)", "discover", "-s", "tests", "-p", f"test_{name}.py"]
                for name in files]
    commands.extend([["node", "--check", "plugins/attention-panel/" + f + ".js"]
                     for f in ("client", "index")])
    commands.append(["node", "tests/attention_ui.cjs"])
    failed = []
    for cmd in commands:
        try:
            result = subprocess.run(cmd, cwd=root, env=env, capture_output=True, timeout=120)
            output = (result.stderr + result.stdout).decode("utf-8", errors="replace")
            count = re.search(r"Ran (\d+) tests?", output)
            ok = result.returncode == 0 and (cmd[0] == "node" or (count and int(count[1]) > 0))
            print("OK" if ok else "ОШИБКА", cmd[-1], count[1] if count else "")
            if not ok:
                failed.append(cmd[-1])
                print(output[-1200:])
        except (OSError, subprocess.TimeoutExpired) as exc:
            failed.append(cmd[-1])
            print(exc)
    return 3 if failed else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", nargs="?", default="P-0029")
    parser.add_argument("--check", action="store_true", help="локальные тесты и проверка открытых этапов")
    parser.add_argument("--resume", help="явно возобновить согласованную карточку плана")
    parser.add_argument("--note", help="причина возобновления")
    args = parser.parse_args()
    if not re.fullmatch(r"P-\d{4,}", args.plan):
        parser.error("Нужен номер плана")
    meta, body = hubio.read_card(hub.get_item_path(hub.PLANS_DIR, "P", args.plan))
    print(args.plan, meta["title"], meta["status"])
    if args.resume:
        if args.resume not in re.findall(r"T-\d{4,}", meta.get("tasks", "")):
            parser.error("Карточка не входит в план")
        card, contents = hub.read_task(hub.get_task_path(args.resume))
        if not card.get("approved_scope") or card["approved_scope"] != hub.scope_digest(card, contents):
            parser.error("Нет действующего согласования")
        if card.get("status") != "RUNNING":
            result = subprocess.run([sys.executable, str(Path(__file__).with_name("hub.py")),
                                     "task", "start", args.resume, "--ref", hub.task_ref(card, contents),
                                     "--note", args.note or ""])
            if result.returncode:
                return result.returncode
    active = []
    incomplete = False
    for task in re.findall(r"T-\d{4,}", meta.get("tasks", "")):
        card, contents = hub.read_task(hub.get_task_path(task))
        print(task, card["status"], card["title"])
        if card["status"] not in ("COMPLETED", "CANCELLED"):
            active.append((card["status"] != "RUNNING", task))
            folder = hub.HUB / "artifacts" / task
            if hub.stages_required(contents, hub.scope_digest(card, contents), folder):
                import steps
                try:
                    steps.check_completion(card, contents, folder)
                except (ValueError, OSError, TypeError, KeyError, AttributeError, steps.delegate.DelegateError) as exc:
                    incomplete = True
                    print(f"{exc}. Детали → python tools/steps.py {task}")
    if active:
        print("Продолжить → python tools/hub.py task context", min(active)[1])
    else:
        step = re.search(r"(?m)^- \[ \] (.+)$", body)
        print("Следующий этап →", step[1] if step else "Открытых задач нет")
    if args.check:
        return check() or (3 if incomplete else 0)
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
