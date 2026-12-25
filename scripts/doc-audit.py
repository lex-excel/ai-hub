#!/usr/bin/env python3
"""Offline documentation watch; findings are signals for the Auditor, not automatic edits."""
from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from tempfile import NamedTemporaryFile

ROOT = Path(__file__).resolve().parent.parent
AREAS = {
    "Запуск и приёмка": (
        ("tools/hub.py", "tools/dispatch.py", "tools/delegate.py", "tools/worker.py"),
        ("docs/ARCHITECTURE.md", "docs/WORKFLOW.md", "docs/DELEGATION.md", "docs/AGENT_PROTOCOL.md"),
    ),
    "Маршруты и экономика": (
        ("config/routes.yaml", "config/model-catalog.yaml", "tools/budget.py", "tools/economy.py"),
        ("docs/MODEL_ROUTING.md", "docs/ECONOMY.md"),
    ),
    "Панель и офис": (
        ("integrations/web-panel/panel.js", "agents/office.json", "integrations/habblaud/app/client/src/"),
        ("integrations/web-panel/docs/DETAIL.md", "integrations/habblaud/README-united.md"),
    ),
    "Установка, расписания и резервные копии": (
        ("scripts/setup-home.ps1", "scripts/install-", "scripts/build-release.py",
         "tools/backup.py", "tools/agents.py", "config/autotasks.yaml"),
        ("docs/INSTALL.md", "docs/UPDATE.md", "docs/BACKGROUND_TASKS.md", "docs/BACKUP-AND-RESTORE.md", "docs/AUTOMATIONS.md"),
    ),
}


def run(*args):
    return subprocess.run(
        args, cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace", timeout=60,
        env={**os.environ, "PYTHONUTF8": "1"},
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def drift(changed):
    for area, (sources, docs) in AREAS.items():
        touched = sorted(name for name in changed if any(
            name.startswith(item) if item.endswith(("/", "-")) else name == item
            for item in sources
        ))
        if touched and not set(docs).intersection(changed):
            yield f"{area}: {', '.join(touched[:4])}; сверить {', '.join(docs)}"


# Устойчивые идентификаторы, не зависящие от даты или вывода инструмента.
FINDING_KEYS = {
    "Markdown": ("markdown-links", "ai-hub"),
    "Правила веб-панели": ("web-panel-rules", "ai-hub"),
    "Навыки": ("skills", "ai-hub"),
}
ACTIVE_STATUSES = {"QUEUED", "PLANNING", "RUNNING", "REVIEW", "WAITING_APPROVAL", "DEFERRED", "BLOCKED", "FAILED"}


def audit_tasks(root, checks, checked_at, python, invoke=run):
    # Код 1 у штатных проверок означает подтверждённое нарушение.
    # Таймауты, ошибки запуска и эвристика git diff остаются сигналами на разбор.
    failures = [(name, *FINDING_KEYS[name]) for name in FINDING_KEYS if checks.get(name) == 1]
    if not failures:
        return []
    report_dir = root / "storage"
    report_dir.mkdir(exist_ok=True)
    lock = report_dir / "doc-audit-routing.lock"
    try:
        lock.mkdir()
    except FileExistsError:
        return [{"status": "pending", "reason": "Маршрутизация уже выполняется или требует проверки блокировки."}]
    try:
        output = []
        day = checked_at[:10]
        for label, key, project in failures:
            marker = f"AUDIT-ID: docs/{key}"
            observation = f"{marker}; наблюдение {day}: проверка «{label}» снова вернула код 1."
            try:
                existing = []
                for path in sorted((root / "tasks").glob("T-*.md")):
                    body = path.read_text(encoding="utf-8-sig")
                    if marker not in body:
                        continue
                    head = body.split("---", 2)
                    if len(head) != 3:
                        continue
                    status = re.search(r"^status: *([A-Z_]+) *$", head[1], re.M)
                    ident = re.search(r"^id: *(T-\d+) *$", head[1], re.M)
                    if status and ident and status[1] in ACTIVE_STATUSES:
                        existing.append((ident[1], body))
                if existing:
                    task, body = existing[0]
                    if observation not in body and f"проверено {day}" not in body:
                        ref = invoke(python, "-B", "tools/hub.py", "task", "show", task, "--ref-only")
                        ref_text = ref.stdout.strip()
                        if ref.returncode or not ref_text.startswith(task + ":"):
                            raise RuntimeError("Не удалось прочитать версию существующей карточки.")
                        note = invoke(python, "-B", "tools/hub.py", "task", "note", task, observation, "--ref", ref_text)
                        if note.returncode:
                            raise RuntimeError("Не удалось обновить существующую карточку.")
                    output.append({"key": key, "task": task, "status": "existing"})
                    continue
                change = invoke(
                    python, "-B", "tools/hub.py", "task", "new",
                    f"Аудит документации: {label} — подтверждённое расхождение",
                    "--project", project, "--type", "plan", "--level", "L1",
                    "--rationale", f"{marker}; проверено {day}: проверка «{label}» вернула код 1. Источник: storage/doc-audit.json.",
                    "--goal", "Сверить причину расхождения и предложить безопасное исправление владельцу.",
                    "--criteria", "Причина подтверждена, решение согласовано, профильная проверка проходит.",
                )
                ident = re.search(r"(?m)^Создана задача (T-\d+):", change.stdout)
                if change.returncode or not ident:
                    raise RuntimeError("Создание карточки не подтверждено; проверить реестр и следующий запуск.")
                output.append({"key": key, "task": ident[1], "status": "created"})
            except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
                output.append({"key": key, "status": "pending", "reason": str(error)})
        return output
    finally:
        lock.rmdir()


def save_report(root, report):
    path = root / "storage" / "doc-audit.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
            temp = Path(stream.name)
            json.dump(report, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        temp.replace(path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", help="baseline revision; default: closest reachable version tag")
    parser.add_argument("--save", action="store_true", help="update the local Harness status")
    options = parser.parse_args()
    findings, checks = [], {}
    python = Path(sys.executable)
    if python.name.lower() == "pythonw.exe":
        python = python.with_name("python.exe")
    commands = {
        "Markdown": (str(python), "-B", "scripts/check-doc-links.py"),
        "Правила веб-панели": (shutil.which("node") or "node", "integrations/web-panel/docs/rules-check.mjs"),
        "Навыки": (str(python), "-B", "tools/skills.py", "check"),
    }
    for label, command in commands.items():
        try:
            result = run(*command)
            checks[label] = result.returncode
            if result.returncode:
                findings.append(f"{label}: код {result.returncode}; повторите вручную: {' '.join(command[1:])}")
                if label == "Markdown":
                    broken = [line for line in result.stdout.splitlines() if line.strip()]
                    findings.extend(broken[:5])
                    if len(broken) > 5 and broken[-1].startswith("Markdown:"):
                        findings.append(broken[-1])
        except (OSError, subprocess.TimeoutExpired):
            checks[label] = None
            findings.append(f"{label}: проверка не запустилась или превысила 60 секунд.")

    baseline = ""
    revision = ""
    try:
        ref = options.base
        if ref is None:
            closest = run("git", "describe", "--tags", "--match", "v[0-9]*", "--abbrev=0", "HEAD")
            ref = closest.stdout.strip() if closest.returncode == 0 else "HEAD"
        head = run("git", "rev-parse", "--verify", "HEAD")
        commit = run("git", "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}")
        if head.returncode or commit.returncode:
            raise RuntimeError
        baseline, revision = commit.stdout.strip(), head.stdout.strip()
        # Compare committed, staged, modified, deleted and new public files.
        diff = run("git", "diff", "--no-renames", "--name-only", "-z", baseline, "--")
        new = run("git", "ls-files", "--others", "--exclude-standard", "-z")
        if diff.returncode or new.returncode:
            raise RuntimeError
        changed = set((diff.stdout + new.stdout).split("\0"))
        findings.extend(drift(changed))
    except (RuntimeError, OSError, subprocess.TimeoutExpired):
        findings.append("Git: не удалось вычислить перечень изменений для сверки документации.")

    report = {
        "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "baseline": baseline, "revision": revision, "checks": checks, "findings": findings,
    }
    if options.save:
        report["routing"] = audit_tasks(ROOT, checks, report["checked_at"], str(python))
        save_report(ROOT, report)
    if sys.stdout is not None:
        sys.stdout.reconfigure(encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2))
    return int(bool(findings))


if __name__ == "__main__":
    raise SystemExit(main())
