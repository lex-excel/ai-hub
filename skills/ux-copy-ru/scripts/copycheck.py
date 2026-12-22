"""Local read-only Russian copy review: cues, not an AI detector."""
from __future__ import annotations
import argparse
import re
import sys
from pathlib import Path

RULES = (
    ("filler", r"\b(?:стоит отметить(?:,? что)?|важно подчеркнуть(?:,? что)?|как известно|в современном мире|на сегодняшний день)\b"),
    ("bureaucratic", r"\b(?:в целях осуществления|осуществлени[ея] (?:поиска|обновления|контроля|проверки)|данный функционал|производится осуществление)\b"),
    ("inflation", r"\b(?:выводит на новый уровень|революционное решение|беспрецедентные возможности|уникальный комплексный подход|эффективность на порядок)\b"),
    ("template-contrast", r"\b(?:не просто|не только)\b[^.!?\n]{1,120}?,?\s+\b(?:а|но и)\b"),
    ("abstract-journey", r"\bот (?:идеи|вопроса|задачи|запроса) до (?:результата|решения|успеха|запуска)\b"),
    ("generic-conclusion", r"\b(?:яснее следующий шаг|проверяем,? а не верим на слово|всё под контролем|это и есть будущее)\b"),
)
PATTERNS = tuple((name,re.compile(pattern,re.I)) for name,pattern in RULES)

def scan(text: str, kind: str = "prose") -> list[tuple[int,str]]:
    hits=[]
    fenced=False
    for n,line in enumerate(text.splitlines(),1):
        if line.strip().startswith((chr(96)*3,"~~~")):
            fenced=not fenced
            continue
        if fenced or not line.strip():
            continue
        for name,pattern in PATTERNS:
            if pattern.search(line):
                hits.append((n,name))
        if kind=="subtitles" and len(line.strip())>170:
            hits.append((n,"long-cue-check-reading-time"))
        if kind in ("slides","subtitles") and re.fullmatch(r"\s*#{0,4}\s*(?:Преимущества|Итог|Результат|Зачем это бизнесу)[.!?]?\s*",line,re.I):
            hits.append((n,"generic-heading"))
    return hits

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("file",nargs="?",help="UTF-8 text; omit to read stdin")
    p.add_argument("--kind",choices=("prose","slides","subtitles","ui","technical"),default="prose")
    a=p.parse_args(argv)
    text=Path(a.file).read_text(encoding="utf-8-sig") if a.file else sys.stdin.read()
    hits=scan(text,a.kind)
    for n,name in hits:
        print(f"line {n}: {name}")
    print(f"review cues: {len(hits)}; inspect context, not an AI score")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
