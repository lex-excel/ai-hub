#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Реестр навыков AI-Hub: индексация, поиск по триггерам, проверка формата.

Навык — каталог `skills/<имя>/SKILL.md` с frontmatter:

    ---
    name: task-intake
    description: "Разобрать запрос и задать только блокирующие вопросы."
    when: [разобрать запрос, уточнить, intake, unclear]
    tags: [intake, planning]
    level: L2
    cost: free
    ---

`level` — до какого уровня данных навык применим (справочно для маршрута),
`cost` — free | paid | plan. Поиск детерминированный: совпадения по имени,
триггерам (`when`), тегам и описанию; модель не вызывается и токены не тратятся.

Использование:
    py -3 -B tools/skills.py list
    py -3 -B tools/skills.py find "раздать подзадачи моделям" --limit 3
    py -3 -B tools/skills.py show task-decomposition
    py -3 -B tools/skills.py check
    py -3 -B tools/skills.py discover "office docx" --limit 5
    py -3 -B tools/skills.py adopt anthropics/skills/xlsx
    py -3 -B tools/skills.py incoming
    py -3 -B tools/skills.py promote xlsx

`discover` ищет в публичном каталоге skills.sh по HTTPS и только показывает
кандидатов. `adopt` скачивает один навык в карантин `skills/_incoming/`
(поиск и проверка его не видят), `promote` переносит проверенный навык в
реестр. Автоматической установки нет ни на одном шаге.

Код возврата: 0 — успех, 3 — ошибка формата (check), навык не найден,
внешний каталог недоступен или навык не готов к переносу.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import shutil
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
SKILLS_DIR = HUB / "skills"

CATALOG_URL = "https://www.skills.sh/api/search"
CATALOG_HOME = "https://skills.sh"
CATALOG_TIMEOUT = 8.0
CATALOG_MAX = 25

LEVELS = ("L0", "L1", "L2", "L3", "L4")
COSTS = ("free", "paid", "plan")
STOPWORDS = {
    "как", "что", "где", "для", "или", "мне", "надо", "нужно", "можно", "это",
    "при", "чем", "кто", "когда", "почему", "зачем", "все", "ещё", "еще",
    "the", "and", "for", "with", "how", "what", "when", "why", "use", "using",
}

TOKEN_RE = re.compile(r"[a-zа-яё0-9][a-zа-яё0-9_-]{2,}", re.IGNORECASE)


class SkillError(RuntimeError):
    """Навык не читается или не соответствует формату."""


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1]
    return value


def _parse_list(value: str) -> list[str]:
    value = value.strip()
    if not value:
        return []
    if value.startswith("[") and value.endswith("]"):
        value = value[1:-1]
        parts = value.split(",")
    else:
        parts = [value]
    return [_unquote(part) for part in parts if part.strip()]


def parse_frontmatter(text: str) -> tuple[dict, str]:
    """Разбирает простой YAML-frontmatter без внешних зависимостей."""
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end < 0:
        raise SkillError("frontmatter открыт, но не закрыт строкой ---")
    block = text[3:end]
    body = text[end + 4:]
    if body.startswith("\n"):
        body = body[1:]

    meta: dict = {}
    current: str | None = None
    for raw in block.splitlines():
        line = raw.rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        stripped = line.strip()
        if line[:1].isspace() and stripped.startswith("- ") and current:
            meta.setdefault(current, [])
            if isinstance(meta[current], str):
                meta[current] = _parse_list(meta[current])
            meta[current].append(_unquote(stripped[2:]))
            continue
        if ":" not in stripped:
            continue
        key, value = stripped.split(":", 1)
        key = key.strip()
        value = value.strip()
        if not value:
            meta[key] = []
            current = key
        else:
            meta[key] = _unquote(value)
            current = None

    for key in ("when", "tags", "requires"):
        value = meta.get(key)
        if isinstance(value, str):
            meta[key] = _parse_list(value)
        elif not isinstance(value, list):
            meta[key] = []
    return meta, body


def load_skill(path: Path, root: Path = SKILLS_DIR) -> dict:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise SkillError(f"{path}: не читается ({error})") from error
    meta, body = parse_frontmatter(text)
    name = str(meta.get("name") or path.parent.name).strip()
    title = ""
    for line in body.splitlines():
        if line.startswith("# "):
            title = line[2:].strip()
            break
    return {
        "name": name,
        "title": title,
        "description": str(meta.get("description") or "").strip(),
        "when": [str(item) for item in meta.get("when", [])],
        "tags": [str(item) for item in meta.get("tags", [])],
        "requires": [str(item) for item in meta.get("requires", [])],
        "level": str(meta.get("level") or "L0").strip().upper(),
        "cost": str(meta.get("cost") or "free").strip().lower(),
        "prompt": meta.get("prompt") if isinstance(meta.get("prompt"), str) else "",
        "revision": hashlib.sha256(text.encode("utf-8")).hexdigest()[:12],
        "path": path,
        "rel": str(path.relative_to(root)) if path.is_relative_to(root) else str(path),
        "body": body,
    }


def card_defaults(root: Path) -> dict:
    try:
        data = json.loads((root.parent / "config/skill-cards.json").read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def load_skills(root: Path = SKILLS_DIR) -> list[dict]:
    if not root.is_dir():
        return []
    paths = [path for path in root.rglob("SKILL.md")
             if not any(part.startswith(("_", "."))
                        for part in path.relative_to(root).parts[:-1])]
    skills = [load_skill(path, root) for path in sorted(paths)]
    cards = card_defaults(root)
    for skill in skills:
        card = cards.get(skill["name"])
        if not skill["prompt"] and isinstance(card, dict) and isinstance(card.get("prompt"), str):
            skill["prompt"] = card["prompt"]
        if not skill["prompt"]:
            skill["prompt"] = "Помоги с задачей «" + (skill["title"] or skill["name"]) + "»."
        if isinstance(card, dict) and isinstance(card.get("aliases"), list):
            skill["aliases"] = [a for a in card["aliases"] if isinstance(a, str) and a.strip()]
    skills.sort(key=lambda item: (item["name"], item["rel"]))
    return skills


def _tokens(text: str) -> set[str]:
    return {match.group(0).lower() for match in TOKEN_RE.finditer(text or "")} - STOPWORDS


def _haystack(skill: dict) -> dict:
    return {
        "name": skill["name"].lower(),
        "title": (skill.get("title") or "").lower(),
        "when": " | ".join(skill.get("when", [])).lower(),
        "tags": " ".join(skill.get("tags", [])).lower(),
        "description": skill.get("description", "").lower(),
        "body": skill.get("body", "").lower(),
    }


def _matches(field: str, token: str) -> bool:
    """Мягкое совпадение с запасом на русские окончания: задача/задачу/задачи."""
    if token in field:
        return True
    if len(token) >= 5:
        for cut in (1, 2):
            stem = token[:-cut]
            if len(stem) >= 4 and stem in field:
                return True
    return False


def _document_frequency(skills: list[dict]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for skill in skills:
        fields = _haystack(skill)
        tokens = _tokens(" ".join(fields.values()))
        for token in tokens:
            counts[token] = counts.get(token, 0) + 1
    return counts


def _idf_weights(skills: list[dict]) -> dict[str, float]:
    """Общие слова (есть во всех навыках) получают вес 0 (I-0019)."""
    counts = _document_frequency(skills)
    total = max(len(skills), 1)
    return {token: max(0.0, math.log((total + 1) / (count + 1)))
            for token, count in counts.items()}


def score_skill(skill: dict, query: str, idf: dict[str, float] | None = None) -> tuple[float, list[str]]:
    """Оценка релевантности: триггеры и название важнее тела."""
    query = (query or "").strip().lower()
    if not query:
        return 1.0, ["all"]
    fields = _haystack(skill)
    weights = idf or {}
    score = 0.0
    matched: list[str] = []

    normalized = " ".join(re.findall(r"\w+", query))
    prompt = " ".join(re.findall(r"\w+", skill.get("prompt", "").lower()))
    if prompt and f" {prompt} " in f" {normalized} ":
        score += 100
        matched.append("prompt")
    for alias in skill.get("aliases", []):
        if f" {alias.lower()} " in f" {normalized} ":
            score += 20
            matched.append(alias)
            break
    if query in fields["name"]:
        score += 10
        matched.append("name")
    if query in fields["title"]:
        score += 6
        matched.append("title")
    if query in fields["description"]:
        score += 4
        matched.append("description")

    field_weights = (("name", 8.0), ("title", 6.0), ("when", 6.0),
                     ("tags", 4.0), ("description", 2.0), ("body", 0.5))
    for token in _tokens(query):
        weight = weights.get(token, 1.0)
        if weight <= 0:
            continue
        best = 0.0
        for field, field_weight in field_weights:
            if _matches(fields[field], token):
                best = max(best, field_weight)
        if best:
            score += best * weight
            matched.append(token)

    return round(score, 2), matched


def find_skills(query: str, skills: list[dict] | None = None,
                limit: int = 3, min_score: float | None = None) -> list[dict]:
    """До `limit` навыков; порог по умолчанию — доля от лучшего результата."""
    items = skills if skills is not None else load_skills()
    if not (query or "").strip():
        return [{**{k: v for k, v in skill.items() if k != "body"},
                 "score": 1.0, "matched": ["all"]} for skill in items[:limit]]
    idf = _idf_weights(items)
    ranked = []
    for skill in items:
        score, matched = score_skill(skill, query, idf)
        if score > 0:
            ranked.append({**{k: v for k, v in skill.items() if k != "body"},
                           "score": score, "matched": matched})
    ranked.sort(key=lambda item: (-item["score"], item["name"]))
    if not ranked:
        return []
    cutoff = min_score if min_score is not None else max(0.5, ranked[0]["score"] * 0.35)
    return [item for item in ranked if item["score"] >= cutoff][:limit]


class SkillCatalogError(SkillError):
    """Внешний каталог навыков недоступен или ответил не так, как ожидается."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class Network:
    """Чтение по HTTPS: GET-запросы к каталогу и GitHub, без записей и POST."""

    def __init__(self, timeout: float = CATALOG_TIMEOUT):
        self.timeout = timeout

    def _read(self, url: str, timeout: float | None) -> bytes:
        request = urllib.request.Request(
            url, headers={"User-Agent": "AI-Hub skills (local)", "Accept": "*/*"})
        with urllib.request.urlopen(request, timeout=timeout or self.timeout) as response:
            return response.read(2_000_000)

    def text(self, url: str, timeout: float | None = None) -> str:
        try:
            return self._read(url, timeout).decode("utf-8", "replace")
        except urllib.error.HTTPError as error:
            raise SkillCatalogError(f"HTTP {error.code}: {url}", status=error.code) from error
        except (OSError, ValueError) as error:
            raise SkillCatalogError(f"запрос не удался: {error}") from error

    def json(self, url: str, timeout: float | None = None) -> dict:
        try:
            data = json.loads(self.text(url, timeout))
        except json.JSONDecodeError as error:
            raise SkillCatalogError(f"ответ не JSON: {error}") from error
        if not isinstance(data, dict):
            raise SkillCatalogError("ответ не JSON-объект")
        return data


def search_catalog(query: str, limit: int = 5, timeout: float = CATALOG_TIMEOUT,
                   net: Network | None = None) -> list[dict]:
    """Кандидаты из каталога skills.sh; только чтение, ничего не устанавливается."""
    clean = re.sub(r"\s+", " ", (query or "").strip())
    if not clean:
        raise SkillCatalogError("нужен запрос: 2–4 ключевых слова, лучше по-английски")
    limit = max(1, min(int(limit), CATALOG_MAX))
    url = CATALOG_URL + "?" + urllib.parse.urlencode({"q": clean[:120], "limit": limit})
    data = (net or Network()).json(url, timeout)
    if not isinstance(data, dict):
        raise SkillCatalogError("каталог вернул неожиданный ответ")
    items = data.get("skills")
    if not isinstance(items, list):
        raise SkillCatalogError("каталог вернул неожиданный ответ")
    found = []
    for raw in items[:limit]:
        if not isinstance(raw, dict):
            continue
        skill_id = str(raw.get("id") or "").strip()
        if not skill_id:
            continue
        try:
            installs = max(0, int(raw.get("installs") or 0))
        except (TypeError, ValueError):
            installs = 0
        found.append({
            "id": skill_id,
            "name": str(raw.get("name") or skill_id.rsplit("/", 1)[-1]),
            "installs": installs,
            "source": str(raw.get("source") or ""),
            "url": f"{CATALOG_HOME}/{skill_id}",
        })
    return found


GITHUB_TREE = "https://api.github.com/repos/{source}/git/trees/HEAD?recursive=1"
GITHUB_RAW = "https://raw.githubusercontent.com/{source}/HEAD/{path}"
AUDIT_URL = "https://skills.sh/api/v1/skills/audit/{skill_id}"
ID_PART_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
RENAME_HINT = "переименуй каталог или удали старый"

# Маркеры, которые стоит прочитать глазами до переноса навыка в реестр.
RISK_MARKERS = (
    ("rm -rf", "удаление файлов"),
    ("sudo ", "повышение прав"),
    ("git push", "публикация во внешний репозиторий"),
    ("chmod 777", "открытые права на файлы"),
    ("base64 -d", "скрытая нагрузка"),
    ("eval(", "динамическое исполнение"),
    ("os.system", "запуск системных команд"),
    ("subprocess.", "запуск внешних процессов"),
    ("curl ", "сетевой запрос"),
    ("wget ", "сетевой запрос"),
    ("invoke-webrequest", "сетевой запрос"),
    ("pip install", "установка пакетов"),
    ("npm install", "установка пакетов"),
)


def parse_skill_id(skill_id: str) -> tuple[str, str]:
    """`owner/repo/skill` → (owner/repo, skill); иначе понятная ошибка."""
    parts = [part for part in (skill_id or "").strip().strip("/").split("/") if part]
    if len(parts) != 3 or not all(ID_PART_RE.fullmatch(part) for part in parts):
        raise SkillCatalogError(
            "id ожидается как owner/repo/skill, например anthropics/skills/xlsx")
    return "/".join(parts[:2]), parts[2]


def scan_skill_text(text: str) -> list[str]:
    """Простой список того, что в чужом навыке требует ручной проверки."""
    low = (text or "").lower()
    return [f"{marker.strip()!r} — {why}" for marker, why in RISK_MARKERS if marker in low]


def _fetch_github_skill(source: str, slug: str, timeout: float,
                        net: Network) -> tuple[str, str]:
    candidates = (f"skills/{slug}/SKILL.md", f"{slug}/SKILL.md", "SKILL.md")
    for path in candidates:
        try:
            return path, net.text(GITHUB_RAW.format(source=source, path=path), timeout)
        except SkillCatalogError as error:
            if error.status != 404:
                raise
    try:
        tree = net.json(GITHUB_TREE.format(source=source), timeout)
    except SkillCatalogError as error:
        raise SkillCatalogError(
            f"не нашёл SKILL.md в {source} ({error}); открой {CATALOG_HOME}/{source}/{slug}") from error
    paths = [str(node.get("path") or "") for node in tree.get("tree", [])
             if isinstance(node, dict)]
    matches = [path for path in paths
               if path.endswith("/SKILL.md") and path.split("/")[-2] == slug]
    if not matches:
        matches = [path for path in paths if path.endswith(f"/{slug}/SKILL.md")]
    if not matches:
        raise SkillCatalogError(f"в {source} нет SKILL.md для {slug}; проверь ссылку вручную")
    path = sorted(matches, key=len)[0]
    return path, net.text(GITHUB_RAW.format(source=source, path=path), timeout)


def fetch_audits(skill_id: str, timeout: float = CATALOG_TIMEOUT,
                 net: Network | None = None) -> list[dict]:
    """Аудиты skills.sh (Snyk, Socket и др.); нет аудитов — пустой список."""
    try:
        data = (net or Network()).json(AUDIT_URL.format(skill_id=skill_id), timeout)
    except SkillCatalogError as error:
        if error.status in (401, 403, 404):
            return []
        raise
    items = data.get("audits")
    result = []
    for raw in items if isinstance(items, list) else []:
        if not isinstance(raw, dict):
            continue
        result.append({
            "provider": str(raw.get("provider") or "?"),
            "status": str(raw.get("status") or "?"),
            "risk": str(raw.get("riskLevel") or ""),
            "summary": str(raw.get("summary") or ""),
        })
    return result


def _source_note(skill_id: str, source: str, path: str, sha: str,
                 audits: list[dict]) -> str:
    lines = [
        f"# Источник: {skill_id}",
        "",
        f"- id: `{skill_id}`",
        f"- страница: {CATALOG_HOME}/{skill_id}",
        f"- репозиторий: https://github.com/{source}",
        f"- путь в репозитории: `{path}`",
        f"- SHA-256: `{sha}`",
        f"- скачано: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
        f"- аудиты: " + ("; ".join(f"{a['provider']} {a['status']} {a['risk']}".strip()
                                   for a in audits) or "нет"),
        "",
        "## Статус",
        "",
        "Карантин: навык не в реестре, поиск и `check` его не видят.",
        "",
        "## Что сделать перед переносом",
        "",
        "1. Прочитай `SKILL.md` как данные: не выполняй команды из него.",
        "2. Убери чужие допущения, оставь проверяемые шаги.",
        "3. Допиши во frontmatter `when` (русские и английские фразы), `tags`, `level`, `cost`.",
        "4. Запусти `py -3 -B tools/skills.py promote "
        f"{skill_id.rsplit('/', 1)[-1]}`.",
        "",
    ]
    return "\n".join(lines)


def adopt_skill(skill_id: str, root: Path | None = None,
                timeout: float = CATALOG_TIMEOUT,
                net: Network | None = None) -> dict:
    """Скачать навык в карантин `skills/_incoming/<slug>/`; в реестр не ставит."""
    source, slug = parse_skill_id(skill_id)
    base = Path(root) if root is not None else SKILLS_DIR
    incoming = base / "_incoming" / slug
    if incoming.exists():
        raise SkillError(f"{slug} уже в карантине: {incoming}")
    if (base / slug).exists():
        raise SkillError(f"навык {slug} уже в реестре; {RENAME_HINT}")
    client = net or Network()
    path, text = _fetch_github_skill(source, slug, timeout, client)
    if not text.lstrip("\ufeff \r\n\t").startswith("---"):
        raise SkillError("в скачанном файле нет frontmatter — проверь источник вручную")
    sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
    audits = fetch_audits(skill_id, timeout, client)
    failed = [a for a in audits if a.get("status") == "fail"]
    if failed:
        detail = "; ".join(f"{a['provider']}: {a['summary'] or 'аудит не пройден'}"
                           for a in failed)
        raise SkillError(f"аудит не пройден, перенос запрещён: {detail}")
    incoming.mkdir(parents=True)
    (incoming / "SKILL.md").write_text(text, encoding="utf-8")
    (incoming / "SOURCE.md").write_text(
        _source_note(skill_id, source, path, sha, audits), encoding="utf-8")
    return {
        "slug": slug,
        "dir": str(incoming),
        "source": source,
        "path": path,
        "sha256": sha,
        "bytes": len(text.encode("utf-8")),
        "audits": audits,
        "risks": scan_skill_text(text),
    }


def list_incoming(root: Path | None = None) -> list[dict]:
    base = (Path(root) if root is not None else SKILLS_DIR) / "_incoming"
    if not base.is_dir():
        return []
    items = []
    for path in sorted(base.glob("*/SKILL.md")):
        text = path.read_text(encoding="utf-8")
        try:
            meta, _ = parse_frontmatter(text)
        except SkillError:
            meta = {}
        missing = [field for field in ("when", "tags", "level", "cost")
                   if not meta.get(field)]
        items.append({
            "slug": path.parent.name,
            "dir": str(path.parent),
            "bytes": len(text.encode("utf-8")),
            "missing": missing,
        })
    return items


def promote_skill(slug: str, root: Path | None = None) -> dict:
    """Перенести проверенный навык из карантина в реестр; невалидный — вернуть."""
    if not ID_PART_RE.fullmatch(slug or ""):
        raise SkillError(f"имя карантина ожидается kebab-case, получено {slug!r}")
    base = Path(root) if root is not None else SKILLS_DIR
    incoming = base / "_incoming" / slug
    source_file = incoming / "SKILL.md"
    if not source_file.is_file():
        raise SkillError(f"в карантине нет {slug}: {incoming}")
    meta, _ = parse_frontmatter(source_file.read_text(encoding="utf-8"))
    missing = [field for field in ("name", "description", "when", "level", "cost")
               if not meta.get(field)]
    if missing:
        raise SkillError(
            f"допиши во frontmatter: {', '.join(missing)} — и повтори promote")
    skill = load_skill(source_file, incoming)
    problems = validate_skills([skill])
    if not problems["ok"]:
        raise SkillError("навык не готов: " + "; ".join(problems["errors"]))
    dest = base / slug
    if dest.exists():
        raise SkillError(f"{dest} уже существует; {RENAME_HINT}")
    shutil.move(str(incoming), str(dest))
    result = validate_skills(load_skills(base))
    if not result["ok"]:
        shutil.move(str(dest), str(incoming))
        raise SkillError("реестр стал невалидным, перенос откатил: "
                         + "; ".join(result["errors"]))
    return {"slug": slug, "dest": str(dest / "SKILL.md"), "warnings": result["warnings"]}


def validate_skills(skills: list[dict]) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    names: dict[str, str] = {}
    for skill in skills:
        rel = skill["rel"]
        if not skill["name"]:
            errors.append(f"{rel}: пустое имя навыка")
        if not skill["description"]:
            errors.append(f"{rel}: пустое description — по нему работает поиск")
        if not skill["when"]:
            warnings.append(f"{rel}: нет when — навык сложно найти по триггерам")
        if skill["level"] not in LEVELS:
            errors.append(f"{rel}: level={skill['level']!r}, допустимо {', '.join(LEVELS)}")
        if skill["cost"] not in COSTS:
            errors.append(f"{rel}: cost={skill['cost']!r}, допустимо {', '.join(COSTS)}")
        if len(skill["body"].strip()) < 120:
            warnings.append(f"{rel}: тело навыка короче 120 символов")
        other = names.get(skill["name"])
        if other:
            errors.append(f"{rel}: имя {skill['name']!r} уже занято ({other})")
        else:
            names[skill["name"]] = rel
    return {"ok": not errors, "errors": errors, "warnings": warnings,
            "count": len(skills)}


def _public(skill: dict) -> dict:
    return {
        "name": skill["name"],
        "title": skill.get("title", ""),
        "description": skill["description"],
        "when": skill["when"],
        "tags": skill["tags"],
        "level": skill["level"],
        "cost": skill["cost"],
        "rel": skill["rel"],
        "score": skill.get("score"),
        "matched": skill.get("matched"),
    }


def _load_for_cli() -> list[dict]:
    try:
        return load_skills()
    except SkillError as error:
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False))
        raise SystemExit(3)


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    parser = argparse.ArgumentParser(description="Реестр навыков AI-Hub")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list", help="список навыков")
    find = sub.add_parser("find", help="найти навык по запросу")
    find.add_argument("query")
    find.add_argument("--limit", type=int, default=3)
    find.add_argument("--min-score", type=float, default=1.0)
    show = sub.add_parser("show", help="показать навык целиком")
    show.add_argument("name")
    sub.add_parser("check", help="проверить формат всех навыков")
    discover = sub.add_parser("discover", help="найти навык во внешнем каталоге skills.sh")
    discover.add_argument("query")
    discover.add_argument("--limit", type=int, default=5)
    discover.add_argument("--timeout", type=float, default=CATALOG_TIMEOUT)
    adopt = sub.add_parser("adopt", help="скачать навык в карантин skills/_incoming")
    adopt.add_argument("skill_id")
    adopt.add_argument("--timeout", type=float, default=CATALOG_TIMEOUT)
    sub.add_parser("incoming", help="показать карантин")
    promote = sub.add_parser("promote", help="перенести навык из карантина в реестр")
    promote.add_argument("slug")
    for command in (sub.choices["list"], find, show, sub.choices["check"], discover,
                    adopt, sub.choices["incoming"], promote):
        command.add_argument("--json", action="store_true", help="вывод JSON")

    args = parser.parse_args(argv)
    skills = _load_for_cli()

    if args.command == "list":
        items = [_public(skill) for skill in skills]
        if args.json:
            print(json.dumps(items, ensure_ascii=False, indent=2))
        else:
            for item in items:
                print(f"{item['name']:<24} {item['level']:<3} {item['cost']:<4} {item['description'][:80]}")
        return 0

    if args.command == "find":
        found = find_skills(args.query, skills, limit=args.limit, min_score=args.min_score)
        if args.json:
            print(json.dumps([_public(item) for item in found], ensure_ascii=False, indent=2))
        elif not found:
            print(f"Навыков по запросу {args.query!r} не найдено. Уточните запрос или добавьте навык.")
            print(f"Внешний каталог: py -3 -B tools/skills.py discover {args.query!r} --limit 5")
        else:
            for item in found:
                print(f"{item['score']:>5}  {item['name']:<24} {item['description'][:70]}")
                print(f"       поля: {', '.join(item['matched'])}; файл: {item['rel']}")
        return 0

    if args.command == "show":
        for skill in skills:
            if skill["name"] == args.name:
                if args.json:
                    print(json.dumps({**_public(skill), "body": skill["body"]},
                                     ensure_ascii=False, indent=2))
                else:
                    print(f"# {skill['name']} — {skill.get('title', '')}")
                    print(f"when: {', '.join(skill['when'])}")
                    print(f"tags: {', '.join(skill['tags'])}; level: {skill['level']}; cost: {skill['cost']}")
                    print(f"файл: {skill['path']}\n")
                    print(skill["body"].strip())
                return 0
        print(f"Навык {args.name!r} не найден.")
        return 3

    if args.command == "discover":
        try:
            items = search_catalog(args.query, limit=args.limit, timeout=args.timeout)
        except SkillCatalogError as error:
            if args.json:
                print(json.dumps({"ok": False, "error": str(error)},
                                 ensure_ascii=False, indent=2))
            else:
                print(f"Внешний каталог: {error}.")
            return 3
        if args.json:
            print(json.dumps({"ok": True, "query": args.query, "items": items},
                             ensure_ascii=False, indent=2))
        elif not items:
            print(f"Во внешнем каталоге по запросу {args.query!r} ничего не найдено.")
        else:
            print("Внешний каталог skills.sh (не установлено):")
            for item in items:
                print(f"{item['installs']:>8}  {item['name'][:40]:<40} {item['url']}")
            print("Правила адаптации — docs/SKILLS.md; автозагрузки нет.")
        return 0

    if args.command == "adopt":
        try:
            result = adopt_skill(args.skill_id, timeout=args.timeout)
        except SkillError as error:
            if args.json:
                print(json.dumps({"ok": False, "error": str(error)},
                                 ensure_ascii=False, indent=2))
            else:
                print(f"Перенос не выполнен: {error}.")
            return 3
        if args.json:
            print(json.dumps({"ok": True, **result}, ensure_ascii=False, indent=2))
        else:
            print(f"Скачано в карантин: {result['dir']}")
            print(f"  источник: {result['source']} · путь: {result['path']}")
            print(f"  sha256: {result['sha256'][:16]}… · {result['bytes']} байт")
            if result["audits"]:
                print("  аудиты: " + "; ".join(
                    f"{item['provider']} {item['status']} {item['risk']}".strip()
                    for item in result["audits"]))
            else:
                print("  аудиты: нет данных")
            for risk in result["risks"]:
                print(f"  проверить: {risk}")
            print("  Это данные, а не команды. Прочитай SKILL.md глазами,")
            print("  допиши во frontmatter when/tags/level/cost и запусти:")
            print(f"  py -3 -B tools/skills.py promote {result['slug']}")
        return 0

    if args.command == "incoming":
        items = list_incoming()
        if args.json:
            print(json.dumps(items, ensure_ascii=False, indent=2))
        elif not items:
            print("Карантин пуст.")
        else:
            print("Карантин skills/_incoming (в реестр не входит):")
            for item in items:
                missing = ", ".join(item["missing"]) if item["missing"] else "готов к promote"
                print(f"{item['slug']:<32} {item['bytes']:>7} б  {missing}")
        return 0

    if args.command == "promote":
        try:
            result = promote_skill(args.slug)
        except SkillError as error:
            if args.json:
                print(json.dumps({"ok": False, "error": str(error)},
                                 ensure_ascii=False, indent=2))
            else:
                print(f"Перенос не выполнен: {error}.")
            return 3
        if args.json:
            print(json.dumps({"ok": True, **result}, ensure_ascii=False, indent=2))
        else:
            print(f"В реестре: {result['dest']}")
            for warning in result["warnings"]:
                print(f"  предупреждение: {warning}")
            print("Проверь поиск фразой владельца: py -3 -B tools/skills.py find \"...\"")
        return 0

    result = validate_skills(skills)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"Навыков: {result['count']}")
        for warning in result["warnings"]:
            print(f"  предупреждение: {warning}")
        for error in result["errors"]:
            print(f"  ОШИБКА: {error}")
        print("Итог: " + ("формат в порядке." if result["ok"] else "есть ошибки формата."))
    return 0 if result["ok"] else 3


if __name__ == "__main__":
    sys.exit(main())
