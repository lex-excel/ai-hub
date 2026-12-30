"""Provider-neutral proof of task acceptance (not an identity or execution attestation)."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from hubio import write_json_atomic

MODES = ("checklist", "evidence", "independent")


# product check: narrow shared-runtime classification for new risk-v1 cards.
BASELINE_POLICY = "risk-v1"
BASELINE_COMMAND = "python -X utf8 -m unittest discover -s tests"
CORE_FILES = frozenset({
    "tools/hub.py", "tools/hubio.py", "tools/task_acceptance.py", "tools/accept.py",
    "tools/dispatch.py", "tools/delegate.py", "tools/worker.py", "tools/worker_http.py",
    "tools/budget.py", "tools/gate.py", "tools/secret_scan.py", "tools/safe_reserve.py",
    "tools/gateway_transport.py", "tools/gateway_receipt.py", "tools/route.py", "tools/learn.py",
    "tools/role_execution.py", "tools/dot_work.py", "tools/direct_receipt.py", "tools/agents.py",
    "tools/coordination_events.py", "tools/signal_io.py", "tools/attention_snapshot.py",
    "config/product-files.json", "config/routing.yaml", "config/routes.yaml",
    "scripts/product.py", "scripts/setup-home.ps1", "scripts/setup.ps1", "scripts/setup.sh",
    "scripts/build-release.py", "scripts/build-github-release.py", "scripts/github-snapshot.py",
    "integrations/web-panel/server.py", "integrations/web-panel/coordination_reader.py",
    "integrations/web-panel/role_execution.py", "integrations/web-panel/role_signal.py",
    "integrations/web-panel/coordination.js", "integrations/web-panel/panel.js",
    "integrations/web-panel/public/app.js", "integrations/habblaud/app/server/ai-hub.ts",
})


def baseline_required(meta, files):
    policy = meta.get("baseline_policy")
    if policy not in (None, BASELINE_POLICY):
        raise ValueError("Unknown baseline policy")
    return (policy == BASELINE_POLICY and
            meta.get("project", "").casefold() == "ai-hub" and
            requires_result(meta) and any(
                f["path"].casefold() in CORE_FILES or f["path"].casefold().startswith("tools/gateway/")
                for f in files))


def baseline_inventory(project):
    """Hash bounded code/tests only; no work data, history, provider keys or user profile."""
    project = project.resolve(strict=True)
    paths = set()
    for folder, glob in (("tools", "*.py"), ("tools/gateway", "*.py"), ("tests", "test*.py"),
                         ("integrations/web-panel", "*.py"), ("integrations/web-panel", "*.cjs"),
                         ("integrations/web-panel", "*.js"), ("integrations/web-panel", "*.ts"),
                         ("integrations/web-panel", "*.jsx")):
        parent = project / folder
        if parent.exists() and parent.resolve() != parent:
            raise ValueError("Linked baseline source directory refused")
        paths.update(p for p in parent.glob(glob) if p.is_file())
    paths.update(project / n for n in CORE_FILES if (project / n).is_file())
    if not any(p.parent == project / "tests" for p in paths):
        raise ValueError("Baseline test inventory is empty")
    digest = hashlib.sha256()
    for p in sorted(paths):
        if p.resolve(strict=True) != p or p.is_symlink() or p.stat().st_nlink != 1:
            raise ValueError("Linked baseline source refused")
        item_hash = hashlib.sha256()
        with p.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                item_hash.update(chunk)
        digest.update(json.dumps([p.relative_to(project).as_posix(), item_hash.hexdigest()],
                                 ensure_ascii=False).encode("utf-8") + b"\n")
    return digest.hexdigest()


def review_project(root, meta):
    project = root.parent.parent
    if (meta.get("project") or "general").casefold() != "general":
        from delegate import project_dir
        project = project_dir(meta)
    return project


def baseline_context(root, meta, scope, result_files):
    if meta.get("project", "").casefold() != "ai-hub" or not requires_result(meta):
        raise ValueError("Baseline context is for independent AI-Hub code changes")
    project = review_project(root, meta).resolve(strict=True)
    if project != root.parent.parent.resolve(strict=True):
        raise ValueError("AI-Hub baseline must use the local Hub project root")
    inventory = baseline_inventory(project)
    return {"schema": 1, "task": meta["id"], "scope": scope,
            "result_files": result_snapshot(root, meta, result_files),
            "inventory_sha256": inventory,
            "test_modules": len(list((project / "tests").glob("test*.py"))),
            "command": BASELINE_COMMAND}


def baseline_file(root, relative, limit):
    if not isinstance(relative, str) or not relative.strip():
        raise ValueError("Missing baseline file")
    rel = Path(relative)
    if rel.anchor or rel.drive or ".." in rel.parts:
        raise ValueError("Invalid baseline path")
    path = root / rel
    if path.resolve(strict=True) != path or not path.is_file() or path.stat().st_nlink != 1 or path.stat().st_size > limit:
        raise ValueError("Linked, missing or oversized baseline file")
    return fingerprint(root, relative)


def check_baseline(root, meta, scope, files, artifact, review_entry):
    """Validate structured local proof; not an identity or execution attestation."""
    entry = baseline_file(root, artifact, 1024 * 1024)
    path = root / entry["path"]
    if path.suffix.lower() != ".json" or path.stat().st_size > 1024 * 1024:
        raise ValueError("Baseline evidence must be bounded JSON")
    data = json.loads(path.read_bytes())
    expected = baseline_context(root, meta, scope, [f["path"] for f in files])
    if not isinstance(data, dict) or any(data.get(k) != v for k, v in expected.items()):
        raise ValueError("Baseline belongs to another scope or source/test snapshot")
    if type(data.get("exit")) is not int or data["exit"] != 0:
        raise ValueError("Full baseline did not exit successfully")
    log_entry = baseline_file(root, data.get("log"), 8 * 1024 * 1024)
    if data.get("log_sha256") != log_entry["sha256"]:
        raise ValueError("Baseline test log checksum mismatch")
    log = root / log_entry["path"]
    if log == path or log.stat().st_size > 8 * 1024 * 1024:
        raise ValueError("Baseline log missing or too large")
    content = log.read_text(encoding="utf-8-sig")
    # Require the final unittest summary, not a sentence or a selected -p test.
    summary = re.search(r"(?:^|\n)Ran (\d+) tests? in [^\r\n]+\r?\n(?:\r?\n)*OK(?: \(skipped=(\d+)\))?\s*\Z", content)
    if (not summary or int(summary.group(1)) < max(1, expected["test_modules"]) or
            len(re.findall(r"(?m)^Ran \d+ tests? in ", content)) != 1):
        raise ValueError("Full baseline log has no successful unittest summary")
    total = int(summary.group(1)); skipped = int(summary.group(2) or 0)
    if skipped >= total or (skipped and not text(data.get("skip_reason"))):
        raise ValueError("Baseline skips require an explicit reason and at least one passed test")
    if any(type(data.get(k)) is not int or data[k] != v for k, v in
           (("total", total), ("passed", total-skipped), ("skipped", skipped), ("failed", 0))):
        raise ValueError("Baseline counts do not match the test summary")
    if baseline_file(root, review_entry["path"], 1024 * 1024) != review_entry:
        raise ValueError("Independent review changed")
    review_path = root / review_entry["path"]
    if review_path.stat().st_size > 1024 * 1024 or entry["sha256"] not in review_path.read_text(encoding="utf-8-sig"):
        raise ValueError("Independent review must cite the exact baseline evidence SHA-256")
    return {"artifact": entry, "log": log_entry, "total": total, "passed": total-skipped, "skipped": skipped}


def mode(meta):
    task_type = meta.get("type")
    if meta.get("weight") == "heavy":
        default = "independent"
    elif task_type == "infra":
        default = "evidence"
    elif task_type == "code-change" and meta.get("weight") != "light":
        default = "independent"
    else:
        default = "checklist"
    requested = meta.get("acceptance", default)
    if requested not in MODES:
        raise ValueError("Неизвестный режим приёмки.")
    if MODES.index(requested) < MODES.index(default):
        raise ValueError(f"Режим приёмки нельзя ослабить: минимум {default}.")
    return requested


def fingerprint(root, relative):
    if not isinstance(relative, str) or not relative.strip():
        raise ValueError("Укажите имя файла проверки.")
    requested = Path(relative)
    if requested.anchor or ".." in requested.parts:
        raise ValueError("Путь проверки должен быть относительным внутри каталога задачи.")
    path = (root / requested).resolve(strict=True)
    if not path.is_relative_to(root) or not path.is_file() or path.stat().st_size == 0:
        raise ValueError("Нужен непустой файл внутри каталога артефактов задачи.")
    if (path.name.lower() in {"acceptance.json", "run.json", "result.json"} or
            path.suffix.lower() not in (".txt", ".log", ".md", ".json")):
        raise ValueError("Используйте отдельный файл отчёта .txt, .log, .md или .json.")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return {"path": path.relative_to(root).as_posix(), "sha256": digest.hexdigest()}


def folder(hub, task_id):
    root = (hub / "artifacts" / task_id).resolve()
    expected = hub.resolve() / "artifacts" / task_id
    if root != expected:
        raise ValueError("Каталог артефактов задачи перенаправлен; приёмка остановлена.")
    return root


def text(value):
    return " ".join(value.split()) if isinstance(value, str) else ""


def validate_review(executor, reviewer, review):
    if not all((executor, reviewer, review)):
        raise ValueError("Независимая приёмка требует исполнителя, проверяющего и отдельный отчёт ревью.")
    if executor.casefold() == reviewer.casefold():
        raise ValueError("Исполнитель не может быть независимым проверяющим своей работы.")


def requires_result(meta):
    return meta.get("type") == "code-change" and mode(meta) == "independent"


def result_snapshot(root, meta, names):
    """Hash only explicitly reviewed project files, never a whole working tree."""
    if not isinstance(names, list) or not names:
        raise ValueError("Для проверки версии кода повторите task verify с --result-file для каждого файла.")
    project = review_project(root, meta)
    blocked = {"storage", "backups", "artifacts", "security", "keys", "secrets",
               "credentials", "private", "tasks", "plans"}
    files = {}
    for name in names:
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Нужно имя файла результата.")
        rel = Path(name.replace("\\", "/"))
        if (rel.anchor or ":" in name or not rel.parts or
                any(part.startswith(".") or part.endswith((" ", ".")) or
                    part.casefold() in blocked or
                    re.search(r"(^|[._-])(auth|env|(?:api|private)?keys?|secrets?|tokens?|credentials?|"
                              r"passwords?|id_rsa|id_ed25519|pem|pfx|p12|kdbx|jks|db)([._-]|$)", part, re.I)
                    for part in rel.parts)):
            raise ValueError("Недопустимый путь файла результата.")
        path = project / rel
        if path.resolve(strict=True) != path or not path.is_file() or path.stat().st_nlink != 1:
            raise ValueError("Нужен обычный файл результата без ссылок внутри проекта.")
        if rel in files:
            raise ValueError("Файл результата указан дважды.")
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        files[rel] = digest.hexdigest()
    return [{"path": rel.as_posix(), "sha256": files[rel]} for rel in sorted(files)]


def record(root, meta, scope, *, checked, artifacts, executor=None, reviewer=None, review=None,
           result_files=None, baseline_artifact=None):
    required = mode(meta)
    checked = text(checked)
    if not checked or not artifacts:
        raise ValueError("Укажите, что проверено по критериям, и приложите файл результата проверки.")
    proof = {"task": meta["id"], "scope": scope, "mode": required, "checked": checked,
             "artifacts": [fingerprint(root, item) for item in artifacts]}
    if required == "independent" or any((executor, reviewer, review)):
        executor, reviewer = text(executor), text(reviewer)
        validate_review(executor, reviewer, review)
        review_file = fingerprint(root, review)
        if review_file["sha256"] in {a["sha256"] for a in proof["artifacts"]}:
            raise ValueError("Отчёт независимого ревью должен отличаться от доказательств исполнителя.")
        proof["review"] = {"executor": executor, "reviewer": reviewer, "artifact": review_file}
    path = root / "acceptance.json"
    if path.is_symlink():
        raise ValueError("Файл acceptance.json не должен быть ссылкой.")
    if requires_result(meta) or result_files:
        proof["result_files"] = result_snapshot(root, meta, result_files)
        if baseline_required(meta, proof["result_files"]) and not baseline_artifact:
            raise ValueError("Shared Core changes require --baseline-artifact (full offline baseline)")
        if baseline_artifact:
            if not requires_result(meta) or meta.get("project", "").casefold() != "ai-hub":
                raise ValueError("Baseline evidence requires independent AI-Hub code acceptance")
            proof["baseline"] = check_baseline(root, meta, scope, proof["result_files"], baseline_artifact,
                                                proof["review"]["artifact"])
        if path.is_file() and requires_result(meta):
            old = json.loads(path.read_bytes())
            if (isinstance(old, dict) and old.get("scope") == scope
                    and old.get("result_files") != proof["result_files"]):
                # A new snapshot must not simply re-label the previous reports.
                try:
                    prior = {a["sha256"] for a in old["artifacts"]}
                    old_review = old["review"]["artifact"]["sha256"]
                except (KeyError, TypeError) as error:
                    raise ValueError("Повреждён старый протокол приёмки, проверьте его перед заменой.") from error
                if (all(a["sha256"] in prior for a in proof["artifacts"]) or
                        old_review == proof["review"]["artifact"]["sha256"]):
                    raise ValueError("Версия результата изменилась. Обновите проверку и независимое ревью.")
    if baseline_artifact and "baseline" not in proof:
        raise ValueError("Baseline requires exact result files")
    write_json_atomic(path, proof)


def verify(root, meta, scope):
    required = mode(meta)
    path = root / "acceptance.json"
    if required == "checklist" and not path.exists() and not path.is_symlink():
        return ""
    if path.is_symlink() or not path.is_file():
        raise ValueError("Нет протокола приёмки. Запишите проверку через task verify --help.")
    raw = path.read_bytes()
    proof = json.loads(raw)
    if (not isinstance(proof, dict) or proof.get("task") != meta["id"] or
            proof.get("scope") != scope or proof.get("mode") != required):
        raise ValueError("Протокол относится к другой задаче, постановке или режиму приёмки.")
    artifacts = proof.get("artifacts")
    if not text(proof.get("checked")) or not isinstance(artifacts, list) or not artifacts:
        raise ValueError("Протокол не содержит результата проверки и приложений.")

    def verify_file(entry):
        if not isinstance(entry, dict) or fingerprint(root, entry.get("path")) != entry:
            raise ValueError("Файл доказательства или его контрольная сумма изменились.")

    for entry in artifacts:
        verify_file(entry)
    review = proof.get("review")
    summary = "доказательства проверены"
    if required == "independent" or review is not None:
        if not isinstance(review, dict):
            raise ValueError("Нет отчёта независимого ревью.")
        executor, reviewer = text(review.get("executor")), text(review.get("reviewer"))
        entry = review.get("artifact")
        validate_review(executor, reviewer, entry)
        verify_file(entry)
        if entry["sha256"] in {a["sha256"] for a in artifacts}:
            raise ValueError("Отчёт ревью совпадает с доказательствами исполнителя.")
        summary += f"; независимое ревью: {reviewer}"
    if requires_result(meta) or "result_files" in proof:
        files = proof.get("result_files")
        if not isinstance(files, list) or not files or not all(isinstance(f, dict) for f in files):
            raise ValueError("Нет версии результата. Повторите проверку и task verify с --result-file.")
        if result_snapshot(root, meta, [f.get("path") for f in files]) != files:
            raise ValueError("Версия результата изменилась. Повторите проверку и task verify.")
        summary += f"; файлов результата: {len(files)}"
    if (requires_result(meta) or "result_files" in proof):
        files = proof["result_files"]
        if baseline_required(meta, files) and "baseline" not in proof:
            raise ValueError("Shared Core baseline evidence missing")
        if "baseline" in proof:
            baseline = proof["baseline"]
            if not isinstance(baseline, dict) or not isinstance(baseline.get("artifact"), dict) or not isinstance(review, dict):
                raise ValueError("Invalid baseline evidence")
            if check_baseline(root, meta, scope, files, baseline["artifact"].get("path"), review["artifact"]) != baseline:
                raise ValueError("Baseline proof changed")
            summary += f"; full baseline: {baseline['passed']}/{baseline['total']}, skipped {baseline['skipped']}"
    elif "baseline" in proof:
        raise ValueError("Baseline without result snapshot")
    return f"{summary}; acceptance.json SHA-256 {hashlib.sha256(raw).hexdigest()}"
