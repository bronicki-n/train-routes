/* Log Helper: the screens. Everything shown comes from files kept on the phone; Native (the Android side) checks for
   newer ones and swaps them in when told to, or when a session ends. Read-only: it never writes to the log. */
'use strict';
const $ = (s, e = document) => e.querySelector(s), esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const num = (x, d = 0) => (+x || 0).toLocaleString('en-US', {minimumFractionDigits: d, maximumFractionDigits: d}), N = window.Native, nat = (f, ...a) => { try { return N && N[f] ? N[f](...a) : ''; } catch (e) { console.error(e); return ''; } };
const S = Object.assign({tab: 'nav', nav: {o: '', d: '', via: [], steer: '', service: '', asked: [], more: false}, recent: [], way: {seg: 'points', q: '', kind: '', state: '', id: ''}, trains: {seg: 'pair', o: '', d: '', q: '', no: ''}, log: {seg: 'legs', q: '', id: ''}, people: {q: '', name: ''}, cars: {code: '', leg: ''}}, (() => { try { return JSON.parse(localStorage.getItem('h') || '{}'); } catch { return {}; } })());
const save = () => { try { localStorage.setItem('h', JSON.stringify(S)); } catch { /* private mode */ } };
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'], niceDay = d => { const p = d.split('-'); return `${MONTHS[+p[1] - 1] || '?'} ${+p[2]}, ${p[0]}`; };
const hm = t => t ? String(t[0]).padStart(2, '0') + String(t[1]).padStart(2, '0') + (t[2] ? ` +${t[2]}` : '') : '', shortId = id => L ? L.no(id) : id;
const TZ = {'America/New_York': 'Eastern', 'America/Toronto': 'Eastern', 'America/Detroit': 'Eastern', 'America/Chicago': 'Central', 'America/Winnipeg': 'Central', 'America/Denver': 'Mountain', 'America/Boise': 'Mountain', 'America/Phoenix': 'Arizona', 'America/Los_Angeles': 'Pacific', 'America/Vancouver': 'Pacific'};
const zone = z => TZ[z] || (z || '').split('/').pop().replace(/_/g, ' ');
const seg = (id, opts, cur) => `<div class="seg" id="${id}" role="group">${opts.map(([k, l]) => `<button data-k="${k}" aria-pressed="${k === cur}">${esc(l)}</button>`).join('')}</div>`;
const legLinks = ids => ids.map(id => `<button class="chip" data-leg="${esc(id)}">${esc(shortId(id))}</button>`).join('');
const show_ = c => c === '#1E1E1E' || c === '#1b1b1b' ? '#0b0b0b' : c;
let L = null, REF = null, TXT = {}, NOW = {};

function toast(t) { let e = $('#toast'); if (!e) { e = document.createElement('div'); e.id = 'toast'; e.setAttribute('role', 'status'); } ($('#dlg').open ? $('#dlg') : document.body).append(e); e.textContent = t; e.hidden = false; clearTimeout(toast.t); toast.t = setTimeout(() => { e.hidden = true; }, 2200); }
async function copy(t) { if (N && N.copy) nat('copy', t); else { try { await navigator.clipboard.writeText(t); } catch { /* shown on screen anyway */ } } toast(`Copied “${t}”`); }

// ---------------------------------------------------------------- the routing worker, started once the screen is up
const get = (p, kind = 'text') => fetch(p).then(r => r.ok ? r[kind]() : kind === 'text' ? '' : null).catch(() => kind === 'text' ? '' : null);
let WK = null, seq = 0; const waits = new Map();
function worker() {
  return WK ||= (async () => {
    const [a, b, c, rail, net, schedule] = await Promise.all([get('ref.js'), get('log.js'), get('rail.js'), get('rail.bin', 'arrayBuffer'), get('net.json', 'json'), get('/log/amtrak_schedule.csv')]);
    const w = new Worker(URL.createObjectURL(new Blob([a, '\n', b, '\n', c], {type: 'text/javascript'})));
    w.onmessage = e => { const m = e.data, h = waits.get(m.id); if (!h) return; if (m.part) { h.part(m.part); return; } waits.delete(m.id); if (m.error) h.no(new Error(m.error)); else h.ok(m.value); };
    w.onerror = e => console.error(e.message);
    const send = (m, part, move = []) => new Promise((ok, no) => { m.id = ++seq; waits.set(m.id, {ok, no, part}); w.postMessage(m, move); });
    await send({op: 'init', rail, net, ref: REF.ref, own: {places: REF.places, config: REF.config}, text: {stations: TXT.stations, legs: TXT.legs, schedule}}, null, [rail]);
    return {call: (op, ...args) => send({op, args}), explore: (q, part) => send({op: 'explore', q}, part), timetable: !!schedule};
  })();
}
let mapJs = null; const maps = () => mapJs ||= (async () => { await Promise.all(['rail.js', 'map.js'].map(s => new Promise((ok, no) => { const e = document.createElement('script'); e.src = s; e.onload = ok; e.onerror = no; document.head.append(e); }))); readBase(await get('base.bin', 'arrayBuffer')); })();
/* A map in a box: routes, pins, and what track is where you tap */
async function mapIn(box, routes, pins) {
  if (box.map) { box.map.set(routes, pins); return box.map; }
  box.classList.add('map'); box.innerHTML = '<div class="say" hidden></div><div class="z"><button data-z="2" aria-label="Zoom in">+</button><button data-z=".5" aria-label="Zoom out">−</button><button data-z="0" aria-label="Fit the map" style="font-size:13px">Fit</button></div>';
  await maps(); if (!box.isConnected) return null; if (box.map) { box.map.set(routes, pins); return box.map; }
  const say = $('.say', box), m = box.map = new MapView(box, {tracks: async b => (await worker()).call('tracks', b), colours: k => REF.colours(k.filter(x => !(x in MAPC))),
    tap: async (lon, lat, r) => { const t = await (await worker()).call('trackAt', lon, lat, r); say.hidden = !t; m.spot = t && t.pt; m.redraw(); if (t) say.innerHTML = `<b>${esc(t.line || 'Unnamed track')}</b><br>${esc(t.owners.join(' & '))}${t.rights.length ? `<br>Rights: ${esc(t.rights.join(', '))}` : ''}<br>${esc(t.kind)}, ${t.mph} mph${t.flag ? `, once ${esc(t.flag)}` : ''}<br><span class="code">${t.pt[1].toFixed(5)}, ${t.pt[0].toFixed(5)}</span>`; }});
  $('.z', box).onclick = e => { const z = e.target.dataset.z; if (z === '0') m.fit(); else if (z) m.by(+z); }; say.onclick = () => { say.hidden = true; m.spot = null; m.redraw(); };
  m.set(routes, pins); return m;
}

// ---------------------------------------------------------------- place boxes that suggest names as you type
let SUG = null;
function suggest(text) {
  if (!SUG) {
    SUG = []; const seen = new Set(), add = (t, sub, w) => { if (t && !seen.has(t)) { seen.add(t); SUG.push({t, sub, w, hay: (t + ' ' + sub).toLowerCase()}); } };
    if (L) for (const p of L.names('places')) add(p.name, `${p.legs.length} leg${p.legs.length === 1 ? '' : 's'}`, 1000 + p.legs.length);
    for (const n of Object.keys(REF.places)) add(n, 'saved place', 900);
    const calls = new Map(); for (const [, pats] of REF.ref.trainStops) for (const c of new Set(pats.flat())) calls.set(c, (calls.get(c) || 0) + 1);      // the busiest first: Newark Penn before Delaware's
    for (const p of REF.ref.points) add(p.kind === 'Amtrak station' ? stationName(p) : p.type, p.kind === 'Amtrak station' ? p.type : p.kind === 'NARN yard' ? 'yard' : p.kind.replace(' station', ''), p.kind === 'Amtrak station' ? 500 + Math.min(390, calls.get(p.type) || 0) : p.kind === 'NARN yard' ? 100 : 200);
  }
  const q = text.trim().toLowerCase(); if (!q) return []; const w = q.split(/[\s,]+/).filter(Boolean), code = /^[a-z]{3}$/.test(q) && REF.byCode.get(q.toUpperCase());
  const hits = SUG.filter(x => w.every(y => x.hay.includes(y))).map(x => [x, x.w + (x.hay.startsWith(q) ? 5000 : 0)]).sort((a, b) => b[1] - a[1]).slice(0, 8).map(x => x[0]);
  if (code) { const t = stationName({id: 'S:' + code.code, name: code.station, city: code.city, state: code.state, type: code.code}); return [{t, sub: code.code}, ...hits.filter(h => h.t !== t)].slice(0, 8); }
  return hits;
}
/* How a leg's origin or destination names this station: as the log does, else the shortest name that finds exactly it */
function stationName(p) {
  const code = p.id.slice(2); if (L && !stationName.log) { stationName.log = new Map(); for (const x of L.names('places')) { const s = REF.station(x.name); if (s && !stationName.log.has(s.code)) stationName.log.set(s.code, x.name); } }
  const mine = L && stationName.log.get(code); if (mine) return mine;                  // the way the log writes it most
  const t = [`${p.city}, ${p.state}`, `${p.name}, ${p.state}`, `${p.name}, ${p.city}, ${p.state}`].find(n => (REF.station(n) || {}).code === code); return t || code; }
function placeBox(input, pick) {
  const wrap = input.parentElement; let box = null, on = -1; const close = () => { if (box) box.remove(); box = null; on = -1; };
  const open = () => { const hits = suggest(input.value); close(); if (!hits.length || hits.some(h => h.t.toLowerCase() === input.value.trim().toLowerCase())) return; box = document.createElement('div'); box.className = 'sug'; box.innerHTML = hits.map(h => `<button type="button" tabindex="-1" data-t="${esc(h.t)}"><b style="font-weight:500">${esc(h.t)}</b><span>${esc(h.sub)}</span></button>`).join(''); wrap.append(box); box.onpointerdown = e => e.preventDefault(); box.onclick = e => { const b = e.target.closest('[data-t]'); if (b) { input.value = b.dataset.t; close(); pick(); } }; };
  input.addEventListener('input', open); input.addEventListener('blur', () => setTimeout(close, 120));
  input.addEventListener('keydown', e => { if (box && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) { e.preventDefault(); const b = [...box.children]; on = (on + (e.key === 'ArrowDown' ? 1 : -1) + b.length) % b.length; b.forEach((x, i) => x.classList.toggle('on', i === on)); } else if (e.key === 'Enter') { e.preventDefault(); if (box && on >= 0) input.value = box.children[on].dataset.t; close(); pick(true); } else if (e.key === 'Escape') close(); });
}

// ---------------------------------------------------------------- Navigator
const NV = {rows: [], pins: [], top: '', busy: false, err: '', left: 0, id: 0};
const V = {};
V.nav = {
  draw(v) {
    const n = S.nav; v.classList.add('both');
    v.innerHTML = `<div class="pane list"><div class="bar"><div class="fw"><input class="f" id="n_o" placeholder="From: town, code, yard" value="${esc(n.o)}" autocomplete="off" autocapitalize="words" aria-label="From" enterkeyhint="next"></div><button class="btn sq" id="n_sw" aria-label="Swap the ends">⇅</button></div>
      <div id="n_v"></div>
      <div class="bar"><div class="fw"><input class="f" id="n_d" placeholder="To" value="${esc(n.d)}" autocomplete="off" autocapitalize="words" aria-label="To" enterkeyhint="go"></div><button class="btn go" id="n_go">Find</button></div>
      <div class="chips"><button class="chip" id="n_via">+ Via</button><button class="chip" id="n_st" aria-expanded="${n.more}">Steering${n.steer || n.service ? ' •' : ''}</button><button class="chip" id="n_tt">Trains</button><button class="chip" id="n_x">Clear</button></div>
      <div id="n_more" ${n.more ? '' : 'hidden'}><textarea class="f" id="n_steer" aria-label="Hidden map steering" placeholder="Hidden map steering, one a line:&#10;prefer NS, prefer MILW (a fallen flag), avoid CSX, line: Pittsburgh Line, CVS" autocapitalize="off" spellcheck="false">${esc(n.steer)}</textarea><div class="s" id="n_say" style="margin:5px 2px"></div><input class="f" id="n_svc" placeholder="Service, e.g. No. 51 Cardinal" aria-label="Service" value="${esc(n.service)}" autocomplete="off" style="margin-bottom:8px"></div>
      <div id="n_out"></div></div><div class="pane detail" id="n_det"></div>`;
    const keep = () => { n.o = $('#n_o').value.trim(); n.d = $('#n_d').value.trim(); n.steer = $('#n_steer').value; n.service = $('#n_svc').value.trim(); n.via = [...document.querySelectorAll('[data-via]')].map(x => x.value.trim()); save(); };
    const vias = focus => { $('#n_v').innerHTML = n.via.map((x, i) => `<div class="bar"><div class="fw"><input class="f" data-via="${i}" value="${esc(x)}" placeholder="Via" aria-label="Via ${i + 1}" autocomplete="off" autocapitalize="words"></div><button class="btn sq" data-vx="${i}" aria-label="Remove this Via">✕</button></div>`).join(''); document.querySelectorAll('[data-via]').forEach(x => placeBox(x, keep)); if (focus) [...document.querySelectorAll('[data-via]')].pop().focus(); };
    const say = async () => { const t = $('#n_steer').value; if (!t.trim()) { $('#n_say').textContent = ''; return; } const r = await (await worker()).call('describe', t); if ($('#n_say') && $('#n_steer').value === t) $('#n_say').innerHTML = r.map(([ok, x]) => `<div class="${ok ? 'ok' : 'no'}">${ok ? '✓' : '⚠'} ${esc(x)}</div>`).join(''); };
    const go = () => { keep(); if (n.o && n.d) { document.activeElement.blur(); this.find(); } };
    vias(); if (n.more && n.steer) say();
    placeBox($('#n_o'), enter => { keep(); if (enter || !n.d) $('#n_d').focus(); else go(); }); placeBox($('#n_d'), () => { keep(); if (n.o) go(); });
    $('#n_v').onclick = e => { const i = e.target.dataset.vx; if (i != null) { keep(); n.via.splice(+i, 1); save(); vias(); } };
    $('#n_go').onclick = go; $('#n_via').onclick = () => { keep(); n.via.push(''); vias(true); }; $('#n_st').onclick = () => { n.more = !n.more; $('#n_more').hidden = !n.more; $('#n_st').setAttribute('aria-expanded', n.more); keep(); };
    $('#n_sw').onclick = () => { keep(); [n.o, n.d] = [n.d, n.o]; n.via.reverse(); save(); $('#n_o').value = n.o; $('#n_d').value = n.d; vias(); if (n.o && n.d && NV.rows.length) this.find(); };
    $('#n_x').onclick = () => { Object.assign(n, {o: '', d: '', via: [], steer: '', service: '', asked: []}); save(); NV.id++; Object.assign(NV, {rows: [], pins: [], top: '', busy: false, err: ''}); this.draw(v); $('#n_o').focus(); };
    $('#n_tt').onclick = () => { keep(); Object.assign(S.trains, {seg: 'pair', o: n.o, d: n.d}); go_('trains', true); if (n.o && n.d) V.trains.pair(); };
    let t; $('#n_steer').oninput = () => { clearTimeout(t); t = setTimeout(say, 350); }; $('#n_svc').onkeydown = e => { if (e.key === 'Enter') go(); };
    $('#n_out').onclick = e => { const r = e.target.closest('[data-r]'), c = e.target.closest('[data-rec]'), a = e.target.closest('[data-all]'); if (r) { NV.top = r.dataset.r; NV.hand = true; this.out(); } if (a) { NV.all = !NV.all; this.out(); } if (c) { const x = S.recent[+c.dataset.rec]; Object.assign(n, {via: [], steer: '', service: '', asked: [], ...x}); save(); this.draw(v); this.find(); } };
    $('#n_out').onkeydown = e => { if (e.target.id === 'n_mark' && e.key === 'Enter') { const p = REF.preferOf(e.target.value), m = p.marks ? [...p.marks] : [...(p.flags || [])].map(c => 'flag:' + c); if (!m.length) { toast('Not a railroad in the network, nor a fallen flag'); return; } n.asked.push(...m.filter(x => !n.asked.includes(x))); NV.want = 'mark:' + m[0]; save(); this.find(); } };
    this.out();
  },
  async find() {
    const n = S.nav, id = ++NV.id, q = {...n, via: n.via.filter(Boolean)}; Object.assign(NV, {rows: [], pins: [], top: '', busy: true, err: '', left: 0, hand: false, all: false});
    S.recent = [{o: n.o, d: n.d, via: q.via, steer: n.steer, service: n.service}, ...S.recent.filter(r => r.o !== n.o || r.d !== n.d || r.steer !== n.steer)].slice(0, 8); save(); this.out();
    let t = 0; const paint = () => { if (!t) t = setTimeout(() => { t = 0; if (id === NV.id) this.out(); }, 60); };
    try { const w = await worker(); if (id !== NV.id) return; await w.explore(q, p => { if (id !== NV.id) return; if (p.error) NV.err = p.error; if (p.pins) NV.pins = p.pins; if (p.left != null) NV.left = p.left; if (p.row) { NV.rows.push(p.row); if (p.row.ok && (!NV.top || (p.row.key === 'steered' && !NV.hand) || p.row.key === NV.want)) NV.top = p.row.key; } paint(); }); }
    catch (e) { if (id === NV.id) NV.err = 'The route search stopped: ' + e.message; }
    if (id === NV.id) { NV.busy = false; NV.want = ''; this.out(); }
  },
  out() {
    const box = $('#n_out'); if (!box) return; const order = {steered: 0, shortest: 1, fastest: 2}, ok = NV.rows.filter(r => r.ok), rank = r => order[r.key] ?? 3;
    const col = REF.colours(NV.rows.filter(r => r.mark && r.ok).sort((a, b) => b.pct - a.pct || a.miles - b.miles).map(r => r.mark)); for (const r of NV.rows) if (r.mark) r.colour = col[r.mark] || '#777';
    ok.sort((a, b) => rank(a) - rank(b) || (b.pct || 0) - (a.pct || 0) || a.miles - b.miles); const main = ok.filter(r => r.good || S.nav.asked.includes(r.mark)), rest = ok.filter(r => !main.includes(r)), no = NV.rows.filter(r => !r.ok);
    const row = r => `<button class="row ${r.key === NV.top ? 'on' : ''}" data-r="${esc(r.key)}"><span class="sw" style="background:${show_(r.colour)}"></span><span class="t"><b>${esc(r.label)}</b><span class="s">${[r.pct != null ? r.pct.toFixed(r.pct > 99.95 ? 0 : 1) + (r.flag ? '% on its track' : '% own rights') : '', r.more == null ? '' : Math.abs(r.more) > .05 ? `${r.more > 0 ? '+' : '−'}${num(Math.abs(r.more), Math.abs(r.more) < 100 ? 1 : 0)} mi` : 'same miles', r.note].filter(Boolean).map(esc).join(' · ')}</span></span><span class="r"><b>${num(r.miles, 1)}</b> mi<br><span class="s">${r.minutes ? fmtDur(r.minutes).replace(/ hrs?/, 'h').replace(/ mins?/, 'm') : ''}</span></span></button>`;
    const recent = !NV.rows.length && !NV.busy && !NV.err ? S.recent : [];
    box.innerHTML = `${NV.err ? `<p class="err">${esc(NV.err)} This app knows stations, yards, the log’s saved places and “lat, lon”.</p>` : ''}${NV.busy && !NV.rows.length ? '<p class="s">Finding routes…</p>' : ''}
      ${main.map(row).join('')}${rest.length ? `<button class="chip" data-all="1" style="margin-top:10px">${NV.all ? 'Hide' : 'Show'} ${rest.length} under 95% own rights</button>${NV.all ? rest.map(row).join('') : ''}` : ''}
      ${NV.busy && NV.rows.length ? `<p class="s">${NV.left ? `${NV.left} more railroads to try…` : 'Trying each railroad…'}</p>` : ''}
      ${NV.rows.length && !NV.busy ? `${no.length ? `<p class="s2">No route: ${no.map(r => `${esc(r.label)} (${esc(r.note)})`).join('; ')}</p>` : ''}<input class="f" id="n_mark" placeholder="Try another: CSX, BNSF, or a fallen flag, MILW" aria-label="Try another railroad or a fallen flag" style="margin-top:10px" autocapitalize="characters" enterkeyhint="go">` : ''}
      ${recent.length ? `<h3>Recent</h3>${recent.map((r, i) => `<button class="row" data-rec="${i}"><span class="t">${esc(r.o)} → ${esc(r.d)}${(r.via || []).length || r.steer || r.service ? `<br><span class="s">${esc([(r.via || []).length ? 'via ' + r.via.join(', ') : '', r.steer.replace(/\n/g, '; '), r.service].filter(Boolean).join(' · '))}</span>` : ''}</span></button>`).join('')}` : ''}`;
    this.det(ok);
  },
  det(ok) {
    const d = $('#n_det'), v = $('#v-nav'), top = NV.rows.find(r => r.key === NV.top); if (!top) { v.classList.remove('open'); d.innerHTML = `<div class="empty">${NV.busy ? '' : 'Routes, miles and whose track it is show here.'}</div>`; return; }
    v.classList.add('open'); if (!$('#n_map')) d.innerHTML = '<div id="n_map"></div><div id="n_txt"></div>';
    const lines = [...ok.filter(r => r.key !== top.key && (r.good || S.nav.asked.includes(r.mark))).slice(0, 8).map(r => ({line: r.line, colour: show_(r.colour), width: 2})), {line: top.line, colour: show_(top.colour), width: 4.5}];
    const sig = [NV.id, top.key, lines.length].join(); if (NV.sig !== sig || !$('#n_map').map) { const keepView = NV.sig && NV.sig.split(',')[0] === String(NV.id) && $('#n_map').map && !$('#n_map').map.fitted; NV.sig = sig; if (keepView) $('#n_map').map.set(lines, NV.pins, true); else mapIn($('#n_map'), lines, NV.pins); }
    const steer = top.steer || '';
    $('#n_txt').innerHTML = `<h2>${esc(top.label)}</h2><p>${num(top.miles, 1)} mi${top.minutes ? `, ${fmtDur(top.minutes)} at line speed` : ''}</p>
      ${steer ? `<button class="big" data-copy="${esc(steer)}"><small>Steering that favours this track</small><span class="code">${esc(steer)}</span></button>` : ''}
      <h3>Whose track, in order</h3><p>${top.hand.map(([k, m]) => `${esc(k)} <span class="s2">${num(m)} mi</span>`).join(' → ')}</p>
      <h3>By owner</h3><table>${top.owners.map(o => `<tr><td><span class="sw" style="background:${show_(o.colour)}"></span>${esc(o.name)}</td><td class="r">${num(o.miles, 1)} mi</td><td class="r">${Math.round(o.pct)}%</td></tr>`).join('')}</table>
      <h3>Lines, in order</h3><table>${top.lines.map(([l, m, k]) => `<tr><td><button data-copy="${esc('line: ' + l)}">${esc(l)}</button> <span class="s2">${esc(k)}</span></td><td class="r">${num(m)} mi</td></tr>`).join('')}</table>
      ${top.flags.length ? `<h3>Fallen flags, c. 1950</h3><p>${top.flags.map(([k, m]) => `${esc(k)} <span class="s2">${num(m)} mi</span>`).join(', ')}</p>` : ''}`;
  }
};

// ---------------------------------------------------------------- Waypoints: stations, yards, places, lines, railroads
let POINTS = null;
function points() {
  if (POINTS) return POINTS; const use = L ? L.usage(REF) : new Map(), list = [...REF.ref.points];
  for (const [n, p] of Object.entries(REF.places)) { const man = p.source === 'manual'; if (!man && (REF.station(n) || REF.commuter(n) || REF.yardKey(n))) continue; const ps = parts(n), st = ps.length > 1 && /^[A-Z]{2}$/.test(ps[ps.length - 1]) ? ps[ps.length - 1] : ''; list.push({id: 'P:' + n, kind: 'Saved place', name: n, city: st && ps.length > 2 ? ps.slice(1, -1).join(', ') : '', state: st, type: n, lat: p.lat, lon: p.lon, tz: st ? REF.tz(n) : '', note: [man ? 'your own spot' : p.source, p.track ? `tied to the ${p.track} track` : '', p.counts_as ? `counts as ${p.counts_as}` : ''].filter(Boolean).join('; ')}); }
  const own = new Map(REF.stations.map(r => ['S:' + r.code, r]));
  for (const p of list) { const s = own.get(p.id); if (s && s.log_names) p.also = s.log_names.split('|').map(x => x.trim()).filter(Boolean); p.use = use.get(p.id); p.hay = [p.name, p.city, p.state, p.type, p.kind, p.line, p.rr, (p.also || []).join(' ')].join(' ').toLowerCase(); }
  const lines = REF.ref.lines.map(([id, line, rr, rights, miles, state, near]) => ({id, line: true, name: line, rr, rights, miles, state: state || '', near, kind: 'line', type: 'line: ' + line, use: use.get(id), hay: [line, rr, near, state].join(' ').toLowerCase()}));
  const marks = REF.ref.marks.map(m => { const n = REF.names[m]; return {id: 'M:' + m, mark: true, name: n && n !== m ? n : m, type: m, kind: 'railroad', state: '', hay: `${m} ${n || ''}`.toLowerCase()}; }).sort((a, b) => (a.name === a.type) - (b.name === b.type) || (a.name < b.name ? -1 : 1));
  const byUse = (a, b) => ((b.use || {legs: []}).legs.length + (b.use ? b.use.steer.length : 0)) - ((a.use || {legs: []}).legs.length + (a.use ? a.use.steer.length : 0));
  return POINTS = {points: list.sort(byUse), lines: lines.sort(byUse), marks};
}
function moreRows(box, rows, html, n = 50) {        // long lists: a screenful at a time as you scroll
  let i = 0; const end = document.createElement('div'), add = () => { const t = document.createElement('template'); t.innerHTML = rows.slice(i, i + n).map(html).join(''); box.insertBefore(t.content, end); i += n; if (i >= rows.length) { io.disconnect(); end.remove(); } };
  box.innerHTML = rows.length ? '' : '<div class="empty">Nothing matches.</div>'; if (!rows.length) return; box.append(end); const io = new IntersectionObserver(e => { if (e.some(x => x.isIntersecting)) add(); }, {rootMargin: '600px'}); add(); if (i < rows.length) io.observe(end);
}
V.way = {
  draw(v) {
    const w = S.way, P = points();
    v.innerHTML = `<div class="pane list"><input class="f" type="search" id="w_q" placeholder="Name, code, town, line, railroad" aria-label="Search waypoints" value="${esc(w.q)}" autocomplete="off" style="margin-bottom:8px">${seg('w_s', [['points', 'Places'], ['lines', 'Lines'], ['marks', 'Railroads']], w.seg)}
      ${w.seg === 'marks' ? '' : `<div class="bar">${w.seg === 'points' ? `<select class="sel" id="w_k" aria-label="Kind"><option value="">Every kind</option>${[...new Set(P.points.map(p => p.kind))].sort().map(k => `<option ${k === w.kind ? 'selected' : ''}>${esc(k)}</option>`).join('')}</select>` : ''}<select class="sel" id="w_st" aria-label="State"><option value="">Every state</option>${[...new Set(P[w.seg].flatMap(p => (p.state || '').split(' ')))].filter(Boolean).sort().map(k => `<option ${k === w.state ? 'selected' : ''}>${esc(k)}</option>`).join('')}</select></div>`}
      <div class="s" id="w_n"></div><div id="w_l"></div></div><div class="pane detail" id="w_d"></div>`;
    const list = () => {
      const q = w.q.toLowerCase().split(/\s+/).filter(Boolean), code = w.q.trim().toUpperCase(); let r = P[w.seg].filter(p => (w.seg !== 'points' || !w.kind || p.kind === w.kind) && (w.seg === 'marks' || !w.state || (p.state || '').split(' ').includes(w.state)) && q.every(x => p.hay.includes(x)));
      if (code) { const s = p => p.type.toUpperCase() === code ? 3 : p.name.toUpperCase().startsWith(code) ? 2 : (p.city || '').toUpperCase().startsWith(code) ? 1 : 0; r = r.map(p => [p, s(p)]).sort((a, b) => b[1] - a[1]).map(x => x[0]); }
      $('#w_n').textContent = `${num(r.length)} ${(w.seg === 'points' ? 'place' : w.seg === 'lines' ? 'line' : 'railroad') + (r.length === 1 ? '' : 's')}${w.q || w.kind || w.state || w.seg === 'marks' ? '' : ', the ones your log uses first'}`;
      moreRows($('#w_l'), r, p => `<button class="row ${p.id === w.id ? 'on' : ''}" data-w="${esc(p.id)}"><span class="t"><b>${esc(p.name)}</b><span class="s">${esc(p.line === true ? [p.rr, p.near ? 'near ' + p.near : ''].filter(Boolean).join(' · ') : p.mark ? '' : [p.kind === 'Saved place' ? 'Saved place' : [p.city, p.state].filter(Boolean).join(', '), p.kind === 'NARN yard' ? 'yard' : p.kind === 'Amtrak station' || p.kind === 'Saved place' ? '' : p.kind.replace(' station', '')].filter(Boolean).join(' · '))}</span></span><span class="r">${p.type !== p.name && (p.mark || p.type.length <= 5) ? `<span class="code">${esc(p.type)}</span>` : p.line === true ? `<span class="s">${num(p.miles)} mi</span>` : ''}</span></button>`);
    };
    list(); let t; $('#w_q').oninput = e => { w.q = e.target.value; clearTimeout(t); t = setTimeout(() => { save(); list(); }, 70); };
    $('#w_s').onclick = e => { const k = e.target.dataset.k; if (k) { Object.assign(w, {seg: k, kind: '', state: '', id: ''}); save(); this.draw(v); } };
    if ($('#w_k')) $('#w_k').onchange = e => { w.kind = e.target.value; save(); list(); }; if ($('#w_st')) $('#w_st').onchange = e => { w.state = e.target.value; save(); list(); };
    $('#w_l').onclick = e => { const b = e.target.closest('[data-w]'); if (b) { w.id = b.dataset.w; save(); mark($('#w_l'), b); this.det(true); } }; this.det();
  },
  det(open) {
    const w = S.way, P = points(), p = P[w.seg].find(x => x.id === w.id), d = $('#w_d'), v = $('#v-way'); if (!p) { v.classList.remove('open'); d.innerHTML = '<div class="empty">Pick a place for how to write it, its track and the legs that use it.</div>'; return; }
    v.classList.add('open'); if (open) d.scrollTop = 0; const full = m => (m || '').split('/').filter(Boolean).map(x => REF.names[x] && REF.names[x] !== x ? `${REF.names[x]} (${x})` : x).join(', '), st = p.id.startsWith('S:'), leg = st ? stationName(p) : p.line === true || p.mark ? '' : p.type, use = p.use;
    const code = (label, t) => t ? `<button class="big" data-copy="${esc(t)}"><small>${label}</small><span class="code">${esc(t)}</span></button>` : '';
    const stops = st ? REF.ref.trainStops.filter(([, q]) => q.some(s => s.includes(p.type))).map(x => x[0]).filter(x => +x < 3000).sort((a, b) => a - b) : [];
    d.innerHTML = `<button class="back" data-back="1">‹ Back</button><h2>${esc(p.name)}</h2><p class="s">${esc(p.line === true ? 'Line or subdivision' : p.mark ? 'Railroad' : [p.kind === 'NARN yard' ? 'Yard near ' + (p.city || '?') : p.kind + (p.city && p.kind !== 'Saved place' ? ', ' + p.city : ''), p.state].filter(Boolean).join(', '))}</p>
      ${p.mark ? code('Steering, to favour its track', 'prefer ' + p.type) + code('Steering, to keep off it', 'avoid ' + p.type) : p.line === true ? code('Steering, to follow it', p.type) : code(st ? 'In a leg’s origin or destination' : 'Write it like this', leg) + (st && leg !== p.type ? code('In steering, a Via point or the Navigator', p.type) : '')}
      <dl class="kv">${p.rr ? `<dt>Track owner</dt><dd>${esc(full(p.rr))}</dd>` : ''}${p.rights ? `<dt>Rights</dt><dd>${esc(full(p.rights))}</dd>` : ''}${p.line && p.line !== true ? `<dt>Line</dt><dd>${esc(p.line)}</dd>` : ''}${p.line === true ? `<dt>Track</dt><dd>${num(p.miles)} mi</dd><dt>States</dt><dd>${esc(p.state || '?')}</dd><dt>Runs near</dt><dd>${esc(p.near || '?')} (roughly)</dd>` : ''}
        ${p.tz ? `<dt>Time zone</dt><dd>${esc(zone(p.tz))}</dd>` : ''}${p.lat != null ? `<dt>Spot</dt><dd><button class="code" data-copy="${(+p.lat).toFixed(5)}, ${(+p.lon).toFixed(5)}">${(+p.lat).toFixed(5)}, ${(+p.lon).toFixed(5)}</button></dd>` : ''}${p.note ? `<dt>Saved as</dt><dd>${esc(p.note)}</dd>` : ''}${(p.also || []).length ? `<dt>Also matches</dt><dd>${esc(p.also.join('; '))}</dd>` : ''}${(p.shared || []).length ? `<dt>Also served by</dt><dd>${esc(p.shared.join(', '))}</dd>` : ''}</dl>
      ${p.lat != null ? '<div class="chips"><button class="chip" data-nav="o">Navigate from here</button><button class="chip" data-nav="d">to here</button><button class="chip" data-nav="via">via here</button></div><div id="w_m"></div>' : p.line === true || p.mark ? '<div class="chips"><button class="chip" data-nav="steer">Steer the Navigator by it</button></div>' : ''}
      ${use && use.legs.length ? `<h3>Legs from or to here, newest first</h3><div class="chips">${legLinks([...use.legs].reverse().slice(0, 24))}</div>` : ''}${use && use.steer.length ? `<h3>Steered by it</h3><div class="chips">${legLinks([...use.steer].reverse().slice(0, 24))}</div>` : ''}${L && !use && !p.mark ? '<p class="s2">Not used in the log yet.</p>' : ''}
      ${stops.length ? `<h3>Trains that stop here</h3><div class="chips">${stops.slice(0, 40).map(t => `<button class="chip" data-train="${t}">${t}</button>`).join('')}${stops.length > 40 ? `<span class="s" style="align-self:center">and ${stops.length - 40} more</span>` : ''}</div>` : ''}`;
    if (p.lat != null) mapIn($('#w_m'), [], [[+p.lon, +p.lat, p.name]]);
    d.onclick = e => { const k = e.target.dataset.nav; if (!k) return; const n = S.nav, t = st ? leg : p.mark ? 'prefer ' + p.type : p.type; if (k === 'via') n.via.push(t); else if (k === 'steer') { n.steer = [n.steer.trim(), t].filter(Boolean).join('\n'); n.more = true; } else n[k] = t; save(); go_('nav', true); if (n.o && n.d) V.nav.find(); };
  }
};
const mark = (box, b) => { box.querySelectorAll('.row.on').forEach(x => x.classList.remove('on')); b.classList.add('on'); };

// ---------------------------------------------------------------- Trains
const TR = {pair: null, busy: false, pace: null};
V.trains = {
  draw(v) {
    const t = S.trains; v.innerHTML = `<div class="pane list">${seg('t_s', [['pair', 'Between two places'], ['one', 'One train']], t.seg)}${t.seg === 'pair' ? `<div class="bar"><div class="fw"><input class="f" id="t_o" placeholder="From" aria-label="From" value="${esc(t.o)}" autocomplete="off" autocapitalize="words" enterkeyhint="next"></div><button class="btn sq" id="t_sw" aria-label="Swap the ends">⇅</button></div><div class="bar"><div class="fw"><input class="f" id="t_d" placeholder="To" aria-label="To" value="${esc(t.d)}" autocomplete="off" autocapitalize="words" enterkeyhint="go"></div><button class="btn go" id="t_go">Find</button></div>` : `<input class="f" type="search" id="t_q" placeholder="Number or name: 51, Cardinal" aria-label="Train number or name" value="${esc(t.q)}" autocomplete="off" style="margin-bottom:8px">`}<div id="t_l"></div></div><div class="pane detail" id="t_d2"></div>`;
    $('#t_s').onclick = e => { const k = e.target.dataset.k; if (k) { t.seg = k; save(); this.draw(v); } };
    if (t.seg === 'pair') { const keep = () => { t.o = $('#t_o').value.trim(); t.d = $('#t_d').value.trim(); save(); }, go = () => { keep(); if (t.o && t.d) { document.activeElement.blur(); this.pair(); } }; placeBox($('#t_o'), () => { keep(); if (t.d) go(); else $('#t_d').focus(); }); placeBox($('#t_d'), go); $('#t_go').onclick = go; $('#t_sw').onclick = () => { keep(); [t.o, t.d] = [t.d, t.o]; $('#t_o').value = t.o; $('#t_d').value = t.d; go(); }; if (TR.pair) this.pairOut(); else if (t.o && t.d) this.pair(); }
    else { const all = REF.ref.trainStops.filter(([n]) => /^\d+$/.test(n) && +n < 3000).map(([n, s]) => ({n, name: REF.trainName(n), ends: s[0] ? [s[0][0], s[0][s[0].length - 1]] : []})).sort((a, b) => a.n - b.n), list = () => { const q = t.q.trim().toLowerCase(), r = all.filter(x => !q || (/^\d+$/.test(q) ? x.n.startsWith(q) : (x.name + ' ' + x.ends.join(' ')).toLowerCase().includes(q))); if (/^\d+$/.test(q)) r.sort((a, b) => (b.n === q) - (a.n === q) || a.n - b.n); moreRows($('#t_l'), r, x => `<button class="row ${x.n === t.no ? 'on' : ''}" data-train="${x.n}"><span class="t"><b>No. ${x.n} ${esc(x.name)}</b><span class="s">${esc(x.ends.map(c => { const s = REF.byCode.get(c); return s ? s.city : c; }).join(' – '))}</span></span></button>`); }; list(); let k; $('#t_q').oninput = e => { t.q = e.target.value; clearTimeout(k); k = setTimeout(() => { save(); list(); }, 70); }; }
    this.one();
  },
  async pair() {
    const t = S.trains; TR.busy = true; TR.pair = null; this.pairOut(); try { const w = await worker(); TR.pair = await w.call('trainsBetween', {o: t.o, d: t.d}); if (!w.timetable) TR.pair.note = 'The timetable comes with the log: connect it in Settings.'; } catch (e) { TR.pair = {trains: [], note: 'That didn’t work: ' + e.message}; } TR.busy = false; this.pairOut();
  },
  pairOut() {
    const b = $('#t_l'); if (!b || S.trains.seg !== 'pair') return; const r = TR.pair; if (!r) { b.innerHTML = TR.busy ? '<p class="s">Looking in the timetable…</p>' : ''; return; }
    b.innerHTML = r.trains.length ? `<p class="s">${r.trains.length} train${r.trains.length === 1 ? '' : 's'}, ${esc(r.from[1])} (${r.from[0]}) to ${esc(r.to[1])} (${r.to[0]}). The timetable doesn’t say which days they run.</p>` + r.trains.map(x => `<button class="row ${x.train === S.trains.no ? 'on' : ''}" data-train="${x.train}"><span class="t"><b>${x.dep} → ${x.arr}${x.plus ? ` +${x.plus}` : ''}</b><span class="s">${esc(x.label)}</span></span><span class="r">${fmtDur(x.minutes).replace(/ hrs?/, 'h').replace(/ mins?/, 'm')}<br><span class="s">${x.miles ? num(x.miles) + ' mi' : ''}</span></span></button>`).join('') : `<div class="empty">${esc(r.note)}</div>`;
  },
  async one(open) {
    const no = S.trains.no, d = $('#t_d2'), v = $('#v-trains'); if (!d) return; if (!no) { v.classList.remove('open'); d.innerHTML = '<div class="empty">Pick a train for its stops and times.</div>'; return; }
    v.classList.add('open'); const w = await worker(), r = await w.call('train', no); if (S.trains.no !== no || !$('#t_d2')) return; if (open) d.scrollTop = 0; let ver = 0; const name = `No. ${no}${r.name ? ' ' + r.name : ''}`, legs = L ? L.legs.filter(l => trainNumbers(l.service).includes(no)).map(l => l.leg_id).reverse() : [];
    const draw = () => { const rows = r.versions[ver] || [], A = S.trains.seg === 'pair' && TR.pair && TR.pair.from ? [TR.pair.from[0], TR.pair.to[0]] : [], i = rows.findIndex(x => x.code === A[0]), j = rows.findIndex(x => x.code === A[1]); let tz = '';
      d.innerHTML = `<button class="back" data-back="1">‹ Back</button><h2>${esc(name)}</h2><button class="big" data-copy="${esc(name)}"><small>Service</small><span class="code">${esc(name)}</span></button>${r.versions.length > 1 ? `<div class="seg" id="t_v">${r.versions.map((_, k) => `<button data-v="${k}" aria-pressed="${k === ver}">Version ${k + 1}</button>`).join('')}</div>` : ''}
        ${rows.some(x => x.arr || x.dep) ? '' : '<p class="no">Times come with the log’s own timetable file.</p>'}<table><thead><tr><th>Stop</th><th class="r">Arrives</th><th class="r">Leaves</th></tr></thead>${rows.map((x, k) => { const z = zone(x.tz), nz = z && z !== tz; if (z) tz = z; const off = i >= 0 && j > i && (k < i || k > j); return `<tr style="${off ? 'opacity:.5' : ''}"><td><button data-way="S:${x.code}"><span class="code">${x.code}</span> ${esc(x.city)}</button>${nz ? `<br><span class="s2">${esc(z)} time</span>` : ''}</td><td class="r">${x.arr !== x.dep || k === rows.length - 1 ? x.arr : ''}</td><td class="r">${k === rows.length - 1 ? '' : x.dep}${x.day > 1 ? `<br><span class="s2">day ${x.day}</span>` : ''}</td></tr>`; }).join('')}</table>${legs.length ? `<h3>In your log</h3><div class="chips">${legLinks(legs.slice(0, 30))}</div>` : ''}`; if ($('#t_v')) $('#t_v').onclick = e => { if (e.target.dataset.v) { ver = +e.target.dataset.v; draw(); } }; };
    draw();
  }
};

// ---------------------------------------------------------------- the log: legs, threads, names
const needLog = d => { d.innerHTML = `<div class="pane"><div class="empty"><p>The log isn’t on this phone yet.</p><p>The Navigator, waypoints and train lists work without it.</p><button class="btn go" data-set="1">Connect it</button></div></div>`; d.classList.add('one'); };
V.log = {
  draw(v) {
    if (!L) { needLog(v); return; } const g = S.log; v.classList.remove('one');
    v.innerHTML = `<div class="pane list"><input class="f" type="search" id="l_q" placeholder="${{legs: 'Leg, place, person, train, date', threads: 'Title, person, place, number', names: 'Service or place as you wrote it'}[g.seg]}" aria-label="Search the log" value="${esc(g.q)}" autocomplete="off" style="margin-bottom:8px">${seg('l_s', [['legs', 'Legs'], ['threads', 'Threads'], ['names', 'Spellings']], g.seg)}<div class="s" id="l_n"></div><div id="l_l"></div></div><div class="pane detail" id="l_d"></div>`;
    const list = () => {
      const q = g.q.toLowerCase().split(/\s+/).filter(Boolean), hit = h => q.every(x => h.includes(x)), n = $('#l_n'), b = $('#l_l');
      if (g.seg === 'legs') { const r = L.legs.filter(l => hit(l.hay ??= [L.no(l.leg_id), l.date, niceDay(l.day), l.service, l.origin, l.dest, l.people.join(' '), l.cars.map(c => L.cars[c]).join(' '), l.consist, L.functionOf(l.leg_id), l.footnotes, l.via].join(' ').toLowerCase())).reverse(); n.innerHTML = q.length ? `${r.length} leg${r.length === 1 ? '' : 's'}` : 'Next free: ' + L.next.map(([k, x]) => `${k.toLowerCase()} <span class="code" style="font-size:13px">${x}</span>`).join(', ');
        moreRows(b, r, l => `<button class="row ${l.leg_id === g.id ? 'on' : ''}" data-l="${esc(l.leg_id)}"><span class="t"><b>${esc(l.o.name)} → ${esc(l.d.name)}</b><span class="s">${esc(shortId(l.leg_id))} · ${esc(l.date)} · ${esc(l.service)}</span></span><span class="r">${hm(l.o.time)}<br><span class="s">${num(l.miles)} mi</span></span></button>`); }
      else if (g.seg === 'threads') { const r = L.threads.filter(t => hit(t.hay ??= [t.thread_id, t.date, t.title, t.location, t.participants, t.people.join(' '), t.status, t.leg_id && shortId(t.leg_id)].join(' ').toLowerCase())).sort((a, c) => a.day < c.day ? 1 : a.day > c.day ? -1 : 0); n.textContent = `${r.length} thread${r.length === 1 ? '' : 's'}`;
        moreRows(b, r, t => `<button class="row ${t.thread_id === g.id ? 'on' : ''}" data-l="${esc(t.thread_id)}"><span class="t"><b>${esc(t.title || '(no title)')}</b><span class="s">${esc([t.thread_id, t.date, t.location || (t.leg_id && shortId(t.leg_id)), t.status].filter(Boolean).join(' · '))}</span></span></button>`); }
      else { const r = ['services', 'places'].flatMap(k => L.names(k).map(x => ({...x, k}))).filter(x => hit(x.name.toLowerCase())); n.textContent = 'Exactly as the log has them. Tap one to copy it.'; moreRows(b, r, x => `<button class="row" data-copy="${esc(x.name)}"><span class="t">${esc(x.name)}<br><span class="s">${x.k === 'services' ? 'Service' : 'Place'}, last on ${esc(x.legs[x.legs.length - 1].date)}</span></span><span class="r s">${x.legs.length}×</span></button>`); }
    };
    list(); let t; $('#l_q').oninput = e => { g.q = e.target.value; clearTimeout(t); t = setTimeout(() => { save(); list(); }, 70); }; $('#l_s').onclick = e => { const k = e.target.dataset.k; if (k) { Object.assign(g, {seg: k, id: ''}); save(); this.draw(v); } };
    $('#l_l').onclick = e => { const b = e.target.closest('[data-l]'); if (b) { g.id = b.dataset.l; save(); mark($('#l_l'), b); this.det(true); } }; this.det();
  },
  det(open) {
    const g = S.log, d = $('#l_d'), v = $('#v-log'), l = L.byId.get(g.id), t = g.seg === 'threads' && L.threads.find(x => x.thread_id === g.id); if (!l && !t) { v.classList.remove('open'); d.innerHTML = `<div class="empty">Pick a ${g.seg === 'threads' ? 'thread' : 'leg'}.</div>`; return; } v.classList.add('open'); if (open) d.scrollTop = 0;
    const who = ns => `<div class="chips">${ns.map(n => `<button class="chip" data-who="${esc(n)}">${esc(n)}</button>`).join('')}</div>`, back = '<button class="back" data-back="1">‹ Back</button>', kv = r => `<dl class="kv">${r.filter(x => x[1]).map(([k, x]) => `<dt>${k}</dt><dd>${x}</dd>`).join('')}</dl>`;
    if (t && !l) { d.innerHTML = `${back}<h2>${esc(t.title)}</h2>${kv([['Number', esc(t.thread_id)], ['Date', esc(t.date) + (t.time ? ', ' + esc(t.time) : '')], ['Where', esc(t.location)], ['Leg', t.leg_id ? `<button class="code" data-leg="${esc(t.leg_id)}">${esc(shortId(t.leg_id))}</button>` : ''], ['Status', esc(t.status)], ['Notes', esc(t.notes)]])}${t.people.length ? `<h3>Who is in it</h3>${who(t.people)}` : ''}${/^https?:/.test(t.url) ? `<p><a href="${esc(t.url)}" target="_blank" rel="noopener">Open the thread</a></p><p class="s2">${esc(t.url)}</p>` : ''}`; return; }
    const i = L.legs.indexOf(l), rooms = L.rooms.filter(r => r.leg_id === l.leg_id), thr = L.threads.filter(x => x.leg_id === l.leg_id), virt = (L.virtual.get(l.leg_id) || []).filter(x => !l.people.includes(x)), code = l.cars.join('');
    const end = p => `<tr><td>${esc(p.name)}${p.suffix ? `<br><span class="s2">${esc(p.suffix)}</span>` : ''}</td><td class="r">${hm(p.time)}</td>${l.o.hold || l.d.hold ? `<td class="r s">${p.hold ? 'train ' + hm(p.hold) : ''}</td>` : ''}</tr>`;
    d.innerHTML = `${back}<h2>${esc(l.o.name)} → ${esc(l.d.name)}</h2><p class="s">${esc(shortId(l.leg_id))} · ${esc(l.date)} (${esc(niceDay(l.day))})</p><p><button data-copy="${esc(l.service)}">${esc(l.service)}</button></p>
      <table>${end(l.o)}${l.vias.map(p => `<tr><td>via ${esc(p.shown || p.name)}${p.shown ? `<br><span class="s2">really ${esc(p.name)}</span>` : ''}</td><td class="r">${hm(p.time)}</td>${l.o.hold || l.d.hold ? '<td></td>' : ''}</tr>`).join('')}${end(l.d)}</table>
      ${kv([['Miles', num(l.miles, +l.miles % 1 ? 1 : 0)], ['Time', esc(l.duration)], ['Assembled', l.asm_date && l.asm_date !== l.date ? esc(l.asm_date) : ''], ['For', esc(L.functionOf(l.leg_id))], ['Steering', l.map_via ? `<button class="code" data-copy="${esc(l.map_via)}">${l.map_via.split(/;\s*/).map(esc).join('<br>')}</button>` : ''], ['Timing', l.timing.split(/;\s*/).map(esc).join('<br>')], ['Footnotes', esc(l.footnotes)]])}
      <h3>Consist: ${esc(l.consist || code)}${l.consist ? '' : ' (not recorded)'}</h3><p class="s">${l.cars.map(c => esc(L.cars[c] || c)).join(' · ')}</p><img class="car" src="/log/consists/${esc(code)}.png" alt="${esc(l.cars.map(c => L.cars[c] || c).join(', '))}" onerror="this.remove()">
      <h3>Aboard: ${l.people.length || 'nobody'}</h3>${who(l.people)}${virt.length ? `<p class="s">Also in the rooms: ${esc(virt.join(', '))}</p>` : ''}
      ${rooms.length ? `<h3>Rooms</h3><table>${rooms.map(r => `<tr><td><span class="code">${esc(r.car)} ${esc(r.room)}</span></td><td>${esc(r.people.join(', '))}</td></tr>`).join('')}</table><div class="chips"><button class="chip" data-plan="${esc(l.leg_id)}">See them on the floor plan</button></div>` : ''}
      ${thr.length ? `<h3>Threads</h3>${thr.map(x => `<button class="row" data-thr="${esc(x.thread_id)}"><span class="t">${esc(x.title)}<br><span class="s">${esc([x.thread_id, x.time, x.status].filter(Boolean).join(' · '))}</span></span></button>`).join('')}` : ''}
      <h3>Map</h3><div id="l_m"></div><div class="chips"><button class="chip" data-tonav="1">Open in the Navigator</button>${i > 0 ? `<button class="chip" data-leg="${esc(L.legs[i - 1].leg_id)}">‹ ${esc(shortId(L.legs[i - 1].leg_id))}</button>` : ''}${i + 1 < L.legs.length ? `<button class="chip" data-leg="${esc(L.legs[i + 1].leg_id)}">${esc(shortId(L.legs[i + 1].leg_id))} ›</button>` : ''}</div>`;
    d.onclick = e => { if (e.target.closest('[data-tonav]')) { Object.assign(S.nav, {o: l.o.name, d: l.d.name, via: l.vias.map(x => x.name), steer: l.map_via.replace(/;\s*/g, '\n'), service: l.service, asked: [], more: !!l.map_via}); save(); go_('nav', true); V.nav.find(); } const h = e.target.closest('[data-thr]'); if (h) { Object.assign(g, {seg: 'threads', id: h.dataset.thr, q: ''}); save(); go_('log', true); } };
    routes().then(R => { const r = R[l.leg_id], m = $('#l_m'); if (!m || S.log.id !== l.leg_id) return; if (r && r.line && r.line.length > 1) mapIn(m, [{line: Float64Array.from(r.line.flat()), colour: '#0c6e57', width: 4}], [[...r.line[0], l.o.name], [...r.line[r.line.length - 1], l.d.name]]); else m.innerHTML = '<p class="s2">No route saved for this leg.</p>'; });
  }
};
let RT = null; const routes = () => RT ||= get('/log/map_data/routes.json', 'json').then(x => x || {});

// ---------------------------------------------------------------- People
const face = n => { const f = (TXT.faces || {})[n]; return f ? `<img class="pic" loading="lazy" decoding="async" src="/log/portraits/${encodeURIComponent(f)}" alt="">` : `<span class="pic" aria-hidden="true">${esc(n.replace(/["“”].*?["“”]/g, '').split(/\s+/).map(w => w[0] || '').filter(c => /\p{L}/u.test(c)).slice(0, 2).join(''))}</span>`; };
V.people = {
  draw(v) {
    if (!L) { needLog(v); return; } const p = S.people; v.classList.remove('one');
    v.innerHTML = `<div class="pane list"><input class="f" type="search" id="p_q" placeholder="Name" aria-label="Search people" value="${esc(p.q)}" autocomplete="off" style="margin-bottom:8px"><div class="s" id="p_n"></div><div id="p_l"></div></div><div class="pane detail" id="p_d"></div>`;
    const list = () => { const q = p.q.toLowerCase().split(/\s+/).filter(Boolean), r = L.board.filter(b => q.every(x => b.name.toLowerCase().includes(x))); $('#p_n').textContent = `${r.length} ${r.length === 1 ? 'person' : 'people'}${q.length ? '' : ', most miles first'}`; moreRows($('#p_l'), r, b => `<button class="row ${b.name === p.name ? 'on' : ''}" data-who="${esc(b.name)}">${face(b.name)}<span class="t"><b>${esc(b.name)}</b><span class="s">${b.legs ? `${b.legs} legs, last ${esc(b.last.date)}` : [b.virtual ? `rooms on ${b.virtual} leg${b.virtual === 1 ? '' : 's'}` : '', b.threads ? `${b.threads} thread${b.threads === 1 ? '' : 's'}` : ''].filter(Boolean).join(', ')}</span></span><span class="r s">${b.legs ? num(b.miles) + ' mi' : ''}</span></button>`, 40); };
    list(); let t; $('#p_q').oninput = e => { p.q = e.target.value; clearTimeout(t); t = setTimeout(() => { save(); list(); }, 70); }; this.det();
  },
  det(open) {
    const n = S.people.name, d = $('#p_d'), v = $('#v-people'), b = L.board.find(x => x.name === n); if (!b) { v.classList.remove('open'); d.innerHTML = '<div class="empty">Pick a person for their spelling, rooms and legs.</div>'; return; } v.classList.add('open'); if (open) d.scrollTop = 0;
    const legs = L.legs.filter(l => l.people.includes(n)), rooms = new Map(), with_ = new Map(), thr = L.threads.filter(t => t.people.includes(n)).sort((a, c) => a.day < c.day ? 1 : -1); let lastRoom = null; const count = (m, k) => m.set(k, (m.get(k) || 0) + 1);
    for (const r of L.rooms) if (r.people.includes(n)) { count(rooms, `${r.car} ${r.room}`); const l = L.byId.get(r.leg_id); if (l && (!lastRoom || l.day >= lastRoom[0])) lastRoom = [l.day, r]; } for (const l of legs) for (const x of l.people) if (x !== n) count(with_, x);
    const top = (m, k) => [...m].sort((a, c) => c[1] - a[1]).slice(0, k), info = (L.config.people || {})[n] || {}, last = legs[legs.length - 1];
    d.innerHTML = `<button class="back" data-back="1">‹ Back</button><div class="bar">${face(n).replace('class="pic"', 'class="pic" style="width:64px;height:64px"')}<div><h2>${esc(n)}</h2><span class="s">${b.rank ? `No. ${b.rank} by miles` : 'Not a passenger on any leg'}${info.suffix ? `, shown alone as ${esc(n)} ${esc(info.suffix)}` : ''}</span></div></div>
      <button class="big" data-copy="${esc(n)}"><small>In the manifest</small><span class="code">${esc(n)}</span></button>
      <dl class="kv">${b.legs ? `<dt>Miles</dt><dd>${num(b.miles)}</dd><dt>Legs</dt><dd>${b.legs}</dd><dt>Time aboard</dt><dd>${fmtDur(b.minutes)}</dd><dt>Last seen</dt><dd>${esc(last.d.name)}, ${esc(last.date)}</dd>` : ''}${rooms.size ? `<dt>Usual rooms</dt><dd>${top(rooms, 4).map(([k, c]) => `<span class="code">${esc(k)}</span> ${c}×`).join(', ')}</dd><dt>Last room</dt><dd><button class="code" data-plan="${esc(lastRoom[1].leg_id)}">${esc(lastRoom[1].car)} ${esc(lastRoom[1].room)}</button> on ${esc(shortId(lastRoom[1].leg_id))}</dd>` : ''}</dl>
      ${with_.size ? `<h3>Rides with</h3><div class="chips">${top(with_, 10).map(([k, c]) => `<button class="chip" data-who="${esc(k)}">${esc(k)} <span class="s">${c}</span></button>`).join('')}</div>` : ''}
      ${legs.length ? `<h3>Legs, newest first</h3><div class="chips">${legLinks(legs.map(l => l.leg_id).reverse().slice(0, 36))}</div>` : ''}${thr.length ? `<h3>Threads, newest first</h3>${thr.slice(0, 30).map(t => `<button class="row" data-thr2="${esc(t.thread_id)}"><span class="t">${esc(t.title)}<br><span class="s">${esc([t.thread_id, t.date, t.status].filter(Boolean).join(' · '))}</span></span></button>`).join('')}` : ''}`;
    d.onclick = e => { const h = e.target.closest('[data-thr2]'); if (h) { Object.assign(S.log, {seg: 'threads', id: h.dataset.thr2, q: ''}); save(); go_('log', true); } };
  }
};

// ---------------------------------------------------------------- Cars: where each one is, and who sleeps where
V.cars = {
  draw(v) {
    if (!L) { needLog(v); return; } const c = S.cars; v.classList.remove('one');
    v.innerHTML = `<div class="pane list">${L.fleet.map(x => `<button class="row ${x.code === c.code ? 'on' : ''}" data-car="${x.code}" style="display:block"><b>${esc(x.name)}</b> <span class="code">${x.code}</span><img class="car" src="/log/consists/${x.code}.png" alt="" style="margin:5px 0" onerror="this.remove()"><span class="s">${x.last ? `At <b style="color:var(--ink)">${esc(x.last.d.name)}</b> since ${esc(x.last.date)} (${esc(shortId(x.last.leg_id))}) · ${num(x.miles)} mi, ${x.legs} legs` : 'No legs yet'}</span></button>`).join('')}</div><div class="pane detail" id="c_d"></div>`;
    $('.list', v).onclick = e => { const b = e.target.closest('[data-car]'); if (b) { c.code = b.dataset.car; save(); mark($('.list', v), b); this.det(true); } }; this.det();
  },
  async det(open) {
    const c = S.cars, d = $('#c_d'), v = $('#v-cars'); if (!c.code || !L.cars[c.code]) { v.classList.remove('open'); d.innerHTML = '<div class="empty">Pick a car for its floor plan and rooms.</div>'; return; } v.classList.add('open'); if (open) d.scrollTop = 0;
    const has = L.legs.filter(l => L.rooms.some(r => r.leg_id === l.leg_id && r.car === c.code)), F = await (this.f ||= get('/log/Floor%20Plans/floorplans.json', 'json')), base = F && F.cars && F.cars[c.code]; if (!$('#c_d')) return; if (!has.some(l => l.leg_id === c.leg)) { c.leg = has.length ? has[has.length - 1].leg_id : ''; c.look = ''; }
    // a car rebuilt along the way has more than one plan (floorplans.json: car, from / until): the leg's own, or one picked to look at
    const day = t => { const [m, n, y] = (t || '').split('.'); return y ? `${y}${m}${n}` : ''; }, alts = base ? Object.entries(F.cars).filter(([, p]) => p.car === c.code) : [], first = alts.find(([, p]) => p.until), plans = [...(first ? [[first[0], first[1], 'Before ' + first[1].until, '']] : []), [c.code, base, first ? 'From ' + first[1].until : 'At first', first ? day(first[1].until) : ''], ...alts.filter(([, p]) => p.from).sort((a, b) => day(a[1].from) < day(b[1].from) ? -1 : 1).map(([k, p]) => [k, p, 'From ' + p.from, day(p.from)])];
    const at = has.findIndex(l => l.leg_id === c.leg), leg = has[at], look = plans.some(p => p[0] === c.look) ? c.look : '', ld = leg ? day(leg.date) : '', own = (leg && [...plans].reverse().find(p => p[3] <= ld)) || plans[plans.length - 1], now = plans.find(p => p[0] === look) || own, plan = now[1];
    const rooms = look ? [] : L.rooms.filter(r => r.leg_id === c.leg && r.car === c.code), kinds = L.carRooms(c.code, plan && plan.kinds ? {[c.code]: plan.kinds} : REF.ref.carRooms), inn = r => rooms.find(x => x.room === r); let on = ''; const fl = L.fleet.find(x => x.code === c.code);
    d.innerHTML = `<button class="back" data-back="1">‹ Back</button><h2>${esc(L.cars[c.code])}</h2>${fl.last ? `<p class="s">At ${esc(fl.last.d.name)} since ${esc(fl.last.date)}</p>` : ''}
      ${plans.length > 1 ? `<div class="seg">${plans.map(p => `<button data-look="${esc(p[0])}" aria-pressed="${p === now}">${esc(p[2])}</button>`).join('')}</div>` : ''}
      ${plan ? `<div class="plan" style="aspect-ratio:${plan.size[0]}/${plan.size[1]}"><img src="/log/Floor%20Plans/${esc(plan.image)}" alt="Floor plan">${Object.entries(plan.rooms || {}).map(([r, [x0, y0, x1, y1]]) => `<button data-room="${esc(r)}" class="${inn(r) ? 'in' : ''}" aria-label="Room ${esc(r)}" style="left:${100 * x0 / plan.size[0]}%;top:${100 * y0 / plan.size[1]}%;width:${100 * (x1 - x0) / plan.size[0]}%;height:${100 * (y1 - y0) / plan.size[1]}%">${esc(r)}</button>`).join('')}</div>` : ''}
      ${look ? '<p class="s">Just the plan. To see who slept where, pick the other dates or open a leg.</p>' : leg ? `<div class="bar"><button class="btn sq" data-step="-1" ${at ? '' : 'disabled'} aria-label="Earlier leg">‹</button><button class="btn" data-leg="${esc(leg.leg_id)}" style="flex:1;white-space:normal;text-align:center;line-height:1.3">${esc(shortId(leg.leg_id))} · ${esc(leg.date)}<br><span class="s">${esc(leg.o.name)} → ${esc(leg.d.name)}</span></button><button class="btn sq" data-step="1" ${at + 1 < has.length ? '' : 'disabled'} aria-label="Later leg">›</button></div>` : '<p class="s">No rooms recorded in this car.</p>'}
      <table id="c_t">${kinds.map(k => { const r = inn(k.room); return `<tr data-rr="${esc(k.room)}"><td><span class="code">${esc(k.room)}</span></td><td>${r ? r.people.map(p => `<button data-who="${esc(p)}">${esc(p)}</button>`).join(', ') + (r.note ? `<br><span class="s">${esc(r.note)}</span>` : '') : look ? '' : '<span class="s2">empty</span>'}</td><td class="r s2">${esc(k.kind)}, ${k.cap}</td></tr>`; }).join('')}</table>`;
    d.onclick = e => { const s = e.target.closest('[data-step]'), r = e.target.closest('[data-room]'); if (s) { c.leg = has[at + +s.dataset.step].leg_id; c.look = ''; save(); this.det(); } const k = e.target.closest('[data-look]'); if (k) { c.look = k.dataset.look === own[0] ? '' : k.dataset.look; save(); this.det(); } if (r) { on = r.dataset.room; d.querySelectorAll('[data-room]').forEach(x => x.classList.toggle('on', x.dataset.room === on)); d.querySelectorAll('[data-rr]').forEach(x => { x.style.background = x.dataset.rr === on ? 'rgba(194,24,91,.28)' : ''; if (x.dataset.rr === on) x.scrollIntoView({block: 'nearest'}); }); } };
  }
};

// ---------------------------------------------------------------- the frame: tabs, Back, what's new, settings
const ICON = {nav: '<circle cx="6" cy="18" r="2.5"/><circle cx="18" cy="6" r="2.5"/><path d="M8.5 18H15a3.5 3.5 0 0 0 0-7H9a3.5 3.5 0 0 1 0-7h6.5" transform="translate(0 1)"/>', way: '<path d="M12 21s-6.5-6-6.5-11a6.5 6.5 0 0 1 13 0c0 5-6.5 11-6.5 11z"/><circle cx="12" cy="10" r="2.4"/>', trains: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7v5l3.5 2"/>', log: '<path d="M6 3.5h12v17H6zM9 8h6M9 12h6M9 16h4"/>', people: '<circle cx="12" cy="8" r="3.6"/><path d="M4.8 20c.6-4 3.500-6 7.200-6s6.600 2 7.200 6"/>', cars: '<path d="M2.500 16V9.500L6 6h15.500v10zM6 10h2.500M12 10h2.500M17.500 10H19M2.500 13.500h19"/><circle cx="7" cy="18" r="1.600"/><circle cx="17" cy="18" r="1.600"/>'};
const TABS = [['nav', 'Navigator'], ['way', 'Waypoints'], ['trains', 'Trains'], ['log', 'Log'], ['people', 'People'], ['cars', 'Cars']]; let trail = [];
function go_(tab, fresh) {
  if (S.tab !== tab) { trail.push(S.tab); if (trail.length > 20) trail.shift(); } S.tab = tab; save();
  document.querySelectorAll('nav button').forEach(b => b.dataset.tab === tab ? b.setAttribute('aria-current', 'page') : b.removeAttribute('aria-current')); document.querySelectorAll('.view').forEach(v => { v.hidden = v.id !== 'v-' + tab; });
  let v = $('#v-' + tab); if (!v) { v = document.createElement('section'); v.className = 'view'; v.id = 'v-' + tab; $('#main').append(v); fresh = true; } if (fresh) V[tab].draw(v);
}
const DET = {way: 'id', trains: 'no', log: 'id', people: 'name', cars: 'code'};
function closeDetail() { const k = DET[S.tab], v = $('#v-' + S.tab); if (!k || !S[S.tab][k] || !v.classList.contains('open')) return false; S[S.tab][k] = ''; save(); v.classList.remove('open'); v.querySelectorAll('.row.on').forEach(x => x.classList.remove('on')); const d = $('.detail', v); d.innerHTML = '<div class="empty">Pick one from the list.</div>'; return true; }
const wide = () => innerWidth >= 600;
document.addEventListener('click', e => {
  const q = a => e.target.closest(`[data-${a}]`), c = q('copy'), l = q('leg'), w = q('who'), t = q('train'), y = q('way'), p = q('plan'); if (c) copy(c.dataset.copy);
  if (q('back')) { if (trail.back) { const b = trail.back; trail.back = null; S[S.tab][DET[S.tab]] = ''; go_(b); trail.pop(); } else closeDetail(); }
  const from = S.tab, jump = (tab, f) => { f(); save(); go_(tab, true); if (from !== tab) trail.back = from; };
  if (l) jump('log', () => Object.assign(S.log, {seg: 'legs', id: l.dataset.leg, q: S.log.seg === 'legs' ? S.log.q : ''}));
  if (w) { if (from === 'people' && !e.target.closest('.detail')) { S.people.name = w.dataset.who; save(); mark($('#p_l'), w); V.people.det(true); } else jump('people', () => Object.assign(S.people, {name: w.dataset.who, q: ''})); }
  if (t) { S.trains.no = t.dataset.train; save(); if (from === 'trains') { mark($('#t_l'), t); V.trains.one(true); } else jump('trains', () => Object.assign(S.trains, {seg: 'one', q: ''})); }
  if (y) jump('way', () => Object.assign(S.way, {seg: 'points', id: y.dataset.way, q: '', kind: '', state: ''})); if (p) jump('cars', () => { const r = L.rooms.filter(x => x.leg_id === p.dataset.plan), l2 = S.people.name && r.find(x => x.people.includes(S.people.name)); Object.assign(S.cars, {look: '', leg: p.dataset.plan, code: (l2 || r[0] || {car: 'C'}).car}); });
  if (q('set')) settings(); const n = q('tab'); if (n) { trail.back = null; if (n.dataset.tab === S.tab) closeDetail(); else go_(n.dataset.tab); }
});
/* Android's Back: out of a dialog, a detail, then to the tab before; 'leave' when there's nothing left to close */
window.Helper = {
  back() { if ($('#dlg').open) { $('#dlg').close(); return 'ok'; } if (trail.back) { const b = trail.back; trail.back = null; if (!wide()) S[S.tab][DET[S.tab]] = ''; go_(b, false); trail.pop(); return 'ok'; } if (!wide() && closeDetail()) return 'ok'; if (trail.length) { go_(trail.pop()); trail.pop(); return 'ok'; } return 'leave'; },
  status(j) { NOW = typeof j === 'string' ? JSON.parse(j) : j; news(); }
};
const ago = ms => { if (!ms) return 'never'; const m = Math.round((Date.now() - ms) / 60000); return m < 1 ? 'just now' : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} hr ago` : new Date(ms).toLocaleDateString('en-US', {month: 'short', day: 'numeric'}); };
let later = '';
function news() {
  const s = NOW, st = $('#stat'), b = $('#news'), up = s.staged, rev = L && L.rev.rev; st.className = s.busy ? 'busy' : up ? 'new' : s.error ? 'bad' : rev ? 'ok' : '';
  $('span', st).textContent = s.busy ? (rev ? `Log ${rev}, checking…` : 'Getting the log…') : !rev ? (s.error || 'Log not connected') : up ? `Log ${rev}, a newer one is ready` : `Log ${rev}, ${s.error ? 'couldn’t check: ' + s.error : 'checked ' + ago(s.checked)}`;
  const id = up ? JSON.stringify(up) : ''; b.hidden = !up || later === id; if (!b.hidden) { b.innerHTML = `<span>${up.log ? `Log ${up.rev || 'update'} is ready.` : 'A newer Log Helper is ready.'}</span><button class="btn go" id="nw">Use it now</button><button class="btn" id="nl">Later</button>`; $('#nw').onclick = () => { save(); nat('approve'); }; $('#nl').onclick = () => { later = id; news(); toast('It goes in when you’re done with this session.'); }; }
  if ($('#dlg').open && $('#s_line')) $('#s_line').textContent = $('span', st).textContent;
}
function settings() {
  const d = $('#dlg'), s = NOW; d.innerHTML = `<h2>Log Helper</h2><p class="s" id="s_line"></p>
    <h3>The log</h3><p class="s">${s.token ? 'Connected with a GitHub token kept on this phone.' : 'Paste a GitHub token that can read your private pace-train-log repository. Read-only access to its contents is enough. It stays on this phone.'}</p>
    <form id="s_f"><input class="f" id="s_t" type="password" placeholder="${s.token ? 'Paste a new token to replace it' : 'GitHub token'}" aria-label="GitHub token" autocomplete="off"><div class="chips"><button class="btn go">${s.token ? 'Replace' : 'Connect'}</button><button type="button" class="btn" id="s_c">Check for new</button>${s.token ? '<button type="button" class="btn" id="s_x">Disconnect</button>' : ''}</div></form>
    <label class="tog"><span>Keep the screen on while this app is showing</span><input type="checkbox" id="s_k" ${s.keep ? 'checked' : ''}></label>
    <p class="s2">New versions download by themselves and wait. They go in when you tap Use it now, or when a session ends: the app closed, or out of sight for 10 minutes.</p><p class="s2">Version ${esc(s.version || '')}. Track: NARN (USDOT/FRA). Land and borders: Natural Earth.</p><div class="chips"><button class="btn" id="s_z">Close</button></div>`;
  $('#s_f').onsubmit = e => { e.preventDefault(); const t = $('#s_t').value.trim(); if (!t) return; $('#s_t').value = ''; nat('setToken', t); d.close(); }; $('#s_c').onclick = () => nat('check'); $('#s_k').onchange = e => { nat('keepOn', e.target.checked); NOW.keep = e.target.checked; }; $('#s_z').onclick = () => d.close();
  if ($('#s_x')) $('#s_x').onclick = () => { if ($('#s_x').dataset.sure) { nat('setToken', ''); d.close(); } else { $('#s_x').dataset.sure = 1; $('#s_x').textContent = 'Remove token and log?'; } }; if (!d.open) d.showModal(); news(); if (!s.token) $('#s_t').focus();
}
$('#stat').onclick = settings; $('nav').innerHTML = TABS.map(([k, l]) => `<button data-tab="${k}"><svg viewBox="0 0 24 24" aria-hidden="true">${ICON[k]}</svg>${l}</button>`).join('');

(async () => {
  try { NOW = JSON.parse(nat('state') || '{}'); } catch { NOW = {}; }
  const p = '/log/', [ref, legs, config, rev, places, stations, threads, rooms, virtual, barn, functions, faces] = await Promise.all([get('ref.json', 'json'), ...['train_log.csv', 'log_config.json', 'rev.json', 'map_data/places.json', 'stations.csv', 'threads.csv', 'rooms.csv', 'virtual_people.csv', 'barn_shuttles.csv', 'leg_functions.csv', 'portraits/index.json'].map(f => NOW.have === false ? '' : get(p + f))]);
  const js = t => { try { return JSON.parse(t); } catch { return {}; } };
  TXT = {legs, stations, faces: js(faces)}; if (legs) L = new LogData({legs, config, rev, threads, rooms, virtual, barn, functions}); REF = new Ref(ref, {places: js(places), config: js(config), stations: stations ? readCsv(stations) : null});
  if (NOW.scale > 1.05) $('nav').style.fontSize = Math.max(7, 12.2 / NOW.scale) + 'px';          // large text: the tab names still fit
  if (!V[S.tab]) S.tab = 'nav'; go_(S.tab); trail = []; news(); nat('ready');
  setTimeout(() => { worker().catch(e => console.error(e)); maps(); }, 120); setInterval(news, 60000);
})();
