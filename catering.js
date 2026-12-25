/* Log Editor's Catering tab, and the top line on Costs (25 Dec 2026). The sums and the rules are the engine's (catering.py, recovery.py), in
   the owner's private repository and shared with the Mac; here are only the pages. */
'use strict';
const CT = {trip: '', open: false, all: false, by: 'trips'};
const usd2 = v => (v < 0 ? '−$' : '$') + Math.abs(v).toLocaleString('en-US', {minimumFractionDigits: 2, maximumFractionDigits: 2});
const bigTiles = a => `<div class="fu-tiles">${a.map(([w, v, s]) => `<div><span>${esc(w)}</span><b>${esc(v)}</b><span>${esc(s)}</span></div>`).join('')}</div>`;

document.head.insertAdjacentHTML('beforeend', `<style>
.ct-l{border-top:1px solid var(--line);padding:9px 0;display:flex;flex-wrap:wrap;gap:6px 12px;align-items:center}.ct-l>div{flex:1 1 250px;min-width:0}.ct-l small{display:block;color:var(--ink2);font-size:12.5px}
.ct-l select{flex:0 1 142px;min-width:0}.ct-l>b{flex:0 0 auto;margin-left:auto;text-align:right}.ct-l>b small{font-weight:400}
#v-catering details.panel>summary{min-height:44px;display:flex;align-items:center;font-weight:600;cursor:pointer}
</style>`);

// ---------------------------------------------------------------- Catering
function renderCatering() {
  const box = $('#v-catering'); if (!box.innerHTML) box.innerHTML = '<p class="muted">Working it out…</p>';
  later(drawCatering);
}
function drawCatering() {
  const box = $('#v-catering'), d = J('catering_all'), top = window.scrollY;
  if (!d) { box.innerHTML = '<p class="muted">Catering comes with the next update on the Mac: apply it in Publish, Sync, Code updates, then press Send.</p>'; return; }
  const rows = [...d.rows].reverse(), m = k => r => r[k] ? usd2(r[k]) : '';
  if (!rows.some(r => r.id === CT.trip)) CT.trip = (rows.find(r => r.total) || rows[0] || {}).id || '';
  box.innerHTML = `${bigTiles(d.tiles)}<p class="muted">${esc(d.rules)}</p>
    <details class="panel"${CT.open ? ' open' : ''} id="ct_r"><summary>Rates</summary><div class="form">${d.labels.map(([k, w]) => `<label>${esc(w)}<input data-ctr="${k}" inputmode="decimal" value="${d.settings[k]}"></label>`).join('')}</div>
      <div class="row" style="margin-top:10px"><button class="btn" id="ct_rs">Save</button><button class="btn ghost" id="ct_rf">Back to the first figures</button></div></details>
    <div class="row" style="margin:10px 0"><button class="btn ghost" id="ct_csv">Export figures</button></div><div class="panel wide" id="ct_t"></div><div id="ct_trip"></div>`;
  $('#ct_r').ontoggle = () => { CT.open = $('#ct_r').open; };
  $('#ct_csv').onclick = () => giveFile('catering.csv', '\ufeff' + J('catering_csv'));
  $('#ct_rs').onclick = () => { const o = {}; let bad = false; box.querySelectorAll('[data-ctr]').forEach(x => { const v = x.value.replace(/[$,\s]/g, ''); if (v === '' || !(+v >= 0)) bad = true; o[x.dataset.ctr] = +v; });
    if (bad) toast('Every figure has to be a number, 0 or more.', true); else edit('catering', {new: o}, 'Saved.'); };
  $('#ct_rf').onclick = () => box.querySelectorAll('[data-ctr]').forEach(x => { x.value = d.first[x.dataset.ctr]; });
  const first = ['Trip', r => r.label, {html: r => `<button class="lnk" data-ctt="${esc(r.id)}">${esc(r.label)}</button>${r.staff ? `<div class="muted">${esc(r.staff)}</div>` : ''}`}];
  grid($('#ct_t'), isDesk() ? [first, ['Heads fed', r => r.meals, {n: 1}], ['Food', r => r.food, {n: 1, html: m('food')}], ['Labor', r => r.labor, {n: 1, html: m('labor')}], ['Both', r => r.total, {n: 1, html: m('total')}],
    ['Comes back', r => r.back, {n: 1, html: m('back')}], ['Net', r => r.net, {n: 1, html: m('net')}]] : [first, ['Cost', r => r.total, {n: 1, html: m('total')}], ['Net', r => r.net, {n: 1, html: m('net')}]], rows, {page: isDesk() ? 12 : 8});
  $('#ct_t').addEventListener('click', e => { const x = e.target.closest('[data-ctt]'); if (x) { CT.trip = x.dataset.ctt; CT.all = false; cateringTrip(d, true); } });
  cateringTrip(d, false); window.scrollTo(0, top);
}
function cateringTrip(d, jump) {
  const box = $('#ct_trip'), t = CT.trip && J('catering_trip', CT.trip); if (!t) { box.innerHTML = ''; return; }
  const idle = x => !x.has && !x.labor && !x.hand && !x.staff_hand, rest = t.legs.filter(idle).length, modes = Object.entries(d.modes), staff = Object.entries(d.staff);
  box.innerHTML = `<div class="panel"><h2>${esc(t.label)}</h2><p>Food ${usd2(t.food)} · labor ${usd2(t.labor)} · comes back <b>${usd2(t.back)}</b></p>
    ${t.runs.map(r => `<p class="muted">${esc(r.text)}${r.assumed.length ? ' · <span class="warn">needs a room</span>' : ''}</p>`).join('')}
    <div class="row" style="gap:6px;margin:8px 0">${t.missing.length ? `<button class="btn" id="ct_add">Add the porters to ${t.missing.length} leg${t.missing.length === 1 ? '' : 's'}</button>` : ''}
      <label style="display:flex;gap:8px;align-items:center">Whole trip${pickSel('id="ct_all"', [['-', 'Fed by…'], ...modes], '-')}</label></div>
    ${t.legs.filter(x => CT.all || !idle(x)).map(x => `<div class="ct-l"><div><b>${legLink(x.id)}</b> ${esc(x.date)} · ${esc(x.route)} · ${esc(x.time)}<small>${esc([x.meals, `${x.heads} aboard`, x.staff, x.hand ? 'set by hand' : x.auto && 'by the rules ' + x.auto].filter(Boolean).join(' · '))}</small></div>
      ${pickSel(`data-ctm="${esc(x.id)}" aria-label="Fed by"`, modes, x.hand)}${pickSel(`data-cts="${esc(x.id)}" aria-label="Staff"`, staff.map(([k, w]) => [k, k ? w : 'Staff: automatic']), x.staff_hand)}
      <b>${usd2(x.food + x.labor)}${x.back ? `<small>${usd2(x.back)} back</small>` : ''}</b></div>`).join('')}
    ${rest ? `<button class="btn ghost" id="ct_more" style="margin-top:8px">${CT.all ? 'Hide' : 'Show'} the ${rest} leg${rest === 1 ? '' : 's'} without a meal</button>` : ''}</div>`;
  if ($('#ct_add')) $('#ct_add').onclick = () => edit('porters', {legs: t.missing});
  if ($('#ct_more')) $('#ct_more').onclick = () => { CT.all = !CT.all; cateringTrip(d, false); };
  $('#ct_all').onchange = e => { if (e.target.value !== '-') edit('catering_leg', {legs: t.legs.map(x => x.id), mode: e.target.value}, 'Saved.'); };
  box.querySelectorAll('[data-ctm]').forEach(x => { x.onchange = () => edit('catering_leg', {legs: [x.dataset.ctm], mode: x.value}, 'Saved.'); });
  box.querySelectorAll('[data-cts]').forEach(x => { x.onchange = () => edit('catering_leg', {legs: [x.dataset.cts], staff: x.value}, 'Saved.'); });
  if (jump) box.scrollIntoView({behavior: 'smooth', block: 'start'});
}
VIEWS.catering = renderCatering;

// ---------------------------------------------------------------- Costs: everything in one line, above what moving the cars cost
function topLine() {
  const box = $('#v-costs'), d = J('top_line', CT.by); if (!d || !box) return;
  if ($('#co_top')) $('#co_top').remove();
  const word = {trips: 'Trip', months: 'Month', functions: 'Function'}[CT.by], cell = k => r => (r[k] || k === 'cost' || k === 'net') ? (k === 'net' && r.net < 0 ? `<b class="rv-up">${usd2(r.net)}</b>` : usd2(r[k])) : '';
  box.insertAdjacentHTML('afterbegin', `<div id="co_top">${bigTiles(d.tiles)}<div class="row" style="margin:12px 0 8px">${segs('co_by', [['trips', 'By trip'], ['months', 'By month'], ['functions', 'By function']], CT.by)}<button class="btn ghost" id="co_topcsv">Save as CSV</button></div>
    <div class="panel wide" id="co_topt"></div><p class="muted">Power is on Fuel, labor and food on Catering, and what comes back on Recovery. Green: more comes back than it cost.</p><h2 style="margin:18px 0 8px">Moving the cars</h2></div>`);
  const rows = CT.by === 'trips' ? [...d.rows].reverse() : d.rows, cols = isDesk() ? d.cols : d.cols.filter(([k]) => ['cost', 'recovered', 'net'].includes(k));
  grid($('#co_topt'), [[word, r => r.label], ...cols.map(([k, w]) => [w, r => r[k], {n: 1, html: cell(k)}])], rows, {page: isDesk() ? 15 : 8});
  onSeg('co_by', k => { CT.by = k; topLine(); });
  $('#co_topcsv').onclick = () => giveFile(`top_line_by_${word.toLowerCase()}.csv`, '\ufeff' + J('top_csv', CT.by));
}
const deskCostsWas = deskCosts, costsWas = VIEWS.costs;
deskCosts = function () { deskCostsWas(); topLine(); };
VIEWS.costs = () => { if (isDesk()) deskCosts(); else { costsWas(); topLine(); } };
