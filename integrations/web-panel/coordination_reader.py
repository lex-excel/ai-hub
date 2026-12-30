"""Bounded read-only projection of the delegate's fixed event directory."""
import json
import os
import re
import stat
from datetime import datetime, timedelta, timezone

MAX_FILES = 100
MAX_SCAN = 4096
TAIL_BYTES = 8192
MAX_LINE = 2048
RUN = re.compile(r'[A-Za-z0-9_-]{1,120}')
LABEL = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}')
MODEL = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}(?:/[A-Za-z0-9][A-Za-z0-9_.:-]{0,79})?')
UTC = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:\+00:00|Z)')
KINDS = {'start', 'heartbeat', 'finish', 'error', 'blocked', 'launch_error'}
TERMINAL = KINDS - {'start', 'heartbeat'}
LABELS = ('part_id', 'route', 'worker', 'requested_model', 'confirmed_model', 'effort')
REQUIRED = {'event_id', 'task_id', 'run_id', 'kind', 'observed_at', 'started_at', 'source'}
FIELDS = REQUIRED | set(LABELS) | {'receipt_written', 'ok'}


def ordinary(info):
    return not (stat.S_ISLNK(info.st_mode) or
                getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def timestamp(value):
    if not isinstance(value, str) or not UTC.fullmatch(value):
        raise ValueError('timestamp')
    return datetime.fromisoformat(value.replace('Z', '+00:00'))


def project(raw, run_id, now):
    if len(raw) > MAX_LINE:
        return None
    try:
        event = json.loads(raw)
        if not isinstance(event, dict) or not REQUIRED <= event.keys() <= FIELDS:
            return None
        kind = event['kind']
        if kind not in KINDS or event['run_id'] != run_id or event['source'] != 'delegate':
            return None
        if not re.fullmatch(r'T-[0-9]{4,12}', event['task_id']):
            return None
        if not re.fullmatch(re.escape(run_id) + r':[1-9][0-9]{0,8}', event['event_id']):
            return None
        if event.get('confirmed_model') is not None:
            return None
        for key in LABELS:
            if key in event and (key != 'confirmed_model' or event[key] is not None):
                if not (MODEL if key == 'requested_model' else LABEL).fullmatch(event[key]):
                    return None
        for key in ('receipt_written', 'ok'):
            if key in event and type(event[key]) is not bool:
                return None
        if kind in {'finish', 'error'} and (event.get('receipt_written') is not True or
                                             event.get('ok') is not (kind == 'finish')):
            return None
        if kind in {'start', 'heartbeat'} and {'receipt_written', 'ok'} & event.keys():
            return None
        seen = timestamp(event['observed_at'])
        if seen > now + timedelta(seconds=5):
            return None
        if kind in {'blocked', 'launch_error'}:
            if event.get('receipt_written') is not True or event.get('ok') is not False or event['started_at'] is not None:
                return None
        elif timestamp(event['started_at']) > seen:
            return None
        return event
    except (ValueError, TypeError, UnicodeError, RecursionError):
        return None


DIRECT = {'accepted', 'running', 'checking', 'result_ready', 'unknown_status', 'completed', 'failed'}
END = {'completed', 'failed'}
SESSION = 'direct-session'
SESSION_RUN = re.compile(r'session_[a-f0-9]{64}')
SESSION_FILE = re.compile(r'session_[a-f0-9]{64}\.session')
SESSION_FIELDS = {
    'run_id', 'worker', 'source', 'kind', 'observed_at',
    'accepted_at', 'requested_model', 'confirmed_model', 'evidence',
}


def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError('Повтор ключа')
    return dict(pairs)


def validate_direct(events, run, now):
    if not re.fullmatch('direct_[a-f0-9]{64}', run) or not 1 <= len(events) <= 6:
        raise ValueError('Идентификатор или длина истории')
    first = events[0]
    previous = None
    for event in events:
        if not isinstance(event, dict) or set(event) != {
            'task_id', 'run_id', 'worker', 'source', 'kind', 'observed_at',
            'accepted_at', 'requested_model', 'confirmed_model', 'evidence'
        }:
            raise ValueError('Схема')
        if (event['run_id'] != run or event['source'] != 'direct'
                or not re.fullmatch(r'T-[0-9]{4,12}', event['task_id'])
                or not LABEL.fullmatch(event['worker'])):
            raise ValueError('Источник')
        for key in ('requested_model', 'confirmed_model'):
            if event[key] is not None and not MODEL.fullmatch(event[key]):
                raise ValueError('Модель')
        kind = event['kind']
        evidence = event['evidence']
        if (kind not in DIRECT or evidence not in {'admission', 'read', 'callback'}
                or (kind == 'accepted') != (previous is None)
                or (kind == 'accepted') != (evidence == 'admission')
                or (kind == 'accepted' and event['confirmed_model'] is not None)
                or (evidence == 'callback' and kind not in END)):
            raise ValueError('Подтверждение')
        seen = timestamp(event['observed_at'])
        if seen > now + timedelta(seconds=5) or first['accepted_at'] != first['observed_at']:
            raise ValueError('Время')
        if previous:
            if (any(first[k] != event[k] for k in ('task_id','worker','requested_model','accepted_at'))
                    or previous['kind'] in END or seen < timestamp(previous['observed_at'])
                    or (seen == timestamp(previous['observed_at']) and kind not in END)
                    or (previous['confirmed_model'] and previous['confirmed_model'] != event['confirmed_model'])):
                raise ValueError('Нарушена последовательность')
        previous = event
    return events


def decode_direct(stream, size, run, now):
    try:
        first = stream.readline(MAX_LINE + 1)
        if len(first) > MAX_LINE or not first.endswith(b'\n'):
            return []
        position = max(len(first), size - TAIL_BYTES)
        stream.seek(position)
        data = stream.read(TAIL_BYTES)
        if len(data) != size - position or (data and not data.endswith(b'\n')):
            return []
        lines = data.split(b'\n')[int(position > len(first)):-1]
        if position > len(first) and not lines:
            return []
        history = [json.loads(first, object_pairs_hook=unique)]
        for line in lines:
            if len(line) > MAX_LINE:
                return []
            event = json.loads(line, object_pairs_hook=unique)
            history = validate_direct(history[:1] + history[1:][-4:] + [event], run, now)
        return validate_direct(history, run, now)
    except (TypeError, ValueError, RecursionError):
        return []


def validate_session_direct(events, run, now):
    if not SESSION_RUN.fullmatch(run) or not 1 <= len(events) <= 6:
        raise ValueError('Идентификатор или длина истории')
    first = events[0]
    previous = None
    for event in events:
        if not isinstance(event, dict) or set(event) != SESSION_FIELDS:
            raise ValueError('Схема')
        if (event['run_id'] != run or event['source'] != SESSION
                or not LABEL.fullmatch(event['worker'])):
            raise ValueError('Источник')
        for key in ('requested_model', 'confirmed_model'):
            if event[key] is not None and not MODEL.fullmatch(event[key]):
                raise ValueError('Модель')
        kind = event['kind']
        evidence = event['evidence']
        if (kind not in DIRECT or evidence not in {'admission', 'read', 'callback'}
                or (kind == 'accepted') != (previous is None)
                or (kind == 'accepted') != (evidence == 'admission')
                or (kind == 'accepted' and event['confirmed_model'] is not None)
                or (evidence == 'callback' and kind not in END)):
            raise ValueError('Подтверждение')
        seen = timestamp(event['observed_at'])
        if seen > now + timedelta(seconds=5) or first['accepted_at'] != first['observed_at']:
            raise ValueError('Время')
        if previous:
            if (any(first[k] != event[k] for k in ('worker', 'requested_model', 'accepted_at'))
                    or previous['kind'] in END or seen < timestamp(previous['observed_at'])
                    or (seen == timestamp(previous['observed_at']) and kind not in END)
                    or (previous['confirmed_model'] and previous['confirmed_model'] != event['confirmed_model'])):
                raise ValueError('Нарушена последовательность')
        previous = event
    return events


def decode_session_direct(stream, size, run, now):
    try:
        first = stream.readline(MAX_LINE + 1)
        if len(first) > MAX_LINE or not first.endswith(b'\n'):
            return []
        position = max(len(first), size - TAIL_BYTES)
        stream.seek(position)
        data = stream.read(TAIL_BYTES)
        if len(data) != size - position or (data and not data.endswith(b'\n')):
            return []
        lines = data.split(b'\n')[int(position > len(first)):-1]
        if position > len(first) and not lines:
            return []
        history = [json.loads(first, object_pairs_hook=unique)]
        for line in lines:
            if len(line) > MAX_LINE:
                return []
            event = json.loads(line, object_pairs_hook=unique)
            history = validate_session_direct(history[:1] + history[1:][-4:] + [event], run, now)
        return validate_session_direct(history, run, now)
    except (TypeError, ValueError, RecursionError):
        return []



def same_directory(path, expected):
    current = path.lstat()
    return ordinary(current) and stat.S_ISDIR(current.st_mode) and os.path.samestat(current, expected)


def tail(path, expected, directories, run_id, now):
    fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0))
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        current = path.lstat()
        if (not ordinary(current) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or not os.path.samestat(info, expected) or not os.path.samestat(info, current)
                or not all(same_directory(p, old) for p, old in directories)):
            raise OSError('event path changed')
        if path.suffix == '.direct':
            return decode_direct(stream, info.st_size, run_id, now)
        if path.suffix == '.session':
            return decode_session_direct(stream, info.st_size, run_id, now)
        offset = max(0, info.st_size - TAIL_BYTES)
        stream.seek(offset)
        lines = stream.read(TAIL_BYTES).split(b'\n')
    latest = None
    timeline = []
    for line in lines[int(offset > 0):-1]:
        event = project(line, run_id, now)
        if event is None:
            continue
        if latest:
            if (latest['kind'] in TERMINAL or latest['task_id'] != event['task_id']
                    or latest['started_at'] != event['started_at']
                    or int(latest['event_id'].rsplit(':', 1)[1]) >= int(event['event_id'].rsplit(':', 1)[1])
                    or timestamp(latest['observed_at']) > timestamp(event['observed_at'])):
                continue
        latest = event
        if timeline and event['kind'] == timeline[-1]['kind'] == 'heartbeat':
            timeline[-1] = event
        else:
            timeline.append(event)
    return timeline[-6:]


def read_coordination(root):
    now = datetime.now(timezone.utc)
    snapshot = {'source': 'delegate', 'generated_at': now.isoformat(), 'status': 'ok',
                'truncated': False, 'runs': []}
    try:
        folder = root / 'storage'
        directories = []
        for directory in (folder, folder / 'coordination-events'):
            try:
                info = directory.lstat()
            except FileNotFoundError:
                return snapshot
            if not ordinary(info) or not stat.S_ISDIR(info.st_mode):
                raise OSError('unsafe event directory')
            directories.append((directory, info))
        entries = []
        with os.scandir(directory) as listing:
            for index, entry in enumerate(listing):
                if index >= MAX_SCAN:
                    snapshot['truncated'] = True
                    break
                if not (entry.name.endswith('.jsonl') and RUN.fullmatch(entry.name[:-6])
                        or re.fullmatch(r'direct_[0-9a-f]{64}\.direct', entry.name)
                        or SESSION_FILE.fullmatch(entry.name)):

                    continue
                if re.fullmatch(r'CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9]', entry.name[:-6], re.I):
                    continue
                try:
                    # Windows DirEntry.stat omits file identity and link count.
                    info = (directory / entry.name).lstat()
                except FileNotFoundError:
                    continue
                if ordinary(info) and stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                    entries.append((info.st_mtime_ns, entry.name, info))
        snapshot['truncated'] |= len(entries) > MAX_FILES
        for _, name, info in sorted(entries, reverse=True)[:MAX_FILES]:
            try:
                events = tail(directory / name, info, directories, name.split('.')[0], now)
            except FileNotFoundError:
                continue
            if events:
                if events[-1]['source'] in ('direct', SESSION):
                    snapshot['source'] = 'delegate+direct'
                snapshot['runs'].append({'latest': events[-1], 'events': events})
            else:
                snapshot['truncated'] = True  # Valid-named file with no readable event, coverage incomplete.
        return snapshot
    except OSError:
        return dict(snapshot, status='unavailable', runs=[])
