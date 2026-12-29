"""Explicit coordinator attestations, not a provider observer or scheduling mechanism.
The shared hub ACL is the trust boundary; only verified observation/callback callers may report.
"""
import argparse
import hashlib
import json
import os
import re
import secrets
import time
from pathlib import Path
from signal_io import bounded, checked, exclusive, pinned, replace_event

SOURCE = 'coordinator-execution-v1'
TTL_MS = 120000
OBSERVATION_LIMIT_MS = 30000
MAX_FILES = 512
TERMINAL_VIEW_MS = 86400000
MAX_SCAN = 4096
HEX = re.compile(r'[0-9a-f]{32}')
FILE = re.compile(r'execution-([0-9a-f]{32})\.json')
ROLE = re.compile(r'[a-z][a-z-]{0,39}')
TASK = re.compile(r'T-[0-9]{4,8}')
PLAN = re.compile(r'P-[0-9]{4,8}')
CLIENTS = {None, 'dot', 'codex', 'deepseek', 'claude', 'opencode', 'local', 'other'}
ACTIVE = {'start', 'heartbeat'}
TERMINAL = {'done', 'error'}
ACTIONS = ACTIVE | TERMINAL | {'reobserve'}
KEYS = set('source role execution phase started heartbeat task_id plan_id client evidence'.split())


def clock():
    return time.time_ns() // 1000000


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('duplicate metadata keys')
    return result


def parse(raw):
    return json.loads(raw, object_pairs_hook=unique)


def roles(root):
    profiles = parse(bounded(root, root/'agents/office.json', 65536))
    if not isinstance(profiles, list):
        raise ValueError('invalid role registry')
    result = {}
    for profile in profiles:
        if not isinstance(profile, dict) or not isinstance(profile.get('id'), str):
            raise ValueError('invalid role profile')
        role = profile['id']
        if not ROLE.fullmatch(role) or role in result:
            raise ValueError('ambiguous role registry')
        result[role] = profile.get('source')
    return {key for key, source in result.items() if source == 'role' and key != 'dot-work'}


def card_fields(root, folder, identifier):
    # Read only canonical card metadata for the exact link; never expose content.
    directory = root/folder
    before = checked(directory, True)
    base = identifier.casefold()
    def matches():
        result = []
        with os.scandir(directory) as listing:
            for index, entry in enumerate(listing):
                if index >= MAX_SCAN * 4:
                    raise ValueError('card registry exceeds bound')
                path = Path(entry.name)
                if path.suffix.casefold() == '.md' and (path.stem.casefold() == base or path.stem.casefold().startswith(base+'-')):
                    result.append(directory/path)
        return sorted(result)
    candidates = matches()
    if len(candidates) != 1:
        raise ValueError('unknown or ambiguous card')
    # Existing card limit; inspect only front matter, do not expose text.
    data = bounded(root, candidates[0], 2*1024*1024).decode('utf-8-sig')
    if not os.path.samestat(before, checked(directory, True)) or matches() != candidates:
        raise OSError('card registry changed')
    lines = data.splitlines()
    if not lines or lines[0] != '---' or '---' not in lines[1:]:
        raise ValueError('invalid card')
    fields = {}
    for line in lines[1:lines.index('---', 1)]:
        if ':' not in line:
            continue
        key, value = line.split(':', 1)
        if key in ('id', 'tasks'):
            if key in fields:
                raise ValueError('ambiguous card metadata')
            fields[key] = value.strip()
    if fields.get('id') != identifier:
        raise ValueError('wrong card identity')
    return fields


def validate_links(root, task, plan):
    if not isinstance(task, str) or not TASK.fullmatch(task):
        raise ValueError('task required')
    card_fields(root, 'tasks', task)
    if plan is not None:
        if not isinstance(plan, str) or not PLAN.fullmatch(plan):
            raise ValueError('plan')
        fields = card_fields(root, 'plans', plan)
        if task not in re.split(r'[,\s]+', fields.get('tasks', '')):
            raise ValueError('task not linked to plan')


def validate(event, execution, allowed, now):
    if not isinstance(event, dict) or set(event) != KEYS or event['source'] != SOURCE or event['execution'] != execution:
        raise ValueError('schema or identity')
    if (not HEX.fullmatch(execution) or not isinstance(event['role'], str) or event['role'] not in allowed
        or not isinstance(event['task_id'], str) or not TASK.fullmatch(event['task_id'])
        or (event['plan_id'] is not None and (not isinstance(event['plan_id'], str) or not PLAN.fullmatch(event['plan_id'])))
        or event['client'] not in CLIENTS):
        raise ValueError('role, task, plan, or client')
    phase = event['phase']
    if phase not in ACTIVE | TERMINAL or event['evidence'] != ('observed-running' if phase in ACTIVE else 'callback'):
        raise ValueError('phase or evidence')
    a, b = event['started'], event['heartbeat']
    if type(a) is not int or type(b) is not int or not 0 < a <= b <= now:
        raise ValueError('timestamps')
    if phase == 'start' and a != b or phase == 'heartbeat' and a >= b:
        raise ValueError('phase timestamps')
    return event


def event_path(root, execution):
    if not isinstance(execution, str) or not HEX.fullmatch(execution):
        raise ValueError('execution identifier')
    return root/'storage/role-signals'/('execution-'+execution+'.json')


class MissingStore(Exception):
    pass


def inventory(root):
    folder = root/'storage/role-signals'
    try:
        storage = checked(root/'storage', True)
    except FileNotFoundError:
        raise MissingStore('not initialized')
    try:
        before = checked(folder, True)
    except FileNotFoundError:
        if not os.path.samestat(storage, checked(root/'storage', True)):
            raise OSError('storage changed')
        raise MissingStore('not initialized')
    files = []
    malformed = False
    with os.scandir(folder) as listing:
        for index, entry in enumerate(listing):
            if index >= MAX_SCAN:
                raise ValueError('observation directory scan limit')
            match = FILE.fullmatch(entry.name)
            if match:
                files.append(match.group(1))
                if len(files) > MAX_FILES:
                    raise ValueError('observation count limit')
            elif entry.name.casefold().startswith('execution-') and not (entry.name=='execution-index.lock' or re.fullmatch(r'execution-[0-9a-f]{32}\.lock',entry.name)):
                malformed = True
    if not os.path.samestat(before, checked(folder, True)) or not os.path.samestat(storage, checked(root/'storage', True)):
        raise OSError('observation folder changed')
    return files, malformed


def attest(root, phase, *, evidence, observed_at, execution=None, role=None, task=None, plan=None, client=None):
    root = Path(root)
    now = clock()
    if phase not in ACTIONS or evidence != ('callback' if phase in TERMINAL else 'observed-running'):
        raise ValueError('actual observation or callback required')
    if type(observed_at) is not int or not 0 < observed_at <= now or now-observed_at > OBSERVATION_LIMIT_MS:
        raise ValueError('observation is not fresh')
    allowed = roles(root)
    if phase == 'start':
        if execution is not None or role not in allowed or client not in CLIENTS:
            raise ValueError('invalid start metadata')
        validate_links(root, task, plan)
        execution = secrets.token_hex(16)
        path = event_path(root, execution)
        with pinned(root, path), exclusive(path.parent/'execution-index.lock'):
            existing, malformed = inventory(root)
            if malformed or len(existing) >= MAX_FILES:
                raise ValueError('observation namespace malformed/capacity reached; explicit administrative review needed')
            try:
                path.lstat()  # Includes dangling links/reparse entries; never replace an occupied name.
            except FileNotFoundError:
                pass
            else:
                raise ValueError('execution already exists')
            event = dict(source=SOURCE, role=role, execution=execution, phase=phase, started=observed_at,
                         heartbeat=observed_at, task_id=task, plan_id=plan, client=client, evidence=evidence)
            validate(event, execution, allowed, now)
            replace_event(path, event)
        return execution
    if any(value is not None for value in (role, task, plan, client)):
        raise ValueError('immutable execution metadata')
    path = event_path(root, execution)
    with pinned(root, path), exclusive(path.with_suffix('.lock')):
        old = validate(parse(bounded(root, path, 1024)), execution, allowed, now)
        if old['phase'] not in ACTIVE or observed_at < old['heartbeat'] or (phase in ('heartbeat', 'reobserve') and observed_at == old['heartbeat']):
            raise ValueError('terminal or stale/replayed event')
        if phase in ('heartbeat', 'reobserve'):
            stale = now-old['heartbeat'] >= TTL_MS
            if phase == 'heartbeat' and stale:
                raise ValueError('stale execution requires explicit new observation')
            if phase == 'reobserve' and not stale:
                raise ValueError('reobserve requires stale nonterminal execution')
            validate_links(root, old['task_id'], old['plan_id'])
        # Explicit fresh reobservation preserves the same handle, role, link and start.
        # A terminal callback closes the attempt and cannot later be revived.
        old.update(phase='heartbeat' if phase == 'reobserve' else phase, heartbeat=observed_at, evidence=evidence)
        replace_event(path, old)
    return execution


def read_executions(root, allowed, now=None):
    """Return (rows by role, observation coverage). No handle or source transcript.
    A valid record whose linked card became ambiguous is withheld; coverage degrades.
    """
    root = Path(root)
    now = clock() if now is None else now
    rows = {role: [] for role in allowed}
    folder = root/'storage/role-signals'
    try:
        if set(allowed) != roles(root):
            raise ValueError('role registry mismatch')
        identifiers, malformed = inventory(root)
    except MissingStore:
        # Only initial absence is an empty store; a mid-scan disappearance is unavailable.
        try:
            if set(allowed) != roles(root):
                return rows, 'unavailable'
        except (OSError, ValueError, TypeError, KeyError):
            return rows, 'unavailable'
        return rows, 'ok'
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        return rows, 'unavailable'
    status = 'partial' if malformed else 'ok'
    links = {}
    latest = {}
    for execution in identifiers:
        try:
            event = validate(parse(bounded(root, event_path(root, execution), 1024)), execution, allowed, now)
            key=(event['role'],event['task_id'],event['plan_id'],event['client'])
            rank=(event['started'],event['heartbeat'],event['phase'] in TERMINAL)
            previous=latest.get(key)
            if previous is None or rank>previous[0]:latest[key]=(rank,execution)
            elif rank==previous[0]:latest[key]=(rank,None)
            if event['phase'] in TERMINAL and now-event['heartbeat'] >= TERMINAL_VIEW_MS:
                continue  # Keep local history, not an indefinitely repeated terminal signal.
            link = (event['task_id'], event['plan_id'])
            if link not in links:
                try:
                    validate_links(root, *link)
                    links[link] = True
                except (OSError, ValueError, TypeError, UnicodeError):
                    links[link] = False
            if not links[link]:
                raise ValueError('ambiguous link')
            public = {k:v for k,v in event.items() if k != 'execution'}
            public['execution_id'] = hashlib.sha256(('role-execution:'+execution).encode('ascii')).hexdigest()
            public['freshness'] = ('terminal' if event['phase'] in TERMINAL else
                                   'fresh' if now-event['heartbeat'] < TTL_MS else 'stale')
            rows[event['role']].append(public)
        except (OSError, ValueError, TypeError, KeyError, UnicodeError, RecursionError):
            status = 'partial'
    for values in rows.values():
        # Explicit work status and freshness are distinct. Keep the latest
        # terminal decision even after its receipt has aged out of the projection.
        for row in values:
            key=(row['role'],row['task_id'],row['plan_id'],row['client'])
            winner=latest.get(key,(None,None))[1]
            row['reported_active']=bool(winner and row['phase'] in ACTIVE and
                     row['execution_id']==hashlib.sha256(('role-execution:'+winner).encode('ascii')).hexdigest())
        values.sort(key=lambda r: (r['heartbeat'],r['execution_id']), reverse=True)
    return rows, status



# Dot is one logical personal assistant with independent actual work attempts.
# Keep legacy dot-work.json readable/updatable until its existing handle ends.
DOT_SOURCE = 'coordinator-report'
DOT_KEYS = set('source role execution phase started heartbeat task_id plan_id'.split())
DOT_FILE = re.compile(r'dot-work-([0-9a-f]{32})\.json')


def dot_path(root, attempt):
    if not isinstance(attempt, str) or not HEX.fullmatch(attempt):
        raise ValueError('Dot attempt identifier')
    return root/'storage/role-signals'/('dot-work-'+attempt+'.json')


def dot_inventory(root):
    folder = root/'storage/role-signals'
    try:
        storage = checked(root/'storage', True)
    except FileNotFoundError:
        raise MissingStore('not initialized')
    try:
        before = checked(folder, True)
    except FileNotFoundError:
        if not os.path.samestat(storage, checked(root/'storage', True)):
            raise OSError('storage changed')
        raise MissingStore('not initialized')
    files, malformed = [], False
    with os.scandir(folder) as listing:
        for index, entry in enumerate(listing):
            if index >= MAX_SCAN:
                raise ValueError('Dot directory scan limit')
            if entry.name == 'dot-work.json' or DOT_FILE.fullmatch(entry.name):
                files.append(folder/entry.name)
                if len(files)>MAX_FILES:
                    raise ValueError('Dot observation count limit')
            elif entry.name.casefold().startswith('dot-work') and entry.name!='dot-work.lock':
                malformed=True
    if not os.path.samestat(before,checked(folder,True)) or not os.path.samestat(storage,checked(root/'storage',True)):
        raise OSError('Dot observation folder changed')
    return files, malformed


def dot_links(root, task, plan):
    if task is not None:
        validate_links(root,task,plan)
    elif plan is not None:
        if not isinstance(plan,str) or not PLAN.fullmatch(plan):raise ValueError('plan')
        card_fields(root,'plans',plan)


def validate_dot(event,path,now):
    if not isinstance(event,dict) or set(event)!=DOT_KEYS or event['source']!=DOT_SOURCE or event['role']!='dot-work':
        raise ValueError('Dot schema')
    attempt=event['execution']; m=DOT_FILE.fullmatch(path.name)
    if not isinstance(attempt,str) or not HEX.fullmatch(attempt) or (path.name!='dot-work.json' and (not m or m.group(1)!=attempt)):
        raise ValueError('Dot identity')
    if event['phase'] not in ACTIVE|TERMINAL:raise ValueError('Dot phase')
    for field, pattern in [('task_id',TASK),('plan_id',PLAN)]:
        v=event[field]
        if v is not None and (not isinstance(v,str) or not pattern.fullmatch(v)):raise ValueError('Dot link')
    a,b=event['started'],event['heartbeat']
    if type(a) is not int or type(b) is not int or not 0<a<=b<=now:raise ValueError('Dot time')
    if event['phase']=='start' and a!=b or event['phase']=='heartbeat' and a>=b:raise ValueError('Dot phase time')
    return event


def dot_events(root,now):
    files, malformed=dot_inventory(root)
    events=[]; seen=set()
    for path in files:
        event=validate_dot(parse(bounded(root,path,1024)),path,now)
        if event['execution'] in seen:raise ValueError('ambiguous Dot attempt')
        seen.add(event['execution']); events.append((path,event))
    if malformed:raise ValueError('malformed Dot namespace')
    return events


def attest_dot(root,phase,attempt=None,task=None,plan=None):
    root=Path(root)
    if phase not in ACTIONS:raise ValueError('Dot phase')
    if phase=='start':
        if attempt is not None:raise ValueError('Dot start with handle')
        dot_links(root,task,plan)
        attempt=secrets.token_hex(16); path=dot_path(root,attempt)
    else:
        if task is not None or plan is not None:raise ValueError('immutable Dot link')
        path=dot_path(root,attempt)
    # One writer lock shared with legacy Dot. No overwrite of another task.
    with pinned(root,path),exclusive(path.parent/'dot-work.lock'):
        now=clock()
        events=dot_events(root,now)
        fresh=lambda e:e['phase'] in ACTIVE and now-e['heartbeat']<TTL_MS
        if phase=='start':
            if len(events)>=MAX_FILES:raise ValueError('Dot capacity reached')
            if any(fresh(e) and e['task_id']==task and (task is not None or e['plan_id']==plan) for _,e in events):
                raise ValueError('same Dot task already has fresh execution')
            try:path.lstat()
            except FileNotFoundError:pass
            else:raise ValueError('Dot path occupied')
            event=dict(role='dot-work',source=DOT_SOURCE,execution=attempt,phase='start',started=now,heartbeat=now,task_id=task,plan_id=plan)
        else:
            matches=[(p,e) for p,e in events if e['execution']==attempt]
            if len(matches)!=1:raise ValueError('unknown Dot attempt')
            path,event=matches[0]
            if event['phase'] not in ACTIVE:raise ValueError('terminal Dot attempt')
            if phase in ('heartbeat','reobserve'):
                stale=now-event['heartbeat']>=TTL_MS
                if (phase=='heartbeat' and stale) or (phase=='reobserve' and not stale):raise ValueError('Dot freshness requires explicit current observation')
                if now<=event['heartbeat']:raise ValueError('replayed Dot observation')
                dot_links(root,event['task_id'],event['plan_id'])
                if any(e['execution']!=attempt and fresh(e) and e['task_id']==event['task_id'] and (e['task_id'] is not None or e['plan_id']==event['plan_id']) for _,e in events):
                    raise ValueError('another current Dot attempt owns task')
            event.update(phase='heartbeat' if phase=='reobserve' else phase,heartbeat=now)
        validate_dot(event,path,now)
        replace_event(path,event)
    return attempt


def read_dot_attempts(root,now=None):
    # Fixed projection, private handles never leave local storage.
    root=Path(root); now=clock() if now is None else now
    try:files,malformed=dot_inventory(root)
    except MissingStore:return [],'ok'
    except (OSError,ValueError,TypeError,KeyError):return [],'unavailable'
    rows=[]; known=set(); status='partial' if malformed else 'ok'; links={}; latest={}
    for path in files:
        try:
            e=validate_dot(parse(bounded(root,path,1024)),path,now)
            if e['execution'] in known:raise ValueError('duplicate Dot identity')
            known.add(e['execution'])
            key=(e['task_id'],None if e['task_id'] else e['plan_id'])
            rank=(e['started'],e['heartbeat'],e['phase'] in TERMINAL)
            previous=latest.get(key)
            if previous is None or rank>previous[0]:latest[key]=(rank,e['execution'])
            elif rank==previous[0]:latest[key]=(rank,None)
            if e['phase'] in TERMINAL and now-e['heartbeat']>=TERMINAL_VIEW_MS:continue
            link=(e['task_id'],e['plan_id'])
            # Old history must not hide unrelated fresh work if a historical
            # card/plan link was later archived. A current observation must
            # always validate the current link (as does explicit reobserve).
            if e['phase'] in ACTIVE and now-e['heartbeat']<TTL_MS and link not in links:
                dot_links(root,*link);links[link]=True
            row={k:v for k,v in e.items() if k!='execution'}
            row['execution_id']=hashlib.sha256(('dot-work:'+e['execution']).encode('ascii')).hexdigest()
            row['freshness']='terminal' if e['phase'] in TERMINAL else 'fresh' if now-e['heartbeat']<TTL_MS else 'stale'
            rows.append(row)
        except (OSError,ValueError,TypeError,KeyError,UnicodeError,RecursionError):status='partial'
    # Retain the terminal decision internally even when its history receipt is omitted.
    for row in rows:
        key=(row['task_id'],None if row['task_id'] else row['plan_id'])
        winner=latest.get(key,(None,None))[1]
        row['reported_active']=bool(winner and row['phase'] in ACTIVE and row['execution_id']==hashlib.sha256(('dot-work:'+winner).encode('ascii')).hexdigest())
    rows.sort(key=lambda e:(e['heartbeat'],e['execution_id']),reverse=True)
    # Duplicate fresh task links are ambiguous rather than two actual streams.
    live=[(x['task_id'],None if x['task_id'] else x['plan_id']) for x in rows if x['freshness']=='fresh']
    if len(live)!=len(set(live)):status='partial'
    return rows,status

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase', choices=sorted(ACTIONS))
    parser.add_argument('--evidence', required=True, choices=['observed-running','callback'])
    parser.add_argument('--observed-at', required=True, type=int, help='actual observation time, Unix milliseconds UTC')
    for name in ('execution','role','task','plan','client'):
        parser.add_argument('--'+name)
    try:
        args = vars(parser.parse_args())
        print(attest(Path(__file__).resolve().parents[1], **args))
    except (ValueError, OSError, TypeError, KeyError, MissingStore):
        parser.error('attestation rejected; no observation published')


if __name__ == '__main__':
    main()
