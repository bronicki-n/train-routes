#!/usr/bin/env python3
"""Packs the public rail map data (data/, py/) small for Log Helper, the Android reference app, into helper/:
  rail.bin   the routing graph: edges, miles, line speeds, fallen flags and geometry
  net.json   what each kind of track is (owner, rights, line name)      (read only when a route is asked for)
  ref.json   stations, yards, commuter stations, lines, railroads, train stops
  base.bin   land, lakes, borders and main lines for the map
and manifest.json, the list of the app's files with their fingerprints: the app checks it for a newer version.
Run it from the repository's top folder after changing data/, py/ or helper/:  python3 tools/make_helper.py
No log data goes in: saved places and the log itself come from the owner's private repository, on the phone."""
import csv, gzip, hashlib, json, os, pickle, shutil, struct, sys
from array import array

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'py'))
sys.dont_write_bytecode = True
import logkit as lk          # noqa: E402
import logmap                # noqa: E402

OUT = os.path.join(ROOT, 'helper')
DATA = os.path.join(ROOT, 'data')
WEB = ('index.html', 'app.js', 'ref.js', 'rail.js', 'log.js', 'map.js', 'rail.bin', 'net.json', 'ref.json', 'base.bin')


def varints(vals) -> bytes:
    out = bytearray()
    for v in vals:
        v = (v << 1) ^ (v >> 63)                 # zigzag: small steps either way stay small
        while v > 127:
            out.append(v & 127 | 128)
            v >>= 7
        out.append(v)
    return bytes(out)


def deltas(vals):
    p = 0
    for v in vals:
        yield v - p
        p = v


def blocks(path, items):
    """[(name, kind, count, bytes)] -> a file: 4-byte header length, JSON header, then the blocks, each 4-aligned."""
    head, body, at = [], b'', 0
    for name, kind, n, b in items:
        b += b'\0' * (-len(b) % 4)
        head.append([name, kind, n, at, len(b)])
        at += len(b)
        body += b
    h = json.dumps(head).encode()
    h += b' ' * (-len(h) % 4)
    with open(path, 'wb') as f:
        f.write(struct.pack('<I', len(h)) + h + body)


def dump(name, data):
    with open(os.path.join(OUT, name), 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, separators=(',', ':'))


def main():
    os.makedirs(OUT, exist_ok=True)
    log = lk.Log(DATA)
    M = logmap.LogMap(log, os.path.join(DATA, 'map_data'))
    M.places = {}                                 # saved places are the log's: the app reads them from there
    net = M.load_net()
    E = len(net.eu)
    flags = M.edge_flags()
    mph = M.speeds()[0]
    gx = [net.gxy[2 * i] for i in range(len(net.gxy) // 2)]
    gy = [net.gxy[2 * i + 1] for i in range(len(net.gxy) // 2)]
    for e in range(E):                            # nodes are the ends of the geometry, so they needn't be stored apart
        a, b = net.goff[e], net.goff[e + 1] - 1
        for k, n in ((a, net.eu[e]), (b, net.ev[e])):
            if (gx[k], gy[k]) != (net.nxy[2 * n], net.nxy[2 * n + 1]):
                raise SystemExit(f'edge {e} does not end at its node')
    with gzip.open(os.path.join(DATA, 'map_data', 'rail_network.pkl.gz'), 'rb') as f:
        big = list(pickle.load(f).get('big') or [1] * net.base_edges)
    for e in range(net.base_edges, E):            # future track, and the halves of a line it joins
        big.append(big[net.split_parent[e]] if e in net.split_parent else 1)
    u16 = lambda v: array('H', v).tobytes()
    blocks(os.path.join(OUT, 'rail.bin'), [
        ('eu', 'dv', E, varints(deltas(net.eu))), ('ev', 'dv', E, varints(deltas(net.ev))),
        ('emi', 'f32', E, array('f', net.emi).tobytes()), ('eat', 'u16', E, u16(net.eat)),
        ('glen', 'v', E, varints(net.goff[e + 1] - net.goff[e] for e in range(E))),
        ('mph', 'u8', E, bytes(mph)), ('flag', 'u16', E, u16(flags)),
        ('big', 'u8', E, bytes(1 if b else 0 for b in big)),
        ('gx', 'dv', len(gx), varints(deltas(gx))), ('gy', 'dv', len(gy), varints(deltas(gy)))])
    dump('net.json', {
        'nodes': len(net.nxy) // 2, 'q': net.q,
        'attrs': [[a[0], a[1], ' '.join(sorted(a[2])), ' '.join(a[3]) if len(a) > 3 else '', a[4] if len(a) > 4 else ''] for a in net.attrs],
        'marks': sorted(net.marks), 'flagCodes': list(M._flag_codes),
        'flagNames': {k: logmap.FLAG_NAMES[k] for k in M._flag_codes if k in logmap.FLAG_NAMES},
        'future': [[e, i['name']] for e, i in net.future_info.items() if i.get('name')]})
    cat = M.catalog()
    pts = [p for p in cat['points'] if not p['id'].startswith('P:')]
    keep = ('id', 'kind', 'name', 'city', 'state', 'type', 'rr', 'rights', 'line', 'track_mi', 'tz', 'lat', 'lon', 'also', 'lines', 'shared')
    dump('ref.json', {
        'points': [{k: p[k] for k in keep if p.get(k) not in (None, '', [])} for p in pts],
        'lines': [[r['id'], r['line'], r['rr'], r['rights'], r['miles'], r['state'], r['near']] for r in cat['lines']],
        'yards': {k: [v[0], v[1], v[3]] for k, v in net.yards.items()},
        'commuter': [[r[c] for c in ('id', 'agency', 'name', 'city', 'state', 'lat', 'lon', 'log_names')] for r in M.commuter_index().rows],
        'stations': [[r.get(c, '') for c in ('code', 'station', 'city', 'state', 'wiki_url', 'tz', 'lat', 'lon', 'log_names')] for r in lk._STATIONS],
        'trainStops': list(M._train_stops().items()), 'markNames': logmap.MARK_NAMES, 'operatorMarks': logmap.OPERATOR_MARKS,
        'railColours': logmap.RAIL_COLOURS, 'spareColours': logmap.SPARE_COLOURS, 'agencies': logmap.AGENCY_NAMES,
        'trainNames': logmap.LogMap.TRAIN_NAMES, 'trainRanges': logmap.LogMap.TRAIN_RANGES,
        'flags': [[c, logmap.FLAG_NAMES.get(c, c)] for c in M._flag_codes if c and c != logmap.FLAG_POST1950],
        'flagJoint': {c: M.joint_owners(c) for c in M._flag_codes if c and M.joint_owners(c)},
        'marks': sorted(net.marks), 'stateTz': lk._STATE_TZ, 'namedStations': lk.NAMED_STATIONS,
        'carRooms': lk.DEFAULT_CAR_ROOMS,
        'defaultStation': [[a, b, c] for (a, b), c in lk.DEFAULT_STATION.items()]})
    base = M.load_base()
    items = []
    for name in ('land', 'lakes', 'states', 'borders', 'rail'):
        ls = base[name]
        items += [(name + 'N', 'v', len(ls), varints(len(a) // 2 for a in ls)),
                  (name + 'X', 'dv', sum(len(a) for a in ls) // 2, varints(deltas([v for a in ls for v in a[0::2]]))),
                  (name + 'Y', 'dv', sum(len(a) for a in ls) // 2, varints(deltas([v for a in ls for v in a[1::2]])))]
    blocks(os.path.join(OUT, 'base.bin'), items)
    shutil.rmtree(os.path.join(DATA, 'map_data', 'cache'), ignore_errors=True)      # what the engine saved for itself
    manifest()


def manifest():
    files = {}
    for n in WEB:
        p = os.path.join(OUT, n)
        if os.path.exists(p):
            b = open(p, 'rb').read()
            files[n] = [hashlib.sha256(b).hexdigest(), len(b)]
            print(f'{n:12} {len(b) / 1024:8.0f} KB, {len(gzip.compress(b)) / 1024:6.0f} KB packed')
    path = os.path.join(OUT, 'manifest.json')
    old = json.load(open(path)) if os.path.exists(path) else {}
    # v goes up when any file changes: the app takes only a higher one. native: what the pages need of the app (Store.java)
    v = old.get('v', 0) + (old.get('files') != files)
    with open(path, 'w') as f:
        json.dump({'v': v, 'native': 1, 'files': files}, f, indent=1)
    print('version', v)


if __name__ == '__main__':
    manifest() if sys.argv[1:] == ['manifest'] else main()
