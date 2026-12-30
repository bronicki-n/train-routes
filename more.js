/* Log Editor, the second part (22 Dec 2026): the Navigator and Waypoints tabs, in both layouts, the Timetable
   assist in the leg form, and helpers that desk.js (the Desktop layout's fuller tabs) shares. Loaded after log.html's own
   script and built on it; the work is done by lite_more.py. Holds no log data and no Log Studio code. */
'use strict';

const DS = Object.assign({nav: {o: '', d: '', via: [], steer: '', service: '', asked: [], only: true}, wp: {view: 'points', q: '', kind: '', state: '', rr: '', tz: '', used: false}},
  JSON.parse(localStorage.getItem('lite.desk') || '{}'));
const dsave = () => localStorage.setItem('lite.desk', JSON.stringify(DS));
const later = f => setTimeout(f, 25);                      // let the page draw "Working…" before Python takes over
// While Python works no tap is answered. So a page that takes seconds is drawn again only once the taps have stopped, and not at all if another tab
// is open by then: it is drawn at the next visit (27 Dec 2026: Publish seemed stuck after awake marks on Staffing)
let LASTTAP = 0; const SLOWT = {};
for (const k of ['pointerdown', 'keydown', 'wheel', 'touchmove']) document.addEventListener(k, () => { LASTTAP = Date.now(); }, {capture: true, passive: true});
function slowly(v, draw) {
  const first = !$('#v-' + v).querySelector('.panel'), go = () => {
    if ($('#v-' + v).hidden) { delete rendered[v]; return; }
    const wait = first ? 0 : 1300 - (Date.now() - LASTTAP); if (wait > 0) SLOWT[v] = setTimeout(go, wait); else draw();
  };
  clearTimeout(SLOWT[v]); SLOWT[v] = setTimeout(go, first ? 60 : 300);
}
let WARMT = 0;
function warmUp() {                                         // the legs' routes, one at a time while nothing is touched: the slow half of those pages
  clearTimeout(WARMT);
  const step = () => { if (Date.now() - LASTTAP > 2500 && !document.hidden) { try { if (!api.warm || !api.warm()) return; } catch { return; } } WARMT = setTimeout(step, 150); };
  WARMT = setTimeout(step, 3000);
}
const J = (fn, ...a) => JSON.parse(more[fn](...a));
const segs = (id, opts, cur) => `<div class="seg" id="${id}" role="group">${opts.map(([k, l]) => `<button data-k="${esc(k)}" aria-pressed="${k === cur}">${esc(l)}</button>`).join('')}</div>`;
const pickSel = (attrs, opts, cur) => `<select ${attrs}>${opts.map(([k, l]) => `<option value="${esc(k)}"${String(k) === String(cur ?? '') ? ' selected' : ''}>${esc(l)}</option>`).join('')}</select>`;
const onSeg = (id, f) => { const s = $('#' + id); if (s) s.onclick = e => { const b = e.target.closest('[data-k]'); if (b) f(b.dataset.k); }; };
const val = s => ($(s) ? $(s).value : '');
const tick = 'style="min-height:auto;width:20px;height:20px"';

document.head.insertAdjacentHTML('beforeend', `<style>
.fu-tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:8px;margin:10px 0}.fu-tiles div{background:var(--raised);border-radius:10px;padding:8px 12px}.fu-tiles div:first-child{background:rgba(255,197,61,.17);box-shadow:inset 0 0 0 1px rgba(255,197,61,.6)}.fu-tiles span{display:block;font-size:12.5px;color:var(--ink2)}.fu-tiles b{font-size:20px}
#toast{position:fixed;left:50%;bottom:24px;transform:translateX(-50%);z-index:2000;background:var(--deep);border:1px solid var(--belt);border-radius:12px;padding:10px 16px;max-width:min(640px,92vw);box-shadow:0 8px 24px rgba(0,0,0,.5);font-size:14px}
#toast.bad{border-color:var(--red)}
.swatch{display:inline-block;width:22px;height:4px;border-radius:2px;vertical-align:middle;box-shadow:0 0 0 1px rgba(255,255,255,.35)}
th[data-sort]{cursor:pointer;user-select:none;white-space:nowrap}th[data-sort]:hover{color:var(--ink)}
tr[data-row]{cursor:pointer}tr[data-row]:hover td{background:var(--plat)}tr[data-row].on td{background:var(--on)}
.wide{overflow-x:auto}.wide td{min-width:44px}.nav-via{display:flex;gap:6px;margin-top:6px}.nav-via input{flex:1}
.steer{font-size:13px;margin-top:4px;line-height:1.5}
.lnk{background:none;border:0;padding:0;color:var(--blue);cursor:pointer;font:inherit;text-align:left}.lnk:hover{text-decoration:underline}
.ttab td{white-space:nowrap}
</style>`);

let toastT = 0;
function toast(text, bad = false) {
  let t = $('#toast'); if (!t) { t = document.createElement('div'); t.id = 'toast'; t.setAttribute('role', 'status'); }
  (([...document.querySelectorAll('dialog[open]')].pop()) || document.body).appendChild(t);      // above an open dialog
  t.textContent = text; t.className = bad ? 'bad' : ''; t.hidden = false; clearTimeout(toastT); toastT = setTimeout(() => { t.hidden = true; }, bad ? 6000 : 3000);
}
/* One edit made by the Mac's own function: queued like every other change, and the page redrawn. */
async function edit(op, args, say = '') {
  const r = JSON.parse(more.apply(op, JSON.stringify(args)));
  if (r.error) { toast(r.error, true); return false; }
  if (r.records.length) await record(r.records);
  if (r.note || say) toast(r.note || say);
  return true;
}
async function giveFile(name, data, type = 'text/csv') {
  if (typeof data === 'string') data = say(data);
  const file = new File([data], name, {type});
  if (navigator.canShare && navigator.canShare({files: [file]}) && (!isDesk() || window.LogLiteNative)) { try { await navigator.share({files: [file]}); return; } catch (err) { if (err.name === 'AbortError') return; } }
  const a = document.createElement('a'); a.href = URL.createObjectURL(file); a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}
const csvOf = rows => rows.map(r => r.map(c => { const s = String(c ?? ''); return /[",\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s; }).join(',')).join('\n') + '\n';
async function copyText(t, say) { try { await navigator.clipboard.writeText(t); toast(say || 'Copied.'); } catch { prompt('Copy this:', t); } }
async function svgPng(svg, name) {                          // a map as a sharp PNG, twice its size, as the Mac saves it
  const el = new DOMParser().parseFromString(svg, 'text/html').querySelector('svg'), vb = el.viewBox.baseVal, k = 2;
  el.setAttribute('width', vb.width); el.setAttribute('height', vb.height); el.removeAttribute('style');
  const url = URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(el)], {type: 'image/svg+xml'})), img = new Image();
  img.src = url; await img.decode();
  const c = document.createElement('canvas'); c.width = vb.width * k; c.height = vb.height * k;
  const g = c.getContext('2d'); g.fillStyle = '#fff'; g.fillRect(0, 0, c.width, c.height); g.drawImage(img, 0, 0, c.width, c.height); URL.revokeObjectURL(url);
  await giveFile(name, await new Promise(ok => c.toBlob(ok, 'image/png')), 'image/png');
}
/* A long table: tap a heading to sort, drawn a page at a time. cols: [label, value(row), {n: right-aligned, html(row)}] */
function grid(box, cols, rows, o = {}) {
  let by = o.sort ?? -1, up = o.up ?? true, show = o.page || 100;
  const draw = () => {
    if (!rows.length) { box.innerHTML = '<p class="muted">Nothing here matches.</p>'; return; }
    let rs = rows;
    if (by >= 0) { const f = cols[by][1]; rs = [...rows].sort((a, b) => { const x = f(a), y = f(b), ex = x === '' || x == null, ey = y === '' || y == null;
      return ex || ey ? ex - ey : (typeof x === 'number' && typeof y === 'number' ? x - y : String(x).localeCompare(String(y), 'en', {numeric: true})) * (up ? 1 : -1); }); }
    box.innerHTML = `<div class="wide"><table><thead><tr>${cols.map((c, i) => `<th data-sort="${i}" class="${(c[2] || {}).n ? 'n' : ''}"${i === by ? ` aria-sort="${up ? 'ascending' : 'descending'}"` : ''}>${esc(c[0])}${i === by ? (up ? ' ▲' : ' ▼') : ''}</th>`).join('')}</tr></thead>
      <tbody>${rs.slice(0, show).map(r => `<tr${o.key ? ` data-row="${esc(o.key(r))}"` : ''}>${cols.map(c => `<td class="${(c[2] || {}).n ? 'n' : ''}">${(c[2] || {}).html ? c[2].html(r) : esc(c[1](r) ?? '')}</td>`).join('')}</tr>`).join('')}</tbody></table></div>
      ${rs.length > show ? `<div class="row" style="margin-top:8px"><button class="btn ghost" data-more="1">Show ${Math.min(200, rs.length - show)} more</button><span class="muted">${show.toLocaleString('en-US')} of ${rs.length.toLocaleString('en-US')}</span></div>` : ''}`;
  };
  box.onclick = e => {
    const h = e.target.closest('[data-sort]'); if (h) { const i = +h.dataset.sort; if (i === by) up = !up; else { by = i; up = !(cols[i][2] || {}).n; } draw(); return; }
    if (e.target.closest('[data-more]')) { show += 200; draw(); return; }
    const tr = e.target.closest('tr[data-row]'); if (tr && o.pick && !e.target.closest('a,button,input,select')) o.pick(tr.dataset.row);
  };
  draw();
}
// Who somebody rode most with (27 Dec 2026): the engine ranks; a dozen first, the rest under one tap. '' while the engine has no ranking
function ridesWith(name, inside = false) {
  const d = more && more.person_rides ? J('person_rides', name) : null; if (!d) return '';
  if (!inside) return `<div data-close="${esc(name)}">${ridesWith(name, true)}</div>${d.thread == null ? '' : `<label class="inrow muted" style="display:flex;gap:8px;align-items:center">A thread counts as <input data-thrmi inputmode="numeric" value="${d.thread}" style="width:90px"> miles</label>`}`;
  if (!d.rows.length) return '<p class="muted">Nobody yet.</p>';
  const row = r => [r.rank, `<a href="#" data-person="${esc(r.name)}">${esc(r.name)}</a><div class="muted">${[r.legs ? manyR(r.legs, 'leg') : '', r.threads ? manyR(r.threads, 'thread') : ''].filter(Boolean).join(' · ')}</div>`, r.legs ? num(r.miles) : '–', esc(r.share) || '–', `<b>${r.index}</b>`], t = a => table(['', 'Person', 'Miles', 'Of theirs', 'Index'], a.map(row), [2, 3, 4]);
  return `${t(d.rows.slice(0, 12))}${d.rows.length > 12 ? `<details><summary>${d.rows.length - 12} more</summary>${t(d.rows.slice(12))}</details>` : ''}<p class="muted">${esc(d.about)}</p>`;
}
const THRMI = {line: Promise.resolve()};
document.addEventListener('change', e => {              // what a thread counts for: only the list above the box is drawn again
  const x = e.target.closest('[data-thrmi]'); if (!x) return;
  wyDo(THRMI, 'thread_miles', {miles: x.value}, () => { const l = x.closest('label').previousElementSibling, open = !!l.querySelector('details[open]'), d = J('person_rides', l.dataset.close); l.innerHTML = ridesWith(l.dataset.close, true); if (open && l.querySelector('details')) l.querySelector('details').open = true; x.value = d.thread; });
});
function dialog(html) {
  const b = $('#formbody'); b.oninput = b.onclick = b.onchange = null; b.innerHTML = html;
  if (!$('#formdlg').open) $('#formdlg').showModal();
  return b;
}
const closeDlg = () => $('#formdlg').close();
const working = t => `<p class="muted" style="padding:10px">${esc(t)}</p>`;
document.addEventListener('click', e => { if (e.target.closest('#formbody [data-leg]')) closeDlg(); }, true);      // a leg named in a dialog

// ================================================================ Navigator
// The Mac's: the shortest route, the fastest at line speed, each railroad's own, and the steered one a leg would follow.
const NV = {rows: [], on: new Set(), top: '', view: null, status: '', marks: null, tt: null, svg: '', q: ''};
function renderNav() {
  const n = DS.nav;
  $('#v-nav').innerHTML = `<div class="panel"><div class="form">
      <label class="w2">From<input id="nv_o" placeholder="Town, code, yard or lat, lon" value="${esc(n.o)}" autocomplete="off"></label>
      <label class="w2">To<input id="nv_d" placeholder="Town, code, yard or lat, lon" value="${esc(n.d)}" autocomplete="off"></label></div>
      <div id="nv_via"></div>
      <details id="nv_more" ${n.steer || n.service ? 'open' : ''} style="margin-top:8px"><summary class="muted">Steering and train</summary><div class="form" style="margin-top:8px">
        <label class="w4">Hidden map steering (prefer a railroad or a fallen flag, as prefer MILW / avoid / line: / start: / end: / a place; one a line)<textarea id="nv_steer" style="min-height:64px">${esc(n.steer)}</textarea></label>
        <label class="w2">Service (an Amtrak number follows its stops)<input id="nv_svc" value="${esc(n.service)}" autocomplete="off"></label></div><div class="steer" id="nv_sn"></div></details>
      <div class="row" style="margin-top:12px"><button class="btn" id="nv_go">Find routes</button><button class="btn ghost" id="nv_swap">Swap ends</button><button class="btn ghost" id="nv_addvia">+ Via point</button>
        <button class="btn ghost" id="nv_tt">Trains and running times</button><button class="btn ghost" id="nv_clear">Clear</button></div>
      ${navSpeeds() ? `<div class="row" style="margin-top:10px"><label style="display:flex;align-items:center;gap:8px">Leaves (HHMM)<input id="nv_dep" value="${esc(n.dep || '')}" inputmode="numeric" autocomplete="off" style="width:110px"></label>
        <label style="display:flex;align-items:center;gap:8px">Speed (average mph)<input id="nv_mph" value="${esc(n.speed || '')}" autocomplete="off" style="width:130px"></label><div class="row" id="nv_speeds">${speedBtns()}</div><span class="muted" id="nv_mphnote"></span></div>` : ''}
      <p class="muted" id="nv_status" style="margin:10px 0 0">${esc(NV.status)}</p></div>
    <div id="nv_out"></div>`;
  const keep = () => { n.o = val('#nv_o').trim(); n.d = val('#nv_d').trim(); n.steer = val('#nv_steer'); n.service = val('#nv_svc').trim();
    n.via = [...document.querySelectorAll('[data-nvia]')].map(x => x.value.trim()); dsave(); };
  const vias = () => {
    $('#nv_via').innerHTML = n.via.map((v, i) => `<div class="nav-via"><input data-nvia="${i}" value="${esc(v)}" placeholder="Via: a station, town, yard or code" autocomplete="off">
      <button class="btn ghost" data-vup="${i}" aria-label="Move up"${i ? '' : ' disabled'}>↑</button><button class="btn ghost" data-vx="${i}" aria-label="Remove">✕</button></div>`).join('');
    document.querySelectorAll('[data-nvia]').forEach(x => quick(x, () => TI.places));
  };
  const steer = () => { $('#nv_sn').innerHTML = J('nav_steer', val('#nv_steer')).map(([ok, t]) => `<div class="${ok ? 'ok' : 'warn'}">${ok ? '✓' : '⚠'} ${esc(t)}</div>`).join(''); };
  vias(); if (n.steer) steer();
  if ($('#nv_dep')) { for (const [id, k] of [['nv_dep', 'dep'], ['nv_mph', 'speed']]) $('#' + id).oninput = e => { n[k] = e.target.value.trim(); dsave(); navClock(); };
    $('#nv_speeds').onclick = e => { const b = e.target.closest('[data-mph]'); if (b) { $('#nv_mph').value = n.speed = b.dataset.mph; dsave(); navClock(); } }; }
  quick($('#nv_o'), () => TI.places); quick($('#nv_d'), () => TI.places); quick($('#nv_svc'), () => TI.services);
  let st = 0;
  $('#nv_steer').oninput = () => { clearTimeout(st); st = setTimeout(steer, 400); };
  $('#nv_via').onclick = e => { const b = e.target.closest('[data-vup],[data-vx]'); if (!b) return; keep();
    if (b.dataset.vx) n.via.splice(+b.dataset.vx, 1); else { const i = +b.dataset.vup; [n.via[i - 1], n.via[i]] = [n.via[i], n.via[i - 1]]; } dsave(); vias(); };
  $('#nv_addvia').onclick = () => { keep(); n.via.push(''); vias(); [...document.querySelectorAll('[data-nvia]')].pop().focus(); };
  $('#nv_swap').onclick = () => { keep(); [n.o, n.d] = [n.d, n.o]; n.via.reverse(); dsave(); renderNav(); };
  $('#nv_clear').onclick = () => { Object.assign(n, {o: '', d: '', via: [], steer: '', service: '', asked: []}); dsave(); Object.assign(NV, {rows: [], status: '', tt: null, view: null, q: ''}); NV.on.clear(); renderNav(); $('#nv_o').focus(); };
  $('#nv_go').onclick = () => { keep(); navFind(); };
  $('#nv_tt').onclick = () => { keep(); if (!n.o || !n.d) { toast('Type where from and where to.', true); return; } $('#nv_status').textContent = 'Looking in the timetable and over the track…';
    later(() => { NV.tt = J('timetable', JSON.stringify(n)); if (!$('#nv_status')) return; $('#nv_status').textContent = NV.status; navOut(); $('#nv_ttp').scrollIntoView({block: 'nearest'}); }); };
  for (const id of ['#nv_o', '#nv_d', '#nv_svc']) $(id).addEventListener('keydown', e => { if (e.key === 'Enter') setTimeout(() => { keep(); if (n.o && n.d) navFind(); }, 0); });
  if (NV.rows.length || NV.tt) navOut();
}
const navSpeeds = () => (SPEEDS = api.speed_presets ? Object.entries(JSON.parse(api.speed_presets())) : []).length;
// Every route at the speed typed (30 Dec 2026): only those cells change. [running time, arrival] by row
function navClock() {
  if (!$('#nv_mph')) return;
  const r = J('nav_times', JSON.stringify(DS.nav)); $('#nv_mphnote').textContent = r.why;
  document.querySelectorAll('[data-own]').forEach(x => { const t = r.times[x.dataset.own]; x.textContent = !t ? x.dataset.line || '' : isDesk() ? t[0] + (t[1] ? `, arr. ${t[1]}` : '') : `${t[0].replace(/ hrs?/, 'h').replace(/ mins?/, 'm')}${t[1] ? ' → ' + t[1] : ''}`; });
}
function navFind(ask) {
  const n = DS.nav;
  if (!n.o || !n.d) { toast('Type where from and where to.', true); return; }
  const q = [n.o, n.d].join('|');
  if (NV.q !== q) { NV.view = null; NV.on.clear(); n.asked = []; NV.q = q; NV.rows = []; NV.tt = null; }
  if (ask && !n.asked.includes(ask)) n.asked.push(ask);
  $('#nv_status').textContent = 'Finding routes…'; $('#nv_go').disabled = true;
  later(() => {
    let r; try { r = J('nav_find', JSON.stringify(n)); } catch (e) { console.error(e); r = {error: 'Could not route that.'}; }
    if (!$('#nv_go')) return;
    $('#nv_go').disabled = false;
    if (r.error) { NV.status = ''; NV.rows = []; $('#nv_out').innerHTML = ''; $('#nv_status').innerHTML = `<span class="err">${esc(r.error)}</span>`; return; }
    dsave(); NV.rows = r.rows; NV.status = r.status; $('#nv_status').textContent = r.status;
    const ok = r.rows.filter(x => x.ok), steered = ok.find(x => x.key === 'steered');
    if (!NV.on.size) ok.filter(x => x.good || n.asked.includes(x.mark)).forEach(x => NV.on.add(x.key));
    if (steered) NV.on.add('steered');
    if (ask && ok.some(x => x.key === 'mark:' + ask)) { NV.top = 'mark:' + ask; NV.on.add(NV.top); } else NV.top = steered ? 'steered' : 'shortest';
    if (ask && !ok.some(x => x.key === 'mark:' + ask)) toast(`${ask.replace(/^flag:/, '')} has no route between them: ${(r.rows.find(x => x.mark === ask) || {}).note || 'no track near one end'}.`, true);
    navOut();
  });
}
const placeOf = v => { const it = v.length === 3 && (TI.places || []).find(p => (Array.isArray(p[2]) ? p[2] : [p[2]]).includes(v.toUpperCase())); return it ? it[0] : v; };
function navOut() {
  const n = DS.nav, ok = NV.rows.filter(r => r.ok), shown = ok.filter(r => r.good || !n.only || n.asked.includes(r.mark)), under = ok.filter(r => !shown.includes(r)), no = NV.rows.filter(r => !r.ok);
  const short = r => r.label.replace(/^Within | rights$/g, '');
  const row = r => `<tr data-row="${esc(r.key)}" class="${r.key === NV.top ? 'on' : ''}"><td><input type="checkbox" data-non="${esc(r.key)}" ${NV.on.has(r.key) ? 'checked' : ''} aria-label="On the map" ${tick}></td>
      <td style="min-width:190px"><span class="swatch" style="background:${esc(r.colour === '#1b1b1b' ? '#e8e8e8' : r.colour)}"></span> <b>${esc(r.label)}</b>${r.note ? `<div class="muted">${esc(r.note)}</div>` : ''}</td><td class="n">${r.miles.toLocaleString('en-US')} mi</td><td style="min-width:90px">${esc(r.time)}</td>${SPEEDS.length ? `<td data-own="${esc(r.key)}" style="min-width:190px;white-space:nowrap"></td>` : ''}<td class="n">${esc(r.extra)}</td>
      <td class="n">${r.pct == null ? '' : r.pct.toFixed(1) + '%'}</td><td style="min-width:220px">${esc(r.owners)}${r.lines && isDesk() ? `<div class="muted">${esc(r.lines)}</div>` : ''}</td></tr>`;
  $('#nv_out').innerHTML = `${NV.rows.length ? `<div class="panel"><div class="wide"><table><thead><tr><th></th><th>Route</th><th class="n">Miles</th><th>At line speed</th>${SPEEDS.length ? '<th>At your speed</th>' : ''}<th class="n">vs shortest</th><th class="n">Own rights</th><th>Whose track, in order (mi)</th></tr></thead><tbody id="nv_rows">${shown.map(row).join('')}</tbody></table></div>
      ${under.length ? `<p class="muted">Under 95% on their own rights: ${under.map(r => `${esc(short(r))} ${r.pct}%`).join(', ')}</p>` : ''}${no.length ? `<p class="muted">No route: ${no.map(r => `${esc(short(r))} (${esc(r.note)})`).join('; ')}</p>` : ''}
      <div class="row"><label class="row muted"><input type="checkbox" id="nv_only" ${n.only ? 'checked' : ''} ${tick}> Only 95%+ on own rights</label>
        <input id="nv_mark" placeholder="Try a railroad or fallen flag: CSX, MILW…" style="width:300px" autocomplete="off"></div></div>
      <div class="row" style="margin-bottom:6px"><button class="btn ghost" id="nv_in" aria-label="Zoom in">+</button><button class="btn ghost" id="nv_zo" aria-label="Zoom out">−</button><button class="btn ghost" id="nv_fit">Fit</button>
        <button class="btn" id="nv_leg">Make it a leg</button><button class="btn ghost" id="nv_png">Save the map</button></div>
      <div class="map zoomable" id="nv_map" data-zoom="nav"></div><div class="panel" id="nv_det" style="margin-top:12px"></div>` : ''}
    <div id="nv_ttp">${NV.tt ? ttHtml(NV.tt, 'Follow its stops', 'Steer by it') : ''}</div>`;
  if (NV.rows.length) {
    $('#nv_rows').onclick = e => { const c = e.target.closest('[data-non]'), tr = e.target.closest('tr[data-row]');
      if (c) { if (c.checked) NV.on.add(c.dataset.non); else NV.on.delete(c.dataset.non); navMap(); return; }
      if (tr) { NV.top = tr.dataset.row; NV.on.add(NV.top); document.querySelectorAll('#nv_rows tr').forEach(x => { x.classList.toggle('on', x === tr); x.querySelector('input').checked = NV.on.has(x.dataset.row); }); navMap(); } };
    $('#nv_only').onchange = e => { n.only = e.target.checked; dsave(); navOut(); };
    NV.marks = NV.marks || J('nav_marks');
    quick($('#nv_mark'), () => NV.marks.map(m => [m[0], m[1], [m[0].replace('flag:', '')], 0]), {onPick: it => navFind(it[0])});
    $('#nv_in').onclick = () => zoomAt($('#nv_map'), null, .5); $('#nv_zo').onclick = () => zoomAt($('#nv_map'), null, 2);
    $('#nv_fit').onclick = () => { NV.view = null; navMap(); };
    $('#nv_png').onclick = () => svgPng(NV.svg, `Route ${n.o} to ${n.d}`.replace(/[^\w -]+/g, '') + '.png');
    $('#nv_leg').onclick = navLeg; navClock();
    $('#nv_map').innerHTML = working('Drawing…'); later(navMap);
  }
  if (NV.tt) navTimes();
}
/* the picked route as a new leg's form */
function navLeg() {
  const n = DS.nav; const r = NV.rows.find(x => x.key === NV.top) || {}, steer = n.steer.split(/[;\n]+/).map(x => x.trim()).filter(Boolean);
      if (r.steer && !steer.some(x => x.toLowerCase() === r.steer.toLowerCase())) steer.push(r.steer);
      openLegForm('', {title: 'New leg from the Navigator', form: {o_name: placeOf(n.o), d_name: placeOf(n.d), via: n.via.filter(Boolean).map(placeOf).join('; '), map_via: steer.join('; '), service: n.service, miles: r.miles ? String(Math.round(r.miles)) : '', o_time: SPEEDS.length ? n.dep || '' : '', speed: SPEEDS.length ? n.speed || '' : ''}}); 
}
function navTimes() {
  const n = DS.nav;
  ttWire($('#nv_ttp'), NV.tt, t => { n.service = t.service; dsave(); renderNav(); navFind(); toast(`The steered route now follows ${t.label}'s stops.`); },
    f => { if (f.steer && !n.steer.toLowerCase().includes(f.steer.toLowerCase())) { n.steer = [n.steer.trim(), f.steer].filter(Boolean).join('\n'); dsave(); renderNav(); } navFind(); });
}
function navMap() {
  const box = $('#nv_map'); if (!box) return;
  const r = J('nav_draw', JSON.stringify({rows: NV.rows.filter(x => x.ok && NV.on.has(x.key)), top: NV.top, view: NV.view}));
  box.innerHTML = NV.svg = r.svg;
  const d = r.detail, top = NV.rows.find(x => x.key === NV.top);
  $('#nv_det').innerHTML = !d || !top ? '<p class="muted">Pick a route in the table for its details.</p>' : `<h2>${esc(top.label)}</h2><p>${d.miles.toLocaleString('en-US')} mi${d.time ? ` · ${esc(d.time)} at line speed` : ''}${d.pct != null ? ` · ${d.pct.toFixed(1)}% on ${d.flag ? `what was ${esc(d.flag)}` : `${esc(d.mark)} rights`}` : ''}</p>
    <div class="grid2"><div>${table(['Owner', 'Miles', 'Share'], d.owners.map(g => [`<span class="swatch" style="background:${esc(g.colour)}"></span> ${esc(g.name)}`, g.miles.toFixed(1), Math.round(g.pct) + '%']), [1, 2])}
      ${d.flags.length ? `<h2 style="margin-top:14px">Fallen flags, c. 1950</h2>${table(['Flag', 'Miles'], d.flags.map(([k, m]) => [esc(k), num(m)]).concat(d.noflag >= 1 ? [['<span class="muted">not in the table</span>', num(d.noflag)]] : []), [1])}` : ''}</div>
      <div><b>Lines, in order</b><ol style="margin:6px 0 0;padding-left:26px">${d.lines.map(([l, k, m]) => `<li>${esc(l)} <span class="muted">${esc(k)}, ${num(m)} mi</span></li>`).join('')}</ol>
      ${d.mark ? `<p class="muted">On a leg, the steering <b>${esc(d.steer)}</b> favours ${d.flag ? 'what was its track' : "this railroad's track"}. Make it a leg adds it for you.</p>` : ''}</div></div>`;
}
ZOOM.nav = v => { NV.view = v; navMap(); };

// ---------------------------------------------------------------- Timetable assist: the Navigator and the leg form
function ttHtml(t, a, b) {
  return `<div class="panel" style="margin-top:12px"><h2>Amtrak trains</h2>${t.trains.length ? `<p class="muted">${t.trains.length} trains, ${esc(t.ends[0])} to ${esc(t.ends[1])}. Days of running aren't in the timetable file.</p>
      <div class="wide ttab" style="max-height:340px;overflow:auto">${table(['Train', 'Leaves', 'Arrives', 'Time', 'Miles', 'mph', 'Stops', ''], t.trains.map((x, i) => [`<b>${esc(x.label)}</b><div class="muted">${esc(x.ends)}</div>`, esc(x.dep), esc(x.arr) + (x.plus ? ` +${x.plus}` : ''), esc(x.time), x.miles ?? '', x.mph ?? '', x.stops, `<button type="button" class="btn ghost" data-ttt="${i}">${esc(a)}</button>`]), [4, 5, 6])}</div>` : `<p class="muted">${esc(t.note)}</p>`}
    <h2 style="margin-top:14px">Freight routings</h2>${t.freight.length ? `<div class="wide">${table(['Routing', 'Miles', 'At line speed', 'At your log\'s pace', 'Whose track (mi)', ''], t.freight.map((x, i) => [`<b>${esc(x.label)}</b>`, x.miles, esc(x.line), esc(x.pace), esc(x.owners), `<button type="button" class="btn ghost" data-ttf="${i}">${esc(b)}</button>`]), [1])}</div>` : '<p class="muted">No routing over the track.</p>'}</div>`;
}
function ttWire(box, t, train, freight) {
  box.onclick = e => { const a = e.target.closest('[data-ttt]'), b = e.target.closest('[data-ttf]'); if (a) train(t.trains[+a.dataset.ttt]); if (b) freight(t.freight[+b.dataset.ttf]); };
}
function formTimetable(check) {
  const f = readForm(); if (!f.o_name || !f.d_name) { $('#f_problems').textContent = 'Fill in both ends first.'; return; }
  $('#f_tt').textContent = 'Looking…';
  later(() => {
    let t; try { t = J('timetable', JSON.stringify({o: f.o_name, d: f.d_name, via: f.via.split(';').map(x => x.trim()).filter(Boolean), steer: f.map_via, service: f.service, date: ''})); }
    catch (e) { console.error(e); t = {trains: [], note: 'Could not work it out.', freight: [], ends: ['', '']}; }
    if (!$('#f_ttbox')) return;
    $('#f_tt').textContent = 'Trains and running times'; $('#f_ttbox').innerHTML = ttHtml(t, 'Use', 'Use');
    const set = (k, v) => { $('#f_' + k).value = v; };
    ttWire($('#f_ttbox'), t, x => { set('service', x.service); set('o_time', x.dep); set('d_time', x.arr); set('d_day', x.plus || 0); if (x.miles) set('miles', x.miles); set('duration', x.time); if ($('#f_speed')) $('#f_speed').value = ''; check(); toast(`Filled in from ${x.label}.`); },
      x => { set('miles', x.miles); if (x.steer && !val('#f_map_via').toLowerCase().includes(x.steer.toLowerCase())) set('map_via', [val('#f_map_via'), x.steer].filter(Boolean).join('; '));
        const dep = val('#f_o_time').replace(':', ''); let how = ' Fill in the departure and use it again to get the arrival.';
        if (/^\d{4}$/.test(dep) && x.minutes) { const s = +dep.slice(0, 2) * 60 + +dep.slice(2) + x.minutes; set('d_time', pad(Math.floor(s / 60) % 24) + pad(s % 60)); set('d_day', Math.min(3, Math.floor(s / 1440))); set('duration', x.pace); if ($('#f_speed')) $('#f_speed').value = ''; how = ' The arrival is at your log\'s usual pace; correct it if the time zone changes.'; }
        check(); toast('Filled in the routing.' + how); });
  });
}

// ================================================================ Waypoints
// Every station, yard, saved place and line name the map knows, and how the log uses it.
let WPD = null, WPKEY = '';
const WPP = ['id', 'kind', 'name', 'type', 'city', 'state', 'rr', 'rights', 'line', 'trains', 'tz', 'legs', 'steer', 'last', 'also'], WPL = ['id', 'line', 'rr', 'rights', 'miles', 'state', 'near', 'type', 'steer', 'last'];
function renderWaypoints() {
  const key = [LEGS.length, PENDING.map(p => p.path).join(), (META.rev || {}).rev].join('|');
  if (!WPD || WPKEY !== key) {
    if (!WPD) $('#v-waypoints').innerHTML = working('Reading every station, yard, place and line. The first time takes a few seconds…');
    later(() => { const d = J('wp_data'), obj = (ks, r) => { const o = {}; ks.forEach((k, i) => { o[k] = r[i]; }); return o; };
      WPD = {points: d.points.map(r => obj(WPP, r)), lines: d.lines.map(r => obj(WPL, r))};
      for (const r of WPD.points) r.hay = [r.name, r.line, r.city, r.state, r.type, r.rr, r.rights, r.kind, r.also].join(' ').toLowerCase();
      for (const r of WPD.lines) r.hay = [r.line, r.near, r.state, r.type, r.rr, r.rights].join(' ').toLowerCase();
      WPKEY = key; renderWaypoints(); });
    return;
  }
  const w = DS.wp, lines = w.view === 'lines', all = WPD[w.view], uniq = f => [...new Set(all.flatMap(f))].filter(Boolean).sort(), opt = (a, t) => [['', t], ...a.map(x => [x, x])];
  $('#v-waypoints').innerHTML = `<div class="row" style="margin-bottom:8px">${segs('wp_view', [['points', 'Stations, yards, places'], ['lines', 'Lines']], w.view)}
      <input id="wp_q" type="search" placeholder="${lines ? 'Search: line, owner, town' : 'Search: name, code, town, line, railroad'}" value="${esc(w.q)}" style="flex:1;min-width:200px"></div>
    <div class="row" style="margin-bottom:8px">${lines ? '' : pickSel('id="wp_kind" aria-label="Kind"', opt(uniq(r => [r.kind]), 'Every kind'), w.kind)}${pickSel('id="wp_state" aria-label="State"', opt(uniq(r => r.state.split(' ')), 'Every state'), w.state)}
      ${pickSel('id="wp_rr" aria-label="Railroad"', opt(uniq(r => (r.rr + '/' + r.rights).split('/')), 'Every railroad'), w.rr)}${lines ? '' : pickSel('id="wp_tz" aria-label="Time zone"', opt(uniq(r => [r.tz]), 'Every time zone'), w.tz)}
      <label class="row muted"><input type="checkbox" id="wp_used" ${w.used ? 'checked' : ''} ${tick}> Only ones my log uses</label>
      <button class="btn ghost" id="wp_csv">Save as CSV</button></div><p class="muted" id="wp_n" style="margin:0 0 6px"></p><div class="panel" id="wp_t"></div>`;
  let rows = [];
  const cols = lines ? [['Line', r => r.line, {html: r => `<b>${esc(r.line)}</b>`}], ['Owner', r => r.rr], ['Also used by', r => r.rights], ['Track mi', r => r.miles, {n: 1}], ['States', r => r.state], ['Runs near (approx.)', r => r.near], ['Steered', r => r.steer || '', {n: 1}], ['Last used', r => r.last]]
    : [['Name', r => r.name, {html: r => `<b>${esc(r.name)}</b><div class="muted">${esc(r.kind)}</div>`}], ['Type this', r => r.type], ['Town', r => r.city, {html: r => esc([r.city, r.state].filter(Boolean).join(', '))}], ['Track owner', r => r.rr], ['Rights', r => r.rights], ['Line', r => r.line],
      ['Trains', r => r.trains || '', {n: 1}], ['Time zone', r => r.tz], ['Legs', r => r.legs || '', {n: 1}], ['Steered', r => r.steer || '', {n: 1}], ['Last used', r => r.last]];
  const draw = () => {
    const words = w.q.toLowerCase().split(/\s+/).filter(Boolean), code = w.q.trim().toUpperCase();
    rows = all.filter(r => (!w.used || r.legs || r.steer) && (!w.state || r.state.split(' ').includes(w.state)) && (!w.rr || (r.rr + '/' + r.rights).split('/').includes(w.rr)) && (lines || ((!w.kind || r.kind === w.kind) && (!w.tz || r.tz === w.tz))) && words.every(x => r.hay.includes(x)));
    if (!lines && /^[A-Z]{3}$/.test(code)) rows.sort((a, b) => (b.type === code) - (a.type === code));       // a code typed: its station first
    $('#wp_n').textContent = `${rows.length.toLocaleString('en-US')} of ${all.length.toLocaleString('en-US')} ${lines ? 'lines' : 'waypoints'}. Tap a heading to sort, a row for more.`;
    grid($('#wp_t'), cols, rows, {key: r => r.id, pick: wpOpen, page: 60});
  };
  onSeg('wp_view', k => { w.view = k; w.state = w.rr = w.kind = w.tz = ''; dsave(); renderWaypoints(); });
  let t = 0; $('#wp_q').oninput = e => { w.q = e.target.value; clearTimeout(t); t = setTimeout(() => { dsave(); draw(); }, 150); };
  for (const [id, k] of [['wp_kind', 'kind'], ['wp_state', 'state'], ['wp_rr', 'rr'], ['wp_tz', 'tz']]) if ($('#' + id)) $('#' + id).onchange = e => { w[k] = e.target.value; dsave(); draw(); };
  $('#wp_used').onchange = e => { w.used = e.target.checked; dsave(); draw(); };
  $('#wp_csv').onclick = () => giveFile(lines ? 'lines.csv' : 'waypoints.csv', csvOf([cols.map(c => c[0]).concat(lines ? ['Type this'] : ['Kind', 'State']), ...rows.map(r => cols.map(c => c[1](r)).concat(lines ? [r.type] : [r.kind, r.state]))]));
  draw();
}
function wpOpen(id) {
  const r = J('wp_one', id); if (!r) return;
  const p = (t, c = '') => t ? `<p class="${c}" style="margin:6px 0">${t}</p>` : '';
  const legsRow = (ids, lab) => ids.length ? p(`${lab} ${ids.map(legLink).join(', ')}`) : '';
  const where = [r.city, r.state].filter(Boolean).join(', '), nm = r.is_line ? r.line : r.name;
  dialog(`<h2>${esc(nm)} <span class="muted">${esc(r.is_line ? 'line' : r.kind)}</span></h2>
    <div class="row"><span class="muted">Type this:</span><kbd style="font-size:15px">${esc(r.type)}</kbd><button class="btn ghost" id="wp_copy">Copy</button></div>
    ${r.is_line ? p('In a leg\'s hidden steering, a <b>line:</b> item follows every stretch of track whose name has all these words.', 'muted') + p('Owned by ' + esc(r.rr_text)) + (r.rights_text ? p('Also used by ' + esc(r.rights_text)) : '') + p(`${(+r.miles).toLocaleString('en-US')} track miles · ${esc(r.state || 'state not known')} · runs near ${esc(r.near || '?')} (approximate)`)
      : p((r.kind === 'NARN yard' ? 'Nearest Amtrak town: ' : '') + esc(where)) + (r.lat != null ? p(`${(+r.lat).toFixed(5)}, ${(+r.lon).toFixed(5)} · ${esc(r.zone ? r.zone + ' time' : 'time zone not known')}`) : '')
        + (r.rr_text ? p(`Track: ${esc(r.rr_text)}${r.line ? ', ' + esc(r.line) : ''}${r.track_mi ? ` (${(+r.track_mi).toFixed(2)} mi from the map point)` : ''}`) + (r.rights_text ? p('Rights there: ' + esc(r.rights_text)) : '') : '')
        + ((r.train_list || []).length ? `<details><summary>${r.train_list.length} trains stop here</summary><p class="muted">${esc(r.train_list.join(', '))}</p></details>` : '')
        + ((r.shared || []).length ? p('Also served by ' + esc(r.shared.join(', '))) : '') + ((r.also || []).length ? p('Also matches: ' + esc(r.also.join('; ')), 'muted') : '')}
    ${legsRow(r.legs_from, 'Legs from or to here:')}${legsRow(r.legs_steer, 'Steered through by:')}${r.legs_from.length || r.legs_steer.length ? '' : p('Not used in the log yet.', 'muted')}
    <div class="row" style="margin-top:12px">${r.is_line ? '<button class="btn" data-nvuse="steer">Steer the Navigator by it</button>' : '<button class="btn" data-nvuse="o">Navigator: from here</button><button class="btn ghost" data-nvuse="d">to here</button><button class="btn ghost" data-nvuse="via">via here</button>'}
      ${r.lat != null ? `<a href="https://www.openstreetmap.org/?mlat=${r.lat}&mlon=${r.lon}#map=15/${r.lat}/${r.lon}" target="_blank" rel="noopener">OpenStreetMap</a>` : ''}${r.wiki ? `<a href="${esc(r.wiki)}" target="_blank" rel="noopener">Wikipedia</a>` : ''}
      <button class="btn ghost" id="wp_close">Close</button></div>`);
  $('#wp_copy').onclick = () => copyText(r.type, `Copied "${r.type}".`); $('#wp_close').onclick = closeDlg;
  $('#formbody').onclick = e => { const b = e.target.closest('[data-nvuse]'); if (!b) return;
    const k = b.dataset.nvuse, n = DS.nav; if (k === 'via') n.via.push(r.type); else if (k === 'steer') n.steer = [n.steer.trim(), r.type].filter(Boolean).join('\n'); else n[k] = r.type;
    dsave(); closeDlg(); delete rendered.nav; show('nav'); };
}
// a trip's pax-miles, null while the engine doesn't count them
const paxOf = t => t.legs.some(l => l.pax != null) ? t.legs.reduce((a, l) => a + l.pax, 0) : null;
// ---------------------------------------------------------------- Fuel: energy trip by trip (the Mac's Trip logistics > Fuel)
const FU = {axles: true, by: 'trips', trip: '', cars: 'LFC'};
function renderFuel() {
  const box = $('#v-fuel');
  if (!box.dataset.on) { box.innerHTML = working('Working out every trip…'); box.dataset.on = 1; setTimeout(drawFuel, 30); } else drawFuel();
}
function drawFuel() {
  const box = $('#v-fuel'), d = J('fuel', FU.axles);
  if (!d.can) { box.innerHTML = '<p class="muted">Fuel shows here once the Mac has the update of 24 Dec 2026 and has sent the log.</p>'; return; }
  const bats = d.settings.filter(x => x[0].startsWith('battery_kwh.')), own = bats.length > 1;      // the batteries have a box of their own
  const verdict = r => `<span class="${r.verdict === 'ok' ? 'ok' : r.verdict === 'big' ? 'warn' : 'err'}">${esc(r.word)}</span>`;
  box.innerHTML = `<div class="panel"><p class="${d.bad ? 'err' : ''}" style="margin:0 0 10px">${esc(d.headline)}</p>
      <div class="row" style="gap:8px;align-items:center">${segs('fu_by', [['trips', 'By trip'], ['months', 'By month']], FU.by)}
        <label style="display:flex;gap:8px;align-items:center"><input type="checkbox" id="fu_ax" style="flex:none;width:20px;height:20px" ${FU.axles ? 'checked' : ''}> Axle generators working</label>
        <button class="btn ghost" id="fu_csv">Save as CSV</button></div></div>
    <div class="panel" id="fu_list"></div><div id="fu_trip"></div>
    <div class="panel"><h2>How long can these cars stand?</h2><div class="row" id="fu_cars" style="gap:6px;margin:8px 0"></div><div id="fu_rake"></div></div>
    ${own ? `<div class="panel" id="fu_bats"><h2>Battery capacity, kWh</h2><div class="form">${bats.map(([k, , v]) => `<label>${esc(d.cars[k.slice(-1)] || k.slice(-1))}<input data-fuset="${esc(k)}" inputmode="decimal" value="${esc(v)}"></label>`).join('')}</div>
      <div class="row" style="margin-top:10px"><button class="btn" id="fu_bsave">Save</button></div></div>` : ''}
    ${d.places.length ? `<details class="panel" id="fu_places"${FU.placesOpen ? ' open' : ''}><summary>Fueling places</summary><p class="muted">${esc(d.fuel_rule || 'Tanks are filled only at checked places, on stops of over 3 hours. A place starts out checked when a yard is within 5 miles, or when it is an Amtrak fuel stop.')}</p>
      <div class="checks">${[...d.places].sort((a, b) => a.auto - b.auto).map(p => `<label><input type="checkbox" style="flex:none" data-fuplace="${esc(p.place)}" ${p.on ? 'checked' : ''}><span style="flex:1;min-width:0">${esc(p.place)}<span class="${p.auto ? 'muted' : 'warn'}" style="display:block">${esc(p.why)} · ${p.stops} stop${p.stops === 1 ? '' : 's'}${p.mine ? ' · changed by you' : ''}</span></span></label>`).join('')}</div>
      ${d.places.some(p => p.mine) ? '<button class="btn ghost" id="fu_rule" style="margin-top:8px">Back to the rule</button>' : ''}</details>` : ''}
    <details class="panel"><summary>Settings and rules</summary>${d.rules.map(x => `<p class="muted">${esc(x)}</p>`).join('')}
      <div class="form">${d.settings.filter(x => !(own && bats.includes(x))).map(([k, l, v]) => `<label class="w2">${esc(l)}<input data-fuset="${esc(k)}" inputmode="decimal" value="${esc(v)}"></label>`).join('')}</div>
      <div class="row" style="margin-top:10px"><button class="btn" id="fu_save">Save</button><button class="btn ghost" id="fu_reset">Back to the original figures</button></div></details>`;
  if (FU.by === 'months') grid($('#fu_list'), [['Month', r => r.id, {html: r => esc(r.month)}], ['Trips', r => r.trips, {n: 1}], ['Gallons', r => r.gal, {n: 1, html: r => r.gal.toFixed(1)}], ['Charging, kWh', r => r.kwh, {n: 1, html: r => num(r.kwh)}],
    ['Cost', r => r.total, {n: 1, html: r => '$' + r.total.toFixed(2)}], ...(d.months.some(r => r.co2 != null) ? [['CO2, lb', r => r.co2, {n: 1, html: r => num(r.co2)}]] : []), ...(d.months.some(r => r.pax != null) ? [['Pax-miles', r => r.pax, {n: 1, html: r => num(r.pax)}], ['CO2/pax-mi, lb', r => r.co2_pax === '' ? '' : +r.co2_pax, {n: 1, html: r => r.co2_pax}]] : []), [d.house_paid ? 'Running on shore, kWh' : 'House power on shore, kWh (not in the cost)', r => r.house, {n: 1, html: r => num(r.house)}]], d.months);
  else { const cols = [['Trip', r => r.id, {html: r => `<button class="lnk" data-futrip="${esc(r.id)}" style="text-align:left">${esc(r.trip)}</button><div class="muted">${esc(r.date)} · ${esc(r.cars)}</div>`}], ['Energy', r => r.word, {html: verdict}],
    ["L's 300 gal", r => r.big], ['Least in reserve', r => r.low, {n: 1, html: r => esc(r.low_text)}], ['Gallons', r => r.gal, {n: 1, html: r => r.gal.toFixed(1)}], ['Charging, kWh', r => r.kwh, {n: 1, html: r => r.kwh.toFixed(0)}], ['Running on shore, kWh', r => r.house ?? 0, {n: 1, html: r => r.house == null ? '' : num(r.house)}],
    ['Cost', r => r.total, {n: 1, html: r => '$' + r.total.toFixed(2)}], ['Likely fuel stops', r => r.fuel]];
    if (d.rows.some(r => r.co2 != null)) cols.splice(8, 0, ['CO2, lb', r => r.co2, {n: 1, html: r => num(r.co2)}]);
    if (d.rows.some(r => r.pax != null)) cols.splice(9, 0, ['Pax-miles', r => r.pax, {n: 1, html: r => num(r.pax)}], ['CO2/pax-mi, lb', r => r.co2_pax === '' ? '' : +r.co2_pax, {n: 1, html: r => r.co2_pax}]);
    FU.fill = ids => grid($('#fu_list'), isDesk() ? cols : [cols[0], cols[1], cols[3], cols[7]], d.rows.filter(r => !ids || ids.has(r.id)), {page: isDesk() ? 15 : 8}); FU.fill(null); }
  $('#fu_list').addEventListener('click', e => { const x = e.target.closest('[data-futrip]'); if (x) { FU.trip = x.dataset.futrip; fuelTrip(true); } });
  onSeg('fu_by', k => { FU.by = k; drawFuel(); });
  $('#fu_ax').onchange = e => { FU.axles = e.target.checked; drawFuel(); };
  $('#fu_csv').onclick = () => giveFile('fuel_by_trip.csv', J('fuel_csv', FU.axles));
  const cars = () => { $('#fu_cars').innerHTML = Object.entries(d.cars).map(([c, n]) => `<button class="btn${FU.cars.includes(c) ? '' : ' ghost'}" aria-pressed="${FU.cars.includes(c)}" data-fucar="${esc(c)}">${esc(n)}</button>`).join('');
    const r = J('fuel_rake', FU.cars); $('#fu_rake').innerHTML = r.length ? `<table><tbody>${r.map(([a, b]) => `<tr><td class="muted">${esc(a)}</td><td>${esc(b)}</td></tr>`).join('')}</tbody></table>` : '<p class="muted">Pick at least one car.</p>'; };
  $('#fu_cars').onclick = e => { const c = (e.target.closest('[data-fucar]') || {dataset: {}}).dataset.fucar; if (c) { FU.cars = FU.cars.includes(c) ? FU.cars.replace(c, '') : FU.cars + c; cars(); } }; cars();
  const save = async figures => { await edit('energy', {figures}, 'Saved.'); };
  if ($('#fu_bsave')) $('#fu_bsave').onclick = () => $('#fu_save').click();
  $('#fu_save').onclick = () => { const f = {}; let bad = false; box.querySelectorAll('[data-fuset]').forEach(x => { const v = x.value.trim(); if (v === '' || !(+v >= 0)) bad = true; f[x.dataset.fuset] = +v; }); if (bad) toast('Every figure has to be a number, 0 or more.', true); else save(f); };
  if ($('#fu_places')) $('#fu_places').ontoggle = e => { FU.placesOpen = e.target.open; };
  if ($('#fu_rule')) $('#fu_rule').onclick = () => edit('fuel_place', {reset: true}, 'Back to the rule.');
  box.onchange = e => { const s = e.target.closest('[data-fustop]'); if (s) { fuStops({[s.dataset.fustop]: s.checked}); return; }
    const x = e.target.closest('[data-fuplace]'); if (x) edit('fuel_place', {place: x.dataset.fuplace, on: x.checked}, `${x.dataset.fuplace}: ${x.checked ? 'fueled there' : 'no fueling there'}.`); };
  FU.on = Object.fromEntries(d.places.map(p => [p.place, p.on]));
  $('#fu_reset').onclick = () => save(Object.fromEntries(d.settings.map(([k, , , def]) => [k, def])));
  if (FU.by === 'trips') { if (!d.rows.some(r => r.id === FU.trip)) FU.trip = d.worst; fuelTrip(false); }
}
const FUS = {line: Promise.resolve()};
const fuStops = checks => wyDo(FUS, 'fuel_stops', {checks}, ok => { if (!ok) drawFuel(); });       // a trip's own fueling checks
function fuelTrip(jump) {
  const t = J('fuel_trip', FU.trip, FU.axles, isDesk() ? 900 : 420), box = $('#fu_trip'); if (!t) { box.innerHTML = ''; return; }
  box.innerHTML = `<div class="panel"><h2>${esc(t.trip)}</h2><div class="muted">${esc(t.from)} to ${esc(t.to)} · ${esc(t.route)} · ${esc(t.cars)} <button class="lnk" data-leg="${esc(t.first)}">First leg</button></div>
    ${t.tiles.length ? `<div class="fu-tiles">${t.tiles.map(([w, v, s]) => `<div><span>${esc(w)}</span><b>${esc(v)}</b><span>${esc(s)}</span></div>`).join('')}</div>
      <div class="row" style="margin:8px 0"><span class="muted">Export the figures:</span>${Object.entries(t.exports).map(([k, w]) => `<button class="btn ghost" data-fuexp="${esc(k)}">${esc(w)}</button>`).join('')}</div>` : ''}
    <p class="${t.verdict === 'ok' ? '' : 'err'}">${esc(t.why)}</p>
    <p class="muted">${t.cost ? esc(t.tiles.length ? t.cost.slice(t.cost.indexOf('For free')) : t.cost) : `${t.gal.toFixed(1)} gallons of diesel, $${t.diesel_usd.toFixed(2)}, and ${t.kwh.toFixed(0)} kWh of charging, $${t.battery_usd.toFixed(2)}: <b>$${t.total.toFixed(2)}</b>. The axles gave the batteries ${num(t.axle)} kWh for free. House power drawn from shore, not counted: ${num(t.house)} kWh.`}</p>
    ${(t.carbon || []).length ? `<h3>Carbon</h3><div class="fu-tiles">${t.carbon.map(([w, v, s]) => `<div><span>${esc(w)}</span><b>${esc(v)}</b><span>${esc(s)}</span></div>`).join('')}</div><p class="muted">${esc(t.carbon_text)}</p>` : ''}
    ${t.draw ? `<h3>Power draw</h3><p class="muted">Above the line: power from HEP, the axle generators and shore. Below it: what the cars took from their own batteries and tanks.</p>${t.draw}<h3>Power reserve</h3>${Object.keys(t.names).length > 1 ? segs('fu_car', [['', 'All cars'], ...Object.entries(t.names).map(([c, n]) => [c, isDesk() ? n : n.split(' ')[0]])], t.names[FU.car] ? FU.car : '') : ''}<p class="muted">What batteries and tanks held (the dashed line is full), and what went in and out each hour.</p><div id="fu_res"></div>` : t.svg}${t.legs.length ? '<h3>Power by leg</h3><div id="fu_l"></div>' : ''}<h3>Fueling</h3>${t.fuelling.some(r => r.key) ? '<p class="muted">A check here is for this trip only.</p>' : ''}<div id="fu_f"></div>${t.fuelling.some(r => r.key) ? `<div class="row" style="gap:6px;margin-top:8px">${[['All', 'true'], ['None', 'false'], ['As the places are', 'null']].map(([w, v]) => `<button class="btn ghost" data-fuall="${v}">${w}</button>`).join('')}</div>` : ''}<details style="margin-top:10px"><summary>Every stop (${t.stops.length})</summary><div id="fu_s"></div></details></div>`;
  box.querySelectorAll('[data-fuall]').forEach(b => b.onclick = () => fuStops(Object.fromEntries(t.fuelling.map(r => [r.key, JSON.parse(b.dataset.fuall)]))));
  box.querySelectorAll('[data-fuexp]').forEach(b => b.onclick = () => giveFile(`power_${t.id}_by_${b.dataset.fuexp}.csv`, '\ufeff' + J('fuel_trip_csv', t.id, FU.axles, b.dataset.fuexp)));
  if (t.draw) { const res = () => { $('#fu_res').innerHTML = J('fuel_reserve', FU.trip, FU.axles, isDesk() ? 900 : 420, t.names[FU.car] ? FU.car : ''); }; res(); if ($('#fu_car')) onSeg('fu_car', k => { FU.car = k; res(); }); }
  if (t.legs.length) { const L = [['Leg', r => r.leg, {html: r => `${legLink(r.leg)}<div class="muted">${esc(r.route)} · ${esc(r.cars)}, ${esc(r.time)}</div>`}], ['Average draw, kW', r => r.kw, {n: 1, html: r => r.kw.toFixed(1)}], ['Drawn, kWh', r => r.kwh, {n: 1}], ['Carried by', r => r.word], ['Gallons', r => r.gal, {n: 1, html: r => r.gal.toFixed(1)}], ['Into batteries, kWh', r => r.charged, {n: 1}], ['Standing after, kWh', r => r.after, {n: 1}], ...(t.legs[0].co2 != null ? [['CO2, lb', r => r.co2, {n: 1, html: r => num(r.co2)}]] : []), ...(t.legs[0].pax != null ? [['Pax-miles', r => r.pax, {n: 1, html: r => num(r.pax)}], ['CO2/pax-mi, lb', r => r.co2_pax === '' ? '' : +r.co2_pax, {n: 1, html: r => r.co2_pax}]] : [])];
    grid($('#fu_l'), isDesk() ? L : [['Leg', r => r.leg, {html: r => `${legLink(r.leg)}<div class="muted">${esc(r.route)} · ${esc(r.cars)}, ${esc(r.time)}<br>${esc(r.word)}${r.after ? `<br>Standing after: ${r.after} kWh` : ''}</div>`}], ['Avg kW', r => r.kw, {n: 1, html: r => r.kw.toFixed(1)}], ['kWh', r => r.kwh, {n: 1}], ...(t.legs[0].co2 != null ? [['CO2, lb', r => r.co2, {n: 1, html: r => num(r.co2) + (r.co2_pax ? `<div class="muted">${r.co2_pax} a pax-mile</div>` : '')}]] : [])], t.legs, {page: isDesk() ? 25 : 8}); }
  const F = [['', r => r.word, {html: r => `<span class="${r.likely ? 'ok' : 'muted'}">${esc(r.word)}</span>`}], ['Fuel here', r => r.place, {html: r => `<label style="display:flex;gap:8px;align-items:flex-start">${r.key ? `<input type="checkbox" style="flex:none;width:20px;height:20px" data-fustop="${esc(r.key)}" ${r.on ? 'checked' : ''}>` : r.place in FU.on ? `<input type="checkbox" style="flex:none;width:20px;height:20px" data-fuplace="${esc(r.place)}" ${FU.on[r.place] ? 'checked' : ''}>` : ''}<span>${esc(r.place)}<span class="muted" style="display:block">${esc(r.when)}</span>${isDesk() ? '' : `<span class="${r.likely ? 'ok' : 'muted'}" style="display:block">${esc(r.word)}</span>`}</span></label>`}], ['Cars', r => r.cars], ['Gallons', r => r.gal, {n: 1, html: r => r.gal.toFixed(1) + (r.refused ? '<div class="muted">short of full</div>' : '')}], ['Cost', r => r.usd, {n: 1, html: r => r.refused ? '' : '$' + r.usd.toFixed(2)}]];
  if (t.fuelling.length) grid($('#fu_f'), isDesk() ? F : [F[1], F[2], ['Gallons', r => r.gal, {n: 1, html: r => `${r.gal.toFixed(1)}<div class="muted">${r.refused ? 'short of full' : '$' + r.usd.toFixed(2)}</div>`}]], t.fuelling);
  else $('#fu_f').innerHTML = '<p class="muted">No stop long enough to refuel, no Amtrak fuel stop, or no car that burns diesel.</p>';
  grid($('#fu_s'), [['Stop', r => r.when, {html: r => `${esc(r.place)}<div class="muted">${esc(r.when)} · ${esc(r.stop)} · ${esc(r.cars)}</div>`}], ['Power', r => r.power], ['Battery used, kWh', r => r.battery, {n: 1}], ['Gallons burned, by car', r => r.gens ?? r.gal], ['Charged, kWh', r => r.charged, {n: 1}], ['Batteries after', r => r.left_kwh, {n: 1}], ['Tanks after', r => r.left_gal, {n: 1}], ['Could stand', r => r.left]], t.stops);
  if (jump) box.scrollIntoView({block: 'start', behavior: 'smooth'});
}
VIEWS.fuel = renderFuel;
VIEWS.nav = renderNav; VIEWS.waypoints = renderWaypoints;

// a person's name anywhere opens that person: outside the People tab it used to do nothing
const _personView = personView;
personView = function (name) {
  localStorage.setItem('lite.person', name);
  if (localStorage.getItem('lite.view') !== 'people' || !$('#personview')) { delete rendered.people; jumpTo('people'); return; }
  if (isDesk()) deskPerson(name); else _personView(name);
};
