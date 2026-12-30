"""Нормализованные подтверждения клиента. Выполнять в локальном контуре."""
import argparse
import hashlib
import json
import os
import re
import secrets
import time
import stat
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'integrations/web-panel'))
from coordination_reader import ordinary, same_directory, tail, timestamp, validate_direct, validate_session_direct, SESSION, MAX_LINE
from signal_io import bounded, checked
from hubio import FRONT_RE, parse_front_value


def exact_card(root, task):
    if not re.fullmatch(r"T-[0-9]{4,12}",task):
        raise ValueError("Нужна одна существующая карточка")
    folder=root/"tasks"
    before=checked(folder,True)
    # Same accepted names as canonical get_task_path; never shadow a bare card.
    def matches():
        return sorted(list(folder.glob(task+"-*.md"))+list(folder.glob(task+".md")))
    paths=matches()
    if len(paths)!=1 or not os.path.samestat(before,checked(folder,True)) or matches()!=paths:
        raise ValueError("Неоднозначная карточка")
    checked(paths[0],False)
    return paths[0]


def direct_card_fields(root,task):
    path=exact_card(root,task)
    text=bounded(root,path,2*1024*1024).decode("utf-8-sig")
    text=text.replace("\r\n","\n")
    match=FRONT_RE.match(text)
    if not match:raise ValueError("Не читается метаинформация")
    fields={}
    for line in match.group(1).splitlines():
        key,sep,value=line.partition(":")
        key=key.strip()
        if sep and key in ("id","status","wait_reason","wait_kind"):
            if key in fields:raise ValueError("Неоднозначная метаинформация")
            fields[key]=parse_front_value(value)
    if fields.get("id")!=task:raise ValueError("Неверная карточка")
    if exact_card(root,task)!=path:raise ValueError("Карточка изменилась")
    return fields


def record(root, task, worker, thread, turn, kind, evidence, at, requested=None, confirmed=None):
    direct_card_fields(root,task)
    if not all(re.fullmatch('[A-Za-z0-9][A-Za-z0-9_-]{0,119}', x) for x in (thread, turn)):
        raise ValueError('Некорректная пара')
    run = 'direct_' + hashlib.sha256((thread+'\0'+turn).encode()).hexdigest()
    stamp = timestamp(at).isoformat()
    folder = root/'storage'/'coordination-events'
    dirs = []
    for directory in (folder.parent, folder):
        directory.mkdir(exist_ok=True)
        info = directory.lstat()
        if not ordinary(info) or not stat.S_ISDIR(info.st_mode):
            raise ValueError('Небезопасная папка')
        dirs.append((directory, info))
    path = folder/(run+'.direct')
    lock = folder/(run+'.lock')
    fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        now = datetime.now(timezone.utc)
        try:
            info = path.lstat()
        except FileNotFoundError:
            events = []
        else:
            if not ordinary(info) or not stat.S_ISREG(info.st_mode):
                raise ValueError('Небезопасный файл')
            events = tail(path, info, dirs, run, now)
            if not events:
                raise ValueError('Повреждённая история')
        if kind == 'accepted':
            if evidence != 'started':
                raise ValueError('Нет подтверждения приёма')
            evidence = 'admission'
        elif evidence not in ('read','callback') or requested is not None:
            raise ValueError('Нужен статус клиента')
        event = dict(source='direct', task_id=task, worker=worker, run_id=run,
                     kind=kind, observed_at=stamp, evidence=evidence,
                     accepted_at=events[0]['accepted_at'] if events else stamp,
                     requested_model=events[0]['requested_model'] if events and kind!='accepted' else requested,
                     confirmed_model=events[-1]['confirmed_model'] if events and confirmed is None and kind!='accepted' else confirmed)
        if event in events:
            return 'Повтор без изменений'
        history = events[:1] + events[1:][-4:] + [event]
        validate_direct(history, run, now)
        data = json.dumps(event, separators=(',',':')).encode()+b'\n'
        if len(data)>MAX_LINE:
            raise ValueError('Размер')
        flags = os.O_APPEND | os.O_WRONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0)
        if not events:
            flags |= os.O_CREAT | os.O_EXCL
        with os.fdopen(os.open(path, flags, 0o600), 'ab', buffering=0) as stream:
            current = path.lstat()
            actual = os.fstat(stream.fileno())
            if (not ordinary(current) or not stat.S_ISREG(actual.st_mode)
                    or actual.st_nlink != 1 or not os.path.samestat(actual,current)
                    or (events and (not os.path.samestat(info,actual) or info.st_size != actual.st_size))
                    or not all(same_directory(p,i) for p,i in dirs)):
                raise ValueError('Файл изменился')
            if stream.write(data) != len(data):
                raise OSError('Неполная запись')
            os.fsync(stream.fileno())
        return run
    finally:
        os.close(fd)
        lock.unlink()


# Direct local client self-attestation. This is a factual local receipt, not
# provider authentication or permission to transmit classified information.
SELF_WORKERS = frozenset(("deepseek", "codex", "claude", "opencode", "local"))
SELF_ATTEMPT = re.compile(r"[a-f0-9]{32}")

def running_card(root, task):
    fields=direct_card_fields(root,task)
    if fields.get("status")!="RUNNING" or fields.get("wait_reason") not in (None,"") or fields.get("wait_kind")=="event":
        raise ValueError("Карточка должна выполняться, а не ждать события")


def self_start(root,task,worker,observed_running,requested=None,confirmed=None):
    if worker not in SELF_WORKERS or observed_running is not True:
        raise ValueError("Только фактическая работа выбранного клиента")
    running_card(root,task)
    attempt=secrets.token_hex(16)
    thread="local-client-"+worker
    at=datetime.now(timezone.utc).isoformat()
    record(root,task,worker,thread,attempt,"accepted","started",at,requested=requested)
    # Distinct actual timestamps, never fake a later observation.
    now=datetime.now(timezone.utc).isoformat()
    while now<=at:
        time.sleep(0.001)
        now=datetime.now(timezone.utc).isoformat()
    record(root,task,worker,thread,attempt,"running","read",now,confirmed=confirmed)
    return attempt

def self_update(root,task,worker,attempt,kind,observed_running=False,observed_callback=False,confirmed=None):
    if worker not in SELF_WORKERS or not isinstance(attempt,str) or not SELF_ATTEMPT.fullmatch(attempt):
        raise ValueError("Неверный локальный идентификатор")
    if kind in ("running","checking"):
        if not observed_running or observed_callback:
            raise ValueError("Требуется реальное текущее наблюдение")
        running_card(root,task)
        evidence="read"
    elif kind in ("completed","failed"):
        if not observed_callback or observed_running:
            raise ValueError("Требуется фактическое завершение")
        evidence="callback"
    else:
        raise ValueError("Неизвестный этап")
    return record(root,task,worker,"local-client-"+worker,attempt,kind,evidence,
                  datetime.now(timezone.utc).isoformat(),confirmed=confirmed)


def session_run(thread, turn):
    return "session_" + hashlib.sha256((thread+"\0"+turn).encode()).hexdigest()


def session_record(root, worker, thread, turn, kind, evidence, at, requested=None, confirmed=None):
    if not all(re.fullmatch('[A-Za-z0-9][A-Za-z0-9_-]{0,119}', x) for x in (thread, turn)):
        raise ValueError('Некорректная пара')
    run = session_run(thread, turn)
    stamp = timestamp(at).isoformat()
    folder = root/'storage'/'coordination-events'
    dirs = []
    for directory in (folder.parent, folder):
        directory.mkdir(exist_ok=True)
        info = directory.lstat()
        if not ordinary(info) or not stat.S_ISDIR(info.st_mode):
            raise ValueError('Небезопасная папка')
        dirs.append((directory, info))
    path = folder/(run+'.session')
    lock = folder/(run+'.lock')
    fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        now = datetime.now(timezone.utc)
        try:
            info = path.lstat()
        except FileNotFoundError:
            events = []
        else:
            if not ordinary(info) or not stat.S_ISREG(info.st_mode):
                raise ValueError('Небезопасный файл')
            events = tail(path, info, dirs, run, now)
            if not events:
                raise ValueError('Повреждённая история')
        if kind == 'accepted':
            if evidence != 'started':
                raise ValueError('Нет подтверждения приёма')
            evidence = 'admission'
        elif evidence not in ('read','callback') or requested is not None:
            raise ValueError('Нужен статус клиента')
        event = dict(source=SESSION, run_id=run, worker=worker,
                     kind=kind, observed_at=stamp, evidence=evidence,
                     accepted_at=events[0]['accepted_at'] if events else stamp,
                     requested_model=events[0]['requested_model'] if events and kind!='accepted' else requested,
                     confirmed_model=events[-1]['confirmed_model'] if events and confirmed is None and kind!='accepted' else confirmed)
        if event in events:
            return 'Повтор без изменений'
        history = events[:1] + events[1:][-4:] + [event]
        validate_session_direct(history, run, now)
        data = json.dumps(event, separators=(',',':')).encode()+b'\n'
        if len(data)>MAX_LINE:
            raise ValueError('Размер')
        flags = os.O_APPEND | os.O_WRONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0)
        if not events:
            flags |= os.O_CREAT | os.O_EXCL
        with os.fdopen(os.open(path, flags, 0o600), 'ab', buffering=0) as stream:
            current = path.lstat()
            actual = os.fstat(stream.fileno())
            if (not ordinary(current) or not stat.S_ISREG(actual.st_mode)
                    or actual.st_nlink != 1 or not os.path.samestat(actual,current)
                    or (events and (not os.path.samestat(info,actual) or info.st_size != actual.st_size))
                    or not all(same_directory(p,i) for p,i in dirs)):
                raise ValueError('Файл изменился')
            if stream.write(data) != len(data):
                raise OSError('Неполная запись')
            os.fsync(stream.fileno())
        return run
    finally:
        os.close(fd)
        lock.unlink()


def session_start(root, worker, observed_running, requested=None, confirmed=None):
    if worker not in SELF_WORKERS or observed_running is not True:
        raise ValueError("Только фактическая работа выбранного клиента")
    attempt = secrets.token_hex(16)
    thread = "local-client-"+worker
    at = datetime.now(timezone.utc).isoformat()
    session_record(root, worker, thread, attempt, "accepted", "started", at, requested=requested)
    now = datetime.now(timezone.utc).isoformat()
    while now <= at:
        time.sleep(0.001)
        now = datetime.now(timezone.utc).isoformat()
    session_record(root, worker, thread, attempt, "running", "read", now, confirmed=confirmed)
    return attempt


def session_update(root, worker, attempt, kind, observed_running=False, observed_callback=False, confirmed=None):
    if worker not in SELF_WORKERS or not isinstance(attempt,str) or not SELF_ATTEMPT.fullmatch(attempt):
        raise ValueError("Неверный локальный идентификатор")
    if kind in ("running","checking"):
        if not observed_running or observed_callback:
            raise ValueError("Требуется реальное текущее наблюдение")
        evidence = "read"
    elif kind in ("completed","failed"):
        if not observed_callback or observed_running:
            raise ValueError("Требуется фактическое завершение")
        evidence = "callback"
    else:
        raise ValueError("Неизвестный этап")
    return session_record(root, worker, "local-client-"+worker, attempt, kind, evidence,
                          datetime.now(timezone.utc).isoformat(), confirmed=confirmed)


def self_cli(argv):
    parser=argparse.ArgumentParser(description="Локальное самоподтверждение прямой работы клиента по точной карточке",allow_abbrev=False)
    parser.add_argument("action",choices=("self-start","self-update","self-session-start","self-session-update"))
    parser.add_argument("--task")
    parser.add_argument("--worker",required=True,choices=sorted(SELF_WORKERS))
    parser.add_argument("--attempt")
    parser.add_argument("--kind",choices=("running","checking","completed","failed"))
    parser.add_argument("--observed-running",action="store_true")
    parser.add_argument("--observed-callback",action="store_true")
    parser.add_argument("--requested")
    parser.add_argument("--confirmed")
    a=parser.parse_args(argv)
    try:
        if a.action=="self-start":
            if not a.task:
                raise ValueError("Нужна карточка")
            if a.attempt or a.kind or a.observed_callback:
                raise ValueError("Неверные аргументы начала")
            print(self_start(ROOT,a.task,a.worker,a.observed_running,a.requested,a.confirmed))
        elif a.action=="self-update":
            if not a.task:
                raise ValueError("Нужна карточка")
            if not a.attempt or not a.kind or a.requested is not None:
                raise ValueError("Нужны попытка и этап; модель запроса неизменна")
            print(self_update(ROOT,a.task,a.worker,a.attempt,a.kind,a.observed_running,a.observed_callback,a.confirmed))
        elif a.action=="self-session-start":
            if a.task or a.attempt or a.kind or a.observed_callback:
                raise ValueError("Неверные аргументы начала")
            print(session_start(ROOT,a.worker,a.observed_running,a.requested,a.confirmed))
        else:
            if a.task or not a.attempt or not a.kind or a.requested is not None:
                raise ValueError("Нужны попытка и этап; модель запроса неизменна")
            print(session_update(ROOT,a.worker,a.attempt,a.kind,a.observed_running,a.observed_callback,a.confirmed))
    except (OSError,ValueError,TypeError) as exc:
        parser.error(str(exc) if isinstance(exc,ValueError) else "Ошибка доступа или формата")


if __name__ == '__main__':
    if len(sys.argv)>1 and sys.argv[1] in ("self-start","self-update","self-session-start","self-session-update"):
        self_cli(sys.argv[1:])
        raise SystemExit(0)
    parser = argparse.ArgumentParser(allow_abbrev=False)
    for name in ('task','worker','thread','turn','kind','evidence','at','requested','confirmed'):
        parser.add_argument('--'+name, required=name not in ('requested','confirmed'))
    try:
        print(record(ROOT, **vars(parser.parse_args())))
    except (OSError, ValueError, TypeError) as exc:
        parser.error(str(exc) if isinstance(exc, ValueError) else 'Ошибка доступа или формата')
