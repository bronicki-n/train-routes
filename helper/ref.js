/* Log Helper: names. Stations, yards, commuter stations, saved places and railroads, found by what the owner writes, by
   the same rules as Log Studio's logkit.py and logmap.py. Used by the page and by the routing worker. */
'use strict';
const hav = (x1, y1, x2, y2) => {
  const r = Math.PI / 180, p1 = y1 * r, p2 = y2 * r, a = Math.sin((p2 - p1) / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin((x2 - x1) * r / 2) ** 2;
  return 7917.5 * Math.asin(Math.min(1, Math.sqrt(a)));
};
const wordRe = (w, f = 'gu') => new RegExp(`(?<![\\p{L}\\p{N}_])(?:${w})(?![\\p{L}\\p{N}_])`, f);
const ABBREV = [['st', 'saint'], ['ft', 'fort'], ['mt', 'mount'], ['n', 'north'], ['s', 'south'], ['e', 'east'], ['w', 'west']].map(([a, b]) => [wordRe(a), b]);
const NOISE = wordRe('amtrak|station|stations|union|depot|transportation|transit|intermodal|center|centre|terminal|the');
const normName = s => { s = s.toLowerCase().replace(/[–-]/g, ' ').replace(/[.']/g, ''); for (const [a, b] of ABBREV) s = s.replace(a, b); return s.replace(NOISE, ' ').replace(/\s+/g, ' ').trim(); };
const tokens = s => normName(s).split(' ').filter(Boolean).map(t => t.length > 3 && t.endsWith('s') ? t.slice(0, -1) : t);
const cTokens = s => { const t = tokens(s); return t.length ? t : s.toLowerCase().match(/[a-z0-9]+/g) || []; };
const sameList = (a, b) => a.length === b.length && a.every((x, i) => x === b[i]);
const LINE_NOISE = new Set(['sub', 'subdivision', 'subdiv', 'the', 'of']);
const lineTokens = t => new Set((t.toLowerCase().match(/[a-z0-9&]+/g) || []).filter(x => !LINE_NOISE.has(x)));
const titleCase = n => n.replace(/\p{L}+/gu, w => w[0].toUpperCase() + w.slice(1).toLowerCase()).replace(/\(([^)]*)\)/g, (m, x) => `(${x.toUpperCase()})`);
const fmtDur = min => { const t = Math.round(min), h = Math.floor(t / 60), m = t % 60, o = []; if (h) o.push(h === 1 ? '1 hr' : `${h} hrs`); if (m || !h) o.push(m === 1 ? '1 min' : `${m} mins`); return o.join(' '); };
const parts = s => (s || '').split(',').map(x => x.trim()).filter(Boolean);
const STATE = /^(?:[A-Z]{2}|D\.C\.)$/, COORD = /^\s*(-?\d+(?:\.\d+)?)\s*[, ]\s*(-?\d+(?:\.\d+)?)\s*$/;
const AGENCY_WORDS = {septa: 'SEPTA', njt: 'NJT', 'nj transit': 'NJT', njtransit: 'NJT', lirr: 'LIRR', mnr: 'MNR', 'metro-north': 'MNR', 'metro north': 'MNR', mnrr: 'MNR', vre: 'VRE', marc: 'MARC'};
const AGENCY_RE = Object.keys(AGENCY_WORDS).sort((a, b) => b.length - a.length).join('|');
const TRAIN_SYMBOL = '(?:[A-Z]{1,3}-[A-Z0-9]{3,}(?:-\\d{1,2})?|[A-Z]{1,3}\\d{1,4}[A-Z]?(?:-\\d{1,2})?|\\d{1,3}[A-Z]{1,2}(?:-\\d{1,2})?)';
const OP_SPLIT = new RegExp('\\s+(?:No\\.|Special\\b|Switching\\b|Turn\\b)|\\s+["“]|\\s+Z\\s|\\s+(?=' + TRAIN_SYMBOL + '(?![\\w-]))');

/* "Place, ST (0941 +1) {1002}" -> name, time and the train's own {time}, each [hour, minute, days later] */
function parsePlace(text) {
  text = String(text || '').trim();
  const all = [...text.matchAll(/([({])\s*(\d{2})(\d{2})\s*(?:\+\s*(\d+))?\s*([)}])/g)];
  if (!all.length) {
    const b = /\s(\d{2})(\d{2})(?:\s*\+\s*(\d+))?\s*$/.exec(text);
    return b ? {name: text.slice(0, b.index).trim().replace(/,+$/, ''), time: [+b[1], +b[2], +(b[3] || 0)], suffix: ''} : {name: text, suffix: ''};
  }
  const p = {name: text.slice(0, all[0].index).trim().replace(/,+$/, '').trim(), suffix: ''};
  for (const t of all) { const v = [+t[2], +t[3], +(t[4] || 0)]; if (t[1] === '(' && !p.time) p.time = v; else if (t[1] === '{' && !p.hold) p.hold = v; }
  const l = all[all.length - 1]; p.suffix = text.slice(l.index + l[0].length).trimEnd();
  return p;
}
/* A waypoint may wear a mask: "Mannheim, IL as O'Hare Airport (1756)". name is where it is, shown what the log calls it. */
const MASK = /^(.*?\S)\s+as\s+(\S.*)$/;
const unmask = t => { const m = MASK.exec(String(t || '').trim()); return m ? m[1].replace(/,+$/, '') : t || ''; };
function parseWay(text) {
  const p = parsePlace(text), m = MASK.exec(p.name);
  if (m) { p.name = m[1].replace(/,+$/, ''); p.shown = m[2].trim(); } else if (/^\s*as\s+\S/.test(p.suffix)) { p.shown = p.suffix.trim().slice(2).trim(); p.suffix = ''; }
  return p;
}
const trainNumbers = service => service.trim().startsWith('No.') ? [...service.matchAll(/No\.\s*(\d+)\b/g)].map(m => m[1]) : [];
/* The hidden map steering, one item a line or ;-separated */
function parseSteer(text) {
  const out = [];
  for (const raw0 of (text || '').split(/[;\n]+/)) {
    const raw = raw0.trim(); if (!raw) continue;
    let m = /^(prefer|avoid)\s+(.+)$/i.exec(raw);
    if (m) { let rest = m[2].trim(), radius = null; const r = /^(.*?)\s+within\s+(\d+(?:\.\d+)?)\s*(?:mi|miles?)?\.?$/i.exec(rest); if (r) { rest = r[1].trim(); radius = +r[2]; } out.push({kind: m[1].toLowerCase(), text: rest, radius, raw}); continue; }
    m = /^line\s*:?\s*(.+)$/i.exec(raw); if (m) { out.push({kind: 'line', text: m[1].trim(), raw}); continue; }
    m = /^(start|from|end|to)\s*:\s*(.+)$/i.exec(raw); if (m) { out.push({kind: /^(start|from)$/i.test(m[1]) ? 'start' : 'end', text: m[2].trim(), raw}); continue; }
    m = /^(?:via|through|thru|passing|past|by)\s+(.+)$/i.exec(raw); out.push({kind: 'point', text: (m ? m[1] : raw).trim(), raw});
  }
  return out;
}

class Ref {
  /* ref: ref.json; own: {places, config, stations} from the log, any of them missing before the first download */
  constructor(ref, own = {}) {
    this.ref = ref; this.places = own.places || {}; this.config = own.config || {};
    this.stations = own.stations && own.stations.length ? own.stations : ref.stations.map(r => ({code: r[0], station: r[1], city: r[2], state: r[3], wiki_url: r[4], tz: r[5], lat: r[6], lon: r[7], log_names: r[8]}));
    this.byCode = new Map(this.stations.map(r => [r.code, r]));
    this.logNames = new Map(); for (const r of this.stations) for (const n of (r.log_names || '').split('|')) if (n.trim() && !this.logNames.has(n.trim())) this.logNames.set(n.trim(), r);
    this.def = new Map(ref.defaultStation.map(([c, s, code]) => [c + '|' + s, code]));
    this.memo = new Map(); this.cmemo = new Map(); this.marks = new Set(ref.marks);
    this.opMarks = {...ref.operatorMarks, ...(this.config.map_operator_marks || {})};
    this.names = {...ref.markNames};
    for (const [op, m] of Object.entries(this.opMarks)) if (m.length === 1 && !(m[0] in this.names)) this.names[m[0]] = op;
    Object.assign(this.names, this.config.mark_names || {});
    this.future = new Map();                        // name -> midpoint, once the network is read
  }
  station(name) { if (!name) return null; if (!this.memo.has(name)) this.memo.set(name, this._station(name)); return this.memo.get(name); }
  _station(name) {
    const own = this.logNames.get(name); if (own) return own;
    const S = this.stations, ps = parts(name), last = ps[ps.length - 1], state = ps.length && STATE.test(last) ? last.replace('D.C.', 'DC') : null, first = ps.length ? tokens(ps[0]) : [];
    for (const [k, code] of Object.entries(this.ref.namedStations)) if (sameList(first, tokens(k)) && this.byCode.has(code) && (!state || this.byCode.get(code).state === state)) return this.byCode.get(code);
    if (state && ps.length >= 2) {
      const c = normName(ps[ps.length - 2]), sub = ps.length > 2 ? ps[0] : '', here = S.filter(r => r.state === state);
      let cand = here.filter(r => c && ((r._n ??= normName(r.station)) === c || (r._c ??= normName(r.city)) === c || r._n.startsWith(c + ' ')));
      const want = sub ? new Set(tokens(sub)) : new Set();
      if (want.size) cand = (cand.length ? cand : here).filter(r => { const t = new Set(tokens(r.station)); return [...want].every(x => t.has(x)); });
      return this.mainOf(cand, c, state);
    }
    if (!state && ps.length === 1) {
      const want = first; if (!want.length) return null;
      const has = t => { const s = new Set(tokens(t)); return want.every(x => s.has(x)); };
      const hits = S.filter(r => has(r.station) || (r.wiki_url && has(r.wiki_url.split('/').pop().replace(/_/g, ' '))));
      if (hits.length === 1) return hits[0];
      const c = normName(ps[0]), here = c ? S.filter(r => (r._c ??= normName(r.city)) === c) : []; if (new Set(here.map(r => r.state)).size === 1) return this.mainOf(here, c, here[0].state);      // a bare city that is in one state only
    }
    return null;
  }
  /* The one of a city's stations that its name alone means: never the airport's or the fairground's while it has another */
  mainOf(cand, c, state) {
    if (cand.length > 1) { const pref = this.def.get(c + '|' + state), a = cand.filter(r => r.code === pref), b = cand.filter(r => normName(r.station) === c), x = cand.filter(r => !/\bairport\b|\bfair\b/i.test(r.station)); cand = a.length ? a : b.length ? b : x.length ? x : cand; }
    return cand[0] || null;
  }
  /* How to write a station so that it is found again: 'Newark, NJ' for Penn, 'Newark Liberty International Airport, NJ' for the airport */
  label(r) { this._lb ??= new Map(); if (!this._lb.has(r.code)) this._lb.set(r.code, (r.state ? [`${r.city}, ${r.state}`, `${r.station}, ${r.state}`, `${r.station}, ${r.city}, ${r.state}`] : []).find(n => (this.station(n) || {}).code === r.code) || r.code); return this._lb.get(r.code); }
  /* A station's code, then those of its city's others when the text names just the city */
  codesOf(text, r) { return [r.code, ...(normName((text || '').split(',')[0]) === normName(r.city) ? this.stations.filter(x => x.code !== r.code && x.city === r.city && x.state === r.state).map(x => x.code) : [])]; }
  _comm() {
    if (!this.comm) {
      this.comm = this.ref.commuter.map(r => ({id: r[0], agency: r[1], name: r[2], city: r[3], state: r[4], lat: +r[5], lon: +r[6], tok: cTokens(r[2]), town: cTokens(r[3] || '')}));
      this.cAlias = new Map(); this.ref.commuter.forEach((r, i) => { for (const n of (r[7] || '').split('|')) if (n.trim()) this.cAlias.set(n.trim(), this.comm[i]); });
    }
    return this.comm;
  }
  commuter(name) { if (!this.cmemo.has(name)) this.cmemo.set(name, this._commuter(name)); return this.cmemo.get(name); }
  _commuter(name) {
    let text = (name || '').trim(); if (!text) return null;
    const rows = this._comm(); if (this.cAlias.has(text)) return this.cAlias.get(text);
    let agency = null, m = new RegExp(`^(${AGENCY_RE})\\s*[:\\-]?\\s+(.+)$`, 'i').exec(text);
    if (m) { agency = AGENCY_WORDS[m[1].toLowerCase()]; text = m[2]; }
    m = new RegExp(`\\s*\\((${AGENCY_RE})\\)`, 'i').exec(text);
    if (m) { agency = AGENCY_WORDS[m[1].toLowerCase()]; text = (text.slice(0, m.index) + text.slice(m.index + m[0].length)).trim(); }
    if (!agency && /\byard\b/i.test(text)) return null;
    let ps = parts(text), state = null;
    if (ps.length >= 2 && STATE.test(ps[ps.length - 1])) { state = ps.pop().replace('D.C.', 'DC'); }
    if (!ps.length) return null;
    const first = cTokens(ps[0]), town = ps.length > 1 ? cTokens(ps[1]) : null; if (!first.length) return null;
    const cand = rows.filter(r => (!agency || r.agency === agency) && (!state || r.state === state));
    let hit = cand.filter(r => sameList(r.tok, first) && (!town || sameList(r.town, town)));
    if (!hit.length && !town && state) { hit = cand.filter(r => sameList(r.town, first)); if (new Set(hit.map(r => r.tok.join(' '))).size > 1) hit = hit.filter(r => sameList(r.tok, first)); }
    if (!hit.length) return null;
    const a = hit[0]; return hit.every(r => hav(a.lon, a.lat, r.lon, r.lat) < .3) ? a : null;
  }
  yardKey(name) {
    const m = /^\s*(.+?)\s+yard\b/i.exec(name || ''), ps = parts(name); if (!m || !ps.length || !/^[A-Z]{2}$/.test(ps[ps.length - 1])) return null;
    const k = m[1].toUpperCase(), s = ps[ps.length - 1]; return [`${k}|${s}`, `${k} YARD|${s}`].find(x => x in this.ref.yards) || null;
  }
  futurePoint(text) { return this.future.get((text.toLowerCase().match(/[a-z0-9&]+/g) || []).join(' ')) || null; }
  /* [lon, lat, what it is] for a place name, or null: this app never looks a new name up on the internet */
  place(name) {
    name = unmask(name); const p = this.places[name]; if (p && p.source === 'manual') return [p.lon, p.lat, 'manual'];
    const st = this.station(name); if (st && st.lat && st.lon) return [+st.lon, +st.lat, 'Amtrak ' + st.code];
    const c = this.commuter(name); if (c) return [c.lon, c.lat, `${this.ref.agencies[c.agency] || c.agency} ${c.name}`];
    const y = this.yardKey(name); if (y) { const v = this.ref.yards[y]; return [v[0], v[1], 'NARN yard ' + titleCase(y.split('|')[0])]; }
    return this.futurePoint(name || '') || (p ? [p.lon, p.lat, p.source || 'OpenStreetMap'] : null);
  }
  /* The same, for anything steering takes: "lat, lon" and Amtrak codes too */
  point(text) {
    text = unmask(text); const m = COORD.exec(text); if (m) { let lat = +m[1], lon = +m[2]; if (lon > 0 && lat < 0) [lat, lon] = [lon, lat]; return [lon, lat, 'coordinates']; }
    const code = text.trim(); if (/^(?:[A-Z]{3}|[a-z]{3})$/.test(code)) { const r = this.byCode.get(code.toUpperCase()); if (r && r.lat) return [+r.lon, +r.lat, 'Amtrak ' + r.code]; }
    return this.futurePoint(text) || this.place(text);
  }
  town(text) { const t = (text || '').trim(), r = /^[A-Za-z]{3}$/.test(t) && this.byCode.get(t.toUpperCase()); return r ? this.label(r) : t; }
  /* 'CN', 'Norfolk Southern', 'NS & CSX' -> reporting marks; null if any part is unknown */
  railroad(text) {
    this.opLower ??= Object.fromEntries(Object.entries(this.opMarks).map(([k, v]) => [k.toLowerCase(), v]));
    const out = new Set();
    for (const p of text.trim().split(/\s*(?:,|&|\/|\band\b)\s*/)) { if (!p) continue; if (this.marks.has(p.toUpperCase())) out.add(p.toUpperCase()); else if (p.toLowerCase() in this.opLower) this.opLower[p.toLowerCase()].forEach(x => out.add(x)); else if (p.toUpperCase() === 'CSX') out.add('CSXT'); else return null; }
    return out.size ? out : null;
  }
  /* 'MILW', 'Milwaukee Road', 'flag UP', 'GN and NP' -> fallen flags (c. 1950 owners); null if any part is unknown */
  flagCodes(text) {
    if (!this.flagBy) { this.flagBy = new Map(); for (const [c, n] of this.ref.flags || []) for (const k of [n, n.replace(/\s*\(.*?\)/g, ''), c]) this.flagBy.set(k.trim().toLowerCase(), c); }
    const t = text.trim().replace(/^(?:fallen\s+)?flag(?:\s*:\s*|\s+)/i, ''), one = x => this.flagBy.get(x.trim().replace(/^the\s+/i, '').toLowerCase());
    if (one(t)) return new Set([one(t)]);
    const got = t.split(/\s*(?:,|\/|\s&\s|\band\b)\s*/).filter(x => x.trim()).map(one); return got.length && got.every(Boolean) ? new Set(got) : null;
  }
  /* What 'prefer X' means: {marks} or {flags}. Today's railroads come first; 'flag X' is always the flag. */
  preferOf(text) {
    if (/^(?:fallen\s+)?flag(?:\s*:|\s)/i.test(text.trim())) return {flags: this.flagCodes(text)};
    const marks = this.railroad(text); return marks ? {marks} : {flags: this.flagCodes(text)};
  }
  flagName(c) { return (this._fn ??= new Map((this.ref.flags || []).map(f => [f[0], f[1]]))).get(c) || c; }
  flagTitle(c) { const n = this.flagName(c); return n.includes(c) ? n : `${n} (${c})`; }
  flagSteer(c) { return this.railroad(c) ? `prefer flag ${c}` : `prefer ${c}`; }
  operator(service) {
    const s = service.trim(); let n;
    if (s.startsWith('No.') || s.toLowerCase().startsWith('amtrak')) n = 'Amtrak'; else n = s.split('/')[0].split(OP_SPLIT)[0].trim() || s;
    return (this.config.operator_aliases || {})[n] || n;
  }
  tz(name) {
    const raw = (name || '').trim(), m = COORD.exec(raw), S = this.stations;
    if (m) { let lat = +m[1], lon = +m[2]; if (lon > 0 && lat < 0) [lat, lon] = [lon, lat]; let b = null; for (const r of S) if (r.lat && r.tz) { const d = (r.lat - lat) ** 2 + ((r.lon - lon) * .7) ** 2; if (!b || d < b[0]) b = [d, r]; } if (b) return b[1].tz; }
    if (/^[A-Z]{3}$/.test(raw) && (this.byCode.get(raw) || {}).tz) return this.byCode.get(raw).tz;
    const st = this.station(name); if (st && st.tz) return st.tz;
    for (const [k, v] of Object.entries(this.config.station_tz || {})) if (raw.toLowerCase().includes(k.toLowerCase())) return v;
    const all = [...raw.matchAll(/,\s*([A-Z]{2})\b/g)]; if (all.length) return this.ref.stateTz[all[all.length - 1][1]] || 'America/New_York';
    const p = this.places[raw]; return p && p.lat != null && p.lon != null ? this.tz(`${p.lat}, ${p.lon}`) : 'America/New_York';      // no state written: where the map has it
  }
  colours(keys) { const spare = [...this.ref.spareColours], out = {}; for (const k of keys) out[k] = this.ref.railColours[k] || spare.shift() || '#8a8a8a'; return out; }
  trainName(t, logged = {}) {
    if (t in logged) return logged[t]; if (t in this.ref.trainNames) return this.ref.trainNames[t];
    const n = /^\d+$/.test(t) ? +t : -1; for (const [a, b, name] of this.ref.trainRanges) if (a <= n && n <= b) return name;
    return n > 1000 && n < 1300 ? this.trainName(String(n - 1000), logged) : '';
  }
}
/* Minutes a time zone is ahead of UTC at a clock time there */
const TZF = new Map();
function utcOff(tz, y, m, d, h = 12, mi = 0) {
  let f = TZF.get(tz); if (!f) { try { f = new Intl.DateTimeFormat('en-US', {timeZone: tz, hourCycle: 'h23', year: 'numeric', month: 'numeric', day: 'numeric', hour: 'numeric', minute: 'numeric'}); } catch { return utcOff('America/New_York', y, m, d, h, mi); } TZF.set(tz, f); }
  const at = Date.UTC(y, m - 1, d, h, mi), off = ms => { const p = {}; for (const x of f.formatToParts(ms)) p[x.type] = +x.value; return (Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute) - ms) / 60000; };
  return off(at - off(at) * 60000);
}
function parseDate(t) {
  t = String(t || '').trim(); let m = /^(\d{1,2})[./](\d{1,2})[./](\d{2}|\d{4})$/.exec(t); if (m) return [m[3].length === 2 ? 2000 + +m[3] : +m[3], +m[1], +m[2]];
  m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(t); return m ? [+m[1], +m[2], +m[3]] : null;
}
if (typeof module !== 'undefined') Object.assign(globalThis, {hav, Ref, parsePlace, parseWay, unmask, parseSteer, trainNumbers, lineTokens, titleCase, fmtDur, utcOff, parseDate, parts, tokens, normName, STATE, COORD});
