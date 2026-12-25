// The finder (owner, 24 Dec 2026): one search, with filters and cards, wherever Log Editor asks for a leg or a trip. The searching and
// the cards are finder.py's, in the owner's private repository and shared with the Mac; here are only the window and the boxes. While
// the Mac's code has no finder yet, everything stays as it was.
let FDCSS = null;
const fdOk = () => {
  if (!api) return false;
  if (FDCSS === null) { FDCSS = api.finder_css ? api.finder_css() : ''; if (FDCSS) document.head.insertAdjacentHTML('beforeend', `<style>${FDCSS}</style>`); }
  return !!FDCSS;
};
const fdFind = (q, filt, o) => JSON.parse(api.finder_find(q || '', JSON.stringify(filt || {}), JSON.stringify(o || {})));
const FDHINT = {leg: 'Place, person, train, date, cars…', trip: 'Trip, place, person, date, cars…', scope: 'Month, trip, place, person…'};
const fdRecent = id => { let r = []; try { r = JSON.parse(localStorage.getItem('lite.recent') || '[]'); } catch (e) { /* none */ }
  if (id) { r = [id, ...r.filter(x => x !== id)].slice(0, 8); try { localStorage.setItem('lite.recent', JSON.stringify(r)); } catch (e) { /* full */ } } return r; };

document.head.insertAdjacentHTML('beforeend', `<style>
#fdlg{width:min(860px,calc(100vw - 32px));max-width:none;height:min(90dvh,940px);max-height:none;padding:0;border:0;border-radius:18px;background:#24413a;color:#fff;overflow:hidden}
#fdlg[open]{display:flex;flex-direction:column}#fdlg::backdrop{background:rgba(0,0,0,.55)}
#fdlg .fdtop{flex:none;display:flex;gap:8px;align-items:center;padding:12px 14px 8px}#fdlg .fdtop input{flex:1;min-width:0;font-size:17px;min-height:48px;background:rgba(255,255,255,.1);border-color:rgba(255,255,255,.25)}
#fdlg .fdtop button{flex:none;min-width:44px;min-height:44px;background:none;border:0;font-size:20px}#fdlg .fdbody{flex:1;overflow-y:auto;overscroll-behavior:contain;padding:0 14px 20px}
#fdlg .fdtitle{padding:0 16px 6px;color:#c4d6d0;font-size:13px}
.fdbar{margin-bottom:10px}.fdbar .bar{margin-bottom:6px}.fdfield{flex:1;min-width:min(100%,260px)}
#hccur[hidden]{display:none}#leglist .fd-card[aria-current=true]{background:rgba(255,197,61,.16)}
@media(max-width:600px){#fdlg{width:100vw;height:100dvh;margin:0;border-radius:0}}
</style>`);
document.body.insertAdjacentHTML('beforeend', `<dialog id="fdlg" aria-label="Find"><div class="fdtop"><input type="search" id="fdq" autocomplete="off" autocapitalize="off" spellcheck="false" enterkeyhint="search"><button type="button" id="fdx" aria-label="Close">✕</button></div>
  <div class="fdtitle" id="fdt" hidden></div><div class="fdbody"><div id="fdf"></div><div id="fdr"></div></div></dialog>`);

// a click on the finder's own buttons: the filters after it, or what was asked
function fdClick(e, S) {
  const g = e.target.closest('[data-ff],[data-fq],[data-fmore],[data-fclear]'); if (!g) return false;
  if (g.dataset.ff) S.filt = JSON.parse(api.finder_toggle(JSON.stringify(S.filt), g.dataset.ff));
  else if (g.dataset.fclear) S.filt = {};
  else if (g.dataset.fq) S.q = g.dataset.fq;
  else S.limit = 1e6;
  return true;
}

// ---------------------------------------------------------------- the window: pick a leg, a trip, or what a map or header is of
let FDS = null;
function openFinder(o) {                       // {kind, value, title, within, onPick}
  FDS = {q: '', filt: {}, limit: 60, ...o};
  $('#fdq').value = ''; $('#fdq').placeholder = FDHINT[o.kind]; $('#fdt').textContent = o.title || ''; $('#fdt').hidden = !o.title;
  fdDraw(); $('#fdlg').showModal(); if (matchMedia('(pointer:fine)').matches) $('#fdq').focus(); else document.activeElement.blur();
  const at = $('#fdr [aria-current=true]'); if (at) at.scrollIntoView({block: 'center'}); else $('#fdlg .fdbody').scrollTop = 0;
}
function fdDraw() {
  const r = fdFind(FDS.q, FDS.filt, {kind: FDS.kind, value: FDS.value, limit: FDS.limit, within: FDS.within, recent: fdRecent(), open: true, cards: true});
  $('#fdf').innerHTML = r.facets; $('#fdr').innerHTML = `<div class="fd">${r.note}</div>${r.cards}`;
}
$('#fdq').oninput = () => { FDS.q = $('#fdq').value; FDS.limit = 60; fdDraw(); };
$('#fdx').onclick = () => $('#fdlg').close();
$('#fdlg').addEventListener('click', e => {
  if (e.target.id === 'fdlg') { $('#fdlg').close(); return; }
  const c = e.target.closest('[data-fd]');
  if (c) { const v = c.dataset.fd; $('#fdlg').close(); if (FDS.kind === 'leg') fdRecent(v); FDS.onPick(v); return; }
  if (fdClick(e, FDS)) { $('#fdq').value = FDS.q; fdDraw(); }
});
$('#fdlg').addEventListener('keydown', e => {
  if (e.target.id !== 'fdq' || !['ArrowDown', 'ArrowUp', 'Enter'].includes(e.key)) return; e.preventDefault();
  const c = [...document.querySelectorAll('#fdr [data-fd]')], i = c.findIndex(x => x.classList.contains('fd-at')); if (!c.length) return;
  if (e.key === 'Enter') { (c[i] || c[0]).click(); return; }
  const j = e.key === 'ArrowDown' ? Math.min(c.length - 1, i + 1) : Math.max(0, i - 1); c.forEach(x => x.classList.remove('fd-at')); c[j].classList.add('fd-at'); c[j].scrollIntoView({block: 'nearest'});
});

// ---------------------------------------------------------------- a field that opens it, in place of a box
function fdField(old, o) {                     // o as for openFinder, value a function; the old box is hidden, not gone
  if (!fdOk() || !old) return null;
  let host = old.parentNode.querySelector(`[data-fdfor="${old.id}"]`);
  if (!host) { host = document.createElement('div'); host.className = 'fdfield'; host.dataset.fdfor = old.id; old.insertAdjacentElement('beforebegin', host); old.hidden = true; }
  const draw = () => { host.innerHTML = api.finder_field(o.kind, o.value() || '', o.empty || ''); };
  host.onclick = () => openFinder({...o, value: o.value() || '', onPick: v => { o.onPick(v); if (host.isConnected) draw(); }});
  draw(); return draw;
}

// ---------------------------------------------------------------- a search box with filters, over a list
function fdBar(host, S, o) {                   // S: {q, filt, open}, kept by the caller; o: {kind, only, hint, onChange}
  host.classList.add('fdbar');
  host.innerHTML = `<div class="bar"><input type="search" placeholder="${esc(o.hint || FDHINT[o.kind])}" aria-label="Search" autocomplete="off" value="${esc(S.q || '')}"><button type="button" class="btn ghost" data-fdopen>Filters</button></div><div data-fdf></div><div class="fd" data-fdn></div>`;
  const box = host.querySelector('input'), find = tell => {
    const r = fdFind(S.q, S.filt, {kind: o.kind, only: o.only, open: S.open});
    S.busy = r.busy; S.legs = r.legs; S.trips = r.trips;
    host.querySelector('[data-fdf]').innerHTML = r.facets; host.querySelector('[data-fdn]').innerHTML = o.quiet ? '' : r.note;
    const b = host.querySelector('[data-fdopen]'); b.textContent = r.filters ? `Filters (${r.filters})` : 'Filters'; b.setAttribute('aria-pressed', !!S.open);
    if (tell) o.onChange(S);
  };
  S.q = S.q || ''; S.filt = S.filt || {};
  box.oninput = () => { S.q = box.value; find(true); };
  host.onclick = e => { if (e.target.closest('[data-fdopen]')) { S.open = !S.open; find(false); } else if (fdClick(e, S)) { box.value = S.q; find(true); } };
  find(false); return find;
}

// ---------------------------------------------------------------- where it goes
// Legs: the box above the list, and the list as cards
let FDLEGS = {limit: 60, key: ''};
function fdHits(q) { return fdOk() ? new Set(fdFind(q, {}, {}).legs) : null; }
function fdLegs(ids) {
  if (!fdOk()) return false;
  const q = $('#q').value || '', key = q + '|' + ids.length; if (key !== FDLEGS.key) FDLEGS = {limit: 60, key};
  const badges = {}; for (const l of LEGS) if (l.new || l.pending) badges[l.id] = l.new ? 'new' : 'changed';
  const all = ids.length === LEGS.length;
  const r = fdFind(q, {}, {within: all ? null : ids, cards: true, attr: 'data-leg', badges, limit: FDLEGS.limit, value: CURLEG});
  $('#leglist').innerHTML = `<div class="fd">${r.note}</div>${r.cards}`;
  if (typeof flBar === 'function') { flBar(); $('#lfcount').textContent = all ? `${LEGS.length} legs, newest first` : `${ids.length} of ${LEGS.length} legs`; }
  return true;
}
$('#leglist').addEventListener('click', e => {
  if (e.target.closest('[data-fmore]')) { FDLEGS.limit = 1e6; LEGQ = true; try { renderLegs(); } finally { LEGQ = false; } }
  const x = e.target.closest('[data-fq]'); if (x) { $('#q').value = x.dataset.fq; $('#q').oninput(); }
});
document.addEventListener('click', e => { const t = e.target.closest('[data-leg]'); if (t && t.dataset.leg) fdRecent(t.dataset.leg); }, true);

// Trips: cards, with the search over them
const FDT = {q: '', filt: {}, open: false};
{
  const was = VIEWS.trips;
  VIEWS.trips = () => {
    if (!fdOk()) return was();
    const cur = localStorage.getItem('lite.trip') || (TRIPS[0] || {}).id;
    $('#v-trips').innerHTML = '<div class="split"><div><div id="tr_find"></div><div id="tr_l"></div></div><div id="tripview"></div></div>';
    const draw = () => { $('#tr_l').innerHTML = fdFind(FDT.q, FDT.filt, {kind: 'trip', cards: true, value: localStorage.getItem('lite.trip') || cur, limit: 1000}).cards; };
    fdBar($('#tr_find'), FDT, {kind: 'trip', onChange: draw}); draw();
    $('#tr_l').onclick = e => {
      const b = e.target.closest('[data-fd]');
      if (b) { document.querySelectorAll('#tr_l [data-fd]').forEach(x => x.setAttribute('aria-current', x === b)); tripView(b.dataset.fd); openPane('trips'); }
      const x = e.target.closest('[data-fq]'); if (x) { FDT.q = x.dataset.fq; VIEWS.trips(); }
    };
    if (cur) tripView(cur);
  };
}

// Waypoint studio, the map, post headers: a field in place of the box
{
  const studio = renderStudio, load = wsLoad, controls = mapControls, bar = refreshConsistBar;
  let studioField = null;
  renderStudio = function () { studio(); studioField = fdField($('#ws_pick'), {kind: 'leg', title: 'Which leg?', value: () => WS.lid, onPick: v => wsLoad(v)}); };
  wsLoad = function (id) { load(id); if (studioField && document.querySelector('[data-fdfor="ws_pick"]')) studioField(); };
  mapControls = function () { controls(); fdField($('#scope'), {kind: 'scope', title: 'What should the map show?', value: () => MAPST.scope, onPick: v => setScope(fdScope(v))}); };
  refreshConsistBar = function () { bar(); if (fdOk() && $('#hccur')) $('#hccur').hidden = true; fdField($('#hcleg'), {kind: 'leg', title: 'Which leg\'s consist?', value: () => hConsistLeg(), onPick: v => hPickConsistLeg(v)}); };
}
// the map's own way to write a trip is by its first leg
const fdScope = v => { const t = /^trip:T\d+$/.test(v) && TRIPS.find(x => x.id === v.slice(5)); return t ? 'trip:' + t.legs[0] : v; };
{
  const was = hVisibleRows;
  hVisibleRows = function () {
    if (!fdOk() || !(HFILT.q || '').trim()) return was();
    const q = HFILT.q, hits = fdHits(q); HFILT.q = ''; try { return was().filter(r => hits.has(r.id)); } finally { HFILT.q = q; }
  };
}

// Fuel: the trips that fit
const FDU = {q: '', filt: {}, open: false};
{
  const was = drawFuel;
  drawFuel = function () {
    was(); if (!fdOk() || !$('#fu_list') || FU.by !== 'trips') return;
    const host = document.createElement('div'), list = $('#fu_list'); list.insertAdjacentElement('beforebegin', host);
    const fit = S => { const ids = S.busy ? new Set(S.trips) : null; FU.fill(ids); if (ids && ids.size && !ids.has(FU.trip)) { FU.trip = S.trips[0]; fuelTrip(false); } };
    fdBar(host, FDU, {kind: 'trip', onChange: fit}); if (FDU.busy) fit(FDU);
  };
}

// Rooms: any month at once
const FDR = {q: '', filt: {}, open: false};
function fdRooms() {
  if (!FDR.busy || !fdOk()) return null;
  const ids = new Set(FDR.legs), seen = new Set();
  return JSON.parse(api.room_periods()).flatMap(p => JSON.parse(api.room_legs(p.key))).filter(l => ids.has(l.id) && !seen.has(l.id) && seen.add(l.id)).reverse();
}
{
  const was = renderRooms;
  renderRooms = function () {
    if (fdOk() && !$('#rfind')) { $('#rperiod').insertAdjacentHTML('beforebegin', '<div id="rfind"></div>'); fdBar($('#rfind'), FDR, {kind: 'leg', only: ['cars', 'who', 'type'], hint: 'Find a leg in any month…', onChange: () => { $('#rperiod').hidden = FDR.busy; roomLegs(); }}); }
    was();
  };
}

// the windows for several legs: only the rows that fit, and those ticked
{
  const over = (open, list, row) => function (...a) {
    open(...a); if (!fdOk() || !$(list)) return;
    const host = document.createElement('div'), S = {q: '', filt: {}, open: false}; $(list).insertAdjacentElement('beforebegin', host); $(list).style.maxHeight = '34vh';
    const show = () => { const ids = S.busy ? new Set(S.legs) : null; document.querySelectorAll(`${list} [${row}]`).forEach(r => { r.hidden = !!ids && !ids.has(r.getAttribute(row)) && !r.querySelector('input').checked; }); };
    fdBar(host, S, {kind: 'leg', onChange: show, hint: 'Find legs to tick…'});
    host.querySelector('.bar').insertAdjacentHTML('beforeend', '<button type="button" class="btn ghost" data-fdall>Tick all found</button>');
    host.querySelector('[data-fdall]').onclick = () => { if (S.busy) document.querySelectorAll(`${list} [${row}]`).forEach(r => { if (!r.hidden && !r.querySelector('input').checked && S.legs.includes(r.getAttribute(row))) r.click(); }); };
    new MutationObserver(show).observe($(list), {childList: true});
  };
  openBulk = over(openBulk, '#bk_list', 'data-bk');
  openPeople = over(openPeople, '#bp_list', 'data-bp');
}
