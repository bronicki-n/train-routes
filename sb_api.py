"""Train Routes: the bridge between the page and Log Studio's own engine (logkit + logmap), run in the browser by
Pyodide. No logged legs or people: the page's trip is the only "log". Everything returns JSON text."""
import json
import os

import logkit as lk
import logmap

ROOT = os.environ.get('TR_ROOT', '/log')
LOG = lk.Log(ROOT)                      # an empty train_log.csv: the page's trip goes in LOG.legs
MAP = logmap.LogMap(LOG)
MAP._geocode = lambda name: None        # no internet lookups from the page: known places only
MAP.publish_aliases()


def _legs(spec):
    out = []
    for i, s in enumerate(spec):
        svc = (s.get('service') or '').strip() or 'Special'
        out.append(lk.Leg(leg_id=f'R{i + 1:02d}', date=s.get('date') or '01.01.26', service=svc,
                          origin=(s.get('from') or '').strip(), dest=(s.get('to') or '').strip(),
                          passengers='EMPTY', miles='0', duration='', consist='',
                          via='', map_via=(s.get('steer') or '').strip()))
    return out


def route_trip(spec_json: str, mode: str = 'kind', title: str = 'Train Routes', arrows: bool = False) -> str:
    spec = json.loads(spec_json)
    legs = _legs(spec)
    LOG.legs = legs
    res = []
    for l in legs:
        row = {'id': l.leg_id, 'from': l.o.name, 'to': l.d.name, 'ok': False, 'miles': None, 'minutes': None,
               'owners': [], 'problems': []}
        if not l.o.name or not l.d.name:
            row['problems'].append('Fill in From and To.')
            res.append(row)
            continue
        for nm in (l.o.name, l.d.name):
            if MAP.place(nm, lookup=False) is None:
                row['problems'].append(f'"{nm}" is not a known place (try a station, yard or junction name).')
        try:
            r = MAP.route(l, lookup=True)
        except Exception as e:                    # never let one leg break the page
            r = None
            row['problems'].append(f'Could not route: {e}')
        if r and r.get('line'):
            row['ok'] = bool(r.get('routed', True))
            row['miles'] = r.get('miles')
            row['problems'] += [str(x) for x in (r.get('steer_errors') or [])]
            if not r.get('routed', True):
                row['problems'].append('No track route found: drawn as a straight line.')
            try:
                prof = MAP.speed_profile(l)
                if prof:
                    row['minutes'] = round(prof[-1][1])
            except Exception:
                pass
            try:
                o = MAP.ownership(l)
            except Exception:
                o = None
            if o:
                row['owners'] = [{'name': g['name'], 'marks': g.get('marks', ''), 'miles': round(g['miles'], 1),
                                  'pct': round(g.get('pct', 0)), 'rights': g.get('rights') or [],
                                  'lines': [[n, round(mi, 1)] for n, mi in (g.get('lines') or [])[:4]]}
                                 for g in o.get('owners') or []]
        if row['miles']:
            l.miles = str(int(round(row['miles'])))       # the map's subtitle and legend count routed miles
        res.append(row)
    try:
        svg = MAP.svg(None, title=title, mode=mode if mode in logmap.MAP_MODES else 'kind', arrows=bool(arrows)) if legs else ''
    except Exception as e:
        svg = ''
        res.append({'id': '', 'problems': [f'Map: {e}']})
    return json.dumps({'legs': res, 'svg': svg})


def place_names() -> str:
    """Names the page offers while typing: Amtrak stations, commuter stations, yards, saved places."""
    import csv
    names = set()
    for s in lk._STATIONS:
        city, st = (s.get('city') or '').strip(), (s.get('state') or '').strip()
        if city and st:
            names.add(lk.station_label(s))
        if (s.get('code') or '').strip():
            names.add(s['code'].strip())
    for fn in ('commuter_stations.csv', 'yard_names.csv'):
        p = os.path.join(MAP.dir, fn)
        if os.path.exists(p):
            with open(p, encoding='utf-8') as f:
                for r in csv.DictReader(f):
                    v = (r.get('type_this') or '').strip()
                    if v:
                        names.add(v)
    names |= set(MAP.places.keys())
    return json.dumps(sorted(names, key=str.lower))


def describe_steer(text: str) -> str:
    try:
        return json.dumps([[bool(ok), str(msg)] for ok, msg in MAP.describe_steer(text or '')])
    except Exception as e:
        return json.dumps([[False, str(e)]])


def steer_help() -> str:
    return logmap.STEER_HELP
