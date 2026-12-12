"""Приёмка результата исполнителя по контракту Фазы 1.

Исполнитель возвращает не прозу, а JSON-контракт (docs/RESULT-CONTRACT.md):
task, executor, base_rev, diff, files_changed, tests[{cmd, exit, log}],
unverified, cost. Приёмка — только при выполнении правил:

  1. все обязательные поля на месте и нужного типа;
  2. тесты непустые и каждый с exit 0 (журнал существует);
  3. diff существует, непуст и меняет ровно files_changed (в границах --scope);
  4. unverified пуст или явно принят (--accept-unverified);
  5. при --rerun команды тестов повторяются в чистой копии (--workspace) и
     должны снова дать exit 0 — проверка независима от журнала исполнителя.

Использование:
    py -3 -B tools/accept.py artifacts/T-0090/task1/result.json
    py -3 -B tools/accept.py artifacts/T-0090/task1/result.json --scope src/ \\
        --workspace C:\\path\\to\\clean-copy --rerun

Код возврата: 0 — принято, 3 — отклонено. Решение печатается JSON-строкой.
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import subprocess
import sys
from pathlib import Path

TASK_RE = re.compile(r"^T-\d{4}$")
DIFF_FILE_RE = re.compile(r"^[+-]{3} [ab]/(.+?)(?:\t.*)?$")
# Команды независимого прогона: только известные тестовые раннеры. Оболочка
# не используется, поэтому `;`, `&&` и подстановки не исполняются.
ALLOWED_COMMANDS = {
    "python", "python3", "py", "node", "npm", "npx", "git", "pytest",
    "dotnet", "cargo", "go", "make", "mvn", "gradle", "java", "ruby", "php",
}


class ContractError(RuntimeError):
    """Контракт нельзя прочитать или разобрать."""


def load_contract(path: Path) -> dict:
    if not path.is_file():
        raise ContractError(f"нет файла контракта: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as error:
        raise ContractError(f"контракт не JSON: {error}") from error
    if not isinstance(data, dict):
        raise ContractError("контракт должен быть JSON-объектом")
    return data


def diff_files(diff_path: Path) -> list[str]:
    """Файлы, которые меняет unified diff (только пары строк ---/+++)."""
    files: list[str] = []
    lines = diff_path.read_text(encoding="utf-8", errors="replace").splitlines()
    for index, line in enumerate(lines[:-1]):
        if not line.startswith("--- "):
            continue
        following = lines[index + 1]
        if not following.startswith("+++ "):
            continue
        for candidate in (line, following):
            match = DIFF_FILE_RE.match(candidate)
            if not match:
                continue
            name = match.group(1).strip()
            if name != "/dev/null" and name not in files:
                files.append(name)
    return files


def resolve(path_text: str, base: Path) -> Path:
    """Разрешает путь только внутри каталога контракта."""
    path = Path(path_text)
    if path.is_absolute():
        raise ContractError(f"абсолютный путь запрещён: {path_text}")
    root = base.resolve()
    candidate = (root / path).resolve()
    if candidate != root and not candidate.is_relative_to(root):
        raise ContractError(f"путь выходит за каталог контракта: {path_text}")
    return candidate


def command_argv(cmd: str) -> list[str]:
    """Безопасно разбирает команду: без оболочки и с белым списком раннеров."""
    argv = shlex.split(cmd, posix=False)
    cleaned = []
    for token in argv:
        if len(token) >= 2 and token[0] == token[-1] and token[0] in "'\"":
            token = token[1:-1]
        cleaned.append(token)
    if not cleaned:
        raise ContractError("пустая команда теста")
    raw = cleaned[0]
    if Path(raw).is_absolute() or "/" in raw or "\\" in raw:
        raise ContractError(f"команда должна начинаться с имени раннера: {raw}")
    name = Path(raw).name.lower()
    if name not in ALLOWED_COMMANDS:
        raise ContractError(f"команда не разрешена: {name}")
    return cleaned


def validate(contract_path: Path, *, scope: list[str] | None = None,
             accept_unverified: bool = False, workspace: Path | None = None,
             rerun: bool = False) -> dict:
    """Проверяет контракт и возвращает решение {accepted, reasons, warnings}."""
    reasons: list[str] = []
    warnings: list[str] = []
    base = contract_path.resolve().parent

    try:
        contract = load_contract(contract_path)
    except ContractError as error:
        return {"accepted": False, "reasons": [str(error)], "warnings": []}

    required = ("task", "executor", "base_rev", "diff", "files_changed", "tests",
                "unverified", "cost")
    for field in required:
        if field not in contract:
            reasons.append(f"нет обязательного поля {field}")

    task = contract.get("task")
    if not isinstance(task, str) or not TASK_RE.match(task):
        reasons.append(f"task должен быть вида T-XXXX, получено {task!r}")

    executor = contract.get("executor")
    if not isinstance(executor, str) or not executor.strip():
        reasons.append("executor пуст")

    base_rev = contract.get("base_rev")
    if not isinstance(base_rev, str) or not base_rev.strip():
        warnings.append("base_rev пуст: нельзя сверить, от какой версии сделан diff")

    # diff
    diff_path = None
    diff_value = contract.get("diff")
    if isinstance(diff_value, str) and diff_value.strip():
        try:
            diff_path = resolve(diff_value, base)
        except ContractError as error:
            reasons.append(str(error))
            diff_path = None
        if diff_path is not None and not diff_path.is_file():
            reasons.append(f"diff не найден: {diff_path}")
            diff_path = None
        elif diff_path is not None and diff_path.stat().st_size == 0:
            reasons.append(f"diff пуст: {diff_path}")
            diff_path = None
    else:
        reasons.append("diff не указан")

    # files_changed
    files_changed = contract.get("files_changed")
    if not isinstance(files_changed, list) or not files_changed:
        reasons.append("files_changed должен быть непустым списком")
        files_changed = []
    else:
        files_changed = [str(item).replace("\\", "/") for item in files_changed if str(item).strip()]

    changed_in_diff: list[str] = []
    if diff_path is not None:
        changed_in_diff = [name.replace("\\", "/") for name in diff_files(diff_path)]
        if not changed_in_diff:
            reasons.append("в diff нет изменённых файлов")
        missing = sorted(set(files_changed) - set(changed_in_diff))
        extra = sorted(set(changed_in_diff) - set(files_changed))
        if missing:
            reasons.append(f"files_changed содержит файлы вне diff: {', '.join(missing)}")
        if extra:
            reasons.append(f"diff меняет файлы, не указанные в files_changed: {', '.join(extra)}")

    if scope:
        prefixes = tuple(item.replace("\\", "/") for item in scope)
        outside = sorted(name for name in changed_in_diff if not name.startswith(prefixes))
        if outside:
            reasons.append(f"diff вне согласованного объёма ({', '.join(prefixes)}): "
                           + ", ".join(outside))

    # tests
    tests = contract.get("tests")
    if not isinstance(tests, list) or not tests:
        reasons.append("tests должен быть непустым списком")
        tests = []
    for index, test in enumerate(tests):
        if not isinstance(test, dict):
            reasons.append(f"tests[{index}] не объект")
            continue
        cmd = test.get("cmd")
        code = test.get("exit")
        log = test.get("log")
        if not isinstance(cmd, str) or not cmd.strip():
            reasons.append(f"tests[{index}].cmd пуст")
        if not isinstance(code, int):
            reasons.append(f"tests[{index}].exit не число")
        elif code != 0:
            reasons.append(f"тест {index} завершился с кодом {code}: {cmd!r}")
        if not isinstance(log, str) or not log.strip():
            reasons.append(f"tests[{index}].log не указан")
        else:
            log_path = resolve(log, base)
            if not log_path.is_file():
                reasons.append(f"журнал теста не найден: {log_path}")

    # unverified
    unverified = contract.get("unverified")
    if not isinstance(unverified, list):
        reasons.append("unverified должен быть списком (пустым, если всё проверено)")
        unverified = []
    elif unverified and not accept_unverified:
        reasons.append("есть непроверенное; примите явно (--accept-unverified) или проверьте: "
                       + "; ".join(str(item) for item in unverified))

    # cost
    cost = contract.get("cost")
    if not isinstance(cost, dict):
        reasons.append("cost должен быть объектом {money, currency, codex_window}")
    else:
        if not isinstance(cost.get("money"), (int, float)):
            reasons.append("cost.money должен быть числом")
        if not isinstance(cost.get("currency"), str) or not cost.get("currency").strip():
            reasons.append("cost.currency не указана")
        if "codex_window" not in cost:
            warnings.append("cost.codex_window не указан (для маршрута Codex нужен)")

    # независимый повторный прогон
    if rerun:
        if workspace is None or not workspace.is_dir():
            reasons.append("--rerun требует существующий --workspace (чистая копия)")
        else:
            for index, test in enumerate(tests):
                if not isinstance(test, dict) or not isinstance(test.get("cmd"), str):
                    continue
                try:
                    argv = command_argv(test["cmd"])
                    log_value = test.get("log")
                    log_path = resolve(log_value, base) if isinstance(log_value, str) else None
                except ContractError as error:
                    reasons.append(f"тест {index}: {error}")
                    continue
                verify_log = (log_path.with_name(f"verify-{index}-{log_path.name}")
                              if log_path is not None else workspace / f"verify-{index}.log")
                try:
                    result = subprocess.run(
                        argv, shell=False, cwd=str(workspace),
                        capture_output=True, text=True, timeout=900,
                    )
                    output = f"$ {test['cmd']}\nexit: {result.returncode}\n\n{result.stdout}\n{result.stderr}"
                    verify_log.write_text(output, encoding="utf-8", errors="replace")
                except (OSError, subprocess.SubprocessError) as error:
                    reasons.append(f"не удалось повторить тест {index}: {error}")
                    continue
                if result.returncode != 0:
                    reasons.append(
                        f"независимый прогон теста {index} дал код {result.returncode}: "
                        f"{test['cmd']!r} (журнал {verify_log})"
                    )

    return {"accepted": not reasons, "reasons": reasons, "warnings": warnings}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Приёмка контракта результата")
    parser.add_argument("contract", help="путь к result.json исполнителя")
    parser.add_argument("--scope", nargs="*", default=None,
                        help="разрешённые префиксы путей согласованного объёма")
    parser.add_argument("--accept-unverified", action="store_true",
                        help="явно принять перечень непроверенного")
    parser.add_argument("--workspace", default=None, help="чистая копия для повторного прогона")
    parser.add_argument("--rerun", action="store_true", help="повторить тесты в чистой копии")
    args = parser.parse_args(argv)

    decision = validate(
        Path(args.contract),
        scope=args.scope,
        accept_unverified=args.accept_unverified,
        workspace=Path(args.workspace) if args.workspace else None,
        rerun=args.rerun,
    )
    print(json.dumps(decision, ensure_ascii=False))
    return 0 if decision["accepted"] else 3


if __name__ == "__main__":
    sys.exit(main())
