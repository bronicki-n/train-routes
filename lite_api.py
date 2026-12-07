"""Log Studio Lite: the bridge between log.html and Log Studio's own engine, run in the browser by Pyodide.

No log data and no Log Studio code live in this public site. At run time the page fetches both from the owner's
private repository with their token (snapshot/ -> /log, studio/*.py -> /studio) and imports this file; everything
here returns JSON text for the page.

Editing (Stage 4): the page never changes the log itself. Each edit becomes a change record (legsync's format, built
here so it matches what the Mac checks), saved on the device, sent to outbox/<device>/ when online, and taken in on the
Mac. Until then the page shows the log as it will be: the snapshot's synced files sit in /base, and overlay() replays
every change not yet taken in onto them with legsync.review, the same code the Mac uses. New legs and threads show
their likely L-/T-numbers (TENT), but every record refers to them by their provisional id.
"""
import json
import re
from datetime import date, datetime

import logkit as lk
import logmap
import costing
import homedash
import bbcode_outputs
import legsync

LOG = None
MAP = None
_COSTS = None
ROOT, BASE = '/log', '/base'     # the log as shown; the snapshot's synced files as sent
TENT = {}                    # likely number -> provisional id, for new legs/threads not taken in yet
PENDING = {'items': [], 'targets': set()}


def _j(x):
    if isinstance(x, (date, datetime)):
        return x.isoformat()
    if isinstance(x, lk.Leg):
        return x.leg_id
    if isinstance(x, float):
        return round(x, 2)
    if isinstance(x, dict):
        return {str(k): _j(v) for k, v in x.items()}
    if isinstance(x, (list, tuple, set)):
        return [_j(v) for v in x]
    return x


def _hm(t) -> str:
    """(4, 14, 0) -> '0414'; a next-day arrival (h, m, 1) -> '0414 +1'."""
    try:
        h, m, off = (list(t) + [0, 0, 0])[:3]
        return f'{int(h):02d}{int(m):02d}' + (f' +{int(off)}' if off else '')
    except Exception:
        return ''


def dumps(x) -> str:
    return json.dumps(_j(x), default=str)


def start(root: str = '') -> str:
    global LOG, MAP, _COSTS, ROOT
    ROOT = root or ROOT
    root = ROOT
    LOG = lk.Log(root)
    MAP = logmap.LogMap(LOG)
    MAP._geocode = lambda name: None          # offline: known places only
    try:
        MAP.publish_aliases()
    except Exception:
        pass
    _COSTS = None
    return dumps({'legs': len(LOG.legs), 'threads': len(LOG.threads)})


def costs():
    global _COSTS
    if _COSTS is None:
        _COSTS = costing.leg_costs(LOG)
    return _COSTS


# ------------------------------------------------------------------ Home
def home() -> str:
    d = homedash.dashboard_data(LOG)
    for k in ('odometers', 'weeks', 'map'):
        d.pop(k, None)
    for c in d.get('fleet', []):
        c.pop('img', None)
    return dumps(d)


# ------------------------------------------------------------------ Legs and trips
def _trip_index():
    out = {}
    for t in LOG.trips():
        for l in t['legs']:
            out[l.leg_id] = t
    return out


def legs() -> str:
    trips = _trip_index()
    cost = {c['leg_id']: c for c in costs()}
    rows = []
    for l in LOG.legs:
        t = trips.get(l.leg_id)
        rows.append({'id': l.leg_id, 'date': l.date, 'service': l.service, 'from': l.o.name, 'to': l.d.name,
                     'dep': _hm(l.o.time), 'arr': _hm(l.d.time), 'miles': l.miles, 'consist': l.consist,
                     'people': l.passengers, 'trip': t['id'] if t else '',
                     'trip_name': (t.get('name') or '') if t else '', 'hidden': bool(getattr(l, 'hidden', '')),
                     'new': l.leg_id in TENT, 'pending': l.leg_id in PENDING['targets'],
                     'cost': (cost.get(l.leg_id) or {}).get('cost')})
    return dumps(rows)


def trips() -> str:
    out = []
    for t in reversed(LOG.trips()):
        out.append({'id': t['id'], 'name': t.get('name') or '', 'first': t['first'].date, 'last': t['last'].date,
                    'from': t['first'].o.name, 'to': t['last'].d.name, 'legs': [l.leg_id for l in t['legs']],
                    'miles': round(t['miles']), 'status': t.get('status', ''),
                    'people': LOG.show_manifest(t['people']) if t['people'] else '',
                    'cars': ' + '.join(LOG.car_name(c) for c in t['cars'])})
    return dumps(out)


def leg(leg_id: str) -> str:
    l = LOG.leg(leg_id)
    row = dict(l.row())
    c = next((x for x in costs() if x['leg_id'] == leg_id), None)
    rooms = [{'car': r.car, 'car_name': LOG.car_name(r.car), 'room': r.room, 'people': r.occupants, 'note': r.note}
             for r in LOG.rooms if r.leg_id == leg_id and (r.people or r.note)]
    threads = [{'id': t.thread_id, 'title': t.title, 'url': t.url, 'date': t.date, 'status': t.status,
                'people': t.participants}
               for t in LOG.threads if t.leg_id == leg_id or leg_id in (t.layover or '')]
    t = _trip_index().get(leg_id)
    return dumps({'leg': row, 'from': l.o.name, 'to': l.d.name, 'dep': _hm(l.o.time), 'arr': _hm(l.d.time),
                  'cost': c, 'rooms': rooms, 'threads': threads, 'new': leg_id in TENT,
                  'pending': leg_id in PENDING['targets'], 'cars': _cars(l),
                  'trip': {'id': t['id'], 'name': t.get('name') or ''} if t else None})


# ------------------------------------------------------------------ Maps
def map_scopes() -> str:
    months = [{'value': m, 'label': MAP.month_label(m)} for m in reversed(LOG.months())]
    trips_ = [{'value': sc, 'label': lab} for sc, lab in MAP.trip_scopes()]
    return dumps({'months': months, 'trips': trips_})


def map_svg(scope: str = 'all', mode: str = 'kind', highlight: str = '') -> str:
    sc = None if scope in ('', 'all', None) else scope
    mode = mode if mode in logmap.MAP_MODES else 'kind'
    return MAP.svg(sc, highlight=highlight or None, mode=mode, width=1100)


# ------------------------------------------------------------------ Costs
def cost_summary() -> str:
    cs = costs()
    tot = costing.totals(cs)
    slim = lambda rows: [{k: v for k, v in r.items() if k != 'rows'} for r in rows]     # no per-leg rows inside
    return dumps({'totals': tot, 'trips': slim(costing.trip_costs(LOG, cs)), 'months': slim(costing.month_costs(LOG, cs)),
                  'functions': slim(costing.function_costs(LOG, cs))})


# ------------------------------------------------------------------ Posts
def periods() -> str:
    return dumps([{'key': k, 'label': lab} for k, lab in bbcode_outputs.period_list(LOG)])


def period_post(key: str, only_with_threads: bool = False) -> str:
    return bbcode_outputs.period_post(LOG, key, only_with_threads)


# ------------------------------------------------------------------ editing (Stage 4)
def _cars(l) -> list:
    codes = [c for c in re.findall(r'[A-Z]', (l.consist or '').upper())]
    return [{'code': c, 'name': LOG.car_name(c)} for c in dict.fromkeys(codes)]


def overlay(records_json: str, taken_json: str) -> str:
    """records: [[path, record], ...] not taken in yet, oldest first; taken: taken/log.json. Rebuilds /log's synced
    files from /base plus the records, restarts the engine, returns the review items."""
    global TENT
    recs = [tuple(x) for x in json.loads(records_json or '[]')]
    taken = json.loads(taken_json or '{}') or {}
    state = {'taken': taken.get('records', {}), 'ids': taken.get('ids', {})}
    r = legsync.review(BASE, recs, {}, state)
    for f, (name, cols) in legsync.FILES.items():
        with open(f'{ROOT}/{name}', 'wb') as fh:
            fh.write(legsync._csv_bytes(cols, list(r['work'][f].values())))
    TENT = {v: k for k, v in r['ids'].items() if k not in state['ids']}
    start(ROOT)
    PENDING['items'] = [it.as_dict() for it in r['items']]
    PENDING['targets'] = {it.target for it in r['items'] if it.target and it.status == 'ready'}
    return dumps(PENDING['items'])


def _prov(text: str) -> str:
    """Likely numbers of not-yet-taken legs/threads -> their provisional ids (records must use those)."""
    return re.sub(r'\b[LT]\d+\b', lambda m: TENT.get(m.group(0), m.group(0)), text or '')


def suggestions() -> str:
    statuses = sorted({t.status for t in LOG.threads if t.status} | {'open', 'complete'})
    return dumps({'services': LOG.services(), 'people': LOG.roster, 'places': LOG.stations(), 'statuses': statuses})


def _hhmm(t) -> str:
    return f'{t[0]:02d}{t[1]:02d}' if t else ''


def _parse_hhmm(text: str):
    m = re.fullmatch(r'\s*(\d{1,2}):?(\d{2})\s*', text or '')
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        return None
    return int(m.group(1)), int(m.group(2))


def leg_form(leg_id: str = '') -> str:
    """The form's fields for a leg (empty for a new one)."""
    if not leg_id:
        return dumps({'date': '', 'service': '', 'o_name': '', 'o_time': '', 'o_day': 0, 'o_hold': '', 'o_suffix': '',
                      'd_name': '', 'd_time': '', 'd_day': 0, 'd_hold': '', 'd_suffix': '', 'people': '', 'miles': '',
                      'duration': '', 'consist': '', 'footnotes': '', 'asm_date': '', 'block': '', 'via': '',
                      'map_via': '', 'hidden': False})
    l = LOG.leg(leg_id)
    o, d = l.o, l.d
    hold = lambda h: (_hhmm(h) + (f' +{h[2]}' if h and h[2] else '')) if h else ''
    return dumps({'date': l.date, 'service': l.service, 'o_name': o.name, 'o_time': _hhmm(o.time),
                  'o_day': (o.time or (0, 0, 0))[2], 'o_hold': hold(o.hold), 'o_suffix': o.suffix,
                  'd_name': d.name, 'd_time': _hhmm(d.time), 'd_day': (d.time or (0, 0, 0))[2], 'd_hold': hold(d.hold),
                  'd_suffix': d.suffix, 'people': '; '.join(l.people) if l.passengers.strip().upper() != 'EMPTY' else '',
                  'miles': l.miles, 'duration': l.duration, 'consist': l.consist, 'footnotes': l.footnotes,
                  'asm_date': l.asm_date, 'block': l.block, 'via': l.via, 'map_via': l.map_via,
                  'hidden': bool(l.hidden)})


def _place(name: str, time_s: str, day, hold_s: str, suffix: str):
    t = _parse_hhmm(time_s)
    h = None
    m = re.fullmatch(r'\s*(\d{1,2}):?(\d{2})\s*(?:\+\s*(\d))?\s*', hold_s or '')
    if m:
        h = (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0))
    return lk.Place((name or '').strip(), (t[0], t[1], int(day or 0)) if t else None, h, (suffix or '').strip())


def build_leg(form_json: str) -> str:
    """The row a form makes, as the Mac's leg form would: ends rendered with their times, the manifest built from the
    names, duration from the clock unless typed, miles and assembly date suggested. Returns {row, auto, problems}."""
    f = json.loads(form_json)
    origin = _place(f.get('o_name'), f.get('o_time'), f.get('o_day'), f.get('o_hold'), f.get('o_suffix')).render('origin')
    dest = _place(f.get('d_name'), f.get('d_time'), f.get('d_day'), f.get('d_hold'), f.get('d_suffix')).render('dest')
    names = [n.strip() for n in re.split(r'[;\n]', f.get('people') or '') if n.strip()]
    names = [LOG.aliases.get(n, n) for n in names]
    manifest = lk.build_manifest(LOG.order_names(names)) if names else 'EMPTY'
    row = {c: '' for c in lk.COLUMNS}
    row.update(date=(f.get('date') or '').strip(), service=(f.get('service') or '').strip(), origin=origin, dest=dest,
               passengers=manifest, miles=(f.get('miles') or '').strip(), duration=(f.get('duration') or '').strip(),
               consist=(f.get('consist') or '').strip().strip('[]').upper(),
               footnotes=(f.get('footnotes') or '').strip().strip('[]'), asm_date=(f.get('asm_date') or '').strip(),
               block=(f.get('block') or '').strip(), via=(f.get('via') or '').strip(),
               map_via=(f.get('map_via') or '').strip(), hidden='1' if f.get('hidden') else '')
    leg = lk.Leg(leg_id='X000', **{c: row[c] for c in lk.COLUMNS if c != 'leg_id'})
    auto, problems = {}, []
    try:
        lk.parse_date(row['date'])
        ok_date = True
    except Exception:
        ok_date = False
        problems.append('a date like 05.13.25')
    if ok_date and leg.o.time and leg.d.time:
        try:
            leg.dep, leg.arr = lk.leg_times(leg)
            clock = lk.elapsed_minutes(leg)
            auto['duration'] = lk.fmt_duration(clock)
            if clock < 0:
                problems.append('arrives before it leaves: check the day')
        except Exception as e:
            problems.append(f'times: {e}')
    if leg.o.name and leg.d.name:
        try:
            sm = LOG.suggest_miles(leg.o.name, leg.d.name)
            if sm:
                auto['miles'] = str(sm)
        except Exception:
            pass
    if ok_date and leg.train_numbers and leg.o.time:
        try:
            auto['asm_date'] = LOG.guess_asm_date(leg) or ''
        except Exception:
            pass
    if not row['duration'] and auto.get('duration'):
        row['duration'] = auto['duration']
    if not row['asm_date'] and auto.get('asm_date'):
        row['asm_date'] = auto['asm_date']
    for k in ('service', 'miles', 'duration'):
        if not row[k]:
            problems.append(k)
    if not leg.o.name or not leg.d.name:
        problems.append('both ends')
    if not leg.o.time:
        problems.append('departure time')
    return dumps({'row': row, 'auto': auto, 'problems': problems, 'from': leg.o.name, 'to': leg.d.name,
                  'people': manifest})


def route_miles(form_json: str) -> str:
    """Miles over the rail network for the form's ends and steering, as the Mac's map routes it."""
    b = json.loads(build_leg(form_json))
    leg = lk.Leg(leg_id='X000', **{c: b['row'][c] for c in lk.COLUMNS if c != 'leg_id'})
    try:
        r = MAP.route(leg, lookup=True) or {}
    except Exception as e:
        return dumps({'miles': None, 'why': str(e)})
    ok = bool(r.get('miles')) and r.get('routed', True)
    return dumps({'miles': round(r['miles']) if ok else None, 'why': '' if ok else 'no track route found'})


def _row(file: str, key: str):
    rows = {legsync.key_of(file, r): r for r in legsync.read_rows(ROOT, file)}
    return rows.get(key)


def rec_leg(leg_id: str, form_json: str, orig_json: str = '', prov: str = '') -> str:
    """A change record from the leg form. New leg (no leg_id): an add of the row the form makes, under prov. Existing
    leg: only the columns the owner changed, found by building the row from the form as opened (orig) and as saved,
    so a field the form would write differently (the manifest's wording, the timing line) is never touched by an edit
    of something else."""
    new_row = json.loads(build_leg(form_json))['row']
    if not leg_id:
        row = {c: str(new_row.get(c, '') or '') for c in lk.COLUMNS}
        row['leg_id'] = prov
        return dumps({'file': 'train_log', 'kind': 'add', 'row': row})
    old_row = json.loads(build_leg(orig_json or leg_form(leg_id)))['row']
    cur = _row('train_log', leg_id) or {}
    fields = {c: {'old': cur.get(c, ''), 'new': str(new_row.get(c, '') or '')} for c in lk.COLUMNS
              if c != 'leg_id' and new_row.get(c, '') != old_row.get(c, '') and cur.get(c, '') != new_row.get(c, '')}
    if not fields:
        return 'null'
    return dumps({'file': 'train_log', 'kind': 'edit', 'key': _prov(leg_id), 'fields': fields})


def rec_leg_delete(leg_id: str) -> str:
    return dumps({'file': 'train_log', 'kind': 'delete', 'key': _prov(leg_id), 'old': _row('train_log', leg_id) or {}})


def rec_room(leg_id: str, car: str, room: str, people: str, note: str = '') -> str:
    names = [LOG.aliases.get(n.strip(), n.strip()) for n in re.split(r'[;\n]', people or '') if n.strip()]
    occ = '; '.join(names)
    car, room, note = (car or '').strip().upper(), (room or '').strip(), (note or '').strip()
    cur = _row('rooms', f'{leg_id}|{car}|{room}')
    if cur is None:
        if not occ and not note:
            return 'null'
        return dumps({'file': 'rooms', 'kind': 'add', 'row': {'leg_id': _prov(leg_id), 'car': car, 'room': room,
                                                               'occupants': occ, 'note': note}})
    fields = {k: {'old': cur.get(k, ''), 'new': v} for k, v in (('occupants', occ), ('note', note)) if cur.get(k, '') != v}
    if not fields:
        return 'null'
    return dumps({'file': 'rooms', 'kind': 'edit', 'key': _prov(f'{leg_id}|{car}|{room}'), 'fields': fields})


def thread_form(thread_id: str = '') -> str:
    t = next((x for x in LOG.threads if x.thread_id == thread_id), None)
    return dumps(t.row() if t else {c: '' for c in lk.THREAD_COLUMNS})


def rec_thread(thread_id: str, fields_json: str, prov: str = '') -> str:
    f = {c: str(v or '').strip() for c, v in json.loads(fields_json).items() if c in lk.THREAD_COLUMNS}
    for k in ('leg_id', 'layover'):
        if k in f:
            f[k] = _prov(f[k])
    if not thread_id:
        row = {c: f.get(c, '') for c in lk.THREAD_COLUMNS}
        row['thread_id'] = prov
        return dumps({'file': 'threads', 'kind': 'add', 'row': row})
    cur = _row('threads', thread_id) or {}
    fields = {c: {'old': cur.get(c, ''), 'new': v} for c, v in f.items()
              if c != 'thread_id' and _prov(cur.get(c, '')) != v}
    if not fields:
        return 'null'
    return dumps({'file': 'threads', 'kind': 'edit', 'key': _prov(thread_id), 'fields': fields})
