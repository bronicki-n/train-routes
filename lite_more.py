"""Log Studio Lite: the rest of the Mac app (22 Dec 2026). Navigator and Waypoints for both layouts; for Desktop also
Fleet, Sandbox, Links, quick jump, and the editing the Mac's other tabs do.

Like lite_api.py this holds no log data and no Log Studio code: it calls the owner's own engine, which the page
fetched from their private repository.

Editing here works the other way round from lite_api's hand-made records: apply() lets the Mac's own function change
the files of the working copy (/log, which overlay() can always rebuild), compares every synced file before and after,
and turns the difference into change records. So whatever a function writes on the Mac is exactly what gets sent.
"""
import base64
import json
import os
import re
import shutil
import traceback
from datetime import date as Date, datetime

import costing
try:
    import energy                       # the Mac's Fuel tab (24 Dec 2026)
except ImportError:
    energy = None
try:
    import recovery                     # the Mac's Recovery tab (25 Dec 2026)
except ImportError:
    recovery = None
try:
    import catering                     # the Mac's Catering tab (25 Dec 2026)
except ImportError:
    catering = None
try:
    import staffing                     # the Mac's Staffing tab (25 Dec 2026, later)
except ImportError:
    staffing = None
try:
    import packages                     # people who come together (25 Dec 2026, later)
except ImportError:
    packages = None
try:
    import riders                       # people from leg to leg (25 Dec 2026, evening)
except ImportError:
    riders = None
try:
    import merging                      # two legs made one, stops on the way (26 Dec 2026)
    import onway
    merging.ZIP = False
except ImportError:
    merging = onway = None
try:
    import roomplan                     # master room plans (26 Dec 2026)
except ImportError:
    roomplan = None
try:
    import virtuals                     # virtual people's miles, and made real (27 Dec 2026)
except ImportError:
    virtuals = None
try:
    import orgchart                     # who holds which job, and the eight bodyguards (27 Dec 2026)
except ImportError:
    orgchart = None
import legsync
import lite_api as A
import logkit as lk
import logmap

dumps = A.dumps


def _esc(s) -> str:
    return (str('' if s is None else s).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
            .replace('"', '&quot;'))


# ------------------------------------------------------------------ edits: run the Mac's function, send the difference
def _prov_row(file: str, row: dict) -> dict:
    refs = legsync.REF_FIELDS.get(file, [])
    return {c: (A._prov(v) if c in refs and isinstance(v, str) else v) for c, v in row.items()}


def _records(before: dict, after: dict) -> list:
    out = []
    for f in legsync.FILES:
        b, a = before[f], after[f]
        if b == a:
            continue
        refs = legsync.REF_FIELDS.get(f, [])
        key = (lambda k: A._prov(k)) if refs else (lambda k: k)
        kf = {'train_log': ('leg_id',), 'threads': ('thread_id',)}.get(f) or legsync.KEY_FIELDS[f]
        for k, row in b.items():
            if k not in a:
                out.append({'file': f, 'kind': 'delete', 'key': key(k), 'old': row})
        for k, row in a.items():
            if k not in b:
                out.append({'file': f, 'kind': 'add', 'row': _prov_row(f, row)})
            elif b[k] != row:
                o, n = _prov_row(f, b[k]), _prov_row(f, row)
                fields = {c: {'old': o.get(c, ''), 'new': n.get(c, '')} for c in n if c not in kf and o.get(c, '') != n.get(c, '')}
                if fields:
                    out.append({'file': f, 'kind': 'edit', 'key': key(k), 'fields': fields})
    return out


def _snap() -> dict:
    return {f: {legsync.key_of(f, r): r for r in legsync.read_rows(A.ROOT, f)} for f in legsync.FILES}


def apply(op: str, args_json: str = '{}') -> str:
    """{'records': [...], 'note'} for the page to queue, or {'error'}. The working copy is put back as it was: the
    page's overlay() then shows the change from the records, as it does for every other edit."""
    raw = {}
    for f, (name, _c) in legsync.FILES.items():
        try:
            with open(f'{A.ROOT}/{name}', 'rb') as fh:
                raw[name] = fh.read()
        except OSError:
            raw[name] = None
    before = _snap()
    err, note, recs = '', '', []
    try:
        note = OPS[op](A.LOG, **json.loads(args_json or '{}')) or ''
        recs = _records(before, _snap())
    except (ValueError, KeyError) as e:
        err = str(e.args[0] if e.args else e)
    except Exception as e:
        traceback.print_exc()
        err = f'{type(e).__name__}: {e}'
    changed = False
    for name, data in raw.items():
        p = f'{A.ROOT}/{name}'
        cur = None
        if os.path.exists(p):
            with open(p, 'rb') as fh:
                cur = fh.read()
        if cur != data:
            changed = True
            if data is None:
                os.remove(p)
            else:
                with open(p, 'wb') as fh:
                    fh.write(data)
    if (changed and not recs) or err:
        A.start(A.ROOT, keep_flags=True)
    if err:
        return dumps({'error': err, 'records': []})
    # raw JSON, not A.dumps: that rounds numbers, and a record must carry exactly what the Mac's function wrote
    return json.dumps({'records': recs, 'note': note if isinstance(note, str) else ''}, ensure_ascii=False)


def _known_leg(leg_id: str):
    """Settings kept by leg number inside log_config.json can't follow a new leg's number: wait until it has one."""
    if leg_id in A.TENT:
        raise ValueError('This leg is new and has no fixed number yet. Commit it first, then set this.')


def _op_layover(LOG, a, b, counts=None, people=None, note=''):
    LOG.set_layover(a, b, counts, passengers=people or None, note=note or '')


def _op_cost_class(LOG, leg, category='', note=''):
    costing.set_class(LOG, leg, category, note)


def _op_cost_function(LOG, legs, function=''):
    costing.set_function(LOG, list(legs), function)


def _op_cost_rates(LOG, rates):
    cur = costing.DEFAULT_RATES
    new = {}
    for k, v in rates.items():
        d = cur.get(k)
        new[k] = bool(v) if isinstance(d, bool) else v if isinstance(d, str) else float(v)
    costing.save_rates(LOG, new)


def _op_energy(LOG, figures):
    energy.save_settings(LOG, {k: float(v) for k, v in figures.items()})      # 'tank_gal.C' is one car's


def _op_fuel_place(LOG, place='', on=True, reset=False):
    if reset:
        energy.save_settings(LOG, {'fuel_places': {}})
    else:
        energy.set_fuel_place(LOG, A.MAP, place, bool(on))


def _op_fuel_stops(LOG, checks):
    """A trip's own fueling checks: {stop: True, False, or None for whatever goes for the place}."""
    energy.set_fuel_stops(LOG, A.MAP, checks)


def _op_trip_name(LOG, trip, name=''):
    LOG.set_trip_name(trip, name)


def _op_link(LOG, text, url, where='service', old=''):
    text, url = (text or '').strip(), (url or '').strip()
    if not text:
        raise ValueError('Enter the text to link.')
    if not re.match(r'^https?://', url, re.I):
        raise ValueError('The address should start with https:// or http://')
    LOG.edit_link(old, text, url, where) if old else LOG.add_link(text, url, where)


def _op_link_delete(LOG, text):
    LOG.delete_link(text)


def _op_maint(LOG, car, item, date, note=''):
    import fleetview
    try:
        d = lk.parse_date(date)
    except Exception:
        raise ValueError('Write the date as MM.DD.YY.')
    fleetview.mark_maintenance(LOG, car, item, d, note or '')


def _op_maint_delete(LOG, row):
    import fleetview
    rows = fleetview.read_maintenance(LOG)
    if row not in rows:
        raise ValueError('That entry is no longer there.')
    rows.remove(row)
    fleetview.write_maintenance(LOG, rows)


def _op_hook(LOG, key, text='', on=True):
    import yearbook
    yearbook.dismiss(LOG, key, text) if on else yearbook.undismiss(LOG, key)


def _op_hook_settings(LOG, values):
    import yearbook
    new = {k: (str(v or '').strip() if k == 'as_of' else int(float(v or 0))) for k, v in values.items()}
    if new.get('as_of'):
        try:
            lk.parse_date(new['as_of'])
        except Exception:
            raise ValueError('The story date should look like 07.09.25.')
    yearbook.save_hook_settings(LOG, new)


def _op_pv_contact(LOG, name, values):
    import pvform
    pvform.save_contact(LOG, name, values)


def _op_pv_car(LOG, car, values):
    import pvform
    pvform.save_car(LOG, car, values)


def _op_pv_settings(LOG, values):
    import pvform
    pvform.save_settings(LOG, values)


def _op_place(LOG, name, text):
    m = re.fullmatch(r'\s*(-?\d+(?:\.\d+)?)\s*[, ]\s*(-?\d+(?:\.\d+)?)\s*', text or '')
    if not m:
        raise ValueError('Type the position as "lat, lon", e.g. 41.4087, -75.6621')
    lat, lon = float(m.group(1)), float(m.group(2))
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError('That position is off the globe: is it "lat, lon"?')
    if lon > 0 and lat < 0:                       # pasted the other way round
        lat, lon = lon, lat
    A.MAP.set_place(name, lon, lat)


# ---- a leg's consist (locos.py's own setters; its file is never touched from here)
def _op_consist(LOG, leg, what, value=None):
    import locos
    _known_leg(leg)
    l = LOG.leg(leg)
    if what == 'loco':
        locos.set_leg_loco(LOG, leg, value or None)
    elif what == 'reroll':
        was = locos.pick_loco(LOG, l)
        got = locos.reroll_leg_loco(LOG, l)
        return f'Rolled {got["name"]}.' if got['id'] != was['id'] else f'Only {got["short"]} to roll here: pick another from the list.'
    elif what == 'freight_type':
        locos.set_leg_freight_type(LOG, leg, value)
    elif what == 'manifest':
        locos.set_leg_manifest_cars(LOG, leg, value)
    elif what == 'manifest_reroll':
        locos.reroll_leg_manifest_cars(LOG, l)
    elif what == 'double_head':
        locos.set_leg_consist_opts(LOG, leg, double_head=bool(value))
    elif what == 'loco2':
        locos.set_leg_consist_opts(LOG, leg, loco2=value or '')
    elif what == 'priority':
        locos.set_leg_consist_opts(LOG, leg, intermodal_priority=bool(value))
    else:
        raise ValueError(f'unknown change {what}')
    return ''


# ---- family tree
def _op_family(LOG, do, view=0, name='', other='', kind='', me_first=True, key='', value=None, extra=None, rows=None, how='',
               keys=None):
    import familytree as ft
    d = ft.load(LOG)
    view = max(0, min(int(view or 0), len(d['views']) - 1))
    v = d['views'][view]
    note = ''

    def add(kind_, a, b, ex):
        why = ft.add_link(d, kind_, a, b, **(ex or {}))
        if why:
            raise ValueError(why)
    if do == 'info':
        info = d['people'].setdefault(name, {})
        value = value.strip() if isinstance(value, str) else value
        if value in ('', False, None):
            info.pop(key, None)
        else:
            info[key] = value
        if not info and ft.universe(LOG, d).get(name, {}).get('source') != 'tree':
            d['people'].pop(name, None)
    elif do == 'link':
        a, b = (name, other) if me_first else (other, name)
        for x in (a, b):
            if x not in ft.universe(LOG, d):
                d['people'].setdefault(x, {})['added'] = True
        add(kind, a, b, extra)
        if not v.get('auto'):
            v['members'] += [x for x in (a, b) if x not in v['members']]
        v['hidden'] = [x for x in v['hidden'] if x not in (a, b)]
    elif do == 'unlink':
        a, b = (name, other) if me_first else (other, name)
        ft.remove_link(d, kind, a, b)
    elif do == 'status':
        ft.set_link(d, 'partner', name, other, status=value)
    elif do == 'child_type':
        a, b = (name, other) if me_first else (other, name)
        ft.set_link(d, 'parent', a, b, type=value)
    elif do == 'sync':
        bad = []
        for r in rows or []:
            why = ft.add_link(d, 'parent', r['parent'], r['child'], type=r.get('type') or 'birth')
            if why:
                bad.append(why)
        note = ('Not added: ' + ' '.join(bad)) if bad else ''
    elif do == 'view_in':
        v['hidden'] = [x for x in v['hidden'] if x != name]
        if name not in v['members']:
            v['members'].append(name)
    elif do == 'view_out':
        v['members'] = [x for x in v['members'] if x != name]
        if name not in v['hidden']:
            v['hidden'].append(name)
    elif do == 'move':
        v['pos'][name] = [ft.snap(float(value[0])), ft.snap(float(value[1]))]
    elif do == 'arrange':
        v['pos'] = {}
    elif do == 'auto':
        v['auto'] = bool(value)
    elif do == 'add_person':
        name = re.sub(r'\s+', ' ', name.strip())
        if name and name not in ft.universe(LOG, d):
            d['people'][name] = {'added': True}
        if name and name not in v['members']:
            v['members'].append(name)
    elif do == 'rename':
        why = ft.rename(d, name, value or '')
        if why:
            raise ValueError(why)
    elif do == 'forget':
        ft.forget(d, name)
    elif do == 'as_of':
        s = d.setdefault('settings', {})
        if (value or '').strip():
            if not lk.parse_birth(value):
                raise ValueError(f'Can\'t read "{value}": write a date like 07/09/2025.')
            s['age_as_of'] = value.strip()
        else:
            s.pop('age_as_of', None)
    elif do == 'suggest':
        want = set(keys or [])
        for sg in ft.suggestions(LOG, d):
            if sg['key'] in want:
                ft.add_link(d, sg['kind'], sg['a'], sg['b'], **sg['extra'])
    elif do == 'suggest_no':
        d.setdefault('dismissed', []).extend(k for k in keys or [] if k not in d.get('dismissed', []))
    elif do == 'view_new':
        nv = {'name': (value or '').strip() or f'View {len(d["views"]) + 1}', 'auto': False, 'members': [], 'hidden': [], 'pos': {}}
        if how == 'family' and name:
            out, front = {name}, {name}
            for _ in range(2):
                nxt = {p for x in front for p in ft.parents(d, x) + ft.children(d, x)}
                out |= nxt
                front = nxt
            for x in list(out):
                out |= {p for p, _s in ft.partners(d, x)} | set(ft.pets(d, x))
                for g in ft.siblings(d, x):
                    out |= set(g)
            nv['members'] = sorted(out)
        elif how == 'copy':
            nv = {**json.loads(json.dumps(v)), 'name': nv['name']}
        d['views'].append(nv)
    elif do == 'view_rename':
        v['name'] = (value or '').strip() or v['name']
    elif do == 'view_delete':
        if len(d['views']) < 2:
            raise ValueError('The last view stays.')
        d['views'].pop(view)
    else:
        raise ValueError(f'unknown change {do}')
    ft.save(LOG, d)
    return note


def _op_fares(LOG, fares):
    recovery.set_fares(LOG, [(a, b, None if v in (None, '') else float(v)) for a, b, v in fares])


def _op_pays(LOG, legs, name, pays=None):
    recovery.set_pays(LOG, legs, name, pays)


def _op_payer(LOG, name, rule=''):
    recovery.set_person(LOG, name, rule)


def _op_fare_stop(LOG, leg, value=''):
    recovery.set_stop(LOG, leg, value)


def _op_fare_area(LOG, place, area=''):
    recovery.set_area(LOG, place, area)


def _op_guards(LOG, legs):
    n = recovery.add_guards(LOG, legs)
    return f'{n} bodyguard{"" if n == 1 else "s"} added.'


def _op_porters(LOG, legs):
    n = catering.add_porters(LOG, legs, A.MAP)
    return f'{n} porter{"" if n == 1 else "s"} added.'


def _op_porters_set(LOG, legs, on):
    for i in legs:
        _known_leg(i)
    return catering.porters_said(LOG, legs, bool(on), catering.set_porters(LOG, legs, bool(on), A.MAP))


def _op_virtual_sync(LOG, leg, names):
    LOG.set_aboard([leg], names, True, True)
    return f'{", ".join(names)} added to {LOG.no(leg)}.'


def _op_package_add(LOG, name, legs):
    return packages.add(LOG, name, legs)['text']


def _op_package_off(LOG, name, legs):
    return packages.take_off(LOG, name, legs)['text']


def _op_package_save(LOG, name, people, old=''):
    packages.save(LOG, name, people, old or '')
    return f'{name} saved.'


def _op_package_delete(LOG, name):
    packages.delete(LOG, name)
    return 'Deleted. Everybody stays on their legs.'


def _op_staff_on(LOG, legs, names, on):
    if on or any(n.lower().startswith('porter') for n in names):
        for i in legs:
            _known_leg(i)
    return staffing.said(LOG, legs, names, bool(on), staffing.set_on(LOG, legs, names, bool(on), A.MAP))


def _op_org(LOG, what):
    """A change on the org chart's page (orgchart.act)."""
    return orgchart.act(LOG, what)


def has_org() -> str:
    return dumps(bool(orgchart))


def org_page() -> str:
    return dumps({'parts': orgchart.page(A.LOG), 'css': orgchart.CSS, 'js': orgchart.JS, 'head': orgchart.TURN_HEAD})


def _op_rename_person(LOG, old, new):
    """A name changed everywhere at once, real or virtual (27 Dec 2026)."""
    r = LOG.rename_person(old, new)
    return f'{r["old"]} is {r["new"]} now, everywhere.'


def rename_check(old: str, new: str) -> str:
    """What a rename would touch, legs by number; null while the engine can't."""
    if not hasattr(A.LOG, 'rename_check'):
        return 'null'
    r = A.LOG.rename_check(old, new)
    return dumps({**r, 'both': [A.LOG.no(i) for i in r['both']]})


def _op_make_real(LOG, who):
    """Virtual people made passengers: {name: [leg ids] or null for all of theirs} (27 Dec 2026)."""
    return virtuals.said(LOG, LOG.make_real(who))


def _op_staff_awake(LOG, legs, names, on):
    """Awake by hand: aboard, no room needed (26 Dec 2026)."""
    for i in legs if on else []:
        _known_leg(i)
    return staffing.said_awake(LOG, legs, names, bool(on), staffing.set_awake(LOG, legs, names, bool(on), A.MAP))


def _op_staff_missing(LOG, add):
    n = staffing.add_missing(LOG, add, A.MAP)
    return f'{n} added. Give them rooms in Rooms.'


def _op_staff_rates(LOG, guards, crew):
    staffing.save_labels(LOG, *({k: float(v) for k, v in x.items()} for x in (guards, crew)))


def _op_catering(LOG, new):
    catering.save_settings(LOG, {k: float(v) for k, v in new.items()})


def _op_catering_meal(LOG, key, on, mode='', usual=True):
    catering.set_meal(LOG, key, bool(on), mode, bool(usual))


def _op_catering_stop(LOG, code, on):
    catering.set_stop(LOG, code, bool(on))


RIDE: dict = {}                         # what the Riders page shows (riders.new_state)


def _op_riders(LOG, what):
    """A tap on the Riders page that changes the log."""
    d, (w, _sep, rest) = riders.page(LOG, RIDE), what.partition('|')
    if w in ('on', 'off', 'all', 'none') and d['people'][int(rest.split('|')[0])]['name'].lower().startswith('porter'):
        for i in d['targets'] + rest.split('|')[-1].split(','):
            _known_leg(i)
    return (riders.act(LOG, RIDE, what, A.MAP) or {}).get('text', '')


WAY: dict = {'leg': ''}                 # the leg the "On the way" panel is of
ROOMP: dict = {}                       # the master room plan on the page (roomplan.new_state)


def _op_onway(LOG, leg, what):
    """A tap on the panel; the leg it is of may be another one afterwards."""
    res = onway.act(LOG, leg, what, A.MAP)
    WAY['leg'] = res['leg']
    return res['text']


def _op_merge_new(LOG):
    """Legs of one train made one, as Log Studio does it when a leg comes in."""
    return ' '.join(f'One train, so one leg now: {merging.told(x)}' for x in merging.auto(LOG, fresh=True))


def _op_room_plan(LOG):
    return roomplan.apply(LOG, ROOMP['legs'], ROOMP['rooms'])['text']


def _op_room_plan_keep(LOG):
    roomplan.keep(LOG, ROOMP['legs'], ROOMP['rooms'])
    return 'Plan saved. It isn\'t on any leg until you put it there.'


def _op_ride_through(LOG, key, value):
    catering.set_ride(LOG, key, value)


def _op_catering_leg(LOG, legs, mode=None, staff=None):
    catering.set_leg(LOG, legs, mode, staff)


def _op_trip_join(LOG, leg, join):
    LOG.set_trip_join(leg, bool(join))


def _op_recovery(LOG, new):
    recovery.save_settings(LOG, {k: float(v) for k, v in new.items()})


def _op_thread_miles(LOG, miles):
    return LOG.set_thread_miles(miles)


OPS = {'org': _op_org, 'fuel_stops': _op_fuel_stops, 'thread_miles': _op_thread_miles, 'rename_person': _op_rename_person, 'make_real': _op_make_real, 'staff_awake': _op_staff_awake, 'onway': _op_onway, 'merge_new': _op_merge_new, 'room_plan': _op_room_plan, 'room_plan_keep': _op_room_plan_keep, 'riders': _op_riders, 'ride_through': _op_ride_through, 'package_add': _op_package_add, 'package_off': _op_package_off, 'package_save': _op_package_save, 'package_delete': _op_package_delete, 'staff_on': _op_staff_on, 'staff_missing': _op_staff_missing, 'staff_rates': _op_staff_rates, 'porters_set': _op_porters_set, 'virtual_sync': _op_virtual_sync, 'fare_area': _op_fare_area, 'guards': _op_guards, 'porters': _op_porters, 'catering': _op_catering, 'catering_leg': _op_catering_leg, 'catering_meal': _op_catering_meal, 'catering_stop': _op_catering_stop, 'trip_join': _op_trip_join, 'fares': _op_fares, 'pays': _op_pays, 'payer': _op_payer, 'fare_stop': _op_fare_stop, 'recovery': _op_recovery, 'energy': _op_energy, 'fuel_place': _op_fuel_place, 'layover': _op_layover, 'cost_class': _op_cost_class, 'cost_function': _op_cost_function,
       'cost_rates': _op_cost_rates, 'trip_name': _op_trip_name, 'link': _op_link, 'link_delete': _op_link_delete,
       'maint': _op_maint, 'maint_delete': _op_maint_delete, 'hook': _op_hook, 'hook_settings': _op_hook_settings,
       'pv_contact': _op_pv_contact, 'pv_car': _op_pv_car, 'pv_settings': _op_pv_settings, 'place': _op_place,
       'consist': _op_consist, 'family': _op_family}


# ------------------------------------------------------------------ Navigator (both layouts)
NAV_GOOD = 95.0
NAV_COL = {'shortest': '#1b1b1b', 'fastest': '#882255', 'steered': '#6a3d9a'}
NAV = {'res': None, 'q': None}


def nav_marks() -> str:
    """[[what to ask for, name]]: today's railroads, then the fallen flags ('flag:MILW')."""
    flags = A.MAP.flag_options() if hasattr(A.MAP, 'flag_options') else []
    return dumps(list(A.MAP.network_marks()) + [(k, f'{n} · fallen flag') for k, n in flags])


def _flag_title(code: str) -> str:
    return A.MAP.flag_title(code) if hasattr(A.MAP, 'flag_title') else code


def _free_colour(own: str, taken) -> str:
    rgb = lambda c: [int(c[i:i + 2], 16) for i in (1, 3, 5)]
    near = lambda c: min((sum((a - b) ** 2 for a, b in zip(rgb(c), rgb(t))) ** 0.5 for t in taken if len(t) == 7), default=999)
    return own if len(own) == 7 and near(own) > 70 else max(('#00897b', '#3949ab', '#8d6e63', '#c2185b', '#7cb342'), key=near)


def nav_steer(text: str) -> str:
    """Whether each steering item is understood, as the Mac says under the box."""
    try:
        return dumps([[bool(ok), t] for ok, t in A.MAP.describe_steer(text or '')] if (text or '').strip() else [])
    except Exception as e:
        return dumps([[False, f'could not read this: {e}']])


def _nav_routes() -> dict:
    res = NAV['res']
    if not res or not res.get('shortest'):
        return {}
    out = {}
    if res.get('steered'):
        out['steered'] = res['steered']
    out['shortest'] = res['shortest']
    if res.get('fastest') and res['fastest']['ok']:
        out['fastest'] = res['fastest']
    for r in res['carriers']:
        out['mark:' + r['mark']] = r
    return out


def _town(text: str) -> str:
    """An Amtrak code as the place name the leg router knows ('PIT' -> 'Pittsburgh, PA'); anything else as typed."""
    t = (text or '').strip()
    if re.fullmatch(r'[A-Za-z]{3}', t):
        st = next((x for x in lk._STATIONS if x['code'] == t.upper()), None)
        if st:
            return lk.station_label(st) if hasattr(lk, 'station_label') else f'{st["city"]}, {st["state"]}'
    return t


def nav_find(q_json: str) -> str:
    """Routes between two places: steered, shortest, fastest at line speed, and each railroad's own."""
    q = json.loads(q_json)
    q['o'], q['d'] = _town(q['o']), _town(q['d'])
    steer = '; '.join(x.strip() for x in re.split(r'[;\n]+', q.get('steer') or '') if x.strip())
    via = [_town(v) for v in q.get('via') or [] if (v or '').strip()]
    res = A.MAP.explore(q['o'], q['d'], q.get('asked') or [], False, None, via, steer, (q.get('service') or '').strip())
    if res['errors']:
        return dumps({'error': '; '.join(res['errors']) + '. Log Editor knows stations, yards, saved places and "lat, lon"; '
                                                          'it can\'t look a new name up on the internet.'})
    NAV.update(res=res, q={**q, 'steer': steer, 'via': via})
    names = A.MAP.mark_names()
    short = res['shortest']
    smi = short['miles'] if short['ok'] else 0
    colours = {**logmap.rail_colours([r['mark'] for r in res['carriers'] if not r.get('flag')])}
    for r in res['carriers']:                    # a flag's own colour, unless it looks like another route's (MILW and BNSF are both orange)
        if r.get('flag'):
            colours[r['mark']] = _free_colour(A.MAP.flag_palette().get(r['flag'], '#777777'), [*NAV_COL.values(), *colours.values()])
    nm = lambda k: '/'.join(names.get(m, m) for m in k.split('/'))
    rows = []
    for key, r in _nav_routes().items():
        m = r.get('mark')
        label = {'steered': 'Steered, as a leg would be drawn' + (f' ({q["service"].strip()})' if (q.get('service') or '').strip() else ''),
                 'shortest': 'Shortest available', 'fastest': 'Fastest at line speed'}.get(key) or \
            (f'Preferring {_flag_title(r["flag"])}, c. 1950' if r.get('flag') else f'Within {names.get(m, m)} ({m}) rights' if names.get(m, m) != m else f'Within {m} rights')
        row = {'key': key, 'mark': m, 'label': label, 'colour': NAV_COL.get(key) or colours.get(m, '#777'), 'ok': r['ok'],
               'good': key in NAV_COL, 'flag': r.get('flag', ''), 'steer': r.get('steer') or (f'prefer {m}' if m else ''), 'note': r['why'] if not r['ok'] else ''}
        if r['ok']:
            notes = []
            a, b = r.get('ends_mi') or (None, None)
            if a and a > 0.5:
                notes.append(f'starts {a:.1f} mi from its track')
            if b and b > 0.5:
                notes.append(f'ends {b:.1f} mi from its track')
            if r.get('flag'):
                if r['unknown'] >= 1:
                    notes.append(f'{r["unknown"]:,.0f} mi of it isn\'t in the fallen flags table')
            elif r['pct'] is not None and r['off_miles'] >= 0.1:
                notes.append(f'{r["off_miles"]:,.1f} mi without {m} rights')
            more = r['miles'] - smi
            row.update(miles=round(r['miles'], 1), time=lk.fmt_duration(r['minutes']) if r.get('minutes') else '',
                       extra='' if key == 'shortest' or not smi else f'+{more:,.1f} mi ({100 * more / smi:+.0f}%)' if more > 0.05 else 'the same',
                       pct=None if r['pct'] is None else round(r['pct'], 1),
                       good=row['good'] or (r['pct'] or 0) >= NAV_GOOD,
                       owners=' → '.join(f'{nm(k)} {mi:,.0f}' for k, mi in r['handoffs']),
                       lines=' → '.join(n for n, _k, _m in r['lines']), note='; '.join(notes))
        rows.append(row)
    n_ok = sum(1 for r in res['carriers'] if r['ok'] and not r.get('flag') and (r['pct'] or 0) >= NAV_GOOD)
    st = res.get('steered')
    status = (f'Shortest {short["miles"]:,.1f} mi · {n_ok} railroad{"s" if n_ok != 1 else ""} can do it {NAV_GOOD:.0f}%+ on '
              f'their own rights' if short['ok'] else f'No route: {short["why"]}')
    if st:
        status += f' · steered {st["miles"]:,.1f} mi' if st['ok'] else f' · steered route: {st["why"]}'
        if st.get('steer_errors'):
            status += ' · steering: ' + '; '.join(st['steer_errors'])
    return dumps({'rows': rows, 'status': status, 'asked': q.get('asked') or []})


def nav_times(q_json: str) -> str:
    """{'times': {row key: [running time, arrival]}, 'why'}: every route at the Navigator's Speed, leaving at its Leaves."""
    q = json.loads(q_json)
    dep_t, sp_t = (q.get('dep') or '').strip(), (q.get('speed') or '').strip()
    dep, mph = A._parse_hhmm(dep_t), lk.parse_speed(sp_t, A.LOG.speed_presets())
    why = [t for t, bad in (('Leaves is a time like 1430', dep_t and not dep), ('Speed is a number of mph', sp_t and not mph)) if bad]
    out = {}
    if mph and NAV['q']:
        a, b = lk.station_tz(NAV['q']['o']), lk.station_tz(NAV['q']['d'])
        for key, r in _nav_routes().items():
            if r['ok']:
                t = lk.run_at_speed(A._last_date(), ((dep or (0, 0))[0], (dep or (0, 0))[1], 0), round(r['miles'], 1), mph, a, b)
                h, m, day = t['arr']
                out[key] = [lk.fmt_duration(t['minutes']), f'{h:02d}{m:02d}' + (f' +{day}' if day else '') if dep else '']
    return dumps({'times': out, 'why': '; '.join(why)})


def nav_draw(spec_json: str) -> str:
    """{svg, detail}: the ticked routes on one map, the picked one on top, and that route's details."""
    s = json.loads(spec_json)
    res, q, routes = NAV['res'], NAV['q'], _nav_routes()
    if not routes:
        return dumps({'svg': '', 'detail': None})
    extra = []
    for row in s.get('rows') or []:
        r = routes.get(row['key'])
        if r and r['ok']:
            extra.append({'line': r['line'], 'colour': row['colour'], 'width': 5.0 if row['key'] == s.get('top') else 3.0,
                          'label': f'{row["label"]} · {r["miles"]:,.0f} mi', 'tip': f'{row["label"]}\n{r["miles"]:,.1f} mi'})
    extra.sort(key=lambda x: -x['width'])
    o, d = res['o'], res['d']
    pins = [(o[0], o[1], q['o'])] + [(x, y, t) for x, y, t in res.get('via', [])]
    if res.get('steered') and any(r['key'] == 'steered' for r in s.get('rows') or []):
        pins += [(x, y, t) for x, y, t in res['steered'].get('steer_points', [])]
    pins.append((d[0], d[1], q['d']))
    title = f'{q["o"]} → {q["d"]}' + (' via ' + ', '.join(q['via']) if q['via'] else '')
    svg = A.MAP.svg(None, view=s.get('view'), extra=extra, title=title, pins=pins,
                    subtitle=f'{len(extra)} route{"s" if len(extra) != 1 else ""} shown · track: North American Rail Network')
    top = routes.get(s.get('top') or '')
    det = None
    if top and top['ok']:
        fl = top.get('flags', [])
        det = {'miles': top['miles'], 'time': lk.fmt_duration(top['minutes']) if top.get('minutes') else '',
               'mark': top.get('mark'), 'flag': _flag_title(top['flag']) if top.get('flag') else '', 'steer': top.get('steer') or (f'prefer {top["mark"]}' if top.get('mark') else ''), 'pct': top['pct'], 'owners': top['owners'], 'lines': top['lines'],
               'flags': [[logmap.FLAG_NAMES.get(k, k), m] for k, m in fl],
               'noflag': max(0.0, top['miles'] - sum(m for _k, m in fl))}
    return dumps({'svg': svg, 'detail': det})


def timetable(q_json: str) -> str:
    """The Mac's Timetable assist: real Amtrak trains between the ends, and freight routings with running times."""
    q = json.loads(q_json)
    r = A.MAP.timetable_assist(_town(q['o']), _town(q['d']), [_town(v) for v in q.get('via') or [] if v], q.get('steer') or '',
                               q.get('service') or '', q.get('date') or '')
    am, fr = r['amtrak'], r['freight']
    own = re.findall(r'No\.\s*(\d+)\b', q.get('service') or '')
    trains = [{'label': t['label'], 'service': t['service'], 'ends': t['ends'], 'dep': t['dep'], 'arr': t['arr'], 'plus': t['plus'],
               'time': lk.fmt_duration(t['minutes']), 'minutes': t['minutes'], 'miles': round(t['miles']) if t.get('miles') else None,
               'mph': round(t['mph']) if t.get('mph') else None, 'stops': len(t['stops']), 'train': t['train']}
              for t in sorted(am['trains'], key=lambda t: t['train'] not in own)]
    routes = [{'key': x['key'], 'label': x['label'] + (f' · {x["pct"]:.0f}% own rights' if x.get('pct') is not None else ''),
               'miles': round(x['miles']), 'line': lk.fmt_duration(x['line_minutes']) if x.get('line_minutes') else '',
               'pace': lk.fmt_duration(x['minutes']) if x.get('minutes') else '', 'minutes': x.get('minutes'),
               'owners': x['owners'], 'steer': x.get('steer') or ''}
              for x in fr['routes']]
    ends = [am.get('o') or {}, am.get('d') or {}]
    note = '' if trains else (am.get('note') or 'No trains.')
    return dumps({'trains': trains, 'note': note, 'ends': [f'{e.get("station", "")} ({e.get("code", "")})' if e else '' for e in ends],
                  'freight': routes, 'fnote': fr.get('note') or ''})


# ------------------------------------------------------------------ Waypoints (both layouts)
WP_TZ = {'America/New_York': 'Eastern', 'America/Toronto': 'Eastern', 'America/Detroit': 'Eastern',
         'America/Chicago': 'Central', 'America/Winnipeg': 'Central', 'America/Denver': 'Mountain',
         'America/Edmonton': 'Mountain', 'America/Phoenix': 'Arizona', 'America/Los_Angeles': 'Pacific',
         'America/Vancouver': 'Pacific', 'America/Anchorage': 'Alaska'}
CAT = {'key': None, 'cat': None}


def _catalog() -> dict:
    """Every station, yard, saved place and line; read once, and again only when a saved place changed."""
    key = json.dumps(A.MAP.places, sort_keys=True, default=str)
    if CAT['key'] != key:
        CAT.update(key=key, cat=A.MAP.catalog())
    A.MAP.__dict__['_lite_cat'] = True
    return CAT['cat']


def wp_data() -> str:
    cat, use = _catalog(), A.MAP.waypoint_usage()
    zone = lambda z: WP_TZ.get(z) or (z.split('/')[-1].replace('_', ' ') if z else '')
    ids = lambda u, k: len(u.get(k) or [])
    pts = []
    for r in cat['points']:
        u = use.get(r['id'], {})
        pts.append([r['id'], r['kind'], r['name'], r['type'], r['city'], r['state'], r['rr'], r['rights'], r['line'],
                    r['trains'] or 0, zone(r['tz']), ids(u, 'legs'), ids(u, 'steer'), u.get('last', ''),
                    ' '.join([r.get('code') or ''] + list(r.get('also', [])))])
    lines = []
    for r in cat['lines']:
        u = use.get(r['id'], {})
        lines.append([r['id'], r['line'], r['rr'], r['rights'], r['miles'], r['state'], r['near'], r['type'],
                      ids(u, 'steer'), u.get('last', '')])
    return json.dumps({'points': pts, 'lines': lines}, default=str)


def wp_one(rid: str) -> str:
    cat = _catalog()
    r = next((x for x in cat['points'] + cat['lines'] if x['id'] == rid), None)
    if r is None:
        return 'null'
    u = A.MAP.waypoint_usage().get(rid, {})
    names = A.MAP.mark_names()
    full = lambda marks: ', '.join(f'{names[m]} ({m})' if m in names else m for m in (marks or '').split('/') if m)
    out = {**r, 'rr_text': full(r.get('rr')), 'rights_text': full(r.get('rights')), 'is_line': rid.startswith('L') and 'line' in r and 'name' not in r,
           'legs_from': [getattr(x, 'leg_id', x) for x in u.get('legs') or []],
           'legs_steer': [getattr(x, 'leg_id', x) for x in u.get('steer') or []]}
    if r.get('tz'):
        out['zone'] = WP_TZ.get(r['tz']) or r['tz'].split('/')[-1].replace('_', ' ')
    return json.dumps(out, default=str)


# ------------------------------------------------------------------ Fleet
def fleet_map(scope: str = 'all') -> str:
    import fleetview
    legs = A.MAP.legs_for(None if scope == 'all' else scope)
    label = A.MAP.month_label(None if scope == 'all' else scope)
    svg, data = fleetview.map_payload(A.LOG, A.MAP, legs, 'Where the cars were' + ('' if scope == 'all' else f' · {label}'))
    js = re.sub(r'</?script>', '', fleetview.FLEET_JS.split('<style>')[0])
    css = fleetview.FLEET_JS.split('<style>')[1].split('</style>')[0] if '<style>' in fleetview.FLEET_JS else ''
    return json.dumps({'svg': svg, 'data': data, 'js': js, 'css': css, 'tz': fleetview.display_tz(A.LOG)}, default=str)


def _car_pic(code: str) -> str:
    uri, w, h = A._consist_local_uri(code)
    return uri or ''


def fleet_cars() -> str:
    import fleetview
    return dumps([{'code': c, 'name': A.LOG.car_name(c), 'colour': fleetview.car_colour(A.LOG, c), 'pic': _car_pic(c)}
                  for c in A.LOG.config.get('cars', {})])


def fleet_dossier(code: str) -> str:
    import fleetview as fv
    LOG, MAP = A.LOG, A.MAP
    D = fv.dossier(LOG, code)
    n = fv._num
    tracks = LOG.car_tracks().get(code, [])
    rails = (LOG.config.get('car_railroads') or {}).get(code) or {}
    rr = []
    if rails.get('home'):
        rr.append(f'Home railroad: {rails["home"]}' + (f' (also {", ".join(rails["also"])})' if rails.get('also') else ''))
    share = lambda x: f'{x["miles"]:,.0f} mi ({100 * x["miles"] / x["total"]:.1f}% of map miles)' if x['total'] else ''
    heir = LOG.car_heir(code) if hasattr(LOG, 'car_heir') else None
    if heir:
        x = share(MAP.heir_miles(tracks, heir['flags'], heir.get('skip_owned_today_by') or [], fill=True))
        rr.append(f'1980s heir: {heir["name"]}' + (f' · {x}' if x else ''))
    mod = LOG.car_modern(code) if hasattr(LOG, 'car_modern') else None
    if mod:
        x = share(MAP.owned_miles(tracks, mod['marks'], fill=True))
        rr.append(f'Modern successor: {mod["name"]}' + (f' · {x}' if x else ''))
    if hasattr(LOG, 'car_owned_lines'):
        for label, marks in LOG.car_owned_lines():
            x = share(MAP.owned_miles(tracks, marks, fill=True))
            if x:
                rr.append(f'{label}: {x}')
    stats = [['Odometer', f'{D["odometer"]:,.0f} mi'], ['Miles in the log', f'{D["miles"]:,.0f}'], ['Legs', str(len(D['legs']))],
             ['Time moving', lk.fmt_duration(D['minutes'])], ['Trips', str(len(D['trips']))], ['Nights aboard', str(len(D['night_dates']))]]
    if D['minutes']:
        stats.append(['Career average', f'{D["miles"] / (D["minutes"] / 60):.1f} mph'])
    if D['longest'] is not None:
        l = D['longest']
        stats.append(['Longest leg', f'{l.leg_id} · {n(l.miles):,.0f} mi · {l.o.name} → {l.d.name}'])
    if D['first'] is not None:
        stats.append(['First in the log', f'{D["first"].date} ({D["first"].leg_id})'])
        stats.append(['Last seen', f'{D["last"].d.name} · {D["last"].date} ({D["last"].leg_id})'])
    nights = []
    for x in D['nights']:
        what = (f'{x["leg"].leg_id} · {x["leg"].service} · {x["leg"].o.name} → {x["leg"].d.name}' if x['kind'] == 'leg' else
                f'layover at {x["layover"].location}')
        nights.append({'night': x['night'].strftime('%a %m.%d.%y'), 'what': what, 'leg': x['leg'].leg_id,
                       'who': ', '.join(x['sleepers']) + ('' if x['exact'] else ' (somewhere in the consist)')})
    maint = []
    for r in fv.maintenance_status(LOG, code):
        last = r['last']
        msg = (f'Never recorded: {r["since"]:,.0f} mi since the log began. Press Done to start counting.' if r['level'] == 'unknown' else
               f'Overdue by {-r["left"]:,.0f} mi' if r['level'] == 'over' else f'Due in {r["left"]:,.0f} mi (at {r["due_at"]:,.0f})')
        maint.append({'item': r['item'], 'level': r['level'], 'share': min(1.0, max(0.0, r['share'])),
                      'text': ' · '.join(x for x in (msg, f'every {r["every"]:,.0f} mi',
                                                     f'last done {last["date"]} at {n(last["miles"]):,.0f} mi' if last else '') if x)})
    return dumps({'code': code, 'name': D['name'], 'colour': fv.car_colour(LOG, code), 'pic': _car_pic(code), 'rails': rr, 'stats': stats,
                  'maint': maint, 'history': [r for r in reversed(fv.read_maintenance(LOG)) if r['car'] == code],
                  'today': D['last'].date if D['last'] is not None else '',
                  'sleepers': D['sleepers'], 'nights': nights,
                  'trips': [{'id': x['trip']['id'], 'label': LOG.trip_label(x['trip']), 'dates': f'{x["legs"][0].date} – {x["legs"][-1].date}',
                             'route': ' → '.join(x['trip'].get('places', [])[:8]), 'legs': len(x['legs']), 'miles': round(x['miles'])} for x in D['trips']],
                  'months': [[A.MAP.month_label(k), round(v)] for k, v in sorted(D['months'].items())],
                  'places': D['places'][:12], 'threads': [{'id': t.thread_id, 'date': t.date, 'title': t.title, 'url': t.url} for t in D['threads']]})


def fleet_calendar(month: str, who: str = 'hosts') -> str:
    import fleetview as fv
    data = fv.calendar_rows(A.LOG, A.MAP, month, who)
    iso = lambda d: d.isoformat()
    return dumps({'days': [[iso(d), d.strftime('%a')[:2], d.day, d.weekday() >= 5] for d in data['days']],
                  'rows': [{'key': r['key'], 'kind': r['kind'], 'label': r['label'], 'code': r.get('code', ''), 'colour': r.get('colour', ''),
                            'host': bool(r.get('host')), 'cells': {iso(d): c for d, c in r['cells'].items()}} for r in data['rows']],
                  'clashes': [{'level': c['level'], 'day': iso(c['day']), 'dayt': c['day'].strftime('%a %m.%d'), 'text': c['text'],
                               'legs': c['legs'], 'threads': c['threads'], 'rows': [f'{k}:{v}' for k, v in c['rows']]} for c in data['clashes']]})


def fleet_day(row: str, day: str) -> str:
    import fleetview as fv
    d = Date.fromisoformat(day)
    kind, name = row.split(':', 1)
    return dumps({'title': (A.LOG.car_name(name) if kind == 'car' else name) + ' · ' + d.strftime('%A %B ') + str(d.day) + d.strftime(', %Y'),
                  'places': list(dict.fromkeys(fv.day_places(A.LOG, A.MAP, name, d))) if kind == 'car' else []})


# ------------------------------------------------------------------ Costs, whole
def costs_full() -> str:
    LOG, cs = A.LOG, A.costs()
    ids = lambda rows: [{**{k: v for k, v in r.items() if k != 'rows'}, 'legs_in': [c['leg_id'] for c in r['rows']]} for r in rows]
    trip_of = {l.leg_id: LOG.trip_label(t) for t in LOG.trips() for l in t['legs']}
    rows = [{**{k: c.get(k) for k in ('leg_id', 'date', 'service', 'route', 'cls', 'overridden', 'miles', 'basis', 'cost', 'function', 'month', 'reason')},
             'cars': ''.join(c['cars']), 'hours': c.get('hours'), 'flags': [str(x) for x in (c.get('flags') or [])], 'trip': trip_of.get(c['leg_id'], '')} for c in cs]
    ov = costing._read_overrides(LOG)
    r, base = costing.rates(LOG), costing.DEFAULT_RATES
    return dumps({'legs': rows, 'totals': costing.totals(cs), 'months': ids(costing.month_costs(LOG, cs)), 'trips': ids(costing.trip_costs(LOG, cs)),
                  'functions': ids(costing.function_costs(LOG, cs)), 'classes': costing.CLASSES, 'order': costing.CLASS_ORDER,
                  'function_names': costing.FUNCTIONS, 'not_set': costing.NOT_SET, 'notes': {k: v.get('note', '') for k, v in ov.items()},
                  'rates': r, 'rate_labels': costing.RATE_LABELS, 'rounding': costing.ROUNDING, 'hours_from': costing.HOURS_FROM,
                  'bools': [k for k, v in base.items() if isinstance(v, bool)], 'choices': [k for k, v in base.items() if isinstance(v, str)]})


def costs_csv(kind: str) -> str:
    return costing.report_csv(A.LOG, kind, A.costs())


# ------------------------------------------------------------------ Recovery: recovery.py's sums, tab and all
def _rec():
    if hasattr(recovery, 'current'):                       # keeps the answer until a file of the log changes
        return recovery.current(A.LOG, A.MAP)
    return recovery.compute(A.LOG, A.MAP)


def recovery_all(by: str = 'trips') -> str:
    """The whole tab but one trip's part; null while the Mac's code has no recovery.py."""
    if recovery is None:
        return 'null'
    R, cs = _rec(), A.costs()
    return dumps({'tiles': recovery.tiles(recovery.totals(A.LOG, R, cs)), 'notes': R['notes'], 'pairs': R['pairs'], 'blank': R['blank'],
                  'people': [{**p, 'word': recovery.ROLES[p['role']]} for p in R['people'] if p['role'] != 'pet'], 'rules': recovery.RULES,
                  'settings': {k: R['settings'][k] for k in recovery.DEFAULTS}, 'labels': [x for x in recovery.LABELS if not staffing or x[0] not in staffing.GUARD_KEYS], 'first': recovery.DEFAULTS, 'parts': recovery.PARTS, 'per': getattr(recovery, 'PER', []), 'exports': recovery.EXPORTS,
                  'who_pays': getattr(recovery, 'WHO_PAYS', ''), 'spots': R.get('spots', []), 'areas': R['settings'].get('areas', {}),
                  'lodging': {'source': recovery.lodging.SOURCE, 'choices': recovery.lodging.choices()} if hasattr(recovery, 'lodging') else None,
                  'rows': recovery.report(A.LOG, R, by, cs), 'stations': [[c, z['name']] for c, z in sorted(recovery.stations(A.LOG).items(), key=lambda x: x[1]['name'])]})


def recovery_trip(trip_id: str) -> str:
    R = _rec()
    d = recovery.trip_detail(A.LOG, R, trip_id, A.costs())
    return dumps({**d, 'choices': R['settings']['stops'], 'per_line': recovery.per_line(d['sum']) if hasattr(recovery, 'per_line') else ''} if d else None)


def guards_short() -> str:
    """The legs with too few bodyguards, by trip; [] while the Mac's code doesn't count them."""
    return dumps(recovery.short_legs(A.LOG) if hasattr(recovery, 'short_legs') else [])


def leg_extras(leg: str, src: str = '') -> str:
    """For one leg: {'from': the leg its missing virtual people are on, 'missing': [names], 'from_legs': [[leg, how many]], 'porters': the trip's
    legs to switch porters on}; null while the Mac's code has none of this."""
    LOG = A.LOG
    if not hasattr(LOG, 'virtual_missing'):
        return 'null'
    src = src or LOG.virtual_source(leg)
    ids = [l.leg_id for l in (LOG.trip_of(leg) or {}).get('legs', [])] or [leg]
    return dumps({'from': src, 'missing': LOG.virtual_missing(src, leg) if src else [], 'from_legs': [[l.leg_id, n] for l in reversed(LOG.legs) for n in [len(LOG.virtual_people(l.leg_id))] if n],
                  'porters': catering.porter_row(LOG, ids) if hasattr(catering, 'porter_row') else []})


def porters_short() -> str:
    """The catered nights whose porters are only assumed, by trip."""
    return dumps(catering.short_legs(A.LOG, A.MAP) if catering else [])


def catering_all() -> str:
    if catering is None:
        return 'null'
    R = _rec()
    return dumps({'tiles': catering.tiles(A.LOG, R), 'rules': catering.RULES_TEXT, 'change': getattr(catering, 'CHANGE_TEXT', ''), 'moved': staffing is not None, 'labels': [x for x in catering.LABELS if not staffing or x[0] not in staffing.CREW_KEYS], 'first': catering.DEFAULTS, 'modes': catering.MODES, 'staff': catering.STAFF,
                  'switches': getattr(catering, 'SWITCHES', []), 'meal_modes': getattr(catering, 'MEAL_MODES', {}), 'stops': [] if staffing else R['catering'].get('stops', []),
                  'settings': {k: R['catering']['settings'][k] for k in catering.DEFAULTS}, 'rows': catering.trip_rows(A.LOG, R)})


def has_staffing() -> str:
    return dumps(staffing is not None)


def has_packages() -> str:
    return dumps(packages is not None)


def packages_on(legs) -> str:
    """packages.status over these legs (a JavaScript list)."""
    return dumps(packages.status(A.LOG, list(legs)))


def live_legs(legs) -> str:
    """Those of these legs with people aboard."""
    return dumps([i for i in legs if A.LOG.people(A.LOG.leg(i))])


def trip_id(leg: str) -> str:
    return dumps((A.LOG.trip_of(leg) or {}).get('id', ''))


def has_riders() -> str:
    return dumps(getattr(riders, 'VERSION', 1) >= 2 if riders else False)


def has_onway() -> str:
    return dumps({'way': bool(onway), 'plan': bool(roomplan)})


def onway_page(leg: str, shut: str = '') -> str:
    """The "On the way" panel of a leg. shut: why nothing can be changed from here now."""
    if not any(l.leg_id == leg for l in A.LOG.legs):
        return 'null'
    l, d = A.LOG.leg(leg), onway.page(A.LOG, leg, A.MAP, shut)
    return dumps({'html': d['html'], 'css': onway.CSS, 'js': riders.JS + onway.JS, 'title': f'{A.LOG.no(l)} · {l.date} · {l.o.name} → {l.d.name}'})


def onway_leg() -> str:
    return dumps(WAY['leg'])


def can_merge_new() -> str:
    """Whether any two legs wait to be made one by the rule."""
    return dumps(bool(merging) and any(x['why'] == 'yes' for x in merging.pairs(A.LOG)))


def room_plan_page(change: str = '{}') -> str:
    """The master room plan, after {'leg': go to its trip, 'tap': one on the page}."""
    LOG, c = A.LOG, json.loads(change)
    if not ROOMP:
        ROOMP.update(roomplan.new_state())
    if c.get('leg') and riders.group_of(riders.groups(LOG), c['leg'])['id'] != ROOMP['trip']:
        roomplan.show(LOG, ROOMP, c['leg'])
    if c.get('tap'):
        roomplan.act(LOG, ROOMP, c['tap'])
    d = roomplan.page(LOG, ROOMP)
    return dumps({**{k: d[k] for k in ('trip', 'label', 'left', 'go', 'kept', 'sum', 'said')}, 'css': roomplan.CSS, 'js': riders.JS, 'how': roomplan.HOW, 'some': bool(ROOMP['legs']) and any(ROOMP['rooms'].values()), 'any': bool(ROOMP['legs']),
                  'legs': roomplan.legs_html(d), 'people': roomplan.people_html(d), 'rooms': roomplan.rooms_html(LOG, d), 'groups': [[g['id'], g['label'], g['legs'][0].leg_id] for g in reversed(riders.groups(LOG))]})


def riders_page(change: str = '{}') -> str:
    """The Riders page, after {'leg': go to it, 'q', 'src', 'tap': one that changes only the page, 'undone': true}."""
    LOG, c = A.LOG, json.loads(change)
    if not RIDE:
        RIDE.update(riders.new_state())
    if c.get('leg'):
        riders.show_leg(LOG, RIDE, c['leg'])
    RIDE.update({k: c[k] for k in ('q', 'src') if k in c})
    if c.get('undone'):
        RIDE['added'] = {}
    if c.get('tap'):
        riders.act(LOG, RIDE, c['tap'], A.MAP)
    d = riders.page(LOG, RIDE)
    legs = {l.leg_id for l in LOG.legs}
    return dumps({**{k: d[k] for k in ('trip', 'label', 'prev', 'next', 'leg', 'no', 'where')}, 'css': riders.CSS, 'js': riders.JS, 'how': riders.HOW, 'strip': riders.strip_html(d),
                  'ticked': bool(d['ticked']), 'after': len(d['after']), 'many': sum(x['live'] for x in d['legs']) > 1, 'board': riders.board_html(LOG, d), 'chips': riders.chips_html(LOG, d), 'from': d['chips']['src'], 'q': RIDE['q'],
                  'src_trip': '' if RIDE['src'] in legs else RIDE['src'], 'src_leg': RIDE['src'] if RIDE['src'] in legs else '', 'first': 'pack|0' if d['chips']['packs'] else 'add|0' if d['chips']['people'] else 'new' if d['chips']['new'] else '',
                  'groups': [[g['id'], g['label'], g['legs'][0].leg_id] for g in reversed(riders.groups(LOG))]})


def staffing_all() -> str:
    """The Staffing tab but one trip's part; null while the Mac's code has no staffing.py."""
    if staffing is None:
        return 'null'
    R = _rec()
    return dumps({'tiles': staffing.tiles(A.LOG, R), 'rules': staffing.RULES_TEXT, 'labels': staffing.labels(), 'states': staffing.STATES, 'marks': staffing.MARKS, 'staff': catering.STAFF,
                  'now': {'guards': {k: R['settings'][k] for k in staffing.GUARD_KEYS}, 'crew': {k: R['catering']['settings'][k] for k in staffing.CREW_KEYS}},
                  'first': {'guards': {k: recovery.DEFAULTS[k] for k in staffing.GUARD_KEYS}, 'crew': {k: catering.DEFAULTS[k] for k in staffing.CREW_KEYS}},
                  'stops': R['catering'].get('stops', []), 'change': catering.CHANGE_TEXT, 'gaps': getattr(staffing, 'GAPS_TEXT', ''), 'rows': staffing.trip_rows(A.LOG, R)})


def staffing_trip(trip_id: str) -> str:
    return dumps(staffing.trip_detail(A.LOG, _rec(), trip_id))


def staffing_csv() -> str:
    return dumps(staffing.report_csv(A.LOG, _rec()))


def catering_trip(trip_id: str) -> str:
    return dumps(catering.trip_detail(A.LOG, _rec(), trip_id))


def catering_csv() -> str:
    return dumps(catering.report_csv(A.LOG, _rec()))


def top_line(by: str = 'trips') -> str:
    """The Costs tab's top line; null while the Mac's code has none."""
    if not hasattr(recovery, 'top_tiles'):
        return 'null'
    R, cs = _rec(), A.costs()
    return dumps({'tiles': recovery.top_tiles(recovery.totals(A.LOG, R, cs)), 'cols': recovery.TOP, 'per': getattr(recovery, 'PER', []), 'rows': recovery.report(A.LOG, R, by, cs)})


def top_csv(by: str) -> str:
    return dumps(recovery.top_csv(A.LOG, _rec(), by))


def trip_joins(trip_id: str) -> str:
    """What was joined to this trip, and the trip it could be joined to; null while the Mac's code can't."""
    t = next((x for x in A.LOG.trips() if x['id'] == trip_id), None)
    return dumps(A.LOG.trip_joins(t) if t and hasattr(A.LOG, 'set_trip_join') else None)


def recovery_csv(by: str) -> str:
    return dumps(recovery.report_csv(A.LOG, _rec(), by))


# ------------------------------------------------------------------ Trips, whole
def trip_more(trip_id: str) -> str:
    """The Mac's extra lines for a trip: rare mileage, fallen flags, layovers in it and the cars that came and went."""
    LOG, MAP = A.LOG, A.MAP
    t = next((x for x in LOG.trips() if x['id'] == trip_id), None)
    if not t:
        return 'null'
    r = MAP.rare_mileage(t['legs'], fill=True)
    f = MAP.flag_mileage(t['legs'], fill=True)
    seq, prev = [], None
    for l in t['legs']:
        cars = ''.join(LOG.cars_of(l))
        if cars != prev:
            seq.append([l.leg_id, cars, l.o.name])
            prev = cars
    inside = {l.leg_id for l in t['legs']}
    lay = [{'from': x.from_leg, 'to': x.to_leg, 'text': x.describe(), 'counts': x.counts} for x in LOG.layovers()
           if x.from_leg in inside and x.to_leg in inside]
    minutes = sum(l.minutes for l in t['legs'])
    return dumps({'rare': r, 'flags': [[x['name'], x['miles'], x['pct']] for x in f['rows'][:12]], 'consists': seq, 'layovers': lay,
                  'time': lk.fmt_duration(minutes), 'mph': t['miles'] / (minutes / 60) if minutes else None,
                  'places': t.get('places', []), 'new': any(l.leg_id in A.TENT for l in t['legs'])})


# ------------------------------------------------------------------ Layovers, whole
def layovers_full() -> str:
    out = []
    for x in A.LOG.layovers():
        out.append({'from': x.from_leg, 'to': x.to_leg, 'where': x.location, 'minutes': x.minutes, 'time': lk.fmt_duration(x.minutes),
                    'arr': x.arr.strftime('%m.%d.%y %H%M'), 'dep': x.dep.strftime('%m.%d.%y %H%M'), 'counts': x.counts, 'auto': x.auto,
                    'override': x.override, 'people': x.continuing, 'credited': x.credited, 'only': x.override_passengers or [], 'note': x.note})
    return dumps(out)


# ------------------------------------------------------------------ Cars, whole
def cars_full() -> str:
    LOG = A.LOG
    out = []
    for c in LOG.car_status():
        hist = [{'leg': l.leg_id, 'date': l.date, 'from': l.o.name, 'to': l.d.name, 'miles': l.miles, 'cars': ''.join(LOG.cars_of(l)), 'service': l.service}
                for l in reversed(LOG.car_tracks().get(c['code'], []))]
        out.append({**{k: v for k, v in c.items() if k != 'minutes'}, 'time': lk.fmt_duration(c['minutes']), 'pic': _car_pic(c['code']), 'history': hist})
    jumps = []
    for car, a, b in LOG.car_jumps():
        a, b = (x if hasattr(x, 'leg_id') else LOG.leg(x) for x in (a, b))
        jumps.append({'car': LOG.car_name(car), 'a': a.leg_id, 'at': a.d.name, 'b': b.leg_id, 'from': b.o.name})
    return dumps({'cars': out, 'jumps': jumps, 'months': [[m, A.MAP.month_label(m)] for m in reversed(LOG.months())]})


def consists(month: str = '', ordered: bool = False) -> str:
    return dumps([{**r, 'time': lk.fmt_duration(r['minutes'])} for r in A.LOG.consist_board(month or None, ordered=bool(ordered))])


def roster() -> str:
    """The locomotives, with their pictures and how many legs each has pulled (read only from locos.py)."""
    import locos
    n = locos.roster_counts(A.LOG)
    out = []
    for i, k in enumerate(locos.LOCO_ORDER):
        try:
            svg = re.sub(r'\b(id="|url\(#|href="#)', lambda m: m.group(1) + f'r{i}_', locos.loco_svg(k))
        except Exception:
            svg = ''
        out.append({'id': k, 'name': locos.LOCOS[k]['name'], 'legs': n.get(k, 0), 'svg': svg})
    return dumps(out)


# ------------------------------------------------------------------ People, whole
def person_rides(name: str) -> str:
    """Who somebody rode most with, ranked: {'rows': [...], 'about'}; null while the engine has no ranking."""
    e = A.LOG.person_entourage(name)
    if 'ranked' not in e:
        return 'null'
    return dumps({'rows': [{**r, 'share': lk.share_text(r['share']) if r['legs'] else ''} for r in e['ranked']], 'about': A.LOG.ENTOURAGE, 'thread': getattr(A.LOG, 'thread_miles', None)})


def person_more(name: str) -> str:
    LOG = A.LOG
    e = LOG.person_entourage(name)
    p = LOG.person_profile(name)
    tl = [{k: v for k, v in x.items() if k not in ('sort', 'date_obj')} for x in reversed(LOG.person_timeline(name))]
    fam = e['family']
    if isinstance(fam, dict):
        fam = [[k, ', '.join(str(z if not isinstance(z, (list, tuple)) else z[0]) for z in v) if isinstance(v, (list, tuple)) else str(v)] for k, v in fam.items() if v]
    else:
        fam = [[' · '.join(str(z) for z in v[:-1]), str(v[-1])] if isinstance(v, (list, tuple)) else ['', str(v)] for v in fam or []]
    rooms = next((r for r in LOG.room_top(5) if r['name'] == e['name']), None)
    rare = A.MAP.rare_mileage(p['legs'], fill=True) if p['legs'] else None
    return dumps({'name': name, 'shown': LOG.single_name(name), 'born': e['born'], 'died': e['died'], 'age': e['age_now'],
                  'companions': e['companions'][:25], 'roommates': e['roommates'][:15], 'co_threads': e['co_threads'][:15], 'family': fam,
                  'timeline': tl, 'car_miles': [[LOG.car_name(c), round(m)] for c, m in p['car_miles']], 'places': p['places'][:15],
                  'last_seen': p['last_seen'], 'rooms': [[LOG.car_name(c), r, n] for c, r, n in rooms['rooms']] if rooms else [],
                  'beds': LOG.berth_text(LOG.berth_habits().get(e['name'], {})) if hasattr(LOG, 'berth_habits') else '', 'rare': rare})


def virtual_rows() -> str:
    """Everybody virtual with their miles; null while the engine has no virtuals.py."""
    return dumps({'rows': virtuals.rows(A.LOG), 'about': virtuals.ABOUT}) if virtuals else 'null'


def virtual_legs(name: str) -> str:
    return dumps(virtuals.legs(A.LOG, name) if virtuals else [])


def cast() -> str:
    LOG = A.LOG
    b = {r['name']: r for r in LOG.leaderboard()}
    return dumps([{'name': n, 'shown': LOG.single_name(n), 'miles': (b.get(n) or {}).get('miles'), 'legs': (b.get(n) or {}).get('legs'),
                   'rank': (b.get(n) or {}).get('rank')} for n in LOG.all_cast()])


def pairs(mode: str = 'legs') -> str:
    d = A.LOG.co_occurrence(mode, limit=14)
    return dumps({**d, 'pairs': d['pairs'][:40]})


def person_map(name: str, mode: str, view_json: str = '', arrows: bool = False) -> str:
    """The career map, colourable and zoomable like the Maps tab."""
    return A.MAP.svg('person:' + name, view=json.loads(view_json) if view_json else None, width=1100,
                     mode=mode if mode in logmap.MAP_MODES else 'kind', **A.way(arrows))


# ------------------------------------------------------------------ Family, whole
def family(view: int = 0, sel: str = '', zoom: float = 1.0) -> str:
    import familytree as ft
    LOG = A.LOG
    d = ft.load(LOG)
    ppl = ft.universe(LOG, d)
    view = max(0, min(int(view), len(d['views']) - 1))
    v = d['views'][view]
    names = ft.view_people(d, v, ppl)
    sel = sel if sel in ppl else ''
    inview = set(names)
    nrel = {}
    for l in d['links']:
        for x in (l['a'], l['b']):
            nrel[x] = nrel.get(x, 0) + 1
    on = ft.as_of(LOG, d)
    out = {'views': [x['name'] for x in d['views']], 'view': view, 'auto': bool(v.get('auto')), 'sel': sel, 'as_of': str((d.get('settings') or {}).get('age_as_of', '')),
           'on': on.strftime('%m/%d/%Y'), 'svg': ft.svg(LOG, d, ppl, names, ft.positions(d, v, names), sel or None, float(zoom)) if names else '',
           'people': [{'name': n, 'shown': u['shown'], 'source': u['source'], 'pet': u['pet'], 'rel': nrel.get(n, 0), 'in': n in inview,
                       'born': str((d['people'].get(n) or {}).get('born', '')), 'life': ft.life_text(LOG, n, d['people'].get(n) or {}, on)} for n, u in ppl.items()],
           'suggest': [{'key': s['key'], 'text': s['text']} for s in ft.suggestions(LOG, d, ppl)],
           'statuses': ft.STATUSES, 'types': ft.CHILD_TYPES, 'sources': ft.SOURCES, 'colours': ft.SOURCE_COLOUR}
    if sel:
        t = lambda a, b: (ft.links_of(d, 'parent', a=a, b=b) or [{}])[0].get('type', 'birth')
        sh = lambda n: ppl.get(n, {}).get('shown', n)
        ex, via = ft.siblings(d, sel)
        out['one'] = {'name': sel, 'shown': sh(sel), 'source': ppl[sel]['source'], 'pet': ppl[sel]['pet'], 'pet_fixed': bool(LOG.is_pet(sel)),
                      'legal': LOG.legal_name(sel) if hasattr(LOG, 'legal_name') else sel, 'info': d['people'].get(sel) or {}, 'in': sel in inview,
                      'life': ft.life_text(LOG, sel, d['people'].get(sel) or {}, on),
                      'parents': [[p, sh(p), t(p, sel)] for p in ft.parents(d, sel)], 'children': [[c, sh(c), t(sel, c)] for c in ft.children(d, sel)],
                      'partners': [[p, sh(p), s] for p, s in ft.partners(d, sel)], 'siblings': [[x, sh(x)] for x in ex], 'via': [sh(x) for x in via],
                      'pets': [[x, sh(x)] for x in ft.pets(d, sel)], 'owners': [[x, sh(x)] for x in ft.owners(d, sel)],
                      'sync': [{**r, 'child_shown': sh(r['child']), 'parent_shown': sh(r['parent'])} for r in ft.sync_plan(d, sel)]}
    return dumps(out)


# ------------------------------------------------------------------ PV forms, whole
def pv_data() -> str:
    import pvform
    s = pvform.settings(A.LOG)
    return dumps({'settings': {k: s.get(k) for k in ('home_break_hours', 'lead_days', 'unoccupied_layover', 'passengers_paid')},
                  'order': s.get('contact_order') or [], 'labels': pvform.CONTACT_LABELS, 'contacts': pvform.contacts(A.LOG),
                  'cars': [{**r, 'car': c, 'name': A.LOG.car_name(c)} for c, r in pvform.cars(A.LOG).items()],
                  'files': [f['files'] for f in pvform.forms(A.LOG)]})


# ------------------------------------------------------------------ Links, places, hooks, tracker
def links() -> str:
    import links_ui
    return dumps([{'text': r['text'], 'url': r['url'], 'where': (r.get('where') or 'service').strip().lower() or 'service',
                   'uses': links_ui._count_uses(A.LOG, r['text'], (r.get('where') or 'service').strip().lower() or 'service')} for r in A.LOG.links])


def places(scope: str = 'all') -> str:
    return json.dumps(A.MAP.place_rows(None if scope == 'all' else scope), default=str)


def hooks_full() -> str:
    import yearbook as y
    hs = y.hooks(A.LOG, include_dismissed=True)
    return dumps({'hooks': [{**{k: h.get(k) for k in ('key', 'kind', 'text', 'detail', 'legs', 'threads', 'dismissed')}, 'label': y.KINDS[h['kind']][0]} for h in hs],
                  'kinds': [[k, y.KINDS[k][0]] for k in y.KIND_ORDER], 'settings': y.hook_settings(A.LOG), 'labels': y.HOOK_SETTING_LABELS,
                  'defaults': y.DEFAULT_HOOK_SETTINGS, 'months': [[m, y.month_label(m)] for m in reversed(y.yearbook_months(A.LOG))],
                  'sections': [[k, y.YEARBOOK_SECTIONS[k]] for k in y.SECTION_ORDER]})


def yearbook_full(o_json: str) -> str:
    import yearbook as y
    o = json.loads(o_json)
    text = y.yearbook_post(A.LOG, o['month'], o['sections'], top=int(o.get('top') or 5), wrap_spoiler=bool(o.get('spoiler')),
                           dohtml=bool(o.get('dohtml')), car_picture=bool(o.get('picture')))
    note = y.unpriced_note(A.LOG, o['month']) if 'costs' in o['sections'] else ''
    return dumps({'text': text, 'note': note, 'bytes': len(text.encode('utf-8')), 'limit': int(A.LOG.config.get('post_limit_bytes') or 0),
                  'html': lk.bbcode_to_html(text)})


def tracker(spec_json: str) -> str:
    """The Mac's other tracker posts: several periods in one, everything, or everything split into postable parts."""
    import bbcode_outputs as bb
    s = json.loads(spec_json)
    only, mode = bool(s.get('only')), s['mode']
    note = ''
    if mode == 'split':
        parts = bb.all_periods_parts(A.LOG, only)
    elif mode == 'all':
        parts = [bb.all_periods_post(A.LOG, only)]
    else:
        keys = [k for k, _l in bb.period_list(A.LOG) if k in set(s.get('keys') or [])]
        if not keys:
            return dumps({'parts': [], 'note': 'Tick the periods to put together.', 'limit': bb._limit(A.LOG)})
        n = str(s.get('length', 'auto'))
        text, step = bb.fit_post(A.LOG, keys, only, int(n) if n.isdigit() else None)
        parts = [text]
        note = bb.diet_note(A.LOG, keys, step, bb.post_bytes(text), only)
    return dumps({'parts': [{'text': p, 'bytes': bb.post_bytes(p)} for p in parts], 'note': note, 'limit': bb._limit(A.LOG)})


def to_html(text: str) -> str:
    return lk.bbcode_to_html(text)


# ------------------------------------------------------------------ Consist details
def consist(leg_id: str) -> str:
    import locos as lo
    LOG = A.LOG
    l = LOG.leg(leg_id)
    spec = lo.header_consist_spec(LOG, l)
    frt = bool(lo.is_scheduled_freight_leg(LOG, l))
    pick = lo.pick_loco(LOG, l)
    pin = (LOG.config.get('leg_locos') or {}).get(lo.power_head(LOG, leg_id))
    o = lo.leg_consist_opts_of(LOG, l)
    out = {'svg': lo.consist_preview_svg(spec, width=760, height=82), 'code': spec.get('code') or '', 'assets': spec.get('total_assets', 0),
           'warnings': spec.get('warnings') or [], 'locos': [[k, lo.LOCOS[k]['name']] for k in lo.LOCO_ORDER],
           'pin': pin if pin == 'none' or pin in lo.LOCOS else '', 'can_roll': not (pick.get('omit') and pick.get('auto')), 'freight': frt,
           'dh': bool(lo.can_double_head_leg(LOG, l)), 'double_head': bool(o.get('double_head')), 'loco2': str(o.get('loco2') or ''),
           'fixed': leg_id not in A.TENT, 'title': f'{l.service} · {l.o.name} → {l.d.name}'}
    if out['dh']:
        out['loco2s'] = list(lo.header_loco2_options(LOG, l, spec.get('loco_id') or '').items())
    if spec.get('loco2_buffered'):
        out['info'] = (f'Shared power: {spec["loco2_short"]} also runs on a Special, so it goes 2nd, between the Pace cars and the freight cars.'
                       if spec.get('loco2_shared') else f'The last freight car needs a buffer, so {spec["loco2_short"]} runs between the Pace cars and the freight cars.')
    if frt:
        ft = lo.freight_type_of(LOG, l)
        n = lo.freight_slot_count(LOG, l)
        saved = (list(lo.leg_manifest_cars_of(LOG, l)) + [''] * n)[:n]
        got = [c['id'] for c in spec.get('host_cars') or []]
        out.update(ftype=ft, ftypes=list(lo.FREIGHT_TYPES.items()), priority=bool(o.get('intermodal_priority')),
                   slots=[{'pin': saved[i], 'auto': lo.FREIGHT_CARS.get(got[i], {}).get('short', '') if i < len(got) else ''} for i in range(n)],
                   options=[[k, v] for k, v in lo.MANIFEST_CAR_OPTIONS.items()])
    return json.dumps(out, default=str)


# ------------------------------------------------------------------ Quick jump
def jump(tabs_json: str, query: str) -> str:
    import quickjump
    return dumps(quickjump.search_items(A.LOG, json.loads(tabs_json), query, limit=20))


# ------------------------------------------------------------------ Sandbox: scenarios on this device only
SB = {'key': None, 'log': None, 'map': None}
SB_KEEP = ('train_log.csv', 'layover_overrides.csv', 'trip_names.csv', 'cost_overrides.csv', 'leg_functions.csv', 'fares.csv', 'fare_payers.csv', 'promoted.json')


def _sb_dir(name: str) -> str:
    import sandbox
    return os.path.join(sandbox.scenario_root(A.LOG), name)


def sb_load(json_text: str) -> None:
    """Put this device's scenarios (kept in the browser) back in place."""
    import sandbox
    root = sandbox.scenario_root(A.LOG)
    shutil.rmtree(root, ignore_errors=True)
    for name, files in (json.loads(json_text or '{}') or {}).items():
        name = sandbox.clean_name(name)
        os.makedirs(os.path.join(root, name), exist_ok=True)
        for f, text in files.items():
            if f in SB_KEEP:
                with open(os.path.join(root, name, f), 'w', encoding='utf-8') as fh:
                    fh.write(text)
    if not sandbox.scenarios(A.LOG):
        os.makedirs(os.path.join(root, 'Scratch'), exist_ok=True)
    SB['key'] = None


def sb_dump() -> str:
    import sandbox
    out = {}
    for n in sandbox.scenarios(A.LOG):
        out[n] = {}
        for f in SB_KEEP:
            p = os.path.join(_sb_dir(n), f)
            if os.path.exists(p):
                with open(p, encoding='utf-8') as fh:
                    out[n][f] = fh.read()
    return json.dumps(out)


def _sb(name: str):
    """The scenario's own log and map, made again whenever the real log restarted under it."""
    import sandbox

    class Log(sandbox.SandboxLog):
        def next_id(self, fields=None, kind=''):         # the Mac's Log.add_leg passes the leg's fields along
            nums = [int(m.group(1)) for l in self.legs for m in [re.match(r'S(\d+)$', l.leg_id)] if m]
            return f'S{(max(nums) + 1 if nums else 1):03d}'
    key = (name, id(A.LOG))
    if SB['key'] != key:
        log = Log(A.LOG, _sb_dir(name))
        mp = sandbox.SandboxMap(log, A.MAP)
        mp._geocode = lambda n: None
        if A.MAP.__dict__.get('_speeds') is not None:
            mp.__dict__['_speeds'] = A.MAP.__dict__['_speeds']
        SB.update(key=key, log=log, map=mp)
    return SB['log'], SB['map']


def sb_view(name: str = '', mode: str = 'kind', view_json: str = '', arrows: bool = False) -> str:
    import sandbox
    names = sandbox.scenarios(A.LOG)
    name = name if name in names else names[0]
    sb, sm = _sb(name)
    for l in sb.legs:                                    # the Mac's map worker does this in the background
        try:
            sm.route(l, lookup=True)
        except Exception:
            traceback.print_exc()
    prom = sb.promoted()
    cs = costing.leg_costs(sb)
    cost = {c['leg_id']: c for c in cs}
    st = sandbox.stats(sb, sm)
    legs = []
    for l in sb.legs:
        plus = (l.arr.date() - l.dep.date()).days if l.dep and l.arr else 0
        c = cost.get(l.leg_id) or {}
        legs.append({'id': l.leg_id, 'date': l.date, 'service': l.service, 'from': l.o.name, 'to': l.d.name, 'dep': l.dep.strftime('%H%M') if l.dep else '',
                     'arr': (l.arr.strftime('%H%M') + (f' +{plus}' if plus else '')) if l.arr else '', 'miles': l.miles, 'time': l.duration,
                     'people': l.passengers, 'cars': ' › '.join(sb.car_name(x) for x in sb.cars_of(l)), 'cost': c.get('cost'),
                     'kind': costing.CLASSES.get(c.get('cls'), 'Needs a kind'), 'basis': c.get('basis') or '', 'added': prom.get(l.leg_id, '')})
    svg = sm.svg(None, view=json.loads(view_json) if view_json else None, width=1100, mode=mode if mode in logmap.MAP_MODES else 'kind',
                 title=f'Sandbox · {name}', **A.way(arrows)) if sb.legs else ''
    return dumps({'names': names, 'name': name, 'legs': legs, 'svg': svg, 'totals': costing.totals(cs),
                  'stats': {**st, 'moving': lk.fmt_duration(st['moving']), 'span': lk.fmt_duration(int(st['span'])),
                            'people': [sb.single_name(p) for p in st['people']], 'owners': st['owners'][:12]}, 'modes': logmap.MAP_MODES})


def sb_leg(name: str, leg_id: str = '') -> str:
    """The leg form's fields for a sandbox leg."""
    sb, _ = _sb(name)
    real, A.LOG = A.LOG, sb
    try:
        return A.leg_form(leg_id)
    finally:
        A.LOG = real


def sb_save(name: str, leg_id: str, form_json: str) -> str:
    sb, _ = _sb(name)
    row = json.loads(A.build_leg(form_json))['row']
    f = {c: row.get(c, '') for c in lk.COLUMNS if c != 'leg_id'}
    if leg_id:
        sb.edit_leg(leg_id, **f)
    else:
        leg_id = sb.add_leg(**f).leg_id
    SB['key'] = None
    return leg_id


def sb_do(name: str, do: str, arg: str = '') -> str:
    """Scenario and leg housekeeping. Returns the scenario to show next."""
    import sandbox
    if do == 'delete_leg':
        sb, _ = _sb(name)
        sb.delete_leg(arg)
    elif do == 'copy_legs':                          # legs of the real log into the scenario, to change freely
        sb, _ = _sb(name)
        for lid in json.loads(arg):
            l = A.LOG.leg(lid)
            sb.add_leg(**{c: getattr(l, c, '') for c in lk.COLUMNS if c not in ('leg_id', 'l_old')})
    elif do in ('new', 'copy', 'rename'):
        new = sandbox.clean_name(arg)
        if not new:
            raise ValueError('Give it a name.')
        if new != name or do != 'rename':
            if new in sandbox.scenarios(A.LOG):
                raise ValueError('There is already a scenario with that name.')
            if do == 'new':
                os.makedirs(_sb_dir(new))
            elif do == 'copy':
                shutil.copytree(_sb_dir(name), _sb_dir(new), ignore=shutil.ignore_patterns('history', 'cache'))
            else:
                os.rename(_sb_dir(name), _sb_dir(new))
        name = new
    elif do == 'delete':
        shutil.rmtree(_sb_dir(name), ignore_errors=True)
        if not sandbox.scenarios(A.LOG):
            os.makedirs(_sb_dir('Scratch'))
        name = sandbox.scenarios(A.LOG)[0]
    elif do == 'mark':                               # which sandbox legs went into the real log
        _sb(name)[0].set_promoted(json.loads(arg))
    SB['key'] = None
    return name


def sb_records(name: str, ids_json: str, prov: str) -> str:
    """Change records adding sandbox legs to the real log, each under its own provisional id."""
    sb, _ = _sb(name)
    recs = []
    head, _d, num = prov.rpartition('-')
    for i, lid in enumerate(json.loads(ids_json)):
        l = sb.leg(lid)
        row = {c: '' if c == 'l_old' else str(getattr(l, c, '') or '') for c in lk.COLUMNS}
        row['leg_id'] = f'{head}-{int(num) + i}'
        recs.append({'file': 'train_log', 'kind': 'add', 'row': row})
    return json.dumps(recs, ensure_ascii=False)


# ------------------------------------------------------------------ Fuel (energy.py, as the Mac's Trip logistics > Fuel)
def _pax(rows):
    """The pounds a pax-mile as text: numbers go over with two decimals."""
    return [{**r, 'co2_pax': '' if r['co2_pax'] is None else f'{r["co2_pax"]:.3f}'} if 'co2_pax' in r else r for r in rows]


def fuel(axles: bool = True) -> str:
    if energy is None:
        return dumps({'can': False})
    LOG = A.LOG
    rows = energy.trips(LOG, A.MAP, bool(axles))
    s = energy.settings(LOG)
    return dumps({'can': True, 'headline': energy.headline(rows, bool(axles)), 'bad': any(t['verdict'] != 'ok' for t in rows),
                  'rows': _pax(energy.trip_row(t) for t in reversed(rows)), 'months': _pax(energy.month_rows(rows)),
                  'worst': max(rows, key=lambda x: (x['verdict'] != 'ok', x['total']))['id'] if rows else '',
                  'places': energy.fuel_places(LOG, A.MAP) if hasattr(energy, 'fuel_places') else [],
                  'fuel_rule': energy.fuel_rule(LOG) if hasattr(energy, 'fuel_rule') else '',
                  'house_paid': hasattr(energy, 'cost_text'), 'cars': LOG.config.get('cars', {}), 'rules': energy.rules_text(LOG),
                  'settings': energy.setting_rows(LOG) if hasattr(energy, 'setting_rows')
                  else [[k, label, s[k], energy.DEFAULTS[k]] for k, label in energy.SETTINGS]})


def fuel_trip(trip_id: str, axles: bool = True, width: int = 900) -> str:
    LOG = A.LOG
    t = next((x for x in energy.trips(LOG, A.MAP, bool(axles)) if x['id'] == trip_id), None)
    if t is None:
        return dumps(None)
    return dumps({**energy.trip_row(t), 'route': t['route'], 'from': energy.when(t['start']), 'to': energy.when(t['end']),
                  'why': energy.why(t), 'draw': energy.draw_svg(LOG, t, int(width)) if hasattr(energy, 'draw_svg') else '',
                  'svg': '' if hasattr(energy, 'draw_svg') else energy.chart_svg(LOG, t, int(width)), 'names': {c: LOG.car_name(c) for c in t['cars']}, 'fuelling': energy.fuel_rows(t),
                  'tiles': energy.cost_tiles(LOG, t) if hasattr(energy, 'cost_tiles') else [], 'exports': getattr(energy, 'EXPORTS', {}),
                  'carbon': energy.carbon_tiles(t) if hasattr(energy, 'carbon_tiles') else [], 'carbon_text': energy.carbon_text(LOG) if hasattr(energy, 'carbon_text') else '',
                  'legs': _pax(energy.leg_rows(LOG, t)) if hasattr(energy, 'leg_rows') else [], 'stops': energy.stop_rows(LOG, t), 'diesel_usd': t['diesel_usd'], 'battery_usd': t['battery_usd'],
                  'cost': energy.cost_text(t) if hasattr(energy, 'cost_text') else '', 'axle': round(t['axle']), 'house': round(t['house']), 'first': t['legs'][0]})


def fuel_reserve(trip_id: str, axles: bool = True, width: int = 900, car: str = '') -> str:
    """The reserve graph of a trip, for all its cars or one."""
    t = next((x for x in energy.trips(A.LOG, A.MAP, bool(axles)) if x['id'] == trip_id), None)
    return dumps(energy.reserve_svg(A.LOG, t, int(width), car) if t else '')


def fuel_trip_csv(trip_id: str, axles: bool = True, what: str = 'hour') -> str:
    t = next((x for x in energy.trips(A.LOG, A.MAP, bool(axles)) if x['id'] == trip_id), None)
    return dumps(energy.trip_csv(A.LOG, t, what) if t else '')


def fuel_rake(cars: str) -> str:
    return dumps(energy.rake_lines(A.LOG, [c for c in cars]) if cars else [])


def fuel_csv(axles: bool = True) -> str:
    return dumps(energy.report_csv(A.LOG, A.MAP, bool(axles)))
