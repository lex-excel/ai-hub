"""Нормализованные подтверждения клиента. Выполнять в локальном контуре."""
import argparse
import hashlib
import json
import os
import re
import stat
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'integrations/web-panel'))
from coordination_reader import ordinary, same_directory, tail, timestamp, validate_direct, MAX_LINE


def record(root, task, worker, thread, turn, kind, evidence, at, requested=None, confirmed=None):
    if not re.fullmatch(r'T-[0-9]{4,12}', task) or len(list((root/'tasks').glob(task+'-*.md'))) != 1:
        raise ValueError('Нужна одна существующая карточка')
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


if __name__ == '__main__':
    parser = argparse.ArgumentParser(allow_abbrev=False)
    for name in ('task','worker','thread','turn','kind','evidence','at','requested','confirmed'):
        parser.add_argument('--'+name, required=name not in ('requested','confirmed'))
    try:
        print(record(ROOT, **vars(parser.parse_args())))
    except (OSError, ValueError, TypeError) as exc:
        parser.error(str(exc) if isinstance(exc, ValueError) else 'Ошибка доступа или формата')
