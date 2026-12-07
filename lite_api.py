"""Log Studio Lite: the bridge between log.html and Log Studio's own engine, run in the browser by Pyodide.

No log data and no Log Studio code live in this public site. At run time the page fetches both from the owner's
private repository with their token (snapshot/ -> /log, studio/*.py -> /studio) and imports this file; everything
here returns JSON text for the page. Read-only (Stage 3): nothing is written back.
"""
import json
from datetime import date, datetime

import logkit as lk
import logmap
import costing
import homedash
import bbcode_outputs

LOG = None
MAP = None
_COSTS = None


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


def start(root: str = '/log') -> str:
    global LOG, MAP, _COSTS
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
                  'cost': c, 'rooms': rooms, 'threads': threads,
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
