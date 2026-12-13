#!/usr/bin/env python3
"""Offline documentation watch; findings are signals for the Auditor, not automatic edits."""
from __future__ import annotations

import argparse
import json
import os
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
        ("plugins/balances-panel/client.js", "agents/office.json", "integrations/habblaud/app/client/src/"),
        ("plugins/balances-panel/docs/DETAIL.md", "integrations/habblaud/README-united.md"),
    ),
    "Установка, расписания и резервные копии": (
        ("scripts/setup-home.ps1", "scripts/install-", "scripts/build-release.py",
         "tools/backup.py", "tools/agents.py", "config/autotasks.yaml"),
        ("docs/INSTALL.md", "docs/UPDATE.md", "docs/BACKGROUND_TASKS.md", "docs/BACKUP-AND-RESTORE.md"),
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
        "Правила Harness": (shutil.which("node") or "node", "plugins/balances-panel/docs/rules-check.mjs"),
        "Навыки": (str(python), "-B", "tools/skills.py", "check"),
    }
    for label, command in commands.items():
        try:
            result = run(*command)
            checks[label] = result.returncode
            if result.returncode:
                findings.append(f"{label}: код {result.returncode}; повторите вручную: {' '.join(command[1:])}")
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
        save_report(ROOT, report)
    if sys.stdout is not None:
        sys.stdout.reconfigure(encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2))
    return int(bool(findings))


if __name__ == "__main__":
    raise SystemExit(main())
