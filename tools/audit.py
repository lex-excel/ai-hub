#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Самоаудит хаба: агенты, автоматизации, знания, навыки и правила.

Зачем: роли, расписания, ссылки и знания устаревают быстрее, чем их замечают.
Инструмент детерминированно находит расхождения (нет файла, которого ждёт
документ или реестр; агент без профиля; задание без скрипта; запись в индексе
знаний без файла; просроченная запись) и отдаёт их двумя форматами: краткая
сводка для человека и JSON для задания DSH, которое разбирает находки.

Что инструмент НЕ делает: не решает, что «лишнее», и не удаляет знания.
Единственное автоисправление (`--fix-safe`) — уборка временных и резервных
копий файлов (`*.prev`, `*.bak`, `*.old`, `*~`, `*.tmp`, `*.orig`): такие файлы
никогда не бывают источником истины, а в Git их история сохраняется.

Запуск:
    py -3 -B tools/audit.py                    # сводка в stdout, отчёт в storage/audit/
    py -3 -B tools/audit.py --json             # находки в JSON
    py -3 -B tools/audit.py --report artifacts/audit/2026-12-11.md
    py -3 -B tools/audit.py --fix-safe         # убрать временные копии
    py -3 -B tools/audit.py --fail-on warn     # код 1 при предупреждениях

Коды выхода: 0 — чисто (или ниже порога), 1 — есть находки, 2 — сбой проверки.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field, asdict
from datetime import date, datetime, timedelta
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent

SEVERITIES = ("error", "warn", "info")
SEVERITY_RANK = {name: index for index, name in enumerate(SEVERITIES)}
ROOMS = {"management", "work", "control"}
SOURCE_KINDS = {"windows", "dsh", "dot"}
STATES = {
    "panel-health", "tasks-json", "backup-status", "git-backup", "release-state",
    "model-watch", "audit-log", "habblaud-health", "run-log", "log-mtime",
    "codex-1c-backup", "demo-display", "doc-audit", "version-check",
    "full-backup", "github-snapshot", "manual-check",
}
# Каталоги, где ссылка на файл — рабочая зависимость, а не историческая справка.
CRITICAL_PREFIXES = ("tools/", "scripts/", "agents/", "config/", "office/")
HYGIENE_PATTERNS = ("*.prev", "*.bak", "*.old", "*~", "*.tmp", "*.orig")
SCAN_SKIP_DIRS = {
    ".git", "storage", "backups", "artifacts", "node_modules", "archive",
    "__pycache__", "dist", "build",
    # Рабочие каталоги инструментов и браузерных профилей: их *.tmp и *.old
    # создаёт не человек и не хаб, а сами программы.
    "tmp", "graphify-out",
}
REF_FILES = (
    "AGENTS.md", "CLAUDE.md", "README.md", "WORK.md", "RULES.md", "ENVIRONMENT.md",
    "OPERATIONS.md", "BOOTSTRAP.md", "PROJECTS.md", "office/readme.md",
    "agents/*.md", "docs/*.md", "knowledge/*.md", "knowledge/*/*.md",
    "skills/*/SKILL.md",
)
# Журналы намеренно хранят исторические ссылки: их не проверяем.
REF_SKIP_NAMES = {
    "DOCS-LOG.md", "AUDIT-LOG.md", "AGENT-AUDIT-LOG.md", "DATA-LINEAGE-LOG.md",
    "INDEX.md",
}
# Исторические документы: реестр решений и отчёты прошлых аудитов. Их текст
# фиксирует состояние на дату, а не рабочий путь; переписывать его нельзя.
REF_HISTORY_NAMES = {"DECISIONS.md", "AGENTS_AUDIT.md"}
# Каталоги, которых нет в Git и в бэкапе: их создают инструменты на машине.
# Ссылка на такой путь описывает данные, а не файл репозитория.
RUNTIME_DIRS = {
    "storage", "artifacts", "backups", "node_modules", "tmp", "graphify-out",
    "dist", "build",
}
# Маски в примерах путей: T-XXXX, 2026-MM-DD, <имя>.
MASK_RE = re.compile(r"X{3,}|Y{3,}|N{3,}|<[^>]*>|\{[^}]*\}")
TOKEN_RE = re.compile(
    r"^[A-Za-z0-9_.\-]+(?:[/\\][A-Za-z0-9_.\-]+)*\.(?:md|py|ps1|psm1|json|yaml|yml|"
    r"mjs|cjs|js|ts|tsx|cmd|vbs|sh|txt|toml|sql|ico|job)$"
)
ID_PREFIXES = {"D": "docs/DECISIONS.md", "T": "tasks", "P": "plans"}
ID_RE = re.compile(r"\b([DTP])-(\d{4})\b")
# product check: согласованные исключения только для известных ожидаемых info.
# Оркестратор — ведущий агент сессии, а не отдельный персонаж офиса.
NON_OFFICE_PROFILES = frozenset({"orchestrator.md"})
# Пара (точный документ, номер) и исходная историческая строка. Новая
# ссылка на тот же номер в другом документе или контексте остаётся находкой.
HISTORICAL_ID_REFERENCES = {}


@dataclass
class Finding:
    check: str
    severity: str
    subject: str
    message: str
    path: str = ""
    line: int = 0
    hint: str = ""

    def sort_key(self):
        return (SEVERITY_RANK.get(self.severity, 9), self.check, self.subject, self.line)


@dataclass
class Report:
    findings: list = field(default_factory=list)
    checks: list = field(default_factory=list)
    fixed: list = field(default_factory=list)
    root: str = ""

    def add(self, finding: Finding) -> None:
        self.findings.append(finding)

    def counts(self) -> dict:
        result = {name: 0 for name in SEVERITIES}
        for finding in self.findings:
            result[finding.severity] = result.get(finding.severity, 0) + 1
        return result

    def worst(self) -> str:
        for name in SEVERITIES:
            if any(f.severity == name for f in self.findings):
                return name
        return "none"


# ---------------------------------------------------------------- утилиты


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return ""


def rel(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root).as_posix()
    except (ValueError, OSError):
        return str(path)


def expand_dirs(root: Path, patterns: tuple) -> list:
    seen, files = set(), []
    for pattern in patterns:
        for path in sorted(root.glob(pattern)):
            if not path.is_file() or path.name in REF_SKIP_NAMES:
                continue
            if any(part in SCAN_SKIP_DIRS for part in path.parts):
                continue
            key = str(path)
            if key in seen:
                continue
            seen.add(key)
            files.append(path)
    return files


def parse_scalar(text: str):
    text = text.strip()
    if not text:
        return ""
    if text[:1] == '"' and text[-1:] == '"':
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text[1:-1]
    if text[:1] == "'" and text[-1:] == "'":
        return text[1:-1]
    low = text.lower()
    if low in ("true", "false"):
        return low == "true"
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    return text


def strip_comment(line: str) -> str:
    """Убирает `# комментарий`, не трогая решётки внутри кавычек."""
    quote = ""
    for index, char in enumerate(line):
        if quote:
            if char == quote:
                quote = ""
        elif char in ('"', "'"):
            quote = char
        elif char == "#" and (index == 0 or line[index - 1].isspace()):
            return line[:index]
    return line


def parse_simple_yaml(text: str) -> list:
    """Минимальный разбор списка словарей: файлам хаба больше не нужно.

    Поддерживает `- key: value`, продолжения с отступом, кавычки и комментарии;
    вложенные структуры не нужны и намеренно не поддерживаются.
    """
    items: list = []
    current = None
    for raw in text.splitlines():
        line = strip_comment(raw).rstrip()
        if not line.strip():
            continue
        if line.lstrip().startswith("- "):
            current = {}
            items.append(current)
            line = line.lstrip()[2:]
        if ":" not in line:
            continue
        if current is None:
            current = {}
            items.append(current)
        key, _, value = line.partition(":")
        current[key.strip()] = parse_scalar(value)
    return items


def load_config(root: Path) -> dict:
    config = {
        "knowledge_max_age_days": 365,
        "ref_files": list(REF_FILES),
        "hygiene_patterns": list(HYGIENE_PATTERNS),
        "scan_skip_dirs": sorted(SCAN_SKIP_DIRS),
    }
    path = root / "config" / "audit.yaml"
    if path.exists():
        for raw in read_text(path).splitlines():
            line = strip_comment(raw).rstrip()
            if ":" not in line or line.startswith((" ", "\t")):
                continue
            key, _, value = line.partition(":")
            if key.strip() == "knowledge_max_age_days" and str(parse_scalar(value)).isdigit():
                config["knowledge_max_age_days"] = int(parse_scalar(value))
    return config


# ---------------------------------------------------------------- проверки


def check_agents(root: Path, report: Report) -> None:
    report.checks.append("agents")
    office = root / "agents" / "office.json"
    if not office.exists():
        report.add(Finding("agents", "error", "agents/office.json", "нет реестра ролей"))
        return
    try:
        roles = json.loads(read_text(office))
    except json.JSONDecodeError as error:
        report.add(Finding("agents", "error", "agents/office.json", f"реестр не разбирается: {error}"))
        return
    from role_execution import merged_technician
    try:
        non_office=NON_OFFICE_PROFILES | ({"model-watch.md","backup.md"} if merged_technician(roles) else set())
    except (ValueError, TypeError, AttributeError) as error:
        report.add(Finding("agents", "error", "agents/office.json", str(error)))
        return
    ids, names = set(), set()
    for role in roles:
        agent_id = str(role.get("id", ""))
        name = str(role.get("name", ""))
        profile = str(role.get("profile", ""))
        subject = f"agents/office.json#{agent_id or '?'}"
        if not agent_id or not profile:
            report.add(Finding("agents", "error", subject, "у роли нет id или profile"))
            continue
        if agent_id in ids:
            report.add(Finding("agents", "error", subject, f"повтор id {agent_id}"))
        ids.add(agent_id)
        if name in names:
            report.add(Finding("agents", "warn", subject, f"повтор имени {name}"))
        names.add(name)
        if not (root / "agents" / profile).exists():
            report.add(Finding("agents", "error", subject, f"нет профиля agents/{profile}",
                               hint="обнови profile или верни файл"))
        if str(role.get("room", "")) not in ROOMS:
            report.add(Finding("agents", "warn", subject, f"неизвестный кабинет {role.get('room')!r}"))
        if not str(role.get("role", "")).strip():
            report.add(Finding("agents", "warn", subject, "пустое поле role"))
    for path in sorted((root / "agents").glob("*.md")):
        if (path.name not in {str(role.get("profile")) for role in roles}
                and path.name not in non_office):
            report.add(Finding("agents", "info", f"agents/{path.name}",
                               "профиль не заявлен в office.json (сирота или забытая регистрация)",
                               hint="реестр офиса — это персонажи: роль без персонажа "
                                    "живёт в навыке или адаптере клиента"))


def check_autotasks(root: Path, report: Report) -> None:
    report.checks.append("autotasks")
    path = root / "config" / "autotasks.yaml"
    if not path.exists():
        report.add(Finding("autotasks", "error", "config/autotasks.yaml", "нет реестра автоматизаций"))
        return
    from agents import load_autotasks

    try:
        jobs = load_autotasks(root)
    except (OSError, ValueError, KeyError) as exc:
        report.add(Finding("autotasks", "error", "config/autotasks.yaml", str(exc)))
        return
    if not jobs:
        report.add(Finding("autotasks", "error", "config/autotasks.yaml", "реестр пуст или не разбирается"))
        return
    role_ids = set()
    merged = False
    office = root / "agents" / "office.json"
    if office.exists():
        try:
            from role_execution import merged_technician
            profiles = json.loads(read_text(office))
            merged = merged_technician(profiles)
            role_ids = {str(role.get("id")) for role in profiles}
        except json.JSONDecodeError:
            role_ids = set()
        except (ValueError, TypeError, AttributeError) as exc:
            report.add(Finding("autotasks", "error", "agents/office.json", str(exc)))
            return
    seen_ids, seen_schedules = set(), {}
    for job in jobs:
        job_id = str(job.get("id", ""))
        subject = f"config/autotasks.yaml#{job_id or '?'}"
        if not job_id:
            report.add(Finding("autotasks", "error", subject, "строка без id"))
            continue
        if job_id in seen_ids:
            report.add(Finding("autotasks", "error", subject, f"повтор id {job_id}"))
        seen_ids.add(job_id)
        # The merged roster permits only the two existing machine-local source
        # IDs. Common jobs must use the canonical role, and raw local assignment
        # is never rewritten by the audit.
        legacy_local = (merged and job.get("scope") == "local"
                        and job.get("agent") in ("backup", "model-watch"))
        if job.get("agent") and role_ids and str(job["agent"]) not in role_ids and not legacy_local:
            report.add(Finding("autotasks", "error", subject, f"агент {job['agent']!r} не заявлен в office.json"))
        kind = str(job.get("source_kind", ""))
        if kind not in SOURCE_KINDS:
            report.add(Finding("autotasks", "error", subject, f"неизвестный source_kind {kind!r}"))
        script = str(job.get("source_script", ""))
        if kind == "windows" and script:
            token = script.split()[0].strip('"')
            if not token.lower().startswith("расписание") and not resolves(root, token):
                report.add(Finding("autotasks", "error", subject, f"нет скрипта {token}",
                                   hint="исправь source_script или верни файл"))
        schedule = str(job.get("schedule_id", ""))
        if kind == "dsh":
            if not schedule:
                report.add(Finding("autotasks", "warn", subject, "расписание DSH не привязано на этом ПК"))
                continue
            if schedule in seen_schedules:
                report.add(Finding("autotasks", "error", subject,
                                   f"schedule_id совпадает с {seen_schedules[schedule]}"))
            seen_schedules.setdefault(schedule, job_id)
        if kind == "dot" and not job.get("automation_id"):
            report.add(Finding("autotasks", "error", subject, "нет привязки независимого расписания Dot"))
        state = str(job.get("state", ""))
        if state and state not in STATES:
            report.add(Finding("autotasks", "warn", subject, f"неизвестный state {state!r}"))
        log_path = str(job.get("log_path", ""))
        if log_path and not job.get("since") and not resolves(root, log_path):
            report.add(Finding("autotasks", "warn", subject, f"log_path не найден: {log_path}"))


def check_refs(root: Path, report: Report, config: dict) -> None:
    report.checks.append("refs")
    allowed = reference_roots(root)
    files = expand_dirs(root, tuple(config["ref_files"]))
    seen = set()
    for path in files:
        if path.name in REF_HISTORY_NAMES:
            continue
        text = read_text(path)
        source = rel(path, root)
        for number, line in enumerate(text.splitlines(), start=1):
            for token, from_link in iter_tokens(line):
                target = token[2:] if token.startswith("./") else token
                normalized = target.replace("\\", "/")
                if not normalized or not TOKEN_RE.match(normalized.lstrip("/")):
                    continue
                if MASK_RE.search(normalized):
                    continue
                segments = normalized.lstrip("/").split("/")
                if segments[0] in RUNTIME_DIRS:
                    continue
                # Имя файла без пути в обратных кавычках — упоминание («STATE.md»,
                # «hub.py»), а не обещание открыть файл. Путь другого компонента
                # (app/, server/) проверяет его собственный репозиторий.
                if not from_link and (len(segments) < 2 or segments[0] not in allowed):
                    continue
                key = (source, number, target)
                if key in seen:
                    continue
                seen.add(key)
                if not resolves(root, target, path.parent):
                    severity = "error" if normalized.startswith(CRITICAL_PREFIXES) else "warn"
                    report.add(Finding("refs", severity, source,
                                       f"нет файла `{target}`", path=source, line=number,
                                       hint="обнови ссылку или верни файл"))


def reference_roots(root: Path) -> set:
    """Каталоги, на которые документы хаба ссылаются относительно: свои разделы
    и соседние проекты на том же диске (\\\\example-server\\api\\<проект>)."""
    names = set()
    for base in (root, root.parent if root.parent != root else None):
        if base is None:
            continue
        try:
            names.update(item.name for item in base.iterdir() if item.is_dir())
        except OSError:
            continue
    return names


def iter_tokens(line: str):
    """Кандидаты в пути: содержимое обратных кавычек и ссылки Markdown.

    Возвращает пары «токен, из ссылки ли он»: ссылка Markdown — обещание
    открыть файл, а обратные кавычки часто просто называют имя.
    """
    for chunk in re.findall(r"`([^`\n]+)`", line):
        for piece in chunk.split():
            yield piece.strip("\"'()[]<>,;:!?"), False
    for target in re.findall(r"\[[^\]]*\]\(([^)\s]+)\)", line):
        if not target.startswith(("http://", "https://", "mailto:", "#", "//")):
            yield target.split("#", 1)[0], True


def resolves(root: Path, token: str, base: Path | None = None) -> bool:
    cleaned = token.strip().rstrip(".,;:)»").replace("\\", "/")
    if not cleaned or cleaned.startswith("~"):
        return True
    if any(char in cleaned for char in "*?<>{}"):
        return True
    # Абсолютные пути проверяем только на локальных дисках: сетевой путь может
    # ждать ответа сервера и вешать аудит.
    if re.match(r"^[A-Za-z]:/", cleaned):
        if not cleaned[:2].upper() in ("C:", "D:"):
            return True
        return Path(cleaned).exists()
    if cleaned.startswith("//"):
        return True
    # Соседние проекты лежат рядом с хабом (\\example-server\api\<проект>): документы
    # хаба ссылаются на них относительно, как project/AGENTS.md.
    candidates = [base or root, root]
    if root.parent != root:
        candidates.append(root.parent)
    for candidate in candidates:
        try:
            if (candidate / cleaned).exists():
                return True
        except OSError:
            return True
    return False


def check_skills(root: Path, report: Report) -> None:
    report.checks.append("skills")
    skills = sorted((root / "skills").glob("*/SKILL.md"))
    if not skills:
        report.add(Finding("skills", "warn", "skills/", "навыки не найдены"))
        return
    names = {}
    for path in skills:
        text = read_text(path)
        name = ""
        match = re.match(r"\A---\s*\n(.*?)\n---", text, re.DOTALL)
        if match:
            for line in match.group(1).splitlines():
                key, _, value = line.partition(":")
                if key.strip() == "name":
                    name = value.strip().strip('"\'')
        subject = f"skills/{path.parent.name}/SKILL.md"
        if not match:
            report.add(Finding("skills", "error", subject, "нет frontmatter"))
        if not name:
            report.add(Finding("skills", "warn", subject, "нет поля name"))
        if name and name != path.parent.name:
            report.add(Finding("skills", "info", subject, f"name={name!r} не совпадает с папкой"))
        if name in names:
            report.add(Finding("skills", "warn", subject, f"повтор name {name!r} и у {names[name]}"))
        names.setdefault(name, subject)


def check_knowledge(root: Path, report: Report, config: dict) -> None:
    report.checks.append("knowledge")
    index_path = root / "knowledge" / "INDEX.md"
    entries: dict = {}
    if index_path.exists():
        text = read_text(index_path)
        for number, line in enumerate(text.splitlines(), start=1):
            for target in re.findall(r"\]\((facts/[^)\s]+|howto/[^)\s]+)\)", line):
                entries[target] = number
                if not (root / "knowledge" / target).exists():
                    report.add(Finding("knowledge", "error", "knowledge/INDEX.md",
                                       f"запись в индексе без файла: {target}", line=number))
    else:
        report.add(Finding("knowledge", "error", "knowledge/INDEX.md", "нет индекса знаний"))
    today = date.today()
    max_age = int(config.get("knowledge_max_age_days", 365))
    for path in sorted((root / "knowledge").glob("*/*.md")):
        subject = f"knowledge/{path.parent.name}/{path.name}"
        key = f"{path.parent.name}/{path.name}"
        # Private preference evidence is not searchable/indexed project knowledge.
        if key.casefold()=="facts/owner-format.md":
            continue
        if key not in entries:
            report.add(Finding("knowledge", "warn", subject, "файла нет в knowledge/INDEX.md"))
        text = read_text(path)
        updated = ""
        for line in text.splitlines()[:20]:
            if line.lower().startswith("updated:"):
                updated = line.split(":", 1)[1].strip().strip('"\'')
                break
        if updated:
            try:
                stamp = datetime.strptime(updated[:10], "%Y-%m-%d").date()
            except ValueError:
                report.add(Finding("knowledge", "warn", subject, f"updated не дата: {updated!r}"))
                continue
            if (today - stamp).days > max_age:
                report.add(Finding("knowledge", "info", subject,
                                   f"запись не проверялась {(today - stamp).days} дн.",
                                   hint="сверь факт с источником и обнови дату или пометь устаревшей"))


def check_rules(root: Path, report: Report) -> None:
    report.checks.append("rules")
    agents = root / "AGENTS.md"
    if agents.exists():
        text = read_text(agents)
        opens = text.count("ИНСТАНС-НАЧАЛО")
        closes = text.count("ИНСТАНС-КОНЕЦ")
        if opens != closes:
            report.add(Finding("rules", "error", "AGENTS.md",
                               f"маркеры инстанса не парные: {opens} начал, {closes} концов"))
    checker = root / "tools" / "client_instructions.py"
    if checker.exists():
        try:
            done = subprocess.run([sys.executable, "-B", str(checker), "--check"],
                                  cwd=str(root), capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=90)
        except (OSError, subprocess.SubprocessError) as error:
            report.add(Finding("rules", "warn", "tools/client_instructions.py",
                               f"проверка инструкций клиентов не запустилась: {error}"))
            return
        if done.returncode != 0:
            tail = " / ".join((done.stdout or done.stderr or "").strip().splitlines()[-3:])
            report.add(Finding("rules", "warn", "tools/client_instructions.py",
                               f"инструкции клиентов расходятся (код {done.returncode}): {tail}",
                               hint="python tools/client_instructions.py --check; --apply --client <id> только для согласованного клиента"))


def check_ids(root: Path, report: Report) -> None:
    """Ссылки на несуществующие карточки, решения и планы."""
    report.checks.append("ids")
    known = {"T": set(), "P": set()}
    for path in (root / "tasks").glob("T-*.md"):
        match = re.match(r"(T-\d{4})", path.name)
        if match:
            known["T"].add(match.group(1))
    for path in (root / "plans").glob("P-*.md"):
        match = re.match(r"(P-\d{4})", path.name)
        if match:
            known["P"].add(match.group(1))
    decisions = read_text(root / "docs" / "DECISIONS.md") if (root / "docs" / "DECISIONS.md").exists() else ""
    known["D"] = set(re.findall(r"^##\s+(D-\d{4})|^\|\s*(D-\d{4})", decisions, re.MULTILINE))
    resolved_d = {a or b for a, b in known["D"]}
    files = [path for path in expand_dirs(root, ("agents/*.md", "docs/*.md", "knowledge/*/*.md"))
             if path.name not in REF_SKIP_NAMES]
    missing = 0
    for path in files:
        source = rel(path, root)
        for number, line in enumerate(read_text(path).splitlines(), start=1):
            if missing >= 25:
                break
            for prefix, number_part in ID_RE.findall(line):
                if prefix == "D":
                    if resolved_d and f"D-{number_part}" not in resolved_d:
                        missing += 1
                        report.add(Finding("ids", "info", source,
                                           f"ссылка на {prefix}-{number_part}, которого нет в DECISIONS.md",
                                           line=number))
                    continue
                identifier = f"{prefix}-{number_part}"
                if known[prefix] and identifier not in known[prefix]:
                    if HISTORICAL_ID_REFERENCES.get((source, identifier)) == line.strip():
                        continue
                    missing += 1
                    report.add(Finding("ids", "info", source,
                                       f"ссылка на {prefix}-{number_part}, которого нет в "
                                       + ("tasks/" if prefix == "T" else "plans/"), line=number))


def check_hygiene(root: Path, report: Report) -> list:
    report.checks.append("hygiene")
    stale = []
    for current, dirs, files in os.walk(root):
        dirs[:] = [name for name in dirs if name not in SCAN_SKIP_DIRS]
        for name in files:
            if name.endswith(".pyc") or name.startswith("~$"):
                continue
            if not any(Path(name).match(pattern) for pattern in HYGIENE_PATTERNS):
                continue
            path = Path(current) / name
            stale.append(path)
            report.add(Finding("hygiene", "warn", rel(path, root),
                               "временная или резервная копия файла", hint="удалить: --fix-safe"))
    return stale


def fix_safe(root: Path, report: Report, stale: list) -> None:
    for path in stale:
        try:
            path.unlink()
            report.fixed.append(rel(path, root))
        except OSError as error:
            report.add(Finding("hygiene", "error", rel(path, root), f"не удалось удалить: {error}"))


# ---------------------------------------------------------------- отчёт


def to_markdown(report: Report) -> str:
    counts = report.counts()
    lines = [
        "# Самоаудит AI-Hub",
        "",
        f"Каталог: `{report.root}`  ",
        f"Время: {datetime.now().strftime('%Y-%m-%d %H:%M')}  ",
        f"Проверки: {', '.join(report.checks)}  ",
        f"Итог: ошибок {counts['error']}, предупреждений {counts['warn']}, сведений {counts['info']}",
        "",
    ]
    if report.fixed:
        lines += ["## Убрано автоматически", ""] + [f"- {item}" for item in report.fixed] + [""]
    if report.findings:
        lines += ["| Важность | Проверка | Где | Что |", "|---|---|---|---|"]
        for finding in sorted(report.findings, key=lambda item: item.sort_key()):
            where = f"{finding.subject}:{finding.line}" if finding.line else finding.subject
            lines.append(f"| {finding.severity} | {finding.check} | `{where}` | {finding.message} |")
    else:
        lines.append("Находок нет.")
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Самоаудит агентов, автоматизаций, знаний и правил")
    parser.add_argument("--root", default=str(HUB), help="каталог хаба")
    parser.add_argument("--json", action="store_true", help="находки в JSON")
    parser.add_argument("--report", help="куда положить отчёт Markdown")
    parser.add_argument("--fix-safe", action="store_true", help="убрать временные копии файлов")
    parser.add_argument("--fail-on", choices=("error", "warn", "info", "never"), default="error",
                        help="порог для кода выхода 1")
    parser.add_argument("--quiet", action="store_true", help="только итоговая строка")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    if not root.exists():
        print(f"каталог не найден: {root}", file=sys.stderr)
        return 2
    config = load_config(root)
    report = Report(root=str(root))

    for check in (lambda: check_agents(root, report),
                  lambda: check_autotasks(root, report),
                  lambda: check_refs(root, report, config),
                  lambda: check_skills(root, report),
                  lambda: check_knowledge(root, report, config),
                  lambda: check_rules(root, report),
                  lambda: check_ids(root, report)):
        try:
            check()
        except Exception as error:  # находка не должна ронять остальные проверки
            report.add(Finding("runtime", "error", "audit", f"проверка упала: {error}"))
    stale = []
    try:
        stale = check_hygiene(root, report)
    except Exception as error:
        report.add(Finding("runtime", "error", "hygiene", f"проверка упала: {error}"))
    if args.fix_safe:
        fix_safe(root, report, stale)

    markdown = to_markdown(report)
    out_dir = root / "storage" / "audit"
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "last.md").write_text(markdown, encoding="utf-8")
        (out_dir / "last.json").write_text(json.dumps({
            "at": datetime.now().isoformat(timespec="seconds"),
            "root": report.root,
            "counts": report.counts(),
            "fixed": report.fixed,
            "findings": [asdict(item) for item in report.findings],
        }, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass
    if args.report:
        target = Path(args.report)
        if not target.is_absolute():
            target = root / target
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(markdown, encoding="utf-8")

    if args.json:
        print(json.dumps({"counts": report.counts(), "fixed": report.fixed,
                          "findings": [asdict(item) for item in report.findings]},
                         ensure_ascii=False, indent=2))
    else:
        counts = report.counts()
        print(f"Самоаудит: ошибок {counts['error']}, предупреждений {counts['warn']}, "
              f"сведений {counts['info']}; проверки: {', '.join(report.checks)}")
        if not args.quiet:
            for finding in sorted(report.findings, key=lambda item: item.sort_key())[:40]:
                where = f"{finding.subject}:{finding.line}" if finding.line else finding.subject
                print(f"  [{finding.severity}] {finding.check} · {where} — {finding.message}")
            if len(report.findings) > 40:
                print(f"  … ещё {len(report.findings) - 40}; полный список — storage/audit/last.md")
        if report.fixed:
            print(f"  убрано автоматически: {len(report.fixed)}")

    threshold = {"error": 1, "warn": 2, "info": 3}.get(args.fail_on)
    if threshold is None:
        return 0
    worst = report.worst()
    if worst == "none":
        return 0
    return 1 if SEVERITY_RANK[worst] < threshold else 0


if __name__ == "__main__":
    sys.exit(main())
