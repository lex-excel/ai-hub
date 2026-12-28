"""Ограниченный этап worker. Сетевой транспорт не включён."""
from datetime import datetime, timezone
from decimal import Decimal
import difflib
import hashlib
import json
import re
import stat
import operator

import budget
import gate
import hub
import hubio

OPS = {'+': operator.add, '-': operator.sub, '*': operator.mul}
FIXTURE = re.compile(r'def combine\(x, y\):\n    return x ([+*-]) y\n')
CAP = 3000  # копейки


class Stop(ValueError):
    pass


def require(value, reason):
    if not value:
        raise Stop(reason)


def integer(value, lo=0, hi=10**12):
    require(type(value) is int and lo <= value <= hi, 'invalid_number')
    return value


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fresh(stamp, ttl=60):
    now = datetime.now(timezone.utc).timestamp()
    require(0 <= now - integer(stamp) <= ttl, 'stale')


def safe_child(root, *names):
    p = root
    for name in names:
        p = p / name
        if p.is_symlink() or getattr(p,"is_junction",lambda:False)():
            raise Stop('unsafe_path')
        if p.exists():
            info = p.lstat()
            require(not (getattr(info,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0)),"unsafe_path")
            require(stat.S_ISDIR(info.st_mode) or
                    (stat.S_ISREG(info.st_mode) and info.st_nlink == 1), 'unsafe_path')
    require(p.resolve().is_relative_to(root.resolve()), 'outside')
    return p


def context(active, contract):
    task, ref = active['task'], active['ref']
    meta, body = hub.read_task(hub.get_task_path(task))
    require(meta['id'] == task and meta['status'] == 'RUNNING'
            and meta.get('worker_attempt') == active['attempt']
            and meta.get('assignee') == 'codex'
            and meta.get('scope_version') in (2, '2') and meta['type'] == 'code-change'
            and meta['level'] in ('L0', 'L1')
            and hub.task_ref(meta, body) == ref == contract['ref']
            and meta['approved_scope'] == hub.scope_digest(meta, body), 'scope')
    require(contract['consent'] is True and contract['provider_allowed'] is True
            and contract['dlp'] is True and contract['ready'] is True
            and contract['permission'] is True, 'policy')
    require(gate.decide(meta['level'], 'cloud', approved_provider=True)[0], 'gate')
    require(contract['files'] == ['combine.py'] and contract['checks'] == ['truth_table']
            and contract['step'] == 'operator' and contract['requests'] == 1
            and type(contract['requests']) is int, 'scope')
    src = safe_child(hub.HUB, 'input', task, 'combine.py')
    require(src.stat().st_size <= 100, 'dlp')
    data = src.read_bytes()
    expected = contract['target']
    require(expected in OPS and digest(data) == contract['sha']
            and ('TEST operator combine.py ' + contract['sha'] + ' ' + expected + ' truth_table')
            in body.partition('## История')[0].splitlines(), 'checkpoint')
    source = data.decode('ascii')
    require(FIXTURE.fullmatch(source), 'dlp')
    # Только арифметический шаблон. Никаких путей, текста карточки или произвольных команд.
    request = json.dumps({'source': source, 'examples': [[2, 3, OPS[expected](2, 3)],
                         [-3, 4, OPS[expected](-3, 4)]], 'response': 'operator'},
                         separators=(',', ':')).encode()
    return source, request


def quote(c, request):
    fresh(c['price_at'])
    fresh(c['balance_at'])
    fresh(c['spent_at'])
    require(c['complete'] is True and c['fixed_rub'] is True, 'unknown_cost')
    # Верхние границы тарифа в микрорублях. Вход включает оболочку провайдера.
    incoming = integer(c['input_cap'], len(request), 4096)
    outgoing = integer(c['output_cap'], 1, 256)
    cost = (incoming * integer(c['input_rate'], 1) + outgoing *
            integer(c['output_rate'], 1) + integer(c['fee']) + 9999) // 10000
    require(0 < cost <= CAP and integer(c['balance']) >= cost, 'budget')
    return cost


def cents(value):
    require(type(value) in (int, float), 'ledger')
    d = Decimal(str(value)) * 100
    require(d.is_finite() and d >= 0, 'ledger')
    return int(d.to_integral_value(rounding='ROUND_CEILING'))


def reserve(task, key, c, request):
    path = hub.STORAGE_DIR / 'budget.json'
    with budget.budget_lock(path):
        cost = quote(c, request)
        now = budget.to_msk()
        start, end = budget.week_bounds(now)
        require((end - now).total_seconds() > 120 and path.is_file(), 'ledger')
        # Отсутствие явного weekly_cap не должно активировать запасной DEFAULT_CAP.
        cfg = hub.HUB/'config/budget.yaml'
        lines = [line.split('#',1)[0].strip() for line in cfg.read_text('utf8').splitlines()]
        caps = [line for line in lines if line.startswith('weekly_cap:')]
        require(len(caps)==1 and re.fullmatch(r'weekly_cap: *[0-9]{1,5}(?:[.][0-9]{1,2})?',caps[0]),'weekly')
        original = hubio.read_json(path)
        require(original.get('week') == budget.week_key(now), 'week_reconcile')
        state = budget.load_state(path, now)
        entries = state.get('archive', []) + state['entries']
        require(len(state.get('archive', [])) < 500 and c['ledger_complete'] is True, 'archive')
        used = integer(c['external_task'])
        ids = set()
        for e in entries:
            require(type(e.get('included_in_spend',False)) is bool
                    and type(e['id']) is str and e['id'] and isinstance(e['task'],str),'ledger')
            require(e['status'] == 'spent' and e['id'] not in ids
                    and e.get('run_id') != key, 'unresolved_or_duplicate')
            ids.add(e['id'])
            amount = cents(e['actual'])
            if e['task'] == task:
                used += amount
        require(used + cost <= CAP, 'task_cap')
        observed = c['observed']
        require(observed['unknown_prices'] is False and observed['spend_fresh'] is True
                and observed['week_start'] == start.date().isoformat(), 'weekly')
        totals = budget.aggregate_amounts(state, observed, now)
        limit = min(70000, integer(c['weekly_cap']), int(Decimal(str(budget.load_cap(cfg)))*100))
        require(sum(totals.values()) * 100 + cost <= limit, 'weekly')
        require(key[:12] not in ids, 'collision')
        entry = dict(id=key[:12], task=task, amount=cost/100, status='reserved',
                     run_id=key, part_id='operator', at=now.isoformat(), note='TEST bounded')
        state['entries'].append(entry)
        budget.save_state(state, path)
        return entry['id'], cost


def settle(entry, cost, response, c, key):
    require(response['id'] == key and response['final'] is True and
            response['model'] == c['model'] and response['requests'] == 1
            and type(response['requests']) is int, 'unknown_outcome')
    incoming = integer(response['input'], 1, c['input_cap'])
    outgoing = integer(response['output'], 1, c['output_cap'])
    ceiling = (incoming*c['input_rate'] + outgoing*c['output_rate'] + c['fee'] + 9999)//10000
    actual = integer(response['billed'], 0, min(cost, ceiling))
    require(response['settled'] is True, 'unknown_cost')
    path = hub.STORAGE_DIR/'budget.json'
    with budget.budget_lock(path):
        state = budget.load_state(path)
        matches = [e for e in state['entries'] + state.get('archive',[]) if e.get('id')==entry]
        require(len(matches)==1 and matches[0]['run_id']==key
                and matches[0]['status']=='reserved' and cents(matches[0]['amount'])==cost
                and matches[0] in state['entries'], 'reconcile')
        matches[0].update(status='spent',actual=actual/100,
                          settled_at=datetime.now(timezone.utc).isoformat())
        budget.save_state(state,path)
    return actual


def patch(folder, source, response, c):
    require(set(response) == {'operator'} and response['operator'] in OPS, 'invalid_patch')
    op = response['operator']
    before = FIXTURE.fullmatch(source).group(1)
    require(before != op, 'empty_patch')
    after = source.replace('x '+before+' y', 'x '+op+' y')
    require(FIXTURE.fullmatch(after), 'invalid_patch')
    for x in range(-5, 6):
        for y in range(-5, 6):
            require(OPS[op](x, y) == OPS[c['target']](x, y), 'checks_failed')
    # Никакого exec, импорта полученного файла или запуска команд модели.
    delta = ''.join(difflib.unified_diff(source.splitlines(True), after.splitlines(True),
                                       'a/combine.py', 'b/combine.py'))
    (folder/'combine.py').write_bytes(after.encode())
    (folder/'change.diff').write_bytes(delta.encode())
    return digest(after.encode())
