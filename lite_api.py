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
import html
import inspect
import json
import re
import time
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
FF = {'secs': None}           # the Fallen Flags sections, worked out once per change of the rules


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


def start(root: str = '', keep_flags: bool = False) -> str:
    """(Re)start the engine on the log in root. The rail network, base map and track speeds are carried over from the
    last start (they never change here), and the flag tagging too when keep_flags (the rules didn't change)."""
    global LOG, MAP, _COSTS, ROOT
    ROOT = root or ROOT
    root = ROOT
    old = MAP
    LOG = lk.Log(root)
    MAP = logmap.LogMap(LOG)
    if old is not None:
        keep = ['net', 'base', '_speeds']
        if keep_flags:                     # all of the flag tagging, or none of it
            keep += [a for a in old.__dict__ if a.startswith(('_flag', '_joint'))]
        for a in keep:
            if old.__dict__.get(a) is not None:
                MAP.__dict__[a] = old.__dict__[a]
        if keep_flags:                     # whose track each leg ran on goes by the flags as well; each answer carries its own signature
            keep_own = old.__dict__.get('_own_cache')
            if keep_own:
                MAP.__dict__['_own_cache'] = keep_own
        if old.__dict__.get('_mpm') is not None:
            MAP.__dict__['_mpm'] = old.__dict__['_mpm']
    MAP._geocode = lambda name: None          # offline: known places only
    _keep_traces(MAP)
    try:
        MAP.publish_aliases()
    except Exception:
        pass
    _COSTS = None
    return dumps({'legs': len(LOG.legs), 'threads': len(LOG.threads)})


# An edit starts the engine again, and tracing every leg over the rail network anew took seconds in which no tap was
# answered (27 Dec 2026: Staffing, after each awake mark). A trace goes by where the leg runs and how it is steered, all
# in the key, so the ones worked out stay for as long as the page is open.
_TRACES = {}
_WARM = []


def _keep_traces(m) -> None:
    trace = getattr(m, '_trace', None)
    if trace is None:
        return

    def key(leg, p):
        return repr((sorted((k, v) for k, v in p.items()), bool(leg.train_numbers) and m.log.operator_of(leg) == 'Amtrak', m.marks_for(leg)))

    def kept(leg, p, with_edges=False):
        try:
            k = (id(m.load_net()), with_edges, key(leg, p))
        except Exception:
            return trace(leg, p, with_edges)
        if k not in _TRACES:
            if len(_TRACES) > 900:
                _TRACES.clear()
            _TRACES[k] = trace(leg, p, with_edges)
        t = _TRACES[k]
        return {**t, 'line': [list(x) for x in t['line']], 'far': list(t['far']), 'edges': list(t['edges'])}
    m._trace = kept
    clock = getattr(m, 'clock_along', None)
    if clock is None:
        return
    spots = hash(repr(sorted(m.places.items())))

    def clocked(leg):
        try:
            r = m.route(leg, lookup=False) or {}
            k = ('clock', spots, repr((r.get('sig'), len(r.get('line') or []), r.get('miles'), leg.origin, leg.dest, leg.date, leg.timing, leg.via, leg.service,
                                       leg.dep, leg.arr)), bool(m.speeds()))
        except Exception:
            return clock(leg)
        if k not in _TRACES:
            _TRACES[k] = clock(leg)
        return _TRACES[k]
    m.clock_along = clocked


def warm(n: int = 1) -> bool:
    """Traces one more leg while nothing else is going on; False once all are done. The page asks again and again when idle."""
    if LOG is None or MAP is None:
        return False
    done = set(_WARM)
    todo = [l for l in reversed(LOG.legs) if l.leg_id not in done]
    for l in todo[:n]:
        _WARM.append(l.leg_id)
        try:
            MAP.clock_along(l)
        except Exception:
            pass
    return len(todo) > n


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


def _locos():
    """locos.py when it knows run-through power (the Mac's update of 7 Dec 2026), else None."""
    try:
        import locos
    except Exception:
        return None
    return locos if hasattr(locos, 'power_links') else None


def _no(leg) -> str:
    """The number a leg is shown by (Log.no, 25 Dec 2026)."""
    return LOG.no(leg) if hasattr(LOG, 'no') else getattr(leg, 'leg_id', leg).split('_')[0]


def legs() -> str:
    trips = _trip_index()
    cost = {c['leg_id']: c for c in costs()}
    rows = []
    lo = _locos()
    for l in LOG.legs:
        pw = {}
        if lo:
            try:
                info = lo.pick_loco(LOG, l)
                pw = {'pw': '' if info.get('omit') else info.get('owner_code', ''), 'rt': bool(info.get('run_through_from')),
                      'loco': '' if info.get('omit') else info.get('short', '')}
            except Exception:
                pw = {}
        t = trips.get(l.leg_id)
        try:
            op = LOG.operator_of(l)
        except Exception:
            op = ''
        rows.append({'id': l.leg_id, 'date': l.date, 'service': l.service, 'from': l.o.name, 'to': l.d.name,
                     'dep': _hm(l.o.time), 'arr': _hm(l.d.time), 'miles': l.miles, 'consist': l.consist,
                     'people': l.passengers, 'trip': t['id'] if t else '',
                     'trip_name': (t.get('name') or '') if t else '', 'hidden': bool(getattr(l, 'hidden', '')),
                     'new': l.leg_id in TENT, 'pending': l.leg_id in PENDING['targets'],
                     'cost': (cost.get(l.leg_id) or {}).get('cost'),
                     # for the filters (7 Dec 2026): cars in running order, minutes, operator, cities, series, old no.
                     'cars': ''.join(LOG.cars_of(l)), 'minutes': l.minutes, 'op': op,
                     'from_city': LOG.city_of(l.o.name), 'to_city': LOG.city_of(l.d.name),
                     'kind': LOG.leg_kind(l) if hasattr(LOG, 'leg_kind') else ('S' if 'switching' in l.service.lower() else 'L'),
                     'old': getattr(l, 'l_old', ''),
                     'no': LOG.no(l) if hasattr(LOG, 'no') else '', 'was': LOG.was(l) if hasattr(LOG, 'was') else '', **pw})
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
                  'cost': c, 'rooms': rooms, 'threads': threads, 'new': leg_id in TENT, 'timing_n': len(l.timing_points),
                  'pending': leg_id in PENDING['targets'], 'cars': _cars(l), 'parts': {n: p.text for n, p in LOG.parts(l).items()} if hasattr(LOG, 'parts') else {},
                  'trip': {'id': t['id'], 'name': t.get('name') or ''} if t else None})


# ------------------------------------------------------------------ Power (run-through, whose power; 7 Dec 2026)
def power(leg_id: str) -> str:
    """The leg's locomotive for the leg dialog: its picture, whose it is, the run-through guess and the owner's word."""
    lo = _locos()
    if not lo:
        return 'null'
    l = LOG.leg(leg_id)
    info = lo.pick_loco(LOG, l)
    link = lo.power_links(LOG).get(l.leg_id) or {}
    head = lo.power_head(LOG, l.leg_id)
    omit = bool(info.get('omit') or info.get('id') == 'none')
    try:
        svg = '' if omit else lo.loco_svg(info['id'])
    except Exception:
        svg = ''
    lu, pics = {}, []
    if hasattr(lo, 'lineup'):                 # both locomotives of a two-locomotive train, and why (22 Dec 2026)
        try:
            lu = lo.lineup(LOG, l)
            # one drawing twice would share its <defs> ids: each picture gets its own
            pics = [re.sub(r'\b(id="|url\(#|href="#)', lambda m, n=n: m.group(1) + f'u{n}_', lo.loco_svg(x['id']))
                    for n, x in enumerate(lu['locos'])]
        except Exception:
            lu, pics = {}, []
    return dumps({'lineup': lu, 'pics': pics, 'name': info.get('name', ''), 'id': info.get('id', ''), 'omit': omit, 'reason': info.get('reason', ''),
                  'label': '' if omit else lo.power_label(info), 'owner': info.get('owner', ''), 'owner_code': info.get('owner_code', ''),
                  'foreign': bool(info.get('foreign')), 'from': info.get('run_through_from', ''), 'head': head,
                  'run': lo.power_run(LOG, l.leg_id), 'status': link.get('status', ''), 'guess': bool(link.get('guess')),
                  'why': link.get('why', ''), 'candidate': link.get('candidate', ''),
                  'set_owner': LOG.power_row(head).get('owner', ''), 'owners': lo.POWER_OWNERS, 'svg': svg,
                  'can_edit': has('power')})


def _power_recs(leg_id: str, **change) -> list:
    """Records turning run_through.csv's row for leg_id into the row with these changes."""
    cur = next((r for r in getattr(LOG, 'power_rows', []) if r['leg_id'] == leg_id), None)
    new = dict(cur or LOG.power_row(leg_id))
    new.update({k: v for k, v in change.items() if v is not None})
    filled = any(new.get(c) for c in lk.POWER_COLUMNS if c != 'leg_id')
    key = _prov(leg_id)
    if cur and not filled:
        return [{'file': 'power', 'kind': 'delete', 'key': key, 'old': dict(cur)}]
    if cur:
        fields = {c: {'old': cur.get(c, ''), 'new': new.get(c, '')} for c in lk.POWER_COLUMNS
                  if c != 'leg_id' and cur.get(c, '') != new.get(c, '')}
        return [{'file': 'power', 'kind': 'edit', 'key': key, 'fields': fields}] if fields else []
    if filled:
        row = {c: new.get(c, '') for c in lk.POWER_COLUMNS}
        row['leg_id'] = key
        if row.get('from_leg'):
            row['from_leg'] = _prov(row['from_leg'])
        return [{'file': 'power', 'kind': 'add', 'row': row}]
    return []


def rec_power(leg_id: str, run_through: str = None, owner: str = None) -> str:
    """run_through 'yes'/'no'/'' (automatic) for this leg; owner (whose power) goes on the head of its run, as on the Mac."""
    lo = _locos()
    if not lo or not has('power'):
        return 'null'
    run_through = run_through if isinstance(run_through, str) else None      # JS null / undefined: leave it
    owner = owner if isinstance(owner, str) else None
    want = {}
    if run_through is not None:
        want.setdefault(leg_id, {})['run_through'] = run_through if run_through in ('yes', 'no') else ''
    if owner is not None:
        want.setdefault(lo.power_head(LOG, leg_id), {})['owner'] = owner if owner in lo.POWER_OWNERS else ''
    recs = [r for lid, ch in want.items() for r in _power_recs(lid, **ch)]
    return dumps(recs) if recs else 'null'


# ------------------------------------------------------------------ Maps
def map_scopes() -> str:
    months = [{'value': m, 'label': MAP.month_label(m)} for m in reversed(LOG.months())]
    trips_ = [{'value': sc, 'label': lab} for sc, lab in MAP.trip_scopes()]
    return dumps({'months': months, 'trips': trips_})


def way(on) -> dict:
    """{'arrows': True} for a map or header to show which way the legs run, when asked and the Mac's code can (30 Dec 2026)."""
    return {'arrows': True} if on is True and 'arrows' in inspect.signature(logmap.LogMap.svg).parameters else {}


def map_svg(scope: str = 'all', mode: str = 'kind', highlight: str = '', arrows: bool = False) -> str:
    sc = None if scope in ('', 'all', None) else scope
    mode = mode if mode in logmap.MAP_MODES else 'kind'
    return MAP.svg(sc, highlight=highlight or None, mode=mode, width=1100, **way(arrows))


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


def period_post_fit(key: str, only_with_threads: bool = False, length: str = 'auto') -> str:
    """The tracker post, slimmed when it is over the limit (or to a chosen step), with its size and what it gave up.
    'options' is {} until the Mac's bbcode_outputs can slim (22 Dec 2026)."""
    if not hasattr(bbcode_outputs, 'fit_post'):
        text = bbcode_outputs.period_post(LOG, key, only_with_threads)
        return dumps({'text': text, 'bytes': len(text.encode('utf-8')), 'limit': bbcode_outputs._limit(LOG), 'note': '',
                      'options': {}})
    text, step = bbcode_outputs.fit_post(LOG, [key], only_with_threads, int(length) if str(length).isdigit() else None)
    size = bbcode_outputs.post_bytes(text)
    return dumps({'text': text, 'bytes': size, 'limit': bbcode_outputs._limit(LOG),
                  'note': bbcode_outputs.diet_note(LOG, [key], step, size, only_with_threads),
                  'options': bbcode_outputs.diet_options()})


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
    flags_same, moved = True, False
    for f, (name, cols) in legsync.FILES.items():
        rows = list(r['work'][f].values())
        data = legsync.file_bytes(f, rows) if hasattr(legsync, 'file_bytes') else legsync._csv_bytes(cols, rows)
        path = f'{ROOT}/{name}'
        try:
            with open(path, 'rb') as fh:
                same = fh.read() == data
        except OSError:
            same = False
        if f == 'flags':
            flags_same = same
        if not same:
            moved = moved or f in ('train_log', 'places')
            with open(path, 'wb') as fh:
                fh.write(data)
    TENT = {v: k for k, v in r['ids'].items() if k not in state['ids']}
    if not flags_same:
        FF['secs'] = None
    start(ROOT, keep_flags=flags_same)
    if moved:
        _route_new()
    PENDING['items'] = [it.as_dict() for it in r['items']]
    PENDING['targets'] = {it.target for it in r['items'] if it.target and it.status == 'ready'}
    return dumps(PENDING['items'])


def _route_new(limit: float = 4.0) -> None:
    """Route the legs the Mac hasn't routed yet (new ones, or whose places or steering changed), so they show on the
    maps here too. The rest wait for the next change if there are very many (a place many legs use was moved)."""
    t0 = time.time()
    for l in reversed(LOG.legs):
        try:
            if MAP.route(l, lookup=False) is None:
                MAP.route(l, lookup=True)
        except Exception:
            continue
        if time.time() - t0 > limit:
            break


def _prov(text: str) -> str:
    """Likely numbers of not-yet-taken legs/threads -> their provisional ids (records must use those)."""
    return re.sub(r'\b(?:[KLBS]\d+(?:_\d{8})?|T\d+)\b', lambda m: TENT.get(m.group(0), m.group(0)), text or '')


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
                      'map_via': '', 'hidden': False, 'leg_type': ''})
    l = LOG.leg(leg_id)
    o, d = l.o, l.d
    hold = lambda h: (_hhmm(h) + (f' +{h[2]}' if h and h[2] else '')) if h else ''
    return dumps({'date': l.date, 'service': l.service, 'o_name': o.name, 'o_time': _hhmm(o.time),
                  'o_day': (o.time or (0, 0, 0))[2], 'o_hold': hold(o.hold), 'o_suffix': o.suffix,
                  'd_name': d.name, 'd_time': _hhmm(d.time), 'd_day': (d.time or (0, 0, 0))[2], 'd_hold': hold(d.hold),
                  'd_suffix': d.suffix, 'people': '; '.join(_with_part(l, p) for p in l.people) if l.passengers.strip().upper() != 'EMPTY' else '',
                  'miles': l.miles, 'duration': l.duration, 'consist': l.consist, 'footnotes': l.footnotes,
                  'asm_date': l.asm_date, 'block': l.block, 'via': l.via, 'map_via': l.map_via,
                  'hidden': bool(l.hidden), 'leg_type': getattr(l, 'type_set', '')})


def _with_part(l, name: str) -> str:
    """A passenger as the form writes him: 'A. Rider (from Town, ST)' when he gets on or off on the way (26 Dec 2026)."""
    p = lk.parse_parts(l.passengers, LOG.aliases).get(name) if hasattr(lk, 'parse_parts') else None
    return f'{name} ({lk.part_text(*p)})' if p else name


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
    parts = {}
    if hasattr(lk, 'split_part'):
        cut = [lk.split_part(n) for n in names]
        names, parts = [n for n, _on, _off in cut], {LOG.aliases.get(n, n): (on, off) for n, on, off in cut if on or off}
    names = [LOG.aliases.get(n, n) for n in names]
    manifest = (lk.build_manifest(LOG.order_names(names), parts) if parts else lk.build_manifest(LOG.order_names(names))) if names else 'EMPTY'
    row = {c: '' for c in lk.COLUMNS}
    row.update(date=(f.get('date') or '').strip(), service=(f.get('service') or '').strip(), origin=origin, dest=dest,
               passengers=manifest, miles=(f.get('miles') or '').strip(), duration=(f.get('duration') or '').strip(),
               consist=(f.get('consist') or '').strip().strip('[]').upper(),
               footnotes=(f.get('footnotes') or '').strip().strip('[]'), asm_date=(f.get('asm_date') or '').strip(),
               block=(f.get('block') or '').strip(), via=(f.get('via') or '').strip(),
               map_via=(f.get('map_via') or '').strip(), hidden='1' if f.get('hidden') else '')
    if 'leg_type' in lk.COLUMNS:
        row['leg_type'] = lk.set_leg_type(f.get('leg_type'))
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
    if 'leg_type' in lk.COLUMNS and row['service']:
        auto['type'] = lk.LEG_TYPES[lk.auto_leg_type(row['service'])]
    return dumps({'row': row, 'auto': auto, 'problems': problems, 'from': leg.o.name, 'to': leg.d.name,
                  'people': manifest})


def leg_types() -> str:
    """The types the leg form offers ({} until the Mac's log has the leg_type column, 22 Dec 2026)."""
    return dumps(lk.LEG_TYPES if 'leg_type' in lk.COLUMNS else {})


def speed_presets() -> str:
    """{'Red ball': 65, 'Slow order': 25}: average speeds with a name; {} until the Mac's code can time a leg by speed (30 Dec 2026)."""
    return dumps(LOG.speed_presets() if hasattr(lk, 'run_at_speed') else {})


def at_speed(form_json: str) -> str:
    """The arrival and duration the form's Speed box gives, as the Mac's: {'d_time', 'd_day', 'duration'} or {'why'}. Without a date yet
    the clocks are taken as on the log's last day; it is worked out again when the date is typed."""
    f = json.loads(form_json)
    mph = lk.parse_speed(f.get('speed'), LOG.speed_presets())
    if not mph:
        return dumps({'why': 'a speed is a number of mph'})
    dep, o, d = _parse_hhmm(f.get('o_time') or ''), (f.get('o_name') or '').strip(), (f.get('d_name') or '').strip()
    miles = lk._num((f.get('miles') or '').replace(',', ''))
    need = [t for t, ok in (('a departure', dep), ('both ends', o and d), ('the miles', miles)) if not ok]
    if need:
        return dumps({'why': 'the speed needs ' + ' and '.join(need)})
    try:
        date = lk.fmt_date(lk.parse_date((f.get('date') or '').strip()))
    except Exception:
        date = _last_date()
    left = _place(o, f.get('o_time'), f.get('o_day'), f.get('o_hold'), '')
    r = lk.run_at_speed(date, left.hold or left.time, miles, mph, lk.station_tz(o), lk.station_tz(d))
    h, m, day = r['arr']
    if day > lk.SPEED_DAYS:
        return dumps({'why': f'at {mph:g} mph it takes {lk.fmt_duration(r["minutes"])}, more than {lk.SPEED_DAYS} days'})
    # the car's own time starts at Departs, which can be before the train's {HHMM}
    leg = lk.Leg(leg_id='X000', **{**{c: '' for c in lk.COLUMNS if c != 'leg_id'}, 'date': date, 'origin': left.render('origin'),
                                   'dest': lk.Place(d, (h, m, day)).render('dest')})
    return dumps({'d_time': f'{h:02d}{m:02d}', 'd_day': day, 'duration': lk.fmt_duration(lk.elapsed_minutes(leg)), 'why': ''})


def _last_date() -> str:
    last = LOG.legs[-1] if LOG.legs else None
    return lk.fmt_date(date.today()) if last is None else lk.fmt_date(last.arr.date()) if last.arr else last.date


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


def leg_raw(leg_id: str) -> str:
    """The leg's row as the log has it: what autosaved records say it was."""
    return dumps(_row('train_log', leg_id) or {})


def rec_leg_auto(leg_id: str, form_json: str, orig_json: str, raw_json: str) -> str:
    """rec_leg for autosave: one record for everything changed since the form was opened, worked out from the form and the
    row as they were then, so it doesn't matter whether an earlier version of it is already shown in the log."""
    new, was, raw = json.loads(build_leg(form_json))['row'], json.loads(build_leg(orig_json))['row'], json.loads(raw_json)
    fields = {c: {'old': raw.get(c, ''), 'new': str(new.get(c, '') or '')} for c in lk.COLUMNS
              if c != 'leg_id' and new.get(c, '') != was.get(c, '') and raw.get(c, '') != new.get(c, '')}
    return dumps({'file': 'train_log', 'kind': 'edit', 'key': _prov(leg_id), 'fields': fields}) if fields else 'null'


def half_typed(form_json: str, orig_json: str) -> str:
    """What on the form isn't finished, beyond build_leg's problems: autosave waits for it."""
    f, o, out = json.loads(form_json), json.loads(orig_json), []
    if (f.get('d_time') or '').strip() or o.get('d_time'):
        if not _parse_hhmm(f.get('d_time') or ''):
            out.append('arrival time')
    if (f.get('o_time') or '').strip() and not _parse_hhmm(f['o_time']):
        out.append('departure time')
    if any((f.get(k) or '').strip() and not re.fullmatch(r'\s*\d{1,2}:?\d{2}\s*(?:\+\s*\d)?\s*', f[k]) for k in ('o_hold', 'd_hold')):
        out.append('train times like 0337 +1')
    if (f.get('miles') or '').strip() and not re.fullmatch(r'[\d,]*\.?\d+', f['miles'].strip()):
        out.append('miles as a number')
    if (f.get('duration') or '').strip() and lk.parse_duration(f['duration']) is None:
        out.append('a duration like 2 hrs 15 mins')
    if (f.get('consist') or '').strip() and hasattr(LOG, 'consist_input'):
        try:
            LOG.consist_input(f['consist'])
        except ValueError as e:
            out.append(f'the consist ({e})')
    return dumps(out)


def rec_leg_delete(leg_id: str, prune_rooms: bool = False) -> str:
    recs = [{'file': 'train_log', 'kind': 'delete', 'key': _prov(leg_id), 'old': _row('train_log', leg_id) or {}}]
    if prune_rooms:
        for r in LOG.rooms:
            if r.leg_id == leg_id and (r.people or r.note):
                k = f'{leg_id}|{r.car}|{r.room}'
                recs.append({'file': 'rooms', 'kind': 'delete', 'key': _prov(k), 'old': r.row()})
        if has('room_skips'):
            for r in getattr(LOG, 'room_skips', []):
                if (r.get('leg_id') or '').strip() == leg_id:
                    recs.append({'file': 'room_skips', 'kind': 'delete', 'key': _prov(leg_id),
                                 'old': {'leg_id': leg_id, 'reason': (r.get('reason') or '').strip()}})
        if has('virtual'):
            for r in LOG.virtual:
                if (r.get('leg_id') or '').strip() == leg_id and (r.get('name') or '').strip():
                    k = f'{leg_id}|{r["name"]}'
                    recs.append({'file': 'virtual', 'kind': 'delete', 'key': _prov(k),
                                 'old': {c: str(r.get(c, '') or '') for c in lk.VIRTUAL_COLUMNS}})
    return dumps(recs if len(recs) > 1 else recs[0])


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


# ------------------------------------------------------------------ Rooms (the Mac's Rooms tab, 7 Dec 2026)
def has(file: str) -> bool:
    """Whether the Mac's sync code knows this file yet (virtual people and flag rules came with its 7 Dec update)."""
    return file in legsync.FILES


def _prunable_rooms():
    """Orphaned (deleted-leg) and non-overnight room data, works with both current and older logkit."""
    if hasattr(LOG, 'prunable_rooms'):
        return LOG.prunable_rooms()
    by_id = {l.leg_id: l for l in LOG.legs}
    rooms_by, skips_by, virt_by = {}, {}, {}
    for r in LOG.rooms:
        if r.people or r.note:
            rooms_by.setdefault(r.leg_id, []).append(r)
    for r in getattr(LOG, 'room_skips', []):
        lid = (r.get('leg_id') or '').strip()
        if lid and lid not in skips_by:
            skips_by[lid] = (r.get('reason') or '').strip()
    for r in LOG.virtual:
        lid, name = (r.get('leg_id') or '').strip(), (r.get('name') or '').strip()
        if lid and name and lid not in by_id:
            virt_by.setdefault(lid, [])
            if name not in virt_by[lid]:
                virt_by[lid].append(name)
    out = []
    for lid in sorted(lid for lid in (set(rooms_by) | set(skips_by) | set(virt_by)) if lid not in by_id):
        out.append({'leg_id': lid, 'reason': 'deleted', 'leg': None,
                    'rooms': sorted(rooms_by.get(lid, []), key=lambda x: (x.car, x.room)),
                    'skipped': lid in skips_by, 'skip_reason': skips_by.get(lid, ''), 'virtual': virt_by.get(lid, [])})
    for l in LOG.legs:
        if LOG.is_overnight(l):
            continue
        if l.leg_id in rooms_by or l.leg_id in skips_by:
            out.append({'leg_id': l.leg_id, 'reason': 'non_overnight', 'leg': l,
                        'rooms': sorted(rooms_by.get(l.leg_id, []), key=lambda x: (x.car, x.room)),
                        'skipped': l.leg_id in skips_by, 'skip_reason': skips_by.get(l.leg_id, ''), 'virtual': []})
    return out


def room_periods() -> str:
    if hasattr(LOG, 'room_legs'):
        return dumps([{'key': k, 'label': lab} for k, lab in LOG.room_periods()])
    has_rooms = {r.leg_id for r in LOG.rooms if r.people or r.note}
    seen = {}
    for l in LOG.legs:
        if not LOG.is_overnight(l) and l.leg_id not in has_rooms:
            continue
        try:
            k, lbl = LOG.tracker_period_for_date(lk.parse_date(l.date))
            seen.setdefault(k, lbl)
        except Exception:
            pass
    return dumps([{'key': k, 'label': lab} for k, lab in seen.items()])


def room_legs(period: str = '') -> str:
    if hasattr(LOG, 'room_legs'):
        legs = LOG.room_legs(period or None)
    else:
        has_rooms = {r.leg_id for r in LOG.rooms if r.people or r.note}
        legs = []
        for l in LOG.legs:
            if not LOG.is_overnight(l) and l.leg_id not in has_rooms:
                continue
            if period:
                try:
                    if not LOG.date_in_period(lk.parse_date(l.date), period):
                        continue
                except Exception:
                    continue
            legs.append(l)
    out = []
    for l in legs:
        chk = LOG.room_check(l)
        out.append({'id': l.leg_id, 'date': l.date, 'service': l.service, 'from': l.o.name, 'to': l.d.name,
                    'cars': ' '.join(LOG.car_name(c) for c in LOG.cars_of(l)), 'aboard': len(LOG.aboard(l)),
                    'unassigned': len(chk['unassigned']), 'new': l.leg_id in TENT,
                    'overnight': LOG.is_overnight(l),
                    'errors': sum(1 for i in chk['issues'] if i['level'] == 'error'),
                    'warns': sum(1 for i in chk['issues'] if i['level'] == 'warn'),
                    'rooms': len(LOG.rooms_for_leg(l.leg_id))})
    return dumps(out)


def room_orphans() -> str:
    """Prunable room assignments: deleted legs and non-overnight legs that still have rooms or skip flags."""
    out = []
    for it in _prunable_rooms():
        leg = it.get('leg')
        out.append({
            'id': it['leg_id'],
            'reason': it['reason'],
            'label': f'{leg.date} · {leg.o.name} → {leg.d.name}' if leg is not None else '',
            'rooms': [{'car': r.car, 'car_name': LOG.car_name(r.car), 'room': r.room,
                       'people': list(r.people), 'note': r.note} for r in it['rooms']],
            'skipped': bool(it.get('skipped')),
            'virtual': list(it.get('virtual') or []),
        })
    return dumps(out)


def room_strays(leg_id: str = '') -> str:
    """Rooms and people that aren't on their leg (one leg, or all), for the clean-up; [] until the Mac's code has it."""
    if not hasattr(LOG, 'clean_rooms'):
        return '[]'
    out = []
    for s in LOG.room_strays([leg_id] if leg_id else None):
        virt = set(LOG.virtual_people(s['leg_id']))
        out.append({'id': s['leg_id'],
                    'rooms': [{**r, 'car_name': LOG.car_name(r['car']), 'virtual': sum(1 for p in r['people'] if p in virt)}
                              for r in s['rooms']],
                    'people': [{**p, 'car_name': LOG.car_name(p['car'])} for p in s['people']]})
    return dumps(out)


def room_plan(leg_id: str) -> str:
    """Everything the Rooms tab shows for one leg: each car's rooms in order with who is in them, who still needs a
    room, the problems, extra (virtual) people, and the legs it can copy rooms from."""
    l = LOG.leg(leg_id)
    chk = LOG.room_check(l)
    assigned = LOG.rooms_for_leg(leg_id)
    shut = LOG.off_limits(leg_id) if hasattr(LOG, 'set_off_limits') else {}
    cars = []
    for code in LOG.cars_of(l):
        rooms = []
        for r in (LOG.car_rooms(code, l) if hasattr(LOG, 'car_layout') else LOG.car_rooms(code)):   # as the car was then
            a = assigned.get((code, r['room']))
            rooms.append({'room': r['room'], 'kind': LOG.room_kind(r) if hasattr(LOG, 'room_kind') else r['kind'],
                          'berth': r.get('berth', ''), 'capacity': r['capacity'], 'people': a.people if a else [], 'note': a.note if a and (code, r['room']) not in shut else '',
                          'off': shut.get((code, r['room']))})
        known = {r['room'] for r in rooms}
        for (c, rm), a in sorted(assigned.items()):
            if c == code and rm not in known:
                rooms.append({'room': rm, 'kind': '(not on the plan)', 'capacity': 0, 'people': a.people, 'note': a.note})
        cars.append({'code': code, 'name': LOG.car_name(code), 'rooms': rooms,
                     'layout': LOG.layout_text(code, l) if hasattr(LOG, 'car_layout') else ''})
    beds = LOG.berth_habits(leg_id) if hasattr(LOG, 'berth_habits') else {}      # lengthwise, widthwise, upper, lower
    by_name = lambda names: sorted(names, key=LOG.name_key) if hasattr(LOG, 'name_key') else names
    prev = LOG.previous_room_leg(l)
    lab = lambda x: f'{_no(x)} · {x.date} · {x.o.name} → {x.d.name}'
    return dumps({'id': leg_id, 'label': lab(l), 'service': l.service, 'new': leg_id in TENT,
                  'overnight': LOG.is_overnight(l),
                  'parts': {n: LOG.part_word(l, n) for n in LOG.parts(l)} if hasattr(LOG, 'part_word') else {},
                  'people': LOG.people(l), 'virtual': by_name(LOG.virtual_people(leg_id)),
                  'aboard': [p for p in LOG.rooming_order(l) if p in set(LOG.aboard(l))] if hasattr(LOG, 'rooming_order')
                  else LOG.aboard(l), 'unassigned': by_name(chk['unassigned']), 'awake': by_name(chk['awake']) if 'awake' in chk else None, 'issues': chk['issues'],
                  'assigned': {p: [c, rm] for p, (c, rm) in chk['assigned'].items()}, 'cars': cars,
                  'previous': {'id': prev.leg_id, 'label': lab(prev),
                               'left_out': LOG.room_copy_left_out(prev.leg_id, leg_id)} if prev else None,
                  'sources': [{'id': x.leg_id, 'label': lab(x), 'rooms': len(LOG.rooms_for_leg(x.leg_id))}
                              for x in LOG.room_source_legs(l)[:15]],
                  'beds': {p: {'text': LOG.berth_text(beds[p]), 'word': LOG.berth_word(beds[p])}
                           for p in LOG.aboard(l) if p in beds},
                  'can_virtual': has('virtual'), 'can_shut': hasattr(LOG, 'set_off_limits')})


def off_near(leg_id: str, rooms_json: str) -> str:
    """The overnight legs in a row around this one that have a car of these rooms ([[car, room]]): up to 15 each way."""
    legs = LOG.adjoining_room_legs(leg_id, {c for c, _r in json.loads(rooms_json)} or None)
    i = next(n for n, l in enumerate(legs) if l.leg_id == leg_id)
    return dumps([{'id': l.leg_id, 'label': f'{_no(l)} · {l.date} · {l.o.name} → {l.d.name}'}
                  for l in legs[max(0, i - 15):i + 16]])


def off_plan(leg_id: str, legs_json: str, rooms_json: str) -> str:
    """What marking these rooms off-limits on these legs comes to, before it's done."""
    ids, rooms = json.loads(legs_json), [tuple(x) for x in json.loads(rooms_json)]
    p = LOG.off_limits_plan(ids, rooms, leg_id)
    return dumps({'spots': len(p['spots']), 'legs': len({x[0] for x in p['spots']}), 'out': p['out'],
                  'closed': sum(1 for x in ids for k in rooms if k in LOG.off_limits(x))})


# ------------------------------------------------------------------ the cars on several legs at once (24 Dec 2026)
def bulk_info(ids_json: str = '[]', cars: str = '') -> str:
    """{'can', 'cars': {code: name}, 'code': the consist typed, tidied ('' while it isn't one), 'error', 'change': legs
    that would change, 'left': rooms left behind, 'left_cars'}."""
    if not hasattr(LOG, 'set_consists'):
        return dumps({'can': False})
    out = {'can': True, 'cars': LOG.config.get('cars', {}), 'code': '', 'error': '', 'change': [], 'left': 0, 'left_cars': []}
    ids = set(json.loads(ids_json))
    try:
        out['code'] = code = LOG.consist_input(cars)
    except ValueError as e:
        return dumps({**out, 'error': str(e)})
    out['change'] = [l.leg_id for l in LOG.legs if l.leg_id in ids and (l.consist or '').strip().upper() != code]
    left = LOG.consist_leftovers(ids, code)
    out.update(left=len(left), left_cars=list(dict.fromkeys(LOG.car_name(c) for _l, c, _r in left)))
    return dumps(out)


def people_info(ids_json: str = '[]', names_json: str = '[]', add: bool = True, virtual: bool = False) -> str:
    """People on several legs: {'can', 'everyone': names, 'only_virtual': those never a passenger, 'names': as the log
    writes them, 'change': {leg: names}, 'rooms': places freed, 'clash': [[name, other leg, leg]], 'empty': legs}."""
    if not hasattr(LOG, 'aboard_plan'):
        return dumps({'can': False})
    real = set(LOG.roster)
    virt = {v['name'] for v in LOG.virtual if v['name']}
    who = LOG.person_names(json.loads(names_json))
    plan = LOG.aboard_plan(json.loads(ids_json), who, bool(add), bool(virtual)) if who else []
    return dumps({'can': True, 'everyone': sorted(real | virt, key=LOG.name_key), 'only_virtual': sorted(virt - real), 'names': who,
                  'virtual': {l.leg_id: v for l in LOG.legs for v in [LOG.virtual_people(l.leg_id)] if v},
                  'change': {r['leg_id']: r['names'] for r in plan},
                  'rooms': sum(sum(p in who for p in x.people) for r in plan for x in r['rooms']),
                  'clash': [[n, x, r['leg_id']] for r in plan for n, x in r['clash']], 'empty': [r['leg_id'] for r in plan if r['empty']]})


def bulk_people(ids_json: str, names_json: str, add: bool = True, virtual: bool = False) -> str:
    """The change records that put these people on these legs, or take them off (and out of their rooms there)."""
    was = {l.leg_id: l.passengers for l in LOG.legs}
    rooms, virt = [r.row() for r in LOG.rooms], [dict(v) for v in LOG.virtual]
    used = lambda rows: {k: v for k, v in _keyed('rooms', rows).items() if v.get('occupants') or v.get('note')}
    try:
        LOG.set_aboard(json.loads(ids_json), json.loads(names_json), bool(add), bool(virtual), save=False)
        recs = [{'file': 'train_log', 'kind': 'edit', 'key': _prov(l.leg_id),
                 'fields': {'passengers': {'old': was[l.leg_id] or '', 'new': l.passengers}}}
                for l in LOG.legs if l.passengers != was[l.leg_id]]
        recs += _diff('rooms', used(rooms), used([r.row() for r in LOG.rooms]))
        recs += _diff('virtual', _keyed('virtual', virt), _keyed('virtual', LOG.virtual))
    finally:
        LOG.rooms, LOG.virtual = [lk.RoomAssignment(**r) for r in rooms], virt
        for l in LOG.legs:
            l.passengers = was[l.leg_id]
    return dumps(recs)


# ------------------------------------------------------------------ the finder (24 Dec 2026): finder.py's search and cards
def finder_css() -> str:
    """Its style, '' while the Mac's code has no finder."""
    try:
        import finder
        return finder.css()
    except ImportError:
        return ''


def finder_find(q: str = '', filt: str = '{}', o: str = '{}') -> str:
    """o: {kind, value, limit, within, recent, only, attr, badges, open (draw the filters), cards (draw the results)}."""
    import finder
    f, o = json.loads(filt), json.loads(o)
    kind = o.get('kind', 'leg')
    got = finder.search(LOG, q, f, o.get('within'))
    busy = bool(q.strip() or any(f.values()))
    return dumps({'legs': got['legs'], 'trips': got['trips'], 'busy': busy, 'filters': sum(len(v) for v in f.values()),
                  'note': finder.note_html(got, kind, q, busy) if o.get('note', True) else '',
                  'facets': finder.facets_html(LOG, f, got, only=o.get('only') or ()) if o.get('open') else '',
                  'cards': finder.results_html(LOG, q, f, kind, o.get('value') or '', o.get('limit') or 60, o.get('within'), o.get('recent') or (), got,
                                               o.get('attr') or 'data-fd', o.get('badges'), people=kind == 'scope', note=False) if o.get('cards') else ''})


def finder_toggle(filt: str, pick: str) -> str:
    import finder
    return dumps(finder.toggled(json.loads(filt), pick))


def finder_field(kind: str, value: str = '', empty: str = '') -> str:
    import finder
    return finder.field_html(LOG, kind, value or '', empty)


def bulk_run(leg_id: str) -> str:
    return dumps(LOG.same_cars_run(leg_id))


def bulk_cars(ids_json: str, cars: str, clear: bool = False) -> str:
    """The change records that give these legs one consist (and take off the rooms that leaves behind)."""
    rows = lambda: {k: v for k, v in _keyed('rooms', [r.row() for r in LOG.rooms]).items() if v.get('occupants') or v.get('note')}
    was, rooms, before = {l.leg_id: l.consist for l in LOG.legs}, list(LOG.rooms), rows()
    try:
        res = LOG.set_consists(json.loads(ids_json), cars, clear_rooms=bool(clear), save=False)
        recs = [{'file': 'train_log', 'kind': 'edit', 'key': _prov(x),
                 'fields': {'consist': {'old': was[x] or '', 'new': res['undo']['to']}}}
                for x in res['legs']]
        recs += _diff('rooms', before, rows())
    finally:
        LOG.rooms = rooms
        for l in LOG.legs:
            l.consist = was[l.leg_id]
    return dumps(recs)


def _keyed(file: str, rows) -> dict:
    return {legsync.key_of(file, r): r for r in rows}


def _diff(file: str, before: dict, after: dict) -> list:
    """Change records turning `before` into `after` (rows by key), with likely numbers back to provisional ids."""
    out = []
    keyf = legsync.KEY_FIELDS[file]
    for k, row in after.items():
        if k not in before:
            out.append({'file': file, 'kind': 'add', 'row': {c: _prov(v) if c == 'leg_id' else v for c, v in row.items()}})
        elif before[k] != row:
            fields = {c: {'old': before[k].get(c, ''), 'new': row.get(c, '')} for c in row
                      if c not in keyf and before[k].get(c, '') != row.get(c, '')}
            if fields:
                out.append({'file': file, 'kind': 'edit', 'key': _prov(k), 'fields': fields})
    for k, row in before.items():
        if k not in after:
            out.append({'file': file, 'kind': 'delete', 'key': _prov(k), 'old': row})
    return out


def rooms_change(leg_id: str, op: str, args_json: str = '{}') -> str:
    """Run one of the Rooms tab's own operations on the engine (set a room, copy from a leg, clear, prune, add or remove an
    extra person) without saving, and return the change records that do the same. ops: set {car, room, names, note},
    copy {from}, clear, clean {rooms, people, virtual}, shut {legs, rooms, on, reason}, prune ({leg_ids} or leg_id=='*' for all), add_virtual {name}, remove_virtual {name}, suggest {names (or all)}."""
    a = json.loads(args_json or '{}')
    rows_r = lambda: {k: v for k, v in _keyed('rooms', [r.row() for r in LOG.rooms]).items()
                      if (v.get('occupants') or v.get('note'))}
    rows_v = lambda: _keyed('virtual', [{c: str(v.get(c, '') or '') for c in lk.VIRTUAL_COLUMNS} for v in LOG.virtual
                                        if v.get('leg_id') and v.get('name')])
    rows_s = lambda: (_keyed('room_skips', [{'leg_id': (r.get('leg_id') or '').strip(),
                                             'reason': (r.get('reason') or '').strip()}
                                            for r in getattr(LOG, 'room_skips', []) if (r.get('leg_id') or '').strip()])
                      if has('room_skips') else {})
    before_r, before_v, before_s = rows_r(), rows_v(), rows_s()
    keep = (list(LOG.rooms), [dict(v) for v in LOG.virtual], [dict(s) for s in getattr(LOG, 'room_skips', [])])
    quiet = ('save_rooms', 'save_virtual', 'save_room_skips', 'refresh_if_changed', '_notify', 'save')
    for n in quiet:
        setattr(LOG, n, lambda *x, **k: None)
    try:
        if op == 'set':
            names = [n for n in (a.get('names') or []) if n]
            LOG.set_room(leg_id, a['car'], a['room'], names, save=False)
            for r in LOG.rooms:
                if r.leg_id == leg_id and r.car == a['car'] and r.room == a['room']:
                    r.note = (a.get('note') or '').strip()
                    break
            else:
                if (a.get('note') or '').strip():
                    LOG.rooms.append(lk.RoomAssignment(leg_id, a['car'], a['room'], '', a['note'].strip()))
        elif op == 'copy':
            LOG.copy_rooms(a['from'], leg_id)
        elif op == 'clear':
            LOG.clear_rooms(leg_id)
        elif op == 'clean':              # rooms / people: true for all, or a list (car code, [car, room]; names)
            pick = lambda v: v if v is True else {tuple(x) if isinstance(x, list) else x for x in (v or [])}
            LOG.clean_rooms(None if leg_id == '*' else [leg_id], rooms=pick(a.get('rooms')), people=pick(a.get('people')),
                            drop_virtual=bool(a.get('virtual')), save=False)
        elif op == 'shut':               # off-limits rooms: legs [ids], rooms [[car, room]], on, reason
            LOG.set_off_limits(a['legs'], [tuple(x) for x in a['rooms']], bool(a.get('on')), a.get('reason') or '',
                               from_leg=leg_id if a.get('on') else '', save=False)
        elif op == 'prune':
            want = None if (leg_id == '*' or not leg_id) else set(a.get('leg_ids') or [leg_id])
            targets = [it for it in _prunable_rooms() if want is None or it['leg_id'] in want]
            all_ids = {t['leg_id'] for t in targets}
            del_ids = {t['leg_id'] for t in targets if t['reason'] == 'deleted'}
            LOG.rooms = [r for r in LOG.rooms if r.leg_id not in all_ids]
            if hasattr(LOG, 'room_skips'):
                LOG.room_skips = [r for r in LOG.room_skips if (r.get('leg_id') or '').strip() not in all_ids]
            if del_ids:
                LOG.virtual = [r for r in LOG.virtual if (r.get('leg_id') or '').strip() not in del_ids]
        elif op == 'add_virtual':
            LOG.add_virtual(leg_id, a['name'], save=False)
        elif op == 'remove_virtual':
            LOG.remove_virtual(leg_id, a['name'])
        elif op == 'suggest':
            _lend_usual_rooms()
            LOG.apply_room_suggestions(leg_id, a.get('names') or None, save=False)
        else:
            raise ValueError(f'unknown rooms operation {op!r}')
        recs = _diff('rooms', before_r, rows_r())
        if has('room_skips'):
            recs += _diff('room_skips', before_s, rows_s())
        if has('virtual'):
            recs += _diff('virtual', before_v, rows_v())
    finally:
        for n in quiet:
            LOG.__dict__.pop(n, None)
        LOG.rooms, LOG.virtual = keep[0], keep[1]
        if hasattr(LOG, 'room_skips'):
            LOG.room_skips = keep[2]
    return dumps(recs)


# ------------------------------------------------------------------ Fallen flags (the Mac's Fallen Flags studio)
def ff_status() -> str:
    r = MAP.flag_mileage(LOG.legs, fill=True)
    return dumps({'total': r['total'], 'identified': r['identified'], 'can_edit': has('flags')})


def _ff_title(x) -> str:
    return (x.get('line') or '(no name)').title() if x.get('line') != '(UNNAMED)' else '(no name)'


def ff_sections() -> str:
    """Track the log has used whose c. 1950 owner isn't known yet, biggest first (a few seconds)."""
    if FF['secs'] is None:
        FF['secs'] = MAP.flag_sections()
    names = logmap.FLAG_NAMES
    out = []
    for x in FF['secs']:
        a = {c for e, c, _ in x['neighbours'] if e == 0}
        b = {c for e, c, _ in x['neighbours'] if e == 1}
        out.append({'key': x['key'], 'title': _ff_title(x), 'line': x['line'], 'owner': x['owner'], 'today': x['today'],
                    'log_miles': x['log_miles'], 'track_miles': x['track_miles'], 'legs': x['legs'],
                    'ends': [[e[2], [names.get(c, c) + (f' ({ln})' if ln else '') for en, c, ln in x['neighbours']
                                     if en == i]] for i, e in enumerate(x['ends'])],
                    'guess': next(iter(a)) if len(a) == 1 and a == b else ''})
    return dumps(out)


def ff_rules(q: str = '') -> str:
    names = logmap.FLAG_NAMES
    words = [w for w in (q or '').lower().split() if w]
    out = []
    for r in MAP.flag_rules():
        row = {'i': r['i'], 'line': r['line'], 'owner': r['owner'], 'where': r['where'], 'flag': r['flag'],
               'flag_name': names.get(r['flag'], r['flag']), 'certainty': r['certainty'], 'note': r['note'],
               'kind': r['kind'], 'log_miles': r.get('log_miles', 0), 'track_miles': r.get('track_miles', 0)}
        hay = ' '.join(str(v) for v in row.values()).lower()
        if all(w in hay for w in words):
            out.append(row)
    return dumps(out)


def ff_codes() -> str:
    names = logmap.FLAG_NAMES
    codes = sorted(set(MAP.flag_codes_in_use()) | set(names), key=lambda c: names.get(c, c).lower())
    return dumps([{'code': c, 'name': names.get(c, c)} for c in codes])


def _ff_find(key: str):
    if key.startswith('rule:'):
        i = int(key[5:])
        rule = next((r for r in MAP.flag_rules() if r['i'] == i), None)
        return (MAP.rule_section(rule) if rule else None), rule
    if FF['secs'] is None:
        FF['secs'] = MAP.flag_sections()
    return next((x for x in FF['secs'] if x['key'] == key), None), None


def ff_map(key: str) -> str:
    """The Fallen Flags map of a section or a rule: it in red, the network around coloured by fallen flag."""
    x, rule = _ff_find(key)
    if not x:
        return ''
    net = MAP.load_net()
    extra = [{'lines': [list(net.geom(e)) for e in x['edges']], 'line': [], 'colour': '#E8112D', 'width': 4.0,
              'tip': f'{_ff_title(x)} · {x.get("today", "")}'}]
    x0, y0, x1, y1 = x['box']
    r = max(logmap._hav(x0, y0, x1, y1) * 0.6, 2.5)
    view = logmap.region_view((y0 + y1) / 2, (x0 + x1) / 2, r, hmap=560, width=720)
    pins = [(e[0], e[1], e[2]) for e in x.get('ends') or []]
    return MAP.svg(None, view=view, width=720, extra=extra, network={'mode': 'flag', 'legs': False}, pins=pins,
                   title=_ff_title(x), subtitle=f'Today: {x.get("today", "")}')


def ff_reach(key: str, whole: bool = False) -> str:
    x, rule = _ff_find(key)
    return dumps(MAP.rule_reach(x, whole_line=bool(whole)) if x and not rule else None)


def _rules_now() -> list:
    import os
    return lk._read_csv(os.path.join(MAP.dir, 'fallen_flags.csv'), legsync.FALLEN_FLAG_COLUMNS)


def ff_assign(key: str, flag: str, certainty: str = 'likely', note: str = '', whole: bool = False) -> str:
    """The change record for "say whose it was" on a section: the rule the studio would append."""
    x, rule = _ff_find(key)
    if not x or rule:
        return 'null'
    from datetime import date as _d
    row = {'line': x['line'] or '(UNNAMED)', 'owner': x['owner'],
           'where': '' if (whole and x['line'] and not x.get('seed')) else MAP.section_where(x),
           'flag': (flag or '').strip(), 'certainty': certainty or 'likely',
           'note': (note or '').strip() or f'Fallen Flags Studio {_d.today().isoformat()} (Lite)'}
    cur = _keyed('flags', _rules_now())
    k = legsync.key_of('flags', row)
    if k in cur:
        return dumps(_diff('flags', {k: cur[k]}, {k: {**cur[k], **{c: row[c] for c in ('flag', 'certainty', 'note')}}}) or None)
    return dumps([{'file': 'flags', 'kind': 'add', 'row': row}])


def ff_edit(i: int, flag: str = '', certainty: str = '', note: str = '', delete: bool = False) -> str:
    rows = _rules_now()
    if not 0 <= int(i) < len(rows):
        return 'null'
    old = rows[int(i)]
    k = legsync.key_of('flags', old)
    if delete:
        return dumps([{'file': 'flags', 'kind': 'delete', 'key': k, 'old': old}])
    new = {**old, 'flag': (flag or old['flag']).strip(), 'certainty': certainty or old['certainty'], 'note': note}
    return dumps(_diff('flags', {k: old}, {k: new}) or None)


# ------------------------------------------------------------------ quick typing (7 Dec 2026)
def type_index() -> str:
    """What the page's quick-type fields search: places (Amtrak codes like NCR, station names, every place the log
    has used, yards, commuter stations, saved places), services, people. Each item: [value, label, keys, uses]."""
    import csv
    import os
    from collections import Counter
    used = Counter()
    for l in LOG.legs:
        used[l.o.name] += 1
        used[l.d.name] += 1
    places = {}

    def add(value, label='', keys=(), n=0):
        value = (value or '').strip()
        if not value:
            return
        it = places.setdefault(value, [value, label or value, set(), 0])
        it[2].update(k for k in keys if k)
        it[3] = max(it[3], n, used.get(value, 0))
    for s in LOG.busiest_stations() if hasattr(LOG, 'busiest_stations') else lk._STATIONS:
        city, st, code = (s.get('city') or '').strip(), (s.get('state') or '').strip(), (s.get('code') or '').strip()
        if city and st:
            v = lk.station_label(s) if hasattr(lk, 'station_label') else f'{city}, {st}'      # NWK is 'Newark, NJ', EWR isn't
            add(v, f'{v} · {s.get("station") or ""} ({code})' if code else v, (code, s.get('station'), city))
    for v in LOG.stations():
        add(v)
    for fn in ('commuter_stations.csv', 'yard_names.csv'):
        p = os.path.join(MAP.dir, fn)
        if os.path.exists(p):
            with open(p, encoding='utf-8') as f:
                for r in csv.DictReader(f):
                    v = (r.get('type_this') or '').strip()
                    if v:
                        add(v, v + (' · yard' if fn.startswith('yard') else ''), ())
    for k in MAP.places:
        add(k)
    svc = Counter(l.service for l in LOG.legs if l.service)
    ppl = Counter(p for l in LOG.legs for p in LOG.people(l))
    return dumps({'places': [[v, lab, sorted(keys), n] for v, lab, keys, n in places.values()],
                  'services': [[s_, s_, [], n] for s_, n in svc.most_common()] +
                              [[s_, s_, [], 0] for s_ in LOG.services() if s_ not in svc],
                  'people': [[p, p, [], ppl.get(p, 0)] for p in LOG.roster]})


# ------------------------------------------------------------------ more of the Mac, read-only (7 Dec 2026)
def problems() -> str:
    active, accepted = LOG.issues()
    seen = {(i.get('leg', ''), i.get('message', '')) for i in active + accepted}
    for it in _prunable_rooms():
        lid = it['leg_id']
        if it['reason'] == 'deleted':
            bits = []
            rms = it['rooms']
            if rms:
                by_car = {}
                for r in rms:
                    by_car.setdefault(r.car, []).append(r.room)
                spots = '; '.join(f'{LOG.car_name(c)} {", ".join(rs)}' for c, rs in by_car.items())
                bits.append(f'{len(rms)} room assignment{"" if len(rms) == 1 else "s"} ({spots})')
            if it.get('skipped'):
                bits.append('a no-rooms-needed flag')
            virt = it.get('virtual') or []
            if virt:
                bits.append(f'{len(virt)} virtual {"person" if len(virt) == 1 else "people"}')
            msg = f'Rooms: {" and ".join(bits)} belong to deleted leg {lid}.'
        elif it['rooms']:
            msg = 'Rooms: This leg is not overnight, but it has rooms assigned.'
        else:
            msg = 'Rooms: This leg is not overnight, but still has a "no rooms needed" flag.'
        if (lid, msg) in seen:
            continue
        entry = {'level': 'warn', 'leg': lid, 'message': msg, 'fix': '', 'field': '', 'action': 'prune_rooms'}
        (accepted if LOG.is_accepted(entry) else active).append(entry)
    row = lambda i: {k: i.get(k, '') for k in ('level', 'leg', 'message', 'fix', 'field', 'action')}
    return dumps({'active': [row(i) for i in active], 'accepted': [row(i) for i in accepted], 'can_accept': has('accepted')})


def rec_fix(leg_id: str, field: str, value: str) -> str:
    """A problem's suggested fix as an edit record of that one field."""
    cur = _row('train_log', leg_id) or {}
    if field not in lk.COLUMNS or cur.get(field, '') == value:
        return 'null'
    return dumps({'file': 'train_log', 'kind': 'edit', 'key': _prov(leg_id), 'fields': {field: {'old': cur.get(field, ''), 'new': value}}})


def threads_list() -> str:
    legs = {l.leg_id: l for l in LOG.legs}
    out = []
    for t in LOG.threads:
        l = legs.get(t.leg_id)
        out.append({**t.row(), 'leg_label': f'{l.o.name} → {l.d.name}' if l else ''})
    return dumps(out)


def trip(trip_id: str) -> str:
    t = next((x for x in LOG.trips() if x['id'] == trip_id), None)
    if not t:
        return 'null'
    cost = {c['leg_id']: c.get('cost') for c in costs()}
    return dumps({'id': t['id'], 'name': t.get('name') or '', 'first': t['first'].date, 'last': t['last'].date,
                  'miles': round(t['miles']), 'status': t.get('status', ''), 'scope': f'trip:{t["first"].leg_id}',
                  'people': LOG.show_manifest(t['people']) if t['people'] else '',
                  'cars': ' + '.join(LOG.car_name(c) for c in t['cars']),
                  'legs': [{'id': l.leg_id, 'date': l.date, 'service': l.service, 'from': l.o.name, 'to': l.d.name,
                            'dep': _hm(l.o.time), 'arr': _hm(l.d.time), 'miles': l.miles, 'pax': round(LOG.pax_miles(l)) if hasattr(LOG, 'pax_miles') else None,
                            'cost': cost.get(l.leg_id)} for l in t['legs']],
                  'total': sum(cost.get(l.leg_id) or 0 for l in t['legs'])})


def people_board() -> str:
    return dumps(LOG.leaderboard())


def person(name: str) -> str:
    legs = [l for l in LOG.legs if name in LOG.people(l)]
    return dumps({'name': name, 'row': next((r for r in LOG.leaderboard() if r['name'] == name), None),
                  'legs': [{'id': l.leg_id, 'date': l.date, 'service': l.service, 'from': l.o.name, 'to': l.d.name,
                            'miles': l.miles} for l in legs],
                  'threads': [{'id': t.thread_id, 'title': t.title, 'url': t.url, 'date': t.date, 'status': t.status}
                              for t in LOG.threads if name in (t.participants or '')]})


def family_svg() -> str:
    import familytree as ft
    d = ft.load(LOG)
    u = ft.universe(LOG, d)
    names = list(u)
    return ft.svg(LOG, d, u, names, ft.positions(d, ft.default_view(), names))


def cars() -> str:
    import fleetview
    out = []
    for c in LOG.car_status():
        nights = fleetview.car_nights(LOG, c['code'])
        out.append({**{k: c[k] for k in ('code', 'name', 'legs', 'miles', 'where', 'since', 'first_date')},
                    'hours': round((c.get('minutes') or 0) / 60), 'nights': len(nights),
                    'last_leg': c['last_leg'].leg_id if hasattr(c.get('last_leg'), 'leg_id') else c.get('last_leg')})
    return dumps(out)


def boards() -> str:
    return dumps({'stations': LOG.station_board(), 'routes': LOG.route_board(), 'operators': LOG.operator_board()})


def layovers() -> str:
    out = []
    for x in LOG.layovers():
        out.append({'from': x.from_leg, 'to': x.to_leg, 'where': x.location, 'minutes': x.minutes, 'counts': x.counts,
                    'credited': ', '.join(x.credited) if isinstance(x.credited, (list, tuple)) else x.credited,
                    'text': x.describe() if callable(getattr(x, 'describe', None)) else ''})
    return dumps({'layovers': out, 'board': LOG.leaderboard()})


def records() -> str:
    return dumps(LOG.records())


def hooks() -> str:
    import yearbook
    return dumps({'hooks': [{k: h.get(k) for k in ('kind_label', 'icon', 'text', 'detail', 'legs', 'dismissed')}
                            for h in yearbook.hooks(LOG)],
                  'months': [{'key': m, 'label': yearbook.month_label(m)} for m in reversed(yearbook.yearbook_months(LOG))]})


def yearbook_post(ym: str) -> str:
    import yearbook
    return yearbook.yearbook_post(LOG, ym)


def info_posts() -> str:
    import infopost
    return dumps([{'i': i, 'name': p['name'], 'group': p['group']} for i, p in enumerate(infopost.load_all(LOG))])


def info_post(i: int) -> str:
    import infopost
    return infopost.render(LOG, infopost.load_all(LOG)[int(i)])


def thread_box(itinerary_url: str = '', consist: str = '', rooms_url: str = '', date: str = '') -> str:
    import threadbox
    if hasattr(threadbox, 'leg_day'):
        html, notes = threadbox.build(LOG, itinerary_url, consist, rooms_url, date, MAP)
    else:                                       # the Mac's code from before the date (24 Dec 2026)
        html, notes = threadbox.build(LOG, itinerary_url, consist, rooms_url)
        notes = notes + (['The date counts once the thread box update is applied on the Mac and sent.'] if date else [])
    return dumps({'html': html, 'notes': notes})


def thread_box_day(consist: str = '') -> str:
    """The date a consist given as a leg starts from: the day it arrived."""
    import threadbox
    return dumps(threadbox.leg_day(LOG, consist) if hasattr(threadbox, 'leg_day') else '')


def pv_forms() -> str:
    import pvform
    return dumps([{'i': i, 'title': f['title'], 'date': f.get('date', ''), 'memo': f.get('memo', ''),
                   'pages': len(f['pages']), 'legs': [l.leg_id for pg in f['pages'] for r in pg for l in [r.get('leg')]
                                                       if hasattr(l, 'leg_id')]}
                  for i, f in enumerate(pvform.forms(LOG))])


def pv_svg(i: int, page: int = 0) -> str:
    import pvform
    return pvform.svg(pvform.forms(LOG)[int(i)], int(page))


# ------------------------------------------------------------------ warnings, short switches, info posts, post headers
def _now_str() -> str:
    from datetime import datetime as _dt
    return _dt.now().strftime('%Y-%m-%d %H:%M')


def rec_accept(leg: str, message: str, accept: bool = True) -> str:
    """Accept a warning (it stays quiet until its leg or thread changes), or take an acceptance back."""
    if not has('accepted'):
        return 'null'
    cur = next((a for a in LOG.accepted if a['leg'] == leg and a['message'] == message), None)
    if accept:
        if cur:
            return 'null'
        return dumps({'file': 'accepted', 'kind': 'add', 'row': {'leg': _prov(leg), 'message': message,
                      'signature': LOG._leg_signature(leg), 'accepted_on': _now_str()}})
    if not cur:
        return 'null'
    return dumps({'file': 'accepted', 'kind': 'delete', 'key': _prov(f'{leg}|{message}'), 'old': dict(cur)})


def _sw(r) -> dict:
    a, b = r['a'], r['b']
    lay = r.get('layover')
    return {'from_leg': a.leg_id, 'to_leg': b.leg_id, 'status': r['status'], 'from': r.get('from', ''), 'to': r.get('to', ''),
            'from_spot': r.get('from_spot', ''), 'to_spot': r.get('to_spot', ''), 'cars': ' › '.join(LOG.car_name(c) for c in r.get('cars', [])),
            'consist': r.get('consist', ''), 'date': a.arr.strftime('%m.%d.%y') if a.arr else a.date,
            'a_arr': a.arr.strftime('%H%M') if a.arr else '', 'b_dep': b.dep.strftime('%H%M') if b.dep else '',
            'next_day': bool(a.arr and b.dep and b.dep.date() > a.arr.date()), 'a_service': a.service, 'b_service': b.service,
            'gap': r.get('gap', 0), 'miles': r.get('miles', 0), 'straight': r.get('straight', 0), 'over_track': r.get('over_track'),
            'guess': r.get('guess', 0), 'minutes': r.get('minutes', 0), 'suggest_miles': r.get('suggest_miles', ''),
            'services': r.get('services', []), 'service': r.get('service', ''), 'map_via': r.get('map_via', ''),
            'counted': bool(r.get('counted')), 'credited': list(r.get('credited') or []), 'aboard': list(r.get('aboard') or []),
            'layover_min': lay.minutes if lay is not None else None, 'note': r.get('note', ''),
            'decision': dict(r['decision']) if r.get('decision') else None}


def switches() -> str:
    """The Short switches tab: Barn shuttles first (with the settings line), then each switch between two legs."""
    out = {'can_edit': has('switches') and has('barn'), 'switches': [], 'barn': [], 'barn_settings': {}}
    try:
        out['switches'] = [_sw(r) for r in MAP.short_switches()]
    except Exception as e:
        out['error'] = f'{type(e).__name__}: {e}'
    try:
        st = MAP.barn_settings()
        out['barn_settings'] = {k: st.get(k) for k in ('city', 'barn', 'min_hours', 'after_minutes', 'before_minutes')}
        for r in MAP.barn_shuttles():
            f = r['fields']
            leg = lk.Leg(leg_id='', **{k: v for k, v in f.items() if k in lk.COLUMNS and k != 'leg_id'})
            out['barn'].append({'key': r['key'], 'half': r['half'], 'status': r['status'], 'from_leg': r['a'].leg_id,
                                'to_leg': r['b'].leg_id, 'spot': r.get('spot', ''), 'gap': r.get('gap', 0),
                                'cars': ' › '.join(LOG.car_name(c) for c in r.get('cars', [])), 'consist': r.get('consist', ''),
                                'date': f.get('date', ''), 'dep': _hm(leg.o.time), 'arr': _hm(leg.d.time),
                                'miles': f.get('miles', ''), 'duration': f.get('duration', ''), 'service': f.get('service', ''),
                                'over_track': r.get('over_track'), 'leg': r['leg'].leg_id if r.get('leg') is not None else ''})
    except Exception as e:
        out['barn_error'] = f'{type(e).__name__}: {e}'
    return dumps(out)


def _switch_row(a_id: str, b_id: str):
    return next((r for r in MAP.short_switches() if r['a'].leg_id == a_id and r['b'].leg_id == b_id), None)


def rec_switch(a_id: str, b_id: str, decision: str = '', note: str = '') -> str:
    """'no_leg' (with a note), or '' to decide again."""
    cur = next((d for d in LOG.switch_decisions if (d['from_leg'], d['to_leg']) == (a_id, b_id)), None)
    if not decision:
        return dumps({'file': 'switches', 'kind': 'delete', 'key': _prov(f'{a_id}|{b_id}'), 'old': dict(cur)}) if cur else 'null'
    a, b = LOG.leg(a_id), LOG.leg(b_id)
    row = {'from_leg': _prov(a_id), 'to_leg': _prov(b_id), 'from_place': a.d.name, 'to_place': b.o.name,
           'decision': decision, 'note': (note or '').strip(), 'decided_on': _now_str()}
    recs = [{'file': 'switches', 'kind': 'delete', 'key': _prov(f'{a_id}|{b_id}'), 'old': dict(cur)}] if cur else []
    return dumps(recs + [{'file': 'switches', 'kind': 'add', 'row': row}])


def switch_leg(a_id: str, b_id: str, opts_json: str, prov: str = '') -> str:
    """The leg the Mac's "Add a leg…" makes for a short switch (LOG.switch_leg_fields), as {row, from, to, dep, arr,
    left} for the preview, and as its add record when prov is given."""
    from datetime import timedelta as _td
    o = json.loads(opts_json or '{}')
    r = _switch_row(a_id, b_id)
    if not r:
        return 'null'
    a, b = r['a'], r['b']
    names = [LOG.aliases.get(n.strip(), n.strip()) for n in re.split(r'[;\n]', o.get('people') or '') if n.strip()]
    after, dur = int(o.get('after') or 0), max(1, int(o.get('minutes') or r['minutes'] or 1))
    f = LOG.switch_leg_fields(a, b, a.arr + _td(minutes=after), dur, str(o.get('miles') or r.get('suggest_miles') or ''),
                              lk.build_manifest(LOG.order_names(names)) if names else 'EMPTY',
                              (o.get('service') or r.get('service') or '').strip(), (o.get('consist') or r.get('consist') or '').strip().upper(),
                              origin_name=(o.get('from') or '').strip(), dest_name=(o.get('to') or '').strip(),
                              map_via=(o.get('map_via') or '').strip(), hidden=bool(o.get('hidden', True)))
    row = {c: str(f.get(c, '') or '') for c in lk.COLUMNS}
    leg = lk.Leg(leg_id='X000', **{c: row[c] for c in lk.COLUMNS if c != 'leg_id'})
    if prov:
        row['leg_id'] = prov
        return dumps([{'file': 'train_log', 'kind': 'add', 'row': row}])
    return dumps({'row': row, 'dep': _hm(leg.o.time), 'arr': _hm(leg.d.time), 'left': r['gap'] - after - dur})


def rec_barn(key: str, action: str, prov: str = '') -> str:
    """Barn shuttle actions as on the Mac: 'add' (the hidden leg + its row), 'no_leg', 'again' (forget the decision),
    'remove' (take the added leg out; it moves to Not needed)."""
    r = next((x for x in MAP.barn_shuttles() if x['key'] == key), None)
    cur = next((x for x in LOG.barn_rows if x['key'] == key), None)
    if r is None and cur is None:
        return 'null'
    base = {'key': key, 'from_leg': r['a'].leg_id if r else cur['from_leg'], 'to_leg': r['b'].leg_id if r else cur['to_leg'],
            'half': r['half'] if r else cur['half'], 'cars': r.get('consist', '') if r else cur['cars'], 'decided_on': _now_str()}
    base = {k: _prov(v) if k in ('key', 'from_leg', 'to_leg') else v for k, v in base.items()}
    recs = [{'file': 'barn', 'kind': 'delete', 'key': _prov(key), 'old': dict(cur)}] if cur else []
    if action == 'add' and r is not None:
        leg = {c: str(r['fields'].get(c, '') or '') for c in lk.COLUMNS}
        leg['leg_id'] = prov
        recs = [{'file': 'train_log', 'kind': 'add', 'row': leg}] + recs + \
               [{'file': 'barn', 'kind': 'add', 'row': {**base, 'status': 'added', 'leg_id': prov}}]
    elif action == 'no_leg':
        recs += [{'file': 'barn', 'kind': 'add', 'row': {**base, 'status': 'no_leg', 'leg_id': ''}}]
    elif action == 'remove':
        lid = cur.get('leg_id') if cur else ''
        if lid and _row('train_log', lid):
            recs = [{'file': 'train_log', 'kind': 'delete', 'key': _prov(lid), 'old': _row('train_log', lid)}] + recs
        recs += [{'file': 'barn', 'kind': 'add', 'row': {**base, 'status': 'no_leg', 'leg_id': ''}}]
    return dumps(recs)


def info_data() -> str:
    import infopost
    return dumps({'posts': infopost.load_all(LOG), 'kinds': infopost.KINDS, 'can_edit': has('info'),
                  'cars': [{'code': c, 'name': LOG.car_name(c)} for c in LOG.car_tracks().keys()]})


def info_blank(kind: str = 'section', label: str = '') -> str:
    import infopost
    if kind == 'post':
        p = infopost.blank(label or 'New post')
        import hashlib
        import time as _t
        p['id'] = hashlib.md5(f'{_t.time()}|{label}'.encode()).hexdigest()[:8]
        p['out'] = f'info_post_{re.sub(r"[^a-z0-9]+", "_", (label or "new post").lower()).strip("_")}_dohtml.txt'
        return dumps(p)
    return dumps(infopost.blank_section(label or 'New section', kind if kind in infopost.KINDS else 'text'))


def info_render(post_json: str) -> str:
    """The post's [dohtml] as it would be written, from the post being edited (nothing is saved)."""
    import infopost
    return infopost.render(LOG, json.loads(post_json))


def rec_info(post_json: str, delete: bool = False) -> str:
    """An info post saved from the editor: an add (new id), an edit of the fields that changed, or a delete."""
    import infopost
    new = json.loads(post_json)
    cur = next((p for p in infopost.load_all(LOG) if p['id'] == new.get('id')), None)
    if delete:
        return dumps({'file': 'info', 'kind': 'delete', 'key': new['id'], 'old': cur}) if cur else 'null'
    if cur is None:
        return dumps({'file': 'info', 'kind': 'add', 'row': new})
    fields = {k: {'old': cur.get(k), 'new': v} for k, v in new.items() if k != 'id' and cur.get(k) != v}
    return dumps({'file': 'info', 'kind': 'edit', 'key': new['id'], 'fields': fields}) if fields else 'null'


def header_setup() -> str:
    lo = _locos()
    loco_list = [[k, lo.LOCOS[k]['name']] for k in lo.LOCO_ORDER] if lo else []
    trips_all = LOG.trips()
    trip_of = {l.leg_id: (t['id'], t.get('name') or '') for t in trips_all for l in t['legs']}
    legs_pick = []
    for i, l in enumerate(reversed(LOG.legs)):
        code = LOG.consist_code(l)
        o_c = l.o.name.split(',')[0].strip()
        d_c = l.d.name.split(',')[0].strip()
        short_id = _no(l)
        old_id = '' if hasattr(LOG, 'no') else getattr(l, 'l_old', '') or ''
        tid, tname = trip_of.get(l.leg_id, ('', ''))
        lbl = f'{short_id} · {l.date} · {l.service} · {o_c} → {d_c}' + (f' [{code}]' if code else '')
        keys = [k for k in ('' if hasattr(LOG, 'no') else l.leg_id, short_id, old_id, l.date, l.service, o_c, d_c,
                            l.o.name, l.d.name, code, tid, tname) if k]
        legs_pick.append([l.leg_id, lbl, keys, len(LOG.legs) - i])
    recent_trips = [
        {'id': t['id'], 'name': t.get('name') or '',
         'label': f"{t['id']} · {t['name']}" if t.get('name') else t['id'],
         'legs': [l.leg_id for l in t['legs']]}
        for t in reversed(trips_all[-6:])
    ]
    return dumps({'people': [r['name'] for r in LOG.leaderboard()], 'layouts': logmap.HEADER_LAYOUTS,
                  'themes': logmap.HEADER_THEME_NAMES, 'group_themes': list(logmap.HEADER_GROUP_THEMES),
                  'consist_aspects': getattr(logmap, 'HEADER_CONSIST_ASPECTS',
                                             {'banner': 'Banner (sleek)', '3to1': '3:1 header'}),
                  'modes': {k: v for k, v in logmap.MAP_MODES.items()}, 'portraits': sorted(_portraits()),
                  'locos': loco_list, 'legs_pick': legs_pick, 'recent_trips': recent_trips,
                  'has_consist_embed': hasattr(MAP, 'consist_header_svg')})


def _portraits() -> dict:
    import os
    p = f'{ROOT}/portraits/index.json'
    if not os.path.exists(p):
        return {}
    with open(p, encoding='utf-8') as f:
        return json.load(f)


def _portrait_uri(name: str):
    import base64
    import os
    fn = _portraits().get(name)
    if not fn or not os.path.exists(f'{ROOT}/portraits/{fn}'):
        return None
    with open(f'{ROOT}/portraits/{fn}', 'rb') as f:
        return 'data:image/jpeg;base64,' + base64.b64encode(f.read()).decode()


def _consist_local_uri(code: str):
    import base64
    import os
    import struct
    if not code:
        return None, 0, 0
    for rel in (f'consists/{code}.png', f'Cars GFX/_Consists/cropped/{code}.png', f'Cars GFX/_Consists/web/{code}.png'):
        p = f'{ROOT}/{rel}'
        if os.path.isfile(p):
            with open(p, 'rb') as f:
                data = f.read()
            w, h = (0, 0)
            if len(data) >= 24 and data[:8] == b'\x89PNG\r\n\x1a\n':
                w, h = struct.unpack('>II', data[16:24])
            return 'data:image/png;base64,' + base64.b64encode(data).decode('ascii'), int(w), int(h)
    return None, 0, 0


def _header_consist_spec(leg_id: str, loco_override: str = '', fb: dict = None,
                         loco2_override: str = '', double_head=None,
                         freight_type: str = '', manifest_seed: int = 0,
                         intermodal_priority=None):
    """Build consist spec dict for Post headers (uses locos.header_consist_spec when available, else compatible fallback)."""
    leg = None
    if leg_id:
        try:
            leg = LOG.leg(leg_id)
        except Exception:
            leg = None
    if leg is None:
        return None
    lo = _locos()
    fb = fb or {}
    code = LOG.consist_code(leg)
    fb_ok = bool(fb.get('uri')) and (not fb.get('code') or fb.get('code') == code)
    fb_uri = fb.get('uri', '') if fb_ok else ''
    fb_w = int(fb.get('w') or 0) if fb_ok else 0
    fb_h = int(fb.get('h') or 0) if fb_ok else 0
    if lo and hasattr(lo, 'header_consist_spec'):
        try:
            return lo.header_consist_spec(LOG, leg, loco_override=loco_override or '',
                                          fallback_uri=fb_uri, fallback_w=fb_w, fallback_h=fb_h,
                                          loco2_override=loco2_override or '',
                                          double_head=None if double_head is None else bool(double_head),
                                          freight_type=freight_type or '', manifest_seed=int(manifest_seed or 0),
                                          intermodal_priority=None if intermodal_priority is None else bool(intermodal_priority))
        except TypeError:
            try:
                return lo.header_consist_spec(LOG, leg, loco_override=loco_override or '',
                                              fallback_uri=fb_uri, fallback_w=fb_w, fallback_h=fb_h,
                                              loco2_override=loco2_override or '',
                                              double_head=None if double_head is None else bool(double_head),
                                              freight_type=freight_type or '', manifest_seed=int(manifest_seed or 0))
            except TypeError:
                return lo.header_consist_spec(LOG, leg, loco_override=loco_override or '',
                                              fallback_uri=fb_uri, fallback_w=fb_w, fallback_h=fb_h)
    # Fallback when studio/locos.py predates header_consist_spec
    cars = [LOG.car_name(c) for c in LOG.cars_of(leg)]
    ov = (loco_override or '').strip()
    omit, loco_id, loco_name, loco_short, l_w, l_svg = True, 'none', 'No locomotive', 'No loco', 0, ''
    if lo:
        ov_norm = getattr(lo, 'LOCO_ALIASES', {}).get(ov, ov)
        if ov == 'none':
            omit, loco_id, loco_name, loco_short = True, 'none', 'No locomotive', 'Coaches only'
        elif ov_norm in lo.LOCOS:
            m = lo.LOCOS[ov_norm]
            omit, loco_id, loco_name, loco_short, l_w = False, ov_norm, m['name'], m['short'], int(m['width'])
            l_svg = lo.loco_svg(loco_id)
        else:
            p = lo.pick_loco(LOG, leg)
            omit = bool(p.get('omit') or p.get('id') == 'none')
            if not omit:
                loco_id, loco_name, loco_short, l_w = p['id'], p['name'], p['short'], int(p['width'])
                l_svg = lo.loco_svg(loco_id)
            else:
                loco_name = 'Trackmobile (no loco)' if p.get('auto') else 'No locomotive'
    c_uri, c_w, c_h = _consist_local_uri(code)
    if not c_uri and fb_uri:
        c_uri, c_w, c_h = fb_uri, fb_w, fb_h
    c_url = LOG.car_image_url(code) if code and hasattr(LOG, 'car_image_url') else ''
    return {'leg_id': leg.leg_id, 'date': leg.date, 'service': (leg.service or '').strip(),
            'origin': leg.o.name, 'dest': leg.d.name, 'miles': leg.miles, 'code': code, 'cars': cars,
            'loco_id': loco_id, 'loco_name': loco_name, 'loco_short': loco_short, 'omit': omit,
            'c_uri': c_uri or '', 'c_w': int(c_w or 0), 'c_h': int(c_h or 0), 'c_url': c_url or '',
            'l_svg': l_svg, 'l_w': l_w, 'l_h': 96}


def _fallback_consist_header_svg(spec: dict, theme: str = 'offwhite', width: int = 900,
                                 aspect: str = 'banner', show_details: bool = True, show_caption: bool = True) -> str:
    """Standalone off-white consist header fallback used if studio/logmap.py has not yet received consist_header_svg."""
    W = int(width)
    T = logmap.HEADER_THEMES.get(theme) or logmap.HEADER_THEMES['offwhite']
    esc = lambda t: str(t).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;')
    is_3to1 = (aspect == '3to1')
    pad_x = round(0.03 * W)
    avail_w = W - 2 * pad_x
    if not spec:
        H = W // 3 if is_3to1 else max(110, round(0.16 * W))
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
                f'font-family="Helvetica Neue, Helvetica, Arial, sans-serif"><rect width="{W}" height="{H}" fill="{T["bg"]}"/>'
                f'<text x="{W / 2:.1f}" y="{H / 2 + 6:.1f}" font-size="22" font-weight="700" text-anchor="middle" '
                f'fill="{T["faint"]}">Pick a leg to render its consist</text></svg>')
    leg_obj = None
    try:
        leg_obj = LOG.leg(spec['leg_id'])
    except Exception:
        pass
    date_str = logmap.header_dates([leg_obj]) if leg_obj is not None else spec.get('date', '')
    o_n, d_n = (spec.get('origin') or '').split(',')[0].strip(), (spec.get('dest') or '').split(',')[0].strip()
    mi = lk._num(spec.get('miles'))
    route_str = f'{o_n} → {d_n}' + (f' · {mi:,.0f} mi' if mi else '') if (o_n and d_n) else ''
    top_lines = []
    if show_details:
        title = f'{date_str}  ·  {spec.get("service", "")}' if (date_str and spec.get('service')) else (date_str or spec.get('service') or spec['leg_id'])
        top_lines.append((title, round((0.029 if is_3to1 else 0.025) * W, 1), True, 'ink'))
        if route_str:
            top_lines.append((route_str, round((0.0185 if is_3to1 else 0.0165) * W, 1), False, 'soft'))
    cap_text = ''
    if show_caption:
        cars_str = ' · '.join(spec.get('cars') or []) or spec.get('code', '')
        ln = spec.get('loco_name', '')
        cap_text = f'{cars_str}   —   {ln}' if (cars_str and ln and not spec.get('omit')) else (cars_str or ln)
    c_uri, c_w, c_h = spec.get('c_uri', ''), int(spec.get('c_w') or 0), int(spec.get('c_h') or 0)
    cw96 = (c_w * 96.0 / c_h) if (c_uri and c_w > 0 and c_h > 0) else (max(1, len(spec.get('code', ''))) * 535.0 if c_uri else 0.0)
    lw96 = float(spec.get('l_w') or 0) if (spec.get('l_svg') and not spec.get('omit')) else 0.0
    ov96 = 3.0 if (cw96 > 0 and lw96 > 0) else 0.0
    tot96 = max(1.0, cw96 + lw96 - ov96)
    train_max_w = 0.70 * avail_w
    max_th = min(round((0.065 if is_3to1 else 0.052) * W, 1), 38.0)
    sc = min(train_max_w / tot96, max_th / 96.0) if (cw96 > 0 or lw96 > 0) else 0.35
    tw, th = tot96 * sc, 96.0 * sc
    top_h = sum(fs * 1.32 for _, fs, _, _ in top_lines)
    cap_fs = round((0.016 if is_3to1 else 0.0145) * W, 1)
    cap_h = cap_fs * 1.35 if cap_text else 0.0
    gap_top = round(0.022 * W) if top_lines else 0.0
    gap_bot = round(0.016 * W) if cap_text else 0.0
    content_h = top_h + gap_top + th + gap_bot + cap_h
    pad_y = round(0.026 * W)
    H = W // 3 if is_3to1 else max(int(round(content_h + 2 * pad_y)), int(round(0.11 * W)))
    y0 = max(pad_y * 0.6, (H - content_h) / 2.0)
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
         f'font-family="Helvetica Neue, Helvetica, Arial, sans-serif"><rect width="{W}" height="{H}" fill="{T["bg"]}"/>']
    yy = y0
    for t, fs, b, col in top_lines:
        bw = 'font-weight="700" ' if b else ''
        o.append(f'<text x="{W / 2:.1f}" y="{yy + fs * 0.92:.1f}" font-size="{fs:.1f}" '
                 f'{bw}text-anchor="middle" fill="{T[col]}">{esc(t)}</text>')
        yy += fs * 1.32
    yy += gap_top
    tx = pad_x + (avail_w - tw) / 2.0
    rail_y = yy + 94.2 * sc
    o.append(f'<line x1="{pad_x}" y1="{rail_y:.2f}" x2="{W - pad_x}" y2="{rail_y:.2f}" stroke="{T["edge"]}" stroke-width="1.2" opacity="0.85"/>')
    if cw96 > 0:
        o.append(f'<image href="{c_uri}" x="{tx:.2f}" y="{yy:.2f}" width="{cw96 * sc:.2f}" height="{th:.2f}" preserveAspectRatio="none"/>')
    if lw96 > 0:
        ls = spec['l_svg']
        i, j = ls.find('>'), ls.rfind('</svg>')
        inner = ls[i + 1:j] if (i != -1 and j != -1 and j > i) else ls
        o.append(f'<svg x="{tx + (cw96 - ov96) * sc:.2f}" y="{yy:.2f}" width="{lw96 * sc:.2f}" height="{th:.2f}" '
                 f'viewBox="0 0 {int(lw96)} 96" preserveAspectRatio="xMidYMid meet">{inner}</svg>')
    yy += th + gap_bot
    if cap_text:
        o.append(f'<text x="{W / 2:.1f}" y="{yy + cap_fs * 0.92:.1f}" font-size="{cap_fs:.1f}" text-anchor="middle" fill="{T["faint"]}">{esc(cap_text)}</text>')
    o.append('</svg>')
    return ''.join(o)


def header_leg_loco(leg_id: str, lead_id: str = '') -> str:
    """Auto locomotive label + consist info + double-head & freight flags for one leg in Lite Post headers."""
    leg = None
    if leg_id:
        try:
            leg = LOG.leg(leg_id)
        except Exception:
            leg = None
    if leg is None:
        return dumps({'auto_label': 'Auto (leg locomotive)', 'auto2_label': 'Auto (standard road livery)',
                      'can_double_head': False, 'is_freight': False, 'freight_type': 'manifest',
                      'code': '', 'c_url': '', 'has_local': False})
    lo = _locos()
    auto_label = 'Auto (leg locomotive)'
    auto2_label = 'Auto (standard road livery)'
    can_dh = False
    is_frt = False
    frt_type = 'manifest'
    saved_dh = False
    saved_l2 = ''
    saved_prio = False
    if lo:
        p = lo.pick_loco(LOG, leg)
        omit = bool(p.get('omit') or p.get('id') == 'none')
        auto_label = ('Auto (Trackmobile — no loco)' if omit and p.get('auto') else
                      'Auto (No locomotive)' if omit else f'Auto ({p["short"]})')
        if hasattr(lo, 'can_double_head_leg'):
            can_dh = bool(lo.can_double_head_leg(LOG, leg))
        elif hasattr(lo, 'is_special_over_500'):
            can_dh = bool(lo.is_special_over_500(LOG, leg))
        if hasattr(lo, 'is_scheduled_freight_leg'):
            is_frt = bool(lo.is_scheduled_freight_leg(LOG, leg))
        if hasattr(lo, 'freight_type_of'):
            frt_type = lo.freight_type_of(LOG, leg)
        if hasattr(lo, 'leg_consist_opts_of'):
            s_opts = lo.leg_consist_opts_of(LOG, leg)
            saved_dh = bool(s_opts.get('double_head'))
            saved_l2 = str(s_opts.get('loco2') or '')
            saved_prio = bool(s_opts.get('intermodal_priority'))
        if hasattr(lo, 'header_loco2_options'):
            auto2_label = lo.header_loco2_options(LOG, leg, lead_id or '').get('', auto2_label)
    else:
        svc = (getattr(leg, 'service', '') or '').lower()
        can_dh = bool('special' in svc and 'switch' not in svc)
    code = LOG.consist_code(leg)
    c_uri, _, _ = _consist_local_uri(code)
    c_url = LOG.car_image_url(code) if code and hasattr(LOG, 'car_image_url') else ''
    return dumps({'auto_label': auto_label, 'auto2_label': auto2_label, 'can_double_head': can_dh,
                  'saved_double_head': saved_dh, 'saved_loco2': saved_l2,
                  'saved_intermodal_priority': saved_prio,
                  'is_freight': is_frt, 'freight_type': frt_type, 'code': code, 'c_url': c_url,
                  'has_local': bool(c_uri)})


def header_legs(crew_json: str = '[]', only: bool = True) -> str:
    crew = json.loads(crew_json or '[]')
    trip_of = {l.leg_id: (t['id'], t.get('name') or '') for t in LOG.trips() for l in t['legs']}
    rows = []
    for l in reversed(LOG.legs):
        ppl = LOG.people(l)
        if only and crew and any(c not in ppl for c in crew):
            continue
        tid, tname = trip_of.get(l.leg_id, ('', ''))
        rows.append({'id': l.leg_id, 'short': _no(l), 'old': '' if hasattr(LOG, 'no') else getattr(l, 'l_old', '') or '',
                     'trip': tid, 'trip_name': tname, 'date': l.date, 'service': l.service,
                     'consist': LOG.consist_code(l),
                     'route': f'{l.o.name} → {l.d.name}', 'miles': l.miles, 'people': ', '.join(ppl)})
    return dumps(rows)


def header_latest(crew_json: str = '[]') -> str:
    crew = json.loads(crew_json or '[]')
    for need_all in (True, False):
        for t in reversed(LOG.trips()):
            ids = [l.leg_id for l in t['legs'] if not crew or (all if need_all else any)(c in LOG.people(l) for c in crew)]
            if ids:
                return dumps(ids)
    return '[]'


def scope_legs(scope: str, crew_json: str = '[]', only: bool = False) -> str:
    """The legs of a month or trip scope, to tick on the header (optionally filtered to crew)."""
    legs = MAP.legs_for(scope)
    crew = json.loads(crew_json or '[]')
    if only and crew:
        legs = [l for l in legs if all(c in LOG.people(l) for c in crew)]
    return dumps([l.leg_id for l in legs])


def header_svg(opts_json: str) -> str:
    """The Mac's post header (MAP.post_header_svg / MAP.consist_header_svg) with synced portraits & consists."""
    h = json.loads(opts_json)
    who = h.get('who', 'one')
    width = int(h.get('px', 1500)) // 2
    theme = h.get('theme', 'offwhite')
    sel = list(h.get('sel') or [])
    c_leg_id = (h.get('consist_leg') or '').strip()
    if not c_leg_id:
        c_leg_id = sel[0] if sel else (LOG.legs[-1].leg_id if LOG.legs else '')
    fb = h.get('consist_fb') or None
    c_loco2 = h.get('consist_loco2') or ''
    c_dh = h.get('consist_double_head')
    c_dh = None if c_dh is None else bool(c_dh)
    c_frt = h.get('consist_freight') or ''
    c_prio = h.get('consist_intermodal_priority')
    c_prio = None if c_prio is None else bool(c_prio)
    c_mseed = int(h.get('consist_manifest_seed') or 0)
    need_url = None
    need_mac_update = False

    if who == 'consist':
        spec = _header_consist_spec(c_leg_id, h.get('consist_loco') or '', fb=fb,
                                    loco2_override=c_loco2, double_head=c_dh,
                                    freight_type=c_frt, manifest_seed=c_mseed,
                                    intermodal_priority=c_prio)
        if spec and not (spec.get('c_uri') or spec.get('c_parts')) and spec.get('c_url'):
            need_url = {'code': spec['code'], 'url': spec['c_url']}
        asp = h.get('consist_aspect', 'banner')
        det = bool(h.get('consist_details', True))
        cap = bool(h.get('consist_caption', True))
        if hasattr(MAP, 'consist_header_svg'):
            svg = MAP.consist_header_svg(spec, theme=theme, width=width, aspect=asp, show_details=det, show_caption=cap)
            info = dict(getattr(MAP, 'last_header', {}) or {})
        else:
            svg = _fallback_consist_header_svg(spec, theme=theme, width=width, aspect=asp, show_details=det, show_caption=cap)
            info = {'legs': 1 if spec else 0, 'dates': spec['date'] if spec else '', 'layout': asp, 'aspect': 0,
                    'consist': spec['code'] if spec else '', 'loco': spec['loco_short'] if spec else '',
                    'leg_id': spec['leg_id'] if spec else ''}
        return dumps({'svg': svg,
                      'info': {k: info.get(k) for k in ('legs', 'dates', 'layout', 'aspect', 'consist', 'loco', 'leg_id')},
                      'warnings': (spec.get('warnings') or []) if spec else [],
                      'loco2_buffered': bool(spec.get('loco2_buffered')) if spec else False,
                      'missing': [], 'need_consist_url': need_url, 'need_mac_update': False})

    spec = None
    if h.get('embed_consist'):
        spec = _header_consist_spec(c_leg_id, h.get('consist_loco') or '', fb=fb,
                                    loco2_override=c_loco2, double_head=c_dh,
                                    freight_type=c_frt, manifest_seed=c_mseed,
                                    intermodal_priority=c_prio)
        if spec and not (spec.get('c_uri') or spec.get('c_parts')) and spec.get('c_url'):
            need_url = {'code': spec['code'], 'url': spec['c_url']}
    common = dict(mode=h.get('mode', 'operator'), layout=h.get('layout', 'auto'), show_name=bool(h.get('name', True)),
                  show_stats=bool(h.get('stats', True)), show_legend=bool(h.get('legend', True)),
                  credit=bool(h.get('credit', True)), theme=theme, width=width, **way(h.get('arrows')))
    if spec is not None:
        if hasattr(MAP, 'consist_header_svg'):
            common['consist'] = spec
        else:
            need_mac_update = True
    if who == 'group':
        svg = MAP.post_header_svg(sel, group=[(n, _portrait_uri(n)) for n in (h.get('group') or [])[:5]], **common)
    else:
        person = h.get('person') or None
        svg = MAP.post_header_svg(sel, person=person, portrait=_portrait_uri(person) if person else None, **common)
    info = dict(getattr(MAP, 'last_header', {}) or {})
    return dumps({'svg': svg,
                  'info': {k: info.get(k) for k in ('legs', 'dates', 'layout', 'aspect', 'consist', 'loco', 'leg_id')},
                  'warnings': (spec.get('warnings') or []) if spec else [],
                  'loco2_buffered': bool(spec.get('loco2_buffered')) if spec else False,
                  'missing': [n for n in ([h.get('person')] if who != 'group' else h.get('group') or [])
                              if n and not _portrait_uri(n)],
                  'need_consist_url': need_url, 'need_mac_update': need_mac_update})


# ------------------------------------------------------------------ Maps, as the Mac's Maps tab (7 Dec 2026)
def map_setup() -> str:
    """Colour-by modes (fallen flag included), the network regions and modes, and the railroads for "one railroad's
    reach"."""
    try:
        marks = [[m, n] for m, n in MAP.network_marks()]
    except Exception:
        marks = []
    return dumps({'arrows': bool(way(True)), 'modes': logmap.MAP_MODES, 'regions': [r[0] for r in logmap.NETWORK_REGIONS],
                  'net_modes': {'owner': 'By track owner', 'rights': "One railroad's reach", 'speed': 'By line speed',
                                'flag': 'By fallen flag'}, 'marks': marks})


def _legend_rows(scope, mode: str) -> dict:
    """What the Mac shows beside the map: every railroad on it by miles; for fallen flags the whole flag legend."""
    out = {'rows': [], 'flags': [], 'unknown': 0}
    tbl = getattr(MAP, 'last_rr_table', None) or {}
    if tbl.get('mode') in ('operator', 'owner', 'flag'):
        out['rows'] = [{'name': r.get('name'), 'code': r.get('code') or '', 'miles': r.get('miles'), 'pct': r.get('pct'),
                        'legs': r.get('legs', ''), 'colour': r.get('colour'), 'why': r.get('why') or '',
                        'owners': ' & '.join(r.get('owners') or [])} for r in tbl.get('rows') or []]
        out['head'] = {'operator': 'Operator', 'owner': 'Track owner', 'flag': 'Fallen flag (c. 1950)'}[tbl['mode']]
    if mode == 'flag':
        fm = MAP.flag_mileage(MAP.legs_for(scope) if scope else LOG.legs)
        cmap = logmap.flag_colours([x['code'] for x in fm['rows']])
        out['flags'] = [{'code': x['code'], 'name': x['name'], 'miles': x['miles'], 'colour': cmap[x['code']]} for x in fm['rows']]
        out['unknown'] = fm['total'] - fm['identified']
        out['unknown_colour'] = logmap.FLAG_UNKNOWN
    if mode in ('sun', 'parts'):                         # day / night, simple or detailed (23 Dec 2026): the cutoffs of the months shown
        legs = MAP.legs_for(scope) if scope else LOG.legs
        out['help'] = MAP.sun_help(legs) if mode == 'sun' else MAP.sun_help(legs, mode)
        out['key'] = [list(x) for x in getattr(MAP, 'last_legend', None) or []]       # the map's own key, readable on a phone
    return out


def map_draw(spec_json: str) -> str:
    """The main map. spec: scope ('all', a month, 'trip:…', 'leg:…', 'person:…'), mode (MAP_MODES), view (zoom: lon,
    lat, mpp, hmap) or none to fit, layer 'legs' or 'network' with net {mode, mark, legs}, region (a NETWORK_REGIONS
    name) or around {place, miles}. Returns {svg, title, legend, network legend, home view, error}."""
    s = json.loads(spec_json or '{}')
    scope = None if s.get('scope') in (None, '', 'all') else s['scope']
    mode = s.get('mode') if s.get('mode') in logmap.MAP_MODES else 'kind'
    view, net, title, home, err = s.get('view'), None, None, None, ''
    if s.get('layer') == 'network':
        n = s.get('net') or {}
        net = {'mode': n.get('mode') or 'owner', 'mark': n.get('mark') or 'AMTK', 'legs': bool(n.get('legs'))}
        around = s.get('around') or {}
        if around.get('place'):
            hit = MAP.steer_point(around['place'], False)
            if hit:
                where = f'{float(around.get("miles") or 25):g} mi around {around["place"]}'
                home = logmap.region_view(hit[1], hit[0], float(around.get('miles') or 25))
            else:
                err = f'Couldn\'t find "{around["place"]}" among the known places.'
        if home is None:
            r = next((r for r in logmap.NETWORK_REGIONS if r[0] == s.get('region')), logmap.NETWORK_REGIONS[0])
            where, home = r[0], logmap.region_view(r[1], r[2], r[3])
        view = view or home
        nm = MAP.mark_names().get(net['mark'], net['mark']) if net['mode'] == 'rights' else ''
        title = {'rights': f'{where} · where {nm} owns or has rights', 'speed': f'{where} · track by line speed',
                 'flag': f'{where} · track by fallen flag (solid: sure · dashed: likely · grey: guess or not known)'
                 }.get(net['mode'], f'{where} · track by owner')
    svg = MAP.svg(scope if not net or net['legs'] else None, highlight=s.get('highlight') or None, view=view, mode=mode,
                  network=net, title=title, **way(s.get('arrows')))
    out = {'svg': svg, 'home': home, 'error': err, 'zoomed': bool(s.get('view'))}
    if net and getattr(MAP, 'last_network', None):
        out['net_legend'] = [[c, t] for c, t in MAP.last_network[1]]
    elif not net:
        out['legend'] = _legend_rows(scope, mode)
    P = dict(getattr(MAP, 'last_view', {}) or {})
    out['across'] = round(3958.8 / P['s'] * P['W']) if P.get('s') else None
    return dumps(out)


# ------------------------------------------------------------------ Waypoint studio, as the Mac's (7 Dec 2026)
# The same engine calls as log_studio.WaypointStudio: rows are [{'name', 'arr', 'dep', 'dwell'}] for the points
# between origin and destination; nothing is saved until rec_timing makes the record.
def ws_legs() -> str:
    """Every leg, newest first, for the quick-typed picker: [id, label, keys, weight]."""
    out = []
    for l in reversed(LOG.legs):
        n = len(l.timing_points)
        out.append([l.leg_id, f'{_no(l)} · {l.date} · {l.service} · {l.o.name} → {l.d.name}'
                    + (f' · {n} timing point{"s" if n != 1 else ""}' if n else ''), [_no(l)], 2 if n else 1])
    return dumps(out)


def ws_load(leg_id: str) -> str:
    leg = LOG.leg(leg_id)
    rows = [{'name': p.name, 'arr': _hhmm(p.arr) if p.arr else '',
             'dep': _hhmm(p.dep) if p.dep and p.dep != p.arr else '', 'dwell': ''} for p in leg.timing_points]
    has_tt = bool(MAP.stops_between(leg)) if MAP.available() else False
    methods = {'timetable': 'Timetable'} if has_tt else {}
    if MAP.available() and MAP.minutes_per_mile() is not None:
        methods['speed'] = 'Line speed'
    methods['distance'] = 'Distance'
    sub = (f'Leaves {_hhmm(leg.o.time) or "----"}, arrives {_hhmm(leg.d.time) or "----"}'
           + (f' +{leg.d.time[2]}' if leg.d.time and leg.d.time[2] else '')
           + f' · {lk.fmt_miles(leg.miles)} mi · {leg.duration}'
           + (f' · in the post: Via {", ".join(getattr(w, "label", w.name) for w in leg.waypoints)}' if leg.waypoints else ''))
    return dumps({'leg': leg_id, 'rows': rows, 'saved': lk.render_timing(leg.timing_points),
                  'head': f'{leg.leg_id} · {leg.date} · {leg.service} · {leg.o.name} → {leg.d.name}', 'sub': sub,
                  'origin': [leg.o.name, _hhmm(leg.o.time)], 'dest': [leg.d.name, _hhmm(leg.d.time)],
                  'has_tt': has_tt, 'methods': methods, 'via': bool(leg.waypoints),
                  'suggest': list(dict.fromkeys([w.name for w in leg.waypoints] + LOG.waypoint_suggestions()))})


def _ws_points(leg, rows):
    entries, idx, bad = [], [], []
    for i, r in enumerate(rows):
        if not r.get('name'):
            continue
        _, a, d, w = lk.studio_entry(r['name'], r.get('arr', ''), r.get('dep', ''), r.get('dwell', ''))
        for txt in (r.get('arr', ''), r.get('dep', '')):
            if txt and _parse_hhmm(txt) is None:
                bad.append(f'{r["name"]}: "{txt}" isn\'t a time (HHMM)')
        if (r.get('dwell') or '').strip() and w is None:
            bad.append(f'{r["name"]}: dwell "{r["dwell"]}" isn\'t minutes (e.g. 8, or 1:05)')
        elif w is not None and _parse_hhmm(r.get('arr')) and _parse_hhmm(r.get('dep')):
            a_, d_ = _parse_hhmm(r['arr']), _parse_hhmm(r['dep'])
            given = (d_[0] * 60 + d_[1] - a_[0] * 60 - a_[1]) % 1440
            if given != w:
                bad.append(f'{r["name"]}: the dwell you typed ({w} mins) is ignored; its times give {given} mins')
        entries.append((r['name'], a, d))
        idx.append(i)
    return LOG.infer_timing(leg, entries), idx, bad


def _ws_complete(tl, pts) -> bool:
    return bool(pts) and not tl['problems'] and all(p.arr is not None for p in pts) \
        and tl['span'] is not None and tl['moving'] + tl['dwell'] == tl['span']


def _ws_untimed(rows) -> list:
    out = []
    for i, r in enumerate(rows):
        if r.get('name'):
            _, a, d, _ = lk.studio_entry(r['name'], r.get('arr', ''), r.get('dep', ''), r.get('dwell', ''))
            if a is None and d is None:
                out.append(i)
    return out


def ws_calc(leg_id: str, rows_json: str, method: str = 'timetable') -> str:
    """Everything the studio shows for these rows: per grid row (origin, each point, destination) the day, dwell,
    runtime, miles, mph and whether it's suggested (grey ≈); suggested times; the summary; problems; the timing text."""
    leg = LOG.leg(leg_id)
    rows = json.loads(rows_json or '[]')
    pts, idx, bad = _ws_points(leg, rows)
    tl_real = LOG.timeline(leg, pts)
    try:
        sugg = MAP.suggest_times(leg, rows, method=method or 'timetable') if MAP.available() else \
            {'times': {}, 'note': '', 'missing': []}
    except Exception as e:
        sugg = {'times': {}, 'note': f'couldn\'t suggest times ({type(e).__name__})', 'missing': []}
    sug = {int(k): v for k, v in (sugg.get('times') or {}).items()}
    merged = [dict(r, arr=sug[i][0], dep=sug[i][1]) if i in sug else r for i, r in enumerate(rows)]
    pts_m, idx, _ = _ws_points(leg, merged)
    tl = LOG.timeline(leg, pts_m)
    trows = tl['rows']
    grid_of = [0] + [k + 1 for k in idx] + [len(rows) + 1]
    row_of = [None] + list(idx) + [None]
    cells = [{'day': '', 'dwell': '', 'run': '', 'mi': '', 'mph': '', 'flag': '', 'grey': [], 'dwell_ph': 'mins',
              'sug': sug.get(g - 1)} for g in range(len(rows) + 2)]
    along = MAP.along_route(leg, [r['name'] for r in trows[1:-1]]) if MAP.available() else None
    try:
        logged = float(leg.miles)
    except ValueError:
        logged = None
    cum = None
    if along:
        cum = [0.0] + along['cum'] + [along['total']]
        if logged and along['total']:
            cum = [None if v is None else v * logged / along['total'] for v in cum]
    base = lk.parse_date(leg.date)
    last_mi = 0.0 if cum else None
    off_map = []
    for k, r in enumerate(trows):
        c = cells[grid_of[k]]
        is_s = row_of[k] in sug
        prev_s = k > 0 and row_of[k - 1] in sug
        t = r['arr'] or r['dep']
        if t is not None:
            day = (t.date() - base).days
            c['day'] = t.strftime('%Z') + (f' +{day}' if day else '')
        if 0 < grid_of[k] <= len(rows):
            dw = r['dwell'] if r['dwell'] is not None and r['dwell'] > 0 else None
            c['dwell_ph'] = (('≈' if is_s else '') + f'{dw} min') if dw else 'mins'
        elif r['dwell'] is not None and r['dwell'] > 0:
            c['dwell'] = lk.fmt_duration(r['dwell'])
        if r['run'] is not None:
            c['run'] = lk.fmt_duration(r['run']) if r['run'] >= 0 else '⚠ ' + lk.fmt_duration(-r['run'])
        if cum is not None and k > 0:
            if cum[k] is None:
                off_map.append(r['name'])
            elif last_mi is not None:
                seg = cum[k] - last_mi
                c['mi'] = f'{seg:,.0f}' if seg >= 10 else f'{seg:.1f}'
                if r['run']:
                    c['mph'] = f'{seg / (r["run"] / 60):.0f}'
                last_mi = cum[k]
        if r['in_post']:
            c['flag'] = 'in post'
        c['grey'] = [x for x in (('day', 'dwell', 'run', 'mi', 'mph') if is_s else ('run', 'mi', 'mph') if prev_s else ())
                     if c[x]]
    moving, dwell, span = tl_real['moving'], tl_real['dwell'], tl_real['span']
    parts = [f'<b>{len(pts)}</b> point{"s" if len(pts) != 1 else ""} · moving <b>{lk.fmt_duration(moving)}</b> · '
             f'standing <b>{lk.fmt_duration(dwell)}</b>']
    if span is not None and pts:
        ok = moving + dwell == span
        parts.append(f'<span class="{"ok" if ok else "bad"}">{"✓" if ok else "⚠"} adds up to '
                     f'{lk.fmt_duration(moving + dwell)}; the leg runs {lk.fmt_duration(span)}</span>')
    if cum is None and pts:
        parts.append('<span class="muted">no map route for this leg yet, so no miles</span>')
    problems = bad + [p_ for p_ in tl_real['problems'] if not p_.endswith('has no time')]
    untimed = [r['name'] for r in tl_real['rows'][1:-1] if r['arr'] is None]
    if sug:
        parts.append(f'<span class="sugg">≈ {len(sug)} suggested time{"s" if len(sug) != 1 else ""} (grey): '
                     f'{html.escape(sugg.get("note", ""))}. Use them with ✓ or "Use suggested times".</span>')
    elif untimed and sugg.get('note'):
        parts.append(f'<span class="muted">No suggestions: {html.escape(sugg["note"])}</span>')
    missing = [m_ for m_ in sugg.get('missing', []) if m_ in untimed and m_ not in off_map]
    if missing:
        problems.append('no suggestion for ' + ', '.join(missing) + ' (not on the map yet, or out of order)')
    leftover = [n_ for n_ in untimed if n_ not in missing and n_ not in off_map
                and not any(rows[i_]['name'] == n_ for i_ in sug)]
    if leftover:
        problems.append(('still needs a time: ' if sug else 'needs a time: ') + ', '.join(leftover))
    if off_map:
        problems.append('not on the map, or off this leg\'s route: ' + ', '.join(off_map)
                        + '. Use a station, a known place or "lat, lon" (new places are looked up on the Mac).')
    stated = lk.parse_duration(leg.duration)
    complete = _ws_complete(tl_real, pts)
    if span is not None:
        kind = ('the clock time' if stated == span else
                'the moving time' if complete and stated == moving else 'neither the clock nor the moving time')
        parts.append(f'Leg duration: <b>{html.escape(leg.duration or "none")}</b>, {kind} '
                     f'(clock {lk.fmt_duration(span)}' + (f', moving {lk.fmt_duration(moving)}' if complete else '') + ')')
    text = lk.render_timing(pts)
    return dumps({'cells': cells, 'sugg': {str(k): v for k, v in sug.items()}, 'summary': '<br>'.join(parts),
                  'problems': problems, 'text': text, 'dirty': text != lk.render_timing(leg.timing_points),
                  'untimed': _ws_untimed(rows), 'show_sugg_bar': bool(untimed),
                  'dur_move': f'Duration = moving time ({lk.fmt_duration(moving)})' if complete and stated != moving else '',
                  'dur_clock': f'Duration = clock time ({lk.fmt_duration(span)})' if span is not None and stated != span else ''})


def ws_fill_tt(leg_id: str, shift: bool = False) -> str:
    leg = LOG.leg(leg_id)
    res = MAP.timetable_entries(leg, shift=bool(shift))
    rows = [{'name': n, 'arr': f'{a[0]:02d}{a[1]:02d}', 'dep': f'{d[0]:02d}{d[1]:02d}' if d else '', 'dwell': ''}
            for n, a, d in res['entries']]
    note = (f'Filled {len(rows)} stops from the {res["note"]}' + (' (times shifted to match)' if shift and res.get('lateness')
                                                                  else '') + '. Edit them to what happened.') if rows else res['note']
    return dumps({'rows': rows, 'note': note})


def ws_add_via(leg_id: str, rows_json: str) -> str:
    leg = LOG.leg(leg_id)
    rows = json.loads(rows_json or '[]')
    pts, idx, _ = _ws_points(leg, rows)
    tl = LOG.timeline(leg, pts)['rows'][1:-1]
    times = {idx[k]: (r['arr'] or r['dep']) for k, r in enumerate(tl)}
    added = 0
    for w in leg.waypoints:
        if any(LOG._same_point(w.name, r['name']) for r in rows if r.get('name')):
            continue
        t = LOG.waypoint_time(leg, w)
        row = {'name': w.name, 'arr': _hhmm(w.time) if w.time else '', 'dep': '', 'dwell': ''}
        at = next((i for i in range(len(rows)) if t is not None and times.get(i) is not None and times[i] > t), len(rows))
        rows.insert(at, row)
        times = {(k + 1 if k >= at else k): v for k, v in times.items()}
        times[at] = t
        added += 1
    return dumps({'rows': rows, 'added': added})


def ws_map(leg_id: str, view_json: str = '', arrows: bool = False) -> str:
    """The leg's own map coloured by track owner, and whose track it runs on (as the Mac's own_html)."""
    leg = LOG.leg(leg_id)
    view = json.loads(view_json) if view_json else None
    svg = MAP.svg(f'leg:{leg_id}', highlight=leg_id, width=460, view=view, by_owner=True, **way(arrows),
                  title=f'{_no(leg_id)} · {leg.o.name.split(",")[0]} → {leg.d.name.split(",")[0]}')
    own = None
    try:
        o = MAP.ownership(leg)
    except Exception as e:
        o, own = None, {'error': type(e).__name__}
    if o is not None and o.get('routed'):
        big = [g for g in o['owners'] if g['pct'] >= 1 or g['miles'] >= 2]
        small = [g for g in o['owners'] if g not in big]
        notes = []
        if o['out_of_service'] >= 0.5:
            notes.append(f'⚠ {o["out_of_service"]:,.0f} mi of it is track the rail network lists as out of service')
        if o.get('future', 0) >= 0.5:
            notes.append(f'ℹ {o["future"]:,.0f} mi of it is future trackage (not yet in service)')
        try:
            lg = float(leg.miles)
            if abs(o['total'] - lg) > max(8.0, 0.12 * lg):
                notes.append(f'the map route ({o["total"]:,.0f} mi) differs from the logged {lg:,.0f} mi, so these '
                             f'shares are only as right as the route')
        except ValueError:
            pass
        likely = o.get('likely', [])
        own = {'total': o['total'], 'notes': notes,
               'owners': [{'name': g['name'], 'marks': g['marks'], 'miles': g['miles'], 'pct': g['pct'], 'colour': g['colour'],
                           'lines': [[n, m] for n, m in g['lines'][:4] if m >= 0.5], 'more': max(0, len(g['lines']) - 4),
                           'rights': g['rights'][:8]} for g in big],
               'small': [len(small), sum(g['miles'] for g in small), ', '.join(g['name'] for g in small)],
               'likely': [[r['name'], r['pct']] for r in likely],
               'near': [[r['name'], r['pct']] for r in o.get('coverage', []) if r not in likely and r['pct'] >= 15][:3]}
    elif o is not None:
        own = {'error': 'no track route found for this leg (drawn straight)'}
    return dumps({'svg': svg, 'own': own})


def rec_timing(leg_id: str, rows_json: str, method: str = 'timetable', how: str = 'save', use_sugg: bool = False) -> str:
    """The record for saving the studio: how 'save' (the timing; points with no time take their suggested time when
    use_sugg, else are left out), 'moving' (timing + duration = moving time) or 'clock' (duration = clock time)."""
    leg = LOG.leg(leg_id)
    rows = json.loads(rows_json or '[]')
    if use_sugg:
        sug = {int(k): v for k, v in json.loads(ws_calc(leg_id, rows_json, method))['sugg'].items()}
        rows = [dict(r, arr=sug[i][0], dep=sug[i][1]) if i in sug else r for i, r in enumerate(rows)]
    keep = set(_ws_untimed(rows))
    pts, _, _ = _ws_points(leg, [r for i, r in enumerate(rows) if i not in keep])
    tl = LOG.timeline(leg, pts)
    cur = _row('train_log', leg_id) or {}
    new = {}
    if how in ('save', 'moving'):
        new['timing'] = lk.render_timing(pts)
    if how == 'moving':
        if not _ws_complete(tl, pts):
            raise ValueError('Give every point a time first, with nothing out of order.')
        new['duration'] = lk.fmt_duration(tl['moving'])
    if how == 'clock' and tl['span'] is not None:
        new['duration'] = lk.fmt_duration(tl['span'])
    fields = {k: {'old': cur.get(k, ''), 'new': v} for k, v in new.items() if cur.get(k, '') != v}
    if not fields:
        return 'null'
    return dumps({'file': 'train_log', 'kind': 'edit', 'key': _prov(leg_id), 'fields': fields})


# ------------------------------------------------------------------ Floor plans, as the Mac's (7 Dec 2026)
def _file_uri(path: str, mime: str):
    import base64
    import os
    if not os.path.exists(path):
        return None
    with open(path, 'rb') as f:
        return f'data:{mime};base64,' + base64.b64encode(f.read()).decode()


def fp_ready() -> str:
    """Whether the Mac has sent the floor plans (Floor Plans/floorplans.json and the trimmed plans)."""
    import floorplan
    return dumps({'plans': sorted(floorplan.plans(LOG))})


def fp_legs(period: str = '') -> str:
    """The legs with rooms, in a Rooms period (or all), for "every roomed leg"."""
    keys = {l['id'] for l in json.loads(room_legs(period))} if period else None
    return dumps([l.leg_id for l in LOG.legs if (keys is None or l.leg_id in keys) and LOG.rooms_for_leg(l.leg_id)])


def fp_leg(leg_id: str) -> str:
    """The floor-plan picture for a leg (floorplan.build, as the Mac draws it): the plans and portraits inlined so
    the page can turn it into a PNG itself."""
    import floorplan
    spec = floorplan.build(LOG, LOG.leg(leg_id))
    pdir = f'{ROOT}/{floorplan.PLAN_DIR}'
    for o in spec['ops']:
        if o['op'] == 'image' and o['src'].startswith('/floor_plans/'):
            from urllib.parse import unquote
            o['src'] = _file_uri(f'{pdir}/Trimmed/{unquote(o["src"][13:])}', 'image/png') or ''
        elif o['op'] == 'disc' and o.get('text') and not o.get('badge'):
            uri = _portrait_uri(o.get('name', ''))
            if uri:
                o['photo'] = uri
                o.pop('fill', None)
                o.pop('text', None)
        elif o['op'] == 'disc' and o.get('photo', '').startswith('/'):
            uri = _portrait_uri(o.get('name', ''))
            if uri:
                o['photo'] = uri
            else:
                o.pop('photo')
                o['fill'], o['text'] = floorplan._colour(o['name']), floorplan.initials(o['name'])
    return dumps({'svg': floorplan.svg(spec), 'w': spec['w'], 'h': spec['h'], 'file': spec['file'],
                  'missing': not floorplan.plans(LOG)})


# ------------------------------------------------------------------ Usual rooms and suggestions (7 Dec 2026)
# The engine's own (logkit.Log.room_usuals / room_suggestions / apply_room_suggestions, sent to the Mac as a code update);
# until the Mac's logkit has them, the same code below is lent to it.
def _lend_usual_rooms():
    from typing import Dict, List, Optional, Tuple  # noqa: F401
    if hasattr(lk.Log, 'room_suggestions'):
        return
    ns = {'Dict': Dict, 'List': List, 'Optional': Optional, 'Tuple': Tuple, 'Leg': lk.Leg}
    exec(compile(_USUAL_SRC, 'usual_rooms', 'exec'), ns)
    for n in ('room_habits', '_leg_room_keys', 'room_usuals', 'room_suggestions', 'apply_room_suggestions'):
        setattr(lk.Log, n, ns[n])


_USUAL_SRC = 'def room_habits(self, skip_leg: str = \'\') -> Dict[str, Dict[Tuple[str, str], List[int]]]:\n    """{person: {(car, room): [times, position of the latest of those legs in log order]}} over every leg\'s rooms\n    (skip_leg left out, so a leg\'s own rooms don\'t count towards its suggestions)."""\n    pos = {l.leg_id: i for i, l in enumerate(self.legs)}\n    out: Dict[str, Dict[Tuple[str, str], List[int]]] = {}\n    for r in self.rooms:\n        if r.leg_id == skip_leg or r.leg_id not in pos:\n            continue\n        for p in r.people:\n            p = self.aliases.get(p, p)\n            h = out.setdefault(p, {}).setdefault((r.car, r.room), [0, -1])\n            h[0] += 1\n            h[1] = max(h[1], pos[r.leg_id])\n    return out\n\ndef _leg_room_keys(self, leg: Leg) -> List[Tuple[str, str]]:\n    keys: List[Tuple[str, str]] = []\n    for c in self.cars_of(leg):\n        for r in self.car_rooms(c):\n            if (c, r[\'room\']) not in keys:\n                keys.append((c, r[\'room\']))\n    return keys\n\ndef room_usuals(self, leg: Leg, habits=None) -> Dict[str, Dict[str, object]]:\n    """For everyone aboard who has slept in any of this leg\'s cars before: the room of this leg they were most\n    often in (on other legs), latest first on a tie. {name: {\'car\', \'room\', \'n\', \'of\', \'ranked\': [(car, room, n)]}}:\n    n = times in that room, of = times in any room of these cars."""\n    habits = self.room_habits(leg.leg_id) if habits is None else habits\n    keys = set(self._leg_room_keys(leg))\n    out: Dict[str, Dict[str, object]] = {}\n    for p in self.aboard(leg):\n        h = {k: v for k, v in (habits.get(self.aliases.get(p, p)) or {}).items() if k in keys}\n        if not h:\n            continue\n        ranked = sorted(h.items(), key=lambda kv: (-kv[1][0], -kv[1][1], kv[0]))\n        (car, room), (n, _last) = ranked[0]\n        out[p] = {\'car\': car, \'room\': room, \'n\': n, \'of\': sum(v[0] for v in h.values()),\n                  \'ranked\': [(c, r, v[0]) for (c, r), v in ranked]}\n    return out\n\ndef room_suggestions(self, leg: Leg) -> Dict[str, Dict[str, object]]:\n    """A room for each person aboard without one, from where they usually sleep (room_usuals): strongest habits\n    first, people before pets, each in their most usual room that still takes them (capacity and pet rules, with\n    whoever is in it and whoever was suggested before); if it doesn\'t, their next most usual. {name: {\'car\',\n    \'room\', \'n\', \'of\', \'usual\': is it their most usual room, \'instead\': (car, room) of the usual one that was full}}.\n    People who never slept in these cars get no suggestion."""\n    usual = self.room_usuals(leg)\n    chk = self.room_check(leg)\n    occ = {k: list(r.people) for k, r in self.rooms_for_leg(leg.leg_id).items()}\n    info = {(c, r[\'room\']): r for c in self.cars_of(leg) for r in self.car_rooms(c)}\n    todo = [p for p in chk[\'unassigned\'] if p in usual]\n    todo.sort(key=lambda p: (self.is_pet(p), -int(usual[p][\'n\']), p))\n    out: Dict[str, Dict[str, object]] = {}\n    for p in todo:\n        u = usual[p]\n        for i, (c, r, n) in enumerate(u[\'ranked\']):\n            inf = info.get((c, r))\n            if inf is None or self.room_problem(inf, occ.get((c, r), []) + [p]):\n                continue\n            occ.setdefault((c, r), []).append(p)\n            out[p] = {\'car\': c, \'room\': r, \'n\': n, \'of\': u[\'of\'], \'usual\': i == 0,\n                      \'instead\': None if i == 0 else (u[\'car\'], u[\'room\'])}\n            break\n    return out\n\ndef apply_room_suggestions(self, leg_id: str, names: Optional[List[str]] = None, save: bool = True) -> int:\n    """Put people (all with a suggestion, or these) in their suggested rooms. Returns how many were placed."""\n    if save:\n        self.refresh_if_changed()\n    sug = self.room_suggestions(self.leg(leg_id))\n    n = 0\n    for p, s_ in sug.items():\n        if names is not None and p not in names:\n            continue\n        cur = self.rooms_for_leg(leg_id).get((s_[\'car\'], s_[\'room\']))\n        self.set_room(leg_id, s_[\'car\'], s_[\'room\'], (list(cur.people) if cur else []) + [p], save=False)\n        n += 1\n    if save and n:\n        self.save_rooms()\n    return n\n\n'


def room_usual(leg_id: str) -> str:
    """Usual rooms and suggestions for one leg: {usual: {name: {car, room, n, of}}, suggest: {name: {car, room, n,
    of, usual, instead}}, regulars: {'car room': [names]}}."""
    _lend_usual_rooms()
    l = LOG.leg(leg_id)
    us = LOG.room_usuals(l)
    reg = {}
    for p, u in us.items():
        reg.setdefault(f'{u["car"]} {u["room"]}', []).append(p)
    sugg = LOG.room_suggestions(l)
    return dumps({'usual': {p: {k: u[k] for k in ('car', 'room', 'n', 'of')} for p, u in us.items()},
                  'suggest': sugg, 'groups': LOG.suggestion_groups(sugg) if hasattr(LOG, 'suggestion_groups') else None, 'regulars': reg,
                  'names': {c: LOG.car_name(c) for c in LOG.cars_of(l)}})
