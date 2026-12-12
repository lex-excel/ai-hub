"""Локальные предпочтения. Сохраняются только значения из словаря и ID источника."""
import argparse
import re
from datetime import date
from pathlib import Path
import hubio

LABELS = {
    "progress": {"stages": "Показывать этапы, проверку и точку продолжения", "final": "Краткий итог"},
    "detail": {"short": "Кратко", "full": "Подробно, с обоснованием"},
    "format": {"table": "Сравнения в таблице", "list": "Список действий"},
    "language": {"ru": "По-русски", "en": "По-английски"},
}
FILE = "knowledge/facts/owner-format.md"


def read(root, project):
    current, seen = {}, {}
    try:
        lines = (root / FILE).read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError):
        return {"confirmed": [], "suggestions": []}
    for line in lines:
        fields = [s.strip() for s in line.strip("|").split("|")]
        if len(fields) != 6:
            continue
        _, area, key, value, status, ref = fields
        if area not in ("*", project) or value not in LABELS.get(key, {}):
            continue
        if not re.fullmatch(r"T-\d{4,}", ref):
            continue
        pair = (area, key)
        if status == "observe":
            seen.setdefault(pair, {}).setdefault(value, set()).add(ref)
        elif status == "confirm":
            seen.pop(pair, None)
            current[pair] = value
        elif status == "revoke":
            seen.get(pair, {}).pop(value, None)
            if current.get(pair, current.get(("*", key))) == value:
                current[pair] = None
    confirmed, suggestions = [], []
    for key, values in LABELS.items():
        value = current.get((project, key), current.get(("*", key)))
        if value:
            confirmed.append(values[value])
        for area in {"*", project}:
            for option, refs in seen.get((area, key), {}).items():
                if len(refs) >= 2 and option != value:
                    suggestions.append(values[option] + " (" + ", ".join(sorted(refs)) + ")")
    return {"confirmed": confirmed, "suggestions": sorted(set(suggestions))}


def update(root, project, key, value, status, source):
    if (value not in LABELS.get(key, {}) or status not in ("observe", "confirm", "revoke")
            or not re.fullmatch(r"T-\d{4,}", source) or not re.fullmatch(r"[\w.-]+|\*", project)):
        raise ValueError("Неверная запись предпочтений")
    path = root / FILE
    text = path.read_text(encoding="utf-8")
    today = date.today().isoformat()
    record = f"| {today} | {project} | {key} | {value} | {status} | {source} |"
    if text.rstrip().endswith(record):
        return
    text = re.sub(r"(?m)^updated: .*", "updated: " + today, text)
    hubio.write_text_atomic(path, text.rstrip() + "\n" + record + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("status", choices=["observe", "confirm", "revoke"])
    p.add_argument("key", choices=LABELS)
    p.add_argument("value", help=str(LABELS))
    p.add_argument("--source", required=True)
    p.add_argument("--project", default="general")
    a = p.parse_args()
    update(Path(__file__).resolve().parents[1], a.project, a.key, a.value, a.status, a.source)
