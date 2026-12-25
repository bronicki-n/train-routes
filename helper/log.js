/* Log Helper: reading the log's own files (CSV as Log Studio writes them). Nothing here changes them. */
'use strict';
function readCsv(t) {
  const rows = []; let r = [], f = '', i = 0; const n = t.length; if (t.charCodeAt(0) === 0xFEFF) i = 1;
  while (i < n) {
    if (t[i] === '"') { let j = i + 1; for (;;) { const k = t.indexOf('"', j); if (k < 0) { f += t.slice(j); i = n; break; } f += t.slice(j, k); if (t[k + 1] === '"') { f += '"'; j = k + 2; } else { i = k + 1; break; } } }
    let j = i; while (j < n && t[j] !== ',' && t[j] !== '\n' && t[j] !== '\r') j++;
    f += t.slice(i, j); r.push(f); f = '';
    if (j >= n) { rows.push(r); r = []; break; }
    if (t[j] === ',') { i = j + 1; if (i >= n) { r.push(''); rows.push(r); r = []; } continue; }
    if (t[j] === '\r' && t[j + 1] === '\n') j++; i = j + 1; rows.push(r); r = [];
  }
  const h = rows.shift() || []; return rows.filter(x => x.length > 1 || x[0]).map(x => { const o = {}; h.forEach((k, a) => { o[k.trim()] = x[a] || ''; }); return o; });
}
const PARTICLES = new Set(['de', 'del', 'van', 'von', 'la', 'le', 'da', 'di', 'du', 'der']);
const surname = full => { const w = full.split(/\s+/); return w.length >= 3 && PARTICLES.has(w[w.length - 2].toLowerCase()) ? w.slice(-2).join(' ') : w[w.length - 1]; };
/* 'Ann, Bob & Cy Smith; Dee Jones' -> full names */
function parsePeople(manifest, aliases = {}) {
  const s = (manifest || '').trim(), out = []; if (!s || s.toUpperCase() === 'EMPTY') return out;
  for (let g of s.split(';')) {
    g = g.trim().replace(/\s+et\s+al\.?$/, '').trim().replace(/\s+and\s+/g, ' & '); const t = g.split(/[,&]/).map(x => x.trim()).filter(Boolean); if (!t.length) continue;
    if (t[t.length - 1].split(/\s+/).length === 1) { out.push(...t); continue; }
    const sn = surname(t[t.length - 1]); t.forEach((x, i) => out.push(i === t.length - 1 || x.split(/\s+/).filter(w => !/^["“”'].*["“”']$/.test(w)).length > 1 ? x : `${x} ${sn}`));
  }
  return out.map(p => p.replace(/\s+/g, ' ').trim()).map(p => aliases[p] || p);
}
const minutesOf = t => { const h = /(\d+)\s*(?:hrs?|hours?)\b/.exec(t || ''), m = /(\d+)\s*(?:mins?|minutes?)\b/.exec(t || ''); return (h ? +h[1] * 60 : 0) + (m ? +m[1] : 0); };
const expandRooms = spec => String(spec || '').split(',').flatMap(p => { p = p.trim(); let m = /^(\d+)\s*[-–]\s*(\d+)$/.exec(p); const run = (a, b, f) => Array.from({length: b - a + 1}, (_, i) => f(a + i)); if (m) return run(+m[1], +m[2], String); m = /^([A-Za-z])\s*[-–]\s*([A-Za-z])$/.exec(p); return m ? run(m[1].toUpperCase().charCodeAt(0), m[2].toUpperCase().charCodeAt(0), x => String.fromCharCode(x)) : p ? [p] : []; });

class LogData {
  /* f: the raw text of the files, any of them missing */
  constructor(f) {
    const json = (t, d) => { try { return t ? JSON.parse(t) : d; } catch { return d; } }, csv = t => t ? readCsv(t) : [];
    this.config = json(f.config, {}); this.rev = json(f.rev, {}); this.legs = csv(f.legs); this.f = f; this.csv = csv; this.json = json;
    const al = this.config.name_aliases || {}; this.aliases = al;
    for (const l of this.legs) { l.o = parsePlace(l.origin); l.d = parsePlace(l.dest); l.people = parsePeople(l.passengers, al); l.cars = [...(l.consist || this.config.default_consist || '').trim().toUpperCase()].filter(c => /[A-Z]/.test(c)); l.vias = (l.via || '').split(';').filter(x => x.trim()).map(parsePlace); l.day = (parseDate(l.date) || [0, 0, 0]).map((x, i) => String(x).padStart(i ? 2 : 4, '0')).join('-'); }
    this.byId = new Map(this.legs.map(l => [l.leg_id, l]));
  }
  lazy(k, make) { const v = make(); Object.defineProperty(this, k, {value: v}); return v; }
  get threads() { return this.lazy('threads', () => this.csv(this.f.threads).map(t => { t.people = parsePeople(t.participants, this.aliases); t.day = (parseDate(t.date) || [0, 0, 0]).map((x, i) => String(x).padStart(i ? 2 : 4, '0')).join('-'); return t; })); }
  get rooms() { return this.lazy('rooms', () => this.csv(this.f.rooms).map(r => { r.people = r.occupants.split(';').map(x => x.trim()).filter(Boolean); return r; }).filter(r => r.people.length)); }
  get virtual() { return this.lazy('virtual', () => { const m = new Map(); for (const v of this.csv(this.f.virtual)) { if (!m.has(v.leg_id)) m.set(v.leg_id, []); m.get(v.leg_id).push(v.name); } return m; }); }
  get cars() { return this.config.cars || {}; }
  aboard(l) { return [...new Set([...l.people, ...(this.virtual.get(l.leg_id) || [])])]; }
  functionOf(id) { this.funcs ??= Object.fromEntries(this.csv(this.f.functions).map(r => [r.leg_id, r.function])); return this.funcs[id] || ''; }
  carRooms(code, dflt) { const own = Object.entries(this.config.car_rooms || {}).find(([k]) => k === code || k.toLowerCase() === (this.cars[code] || '').toLowerCase()); return ((own && own[1]) || dflt[code] || []).flatMap(([kind, rooms, cap]) => expandRooms(rooms).map(room => ({room, kind, cap}))); }
  /* The number each leg is shown by (Log.no on the Mac): L001... in the log's order; Barn shuttles and short switches have series of their
     own. leg_id is only a key: never shown (owner, 25 Dec 2026) */
  get nos() {
    return this.lazy('nos', () => {
      const homes = (this.config.home_cities || ['Philadelphia, PA', 'Washington, DC']).map(x => x.toLowerCase()), n = {L: 0, B: 0, S: 0}, city = t => t.split(',').slice(-2).map(x => x.trim()).join(', ').toLowerCase().replace('d.c.', 'dc');
      return new Map(this.legs.map(l => {
        const type = (l.leg_type || '').trim().toLowerCase(), moves = ['sked', 'special', 'switch'].includes(type) ? type === 'switch' : /switching/i.test(l.service || ''), a = city(l.o.name);
        const k = !moves ? 'L' : a === city(l.d.name) && homes.includes(a) ? 'B' : 'S';
        return [l.leg_id, k + String(++n[k]).padStart(k === 'L' ? 3 : 2, '0')];
      }));
    });
  }
  no(id) { return this.nos.get(id) || (/^[LBS]\d+_\d{8}$|^K\d{6}$/.test(id || '') ? 'a deleted leg' : id || ''); }
  /* The next number in each series, for a leg added at the end */
  get next() {
    return this.lazy('next', () => {
      const all = [...this.nos.values()], n = (k, w) => k + String(all.filter(x => x[0] === k).length + 1).padStart(w, '0'), top = Math.max(0, ...this.threads.map(t => +((/^T(\d+)$/.exec(t.thread_id) || [0, 0])[1]))) + 1;
      return [['Leg', n('L', 3)], ['Switch', n('S', 2)], ['Barn shuttle', n('B', 2)], ['Thread', 'T' + String(top).padStart(3, '0')]];
    });
  }
  get board() {
    return this.lazy('board', () => {
      const m = new Map(), get = n => { if (!m.has(n)) m.set(n, {name: n, miles: 0, legs: 0, minutes: 0, virtual: 0, threads: 0, last: null}); return m.get(n); };
      for (const l of this.legs) for (const p of l.people) { const s = get(p); s.miles += +l.miles || 0; s.legs++; s.minutes += minutesOf(l.duration); s.last = l; }
      for (const l of this.legs) for (const p of this.virtual.get(l.leg_id) || []) if (!l.people.includes(p)) get(p).virtual++;
      for (const t of this.threads) for (const p of t.people) get(p).threads++;
      const rows = [...m.values()].sort((a, b) => b.miles - a.miles || b.legs - a.legs || b.virtual + b.threads - a.virtual - a.threads || (a.name < b.name ? -1 : 1)); rows.forEach((r, i) => { r.rank = r.legs ? i + 1 : 0; }); return rows;
    });
  }
  get fleet() { return this.lazy('fleet', () => Object.entries(this.cars).map(([code, name]) => { const legs = this.legs.filter(l => l.cars.includes(code)), last = legs[legs.length - 1]; return {code, name, legs: legs.length, miles: legs.reduce((a, l) => a + (+l.miles || 0), 0), last}; })); }
  /* Everything written the same way again and again, newest use first: services, places */
  names(kind) {
    this._names ??= {}; if (this._names[kind]) return this._names[kind];
    const m = new Map(), add = (n, l) => { if (!n) return; if (!m.has(n)) m.set(n, {name: n, legs: []}); m.get(n).legs.push(l); };
    for (const l of this.legs) { if (kind === 'services') add(l.service, l); else { add(l.o.name, l); if (l.d.name !== l.o.name) add(l.d.name, l); for (const v of l.vias) if (v.name !== l.o.name && v.name !== l.d.name) add(v.name, l); } }
    return this._names[kind] = [...m.values()].sort((a, b) => b.legs.length - a.legs.length || (a.name < b.name ? -1 : 1));
  }
  /* Which waypoint of the list a name means, as Log Studio's Waypoints tab counts it */
  keyOf(ref, text) {
    const t = (text || '').trim(); if (!t || COORD.test(t)) return ''; const p = ref.places[t]; if (p && p.source === 'manual') return 'P:' + t;
    if (/^(?:[A-Z]{3}|[a-z]{3})$/.test(t)) return 'S:' + t.toUpperCase();
    const s = ref.station(t); if (s) return 'S:' + s.code; const c = ref.commuter(t); if (c) return 'C:' + c.id; const y = ref.yardKey(t); return y ? 'Y:' + y : 'P:' + t;
  }
  stationFor(ref, i, which) {
    const n = this.legs[i][which].name, st = ref.station(n); if (!st) return null; const key = x => { const c = (ref.places[x] || {}).counts_as || x, p = parts(c); return p.length >= 2 && STATE.test(p[p.length - 1]) ? p.slice(-2).join(', ').toLowerCase().replace('d.c.', 'dc') : c.toLowerCase(); };
    if ((n.match(/,/g) || []).length === 1) { const nb = which === 'o' ? i > 0 && this.legs[i - 1].d.name : i + 1 < this.legs.length && this.legs[i + 1].o.name; if (nb && (nb.match(/,/g) || []).length >= 2 && key(nb) === key(n)) return ref.station(nb); }
    return st;
  }
  usage(ref) {
    if (this._use) return this._use; const m = new Map(), lineTok = ref.ref.lines.map(l => [l[0], lineTokens(l[1])]);
    const note = (k, which, l) => { if (!m.has(k)) m.set(k, {legs: [], steer: [], last: ''}); const u = m.get(k); if (!u[which].includes(l.leg_id)) u[which].push(l.leg_id); if (l.day > u.last) u.last = l.day; };
    this.legs.forEach((l, i) => {
      for (const w of ['o', 'd']) { const n = l[w].name, p = ref.places[n], st = p && p.source === 'manual' ? null : this.stationFor(ref, i, w); note(st ? 'S:' + st.code : this.keyOf(ref, n) || 'P:' + n, 'legs', l); }
      for (const it of parseSteer(l.map_via)) { if (['point', 'start', 'end'].includes(it.kind)) { const k = this.keyOf(ref, it.text); if (k) note(k, 'steer', l); } else if (it.kind === 'line') { const want = [...lineTokens(it.text)]; if (want.length) for (const [id, t] of lineTok) if (want.every(x => t.has(x))) note(id, 'steer', l); } }
    });
    return this._use = m;
  }
}
if (typeof module !== 'undefined') Object.assign(globalThis, {readCsv, parsePeople, LogData, minutesOf});
