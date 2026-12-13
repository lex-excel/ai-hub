"""Provider-neutral proof of task acceptance (not an identity or execution attestation)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from hubio import write_json_atomic

MODES = ("checklist", "evidence", "independent")


def mode(meta):
    if meta.get("type") == "infra":
        default = "evidence"
    elif meta.get("type") == "code-change" and meta.get("weight") != "light":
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
    if (path.name.lower() in {"acceptance.json", "run.json"} or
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


def record(root, meta, scope, *, checked, artifacts, executor=None, reviewer=None, review=None):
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
    return f"{summary}; acceptance.json SHA-256 {hashlib.sha256(raw).hexdigest()}"
