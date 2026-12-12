#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Псевдонимизация значений: HMAC-SHA256 с локальной солью (ТЗ §12).

Токены стабильны (одно и то же значение -> один и тот же токен), обратного
преобразования НЕТ. Обычный SHA256 без ключа не используется — он предсказуем.

Использование:
  python tools/tokenize.py encode --space client "ООО Ромашка" "ИП Иванов"
  python tools/tokenize.py encode --space supplier --quiet "Поставщик 1"

Пространства (space): client(C) supplier(S) sku(SKU) group(G) manager(M) contract(D)
или собственный префикс: --space "регион:R"

ВАЖНО (ТЗ §12): псевдонимизация НЕ равна гарантированной анонимизации.
Соль хранится в storage/.token_salt (в Git не попадает) или в HUB_TOKEN_SALT.
Не передавать соль и исходные значения облачным моделям.
"""
import argparse
import hashlib
import hmac
import os
import secrets
import sys
from pathlib import Path

SPACES = {"client": "C", "supplier": "S", "sku": "SKU", "group": "G",
          "manager": "M", "contract": "D"}


def hub_root():
    return Path(os.environ.get("AI_HUB_ROOT") or Path(__file__).resolve().parent.parent)


def get_salt():
    env = os.environ.get("HUB_TOKEN_SALT", "").strip()
    if env:
        return env.encode("utf-8")
    f = hub_root() / "storage" / ".token_salt"
    f.parent.mkdir(parents=True, exist_ok=True)
    if not f.exists():
        f.write_bytes(secrets.token_bytes(32))
    return f.read_bytes()


def encode(space, value):
    prefix = SPACES.get(space, None)
    if prefix is None:
        if ":" in space:
            prefix = space.split(":", 1)[1]
        else:
            prefix = space.upper()[:3]
    dig = hmac.new(get_salt(), f"{space}|{value}".encode("utf-8"), hashlib.sha256)
    return f"{prefix}_{dig.hexdigest()[:8].upper()}"


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("encode", help="значение -> стабильный токен")
    e.add_argument("--space", default="client", help="client|supplier|sku|group|manager|contract|'имя:ПРЕФ'")
    e.add_argument("--quiet", action="store_true", help="печатать только токены, без исходных значений")
    e.add_argument("values", nargs="+", help="одно или несколько значений")
    args = ap.parse_args()

    for v in args.values:
        tok = encode(args.space, v)
        print(tok if args.quiet else f"{v} -> {tok}")


if __name__ == "__main__":
    main()
