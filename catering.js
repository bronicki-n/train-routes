/* Log Editor's Catering tab, and the top line on Costs (25 Dec 2026). The sums and the rules are the engine's (catering.py, recovery.py), in
   the owner's private repository and shared with the Mac; here are only the pages. */
'use strict';
const CT = {trip: '', open: false, all: false, by: 'trips'};
const usd2 = v => (v < 0 ? '−$' : '$') + Math.abs(v).toLocaleString('en-US', {minimumFractionDigits: 2, maximumFractionDigits: 2});
// by the mile (27 Dec 2026): columns of their own on a big screen, a small line under each figure on a phone
const perCols = per => (isDesk() ? per : []).map(([k, w]) => [w, r => r[k], {n: 1, html: r => r[k] == null ? '' : k === 'miles' ? num(r[k]) : usd2(r[k])}]);
const perSub = (r, k) => (!isDesk() && r[`${k}_mi`] != null ? `<div class="muted" style="font-weight:400">${usd2(r[`${k}_mi`])}/mi</div>` : '');
const perMiles = r => (!isDesk() && r.miles != null ? `<div class="muted">${num(r.miles)} mi</div>` : '');
const bigTiles = a => `<div class="fu-tiles">${a.map(([w, v, s]) => `<div><span>${esc(w)}</span><b>${esc(v)}</b><span>${esc(s)}</span></div>`).join('')}</div>`;

document.head.insertAdjacentHTML('beforeend', `<style>
.ct-l{border-top:1px solid var(--line);padding:9px 0;display:flex;flex-wrap:wrap;gap:6px 12px;align-items:center}.ct-l>div{flex:1 1 250px;min-width:0}.ct-l small{display:block;color:var(--ink2);font-size:12.5px}
.ct-m{display:flex;flex-wrap:wrap;gap:4px 12px;align-items:center;padding:3px 0 5px 14px}.ct-m label,.ct-s label{display:flex;gap:10px;align-items:center;flex:1 1 230px;min-width:0}.ct-m input,.ct-s input{width:22px;height:22px;min-height:0;flex:none}
.ct-m select{flex:0 1 210px;min-width:0}.ct-m small{color:var(--ink2);flex:none;margin-left:auto}.ct-s label{padding:5px 0}.ct-s small{display:block;color:var(--ink2);font-size:12.5px}
.ct-l select{flex:0 1 142px;min-width:0}.ct-l>b{flex:0 0 auto;margin-left:auto;text-align:right}.ct-l>b small{font-weight:400}
#v-catering details.panel>summary{min-height:44px;display:flex;align-items:center;font-weight:600;cursor:pointer}
</style>`);

// the places to get on and off, those they can first; staffing.js has them once the Mac's code does
const stopLists = stops => [[true, 'They can'], [false, 'They can’t']].map(([on, t]) => { const zs = stops.filter(z => z.on === on); return !zs.length ? '' : `<h4 style="margin:12px 0 4px">${t} (${zs.length})</h4><div class="rv-fares ct-s">${zs.map(z => `<label><input type="checkbox" data-ctz="${esc(z.code)}"${z.on ? ' checked' : ''}><span><b>${esc(z.name)}</b><small>${z.airport ? `${esc(z.airport)}, ${z.k.toLocaleString()} thousand boardings` : 'no airport near'} · ${esc(z.when.join(', '))}</small></span></label>`).join('')}</div>`; }).join('');

// ---------------------------------------------------------------- Catering
function renderCatering() {
  const box = $('#v-catering'); if (!box.innerHTML) box.innerHTML = '<p class="muted">Working it out…</p>';
  slowly('catering', drawCatering);
}
function drawCatering() {
  const box = $('#v-catering'), d = J('catering_all'), top = window.scrollY;
  if (!d) { box.innerHTML = '<p class="muted">Catering comes with the next update on the Mac: apply it in Publish, Sync, Code updates, then press Send.</p>'; return; }
  const rows = [...d.rows].reverse(), m = k => r => r[k] ? usd2(r[k]) : '';
  if (!rows.some(r => r.id === CT.trip)) CT.trip = (rows.find(r => d.moved ? r.food : r.total) || rows[0] || {}).id || '';
  box.innerHTML = `${bigTiles(d.tiles)}<p class="muted">${esc(d.rules)}</p>
    <details class="panel"${CT.open ? ' open' : ''} id="ct_r"><summary>Rates</summary><div class="form">${d.labels.map(([k, w]) => `<label>${esc(w)}<input data-ctr="${k}" inputmode="decimal" value="${d.settings[k]}"></label>`).join('')}</div>
      ${(d.switches || []).map(([k, w]) => `<div class="ct-s"><label><input type="checkbox" data-ctw="${k}"${d.settings[k] ? ' checked' : ''}><span>${esc(w)}</span></label></div>`).join('')}
      <div class="row" style="margin-top:10px"><button class="btn" id="ct_rs">Save</button><button class="btn ghost" id="ct_rf">Back to the first figures</button></div></details>
    ${(d.stops || []).length ? `<details class="panel" id="ct_st"${CT.stops ? ' open' : ''}><summary>Where ${d.change ? 'cooks and bodyguards' : 'cooks'} get on and off: ${d.stops.filter(z => z.on).length} places</summary><p class="muted">${esc(d.change || 'Stops of the scheduled Amtrak legs that are catered. Checked: cooks can get on or off there, in the hours under Rates. By itself a stop is checked when an airport with enough flights is near.')}</p>
      ${stopLists(d.stops)}</details>` : ''}
    <div class="row" style="margin:10px 0"><button class="btn ghost" id="ct_csv">Export figures</button></div><div class="panel wide" id="ct_t"></div><div id="ct_trip"></div>`;
  $('#ct_r').ontoggle = () => { CT.open = $('#ct_r').open; };
  if ($('#ct_st')) $('#ct_st').ontoggle = () => { CT.stops = $('#ct_st').open; };
  box.querySelectorAll('[data-ctz]').forEach(x => { x.onchange = () => edit('catering_stop', {code: x.dataset.ctz, on: x.checked}, 'Saved.'); });
  box.querySelectorAll('[data-ctw]').forEach(x => { x.onchange = () => edit('catering', {new: {[x.dataset.ctw]: x.checked ? 1 : 0}}, 'Saved.'); });
  $('#ct_csv').onclick = () => giveFile('catering.csv', '\ufeff' + J('catering_csv'));
  $('#ct_rs').onclick = () => { const o = {}; let bad = false; box.querySelectorAll('[data-ctr]').forEach(x => { const v = x.value.replace(/[$,\s]/g, ''); if (v === '' || !(+v >= 0)) bad = true; o[x.dataset.ctr] = +v; });
    if (bad) toast('Every figure has to be a number, 0 or more.', true); else edit('catering', {new: o}, 'Saved.'); };
  $('#ct_rf').onclick = () => box.querySelectorAll('[data-ctr]').forEach(x => { x.value = d.first[x.dataset.ctr]; });
  const first = ['Trip', r => r.label, {html: r => `<button class="lnk" data-ctt="${esc(r.id)}">${esc(r.label)}</button>${r.staff ? `<div class="muted">${esc(r.staff)}</div>` : ''}`}];
  grid($('#ct_t'), d.moved ? [first, ...(isDesk() ? [['Heads fed', r => r.meals, {n: 1}]] : []), ['Food', r => r.food, {n: 1, html: m('food')}], ...(isDesk() ? [['Comes back', r => r.back, {n: 1, html: m('back')}]] : []), ['Net', r => r.net, {n: 1, html: m('net')}]] : isDesk() ? [first, ['Heads fed', r => r.meals, {n: 1}], ['Food', r => r.food, {n: 1, html: m('food')}], ['Labor', r => r.labor, {n: 1, html: m('labor')}], ['Both', r => r.total, {n: 1, html: m('total')}],
    ['Comes back', r => r.back, {n: 1, html: m('back')}], ['Net', r => r.net, {n: 1, html: m('net')}]] : [first, ['Cost', r => r.total, {n: 1, html: m('total')}], ['Net', r => r.net, {n: 1, html: m('net')}]], rows, {page: isDesk() ? 12 : 8});
  $('#ct_t').addEventListener('click', e => { const x = e.target.closest('[data-ctt]'); if (x) { CT.trip = x.dataset.ctt; CT.all = false; cateringTrip(d, true); } });
  cateringTrip(d, false); window.scrollTo(0, top);
}
function cateringTrip(d, jump) {
  const box = $('#ct_trip'), t = CT.trip && J('catering_trip', CT.trip); if (!t) { box.innerHTML = ''; return; }
  const idle = x => !x.has && !x.hand && (d.moved || (!x.labor && !x.staff_hand)), rest = t.legs.filter(idle).length, modes = Object.entries(d.modes), staff = Object.entries(d.staff);
  box.innerHTML = `<div class="panel"><h2>${esc(t.label)}</h2><p>Food ${usd2(t.food)}${d.moved ? '' : ` · labor ${usd2(t.labor)}`} · comes back <b>${usd2(t.back)}</b></p>
    ${(d.moved ? [] : t.runs).map(r => `<p class="muted">${esc(r.text)}${r.assumed.length ? ' · <span class="warn">needs a room</span>' : ''}</p>`).join('')}
    ${typeof porterRow === 'function' && !d.moved ? porterRow(t.porters) : ''}
    <div class="row" style="gap:6px;margin:8px 0">${t.missing.length && !d.moved ? `<button class="btn" id="ct_add">Add the porters to ${t.missing.length} leg${t.missing.length === 1 ? '' : 's'}</button>` : ''}
      <label style="display:flex;gap:8px;align-items:center">Whole trip${pickSel('id="ct_all"', [['-', 'Fed by…'], ...modes], '-')}</label>${d.moved && t.legs.length ? `<button class="btn ghost" data-staffof="${esc(t.legs[0].id)}">Porters and cooks</button>` : ''}</div>
    ${t.legs.filter(x => CT.all || !idle(x)).map(x => `<div class="ct-l"><div><b>${legLink(x.id)}</b> ${esc(x.date)} · ${esc(x.route)} · ${esc(x.time)}<small>${esc([x.table ? '' : x.meals, `${x.heads} aboard`, x.staff, x.hand ? 'set by hand' : x.auto && 'by the rules ' + x.auto].filter(Boolean).join(' · '))}</small></div>
      ${pickSel(`data-ctm="${esc(x.id)}" aria-label="Fed by"`, modes, x.hand)}${d.moved ? '' : pickSel(`data-cts="${esc(x.id)}" aria-label="Staff"`, staff.map(([k, w]) => [k, k ? w : 'Staff: automatic']), x.staff_hand)}
      <b>${usd2(x.food + (d.moved ? 0 : x.labor))}${x.back ? `<small>${usd2(x.back)} back</small>` : ''}</b></div>${(x.table || []).map((m, i) => `<div class="ct-m"><label><input type="checkbox" data-ctc="${esc(x.id)}|${i}"${m.on ? ' checked' : ''}><span>${esc(m.text)}</span></label>
        ${m.on ? pickSel(`data-ctd="${esc(x.id)}|${i}" aria-label="How this meal is fed"`, Object.entries(d.meal_modes).map(([k, w]) => [k, k ? w : `As the leg: ${x.mode === 'catered' ? 'catered' : 'home cooking'}`]), d.meal_modes[m.hand] ? m.hand : '') : ''}<small>${m.on ? (m.n ? `${m.n} × ${usd2(m.usd / m.n)}` : 'nobody to feed') : 'not counted'}</small></div>`).join('')}`).join('')}
    ${rest ? `<button class="btn ghost" id="ct_more" style="margin-top:8px">${CT.all ? 'Hide' : 'Show'} the ${rest} leg${rest === 1 ? '' : 's'} without a meal</button>` : ''}</div>`;
  if ($('#ct_add')) $('#ct_add').onclick = () => edit('porters', {legs: t.missing});
  if ($('#ct_more')) $('#ct_more').onclick = () => { CT.all = !CT.all; cateringTrip(d, false); };
  $('#ct_all').onchange = e => { if (e.target.value !== '-') edit('catering_leg', {legs: t.legs.map(x => x.id), mode: e.target.value}, 'Saved.'); };
  box.querySelectorAll('[data-ctm]').forEach(x => { x.onchange = () => edit('catering_leg', {legs: [x.dataset.ctm], mode: x.value}, 'Saved.'); });
  box.querySelectorAll('[data-cts]').forEach(x => { x.onchange = () => edit('catering_leg', {legs: [x.dataset.cts], staff: x.value}, 'Saved.'); });
  const meal = k => { const [id, i] = k.split('|'); return t.legs.find(x => x.id === id).table[+i]; }, own = m => d.meal_modes[m.hand] ? m.hand : '';
  box.querySelectorAll('[data-ctc]').forEach(x => { x.onchange = () => { const m = meal(x.dataset.ctc); edit('catering_meal', {key: m.key, on: x.checked, mode: own(m), usual: m.usual}, 'Saved.'); }; });
  box.querySelectorAll('[data-ctd]').forEach(x => { x.onchange = () => { const m = meal(x.dataset.ctd); edit('catering_meal', {key: m.key, on: true, mode: x.value, usual: m.usual}, 'Saved.'); }; });
  if (jump) box.scrollIntoView({behavior: 'smooth', block: 'start'});
}
VIEWS.catering = renderCatering;

// ---------------------------------------------------------------- Costs: everything in one line, above what moving the cars cost
function topLine() {
  const box = $('#v-costs'), d = J('top_line', CT.by); if (!d || !box) return;
  if ($('#co_top')) $('#co_top').remove();
  const word = {trips: 'Trip', months: 'Month', functions: 'Function', legs: 'Leg'}[CT.by], cell = k => r => (r[k] || k === 'cost' || k === 'net') ? (k === 'net' && r.net < 0 ? `<b class="rv-up">${usd2(r.net)}</b>` : usd2(r[k])) + perSub(r, k) : '';
  box.insertAdjacentHTML('afterbegin', `<div id="co_top">${bigTiles(d.tiles)}<div class="row" style="margin:12px 0 8px">${segs('co_by', [['trips', 'By trip'], ['months', 'By month'], ['functions', 'By function'], ['legs', 'By leg']], CT.by)}<button class="btn ghost" id="co_topcsv">Save as CSV</button></div>
    <div class="panel wide per-t" id="co_topt"></div><p class="muted">Power is on Fuel, labor on Staffing, food on Catering, and what comes back on Recovery. Green: more comes back than it cost.</p><h2 style="margin:18px 0 8px">Moving the cars</h2></div>`);
  const rows = ['trips', 'legs'].includes(CT.by) ? [...d.rows].reverse() : d.rows, cols = isDesk() ? d.cols : d.cols.filter(([k]) => ['cost', 'recovered', 'net'].includes(k));
  grid($('#co_topt'), [[word, r => r.label, {html: r => (CT.by === 'legs' ? `${legLink(r.id)}<div class="muted">${esc(r.date)} · ${esc(r.route)}</div>` : esc(r.label)) + perMiles(r)}], ...cols.map(([k, w]) => [w, r => r[k], {n: 1, html: cell(k)}]), ...perCols(d.per || [])], rows, {page: isDesk() ? 15 : 8});
  onSeg('co_by', k => { CT.by = k; topLine(); });
  $('#co_topcsv').onclick = () => giveFile(`top_line_by_${word.toLowerCase()}.csv`, '\ufeff' + J('top_csv', CT.by));
}
const deskCostsWas = deskCosts, costsWas = VIEWS.costs;
deskCosts = function () { deskCostsWas(); topLine(); };
VIEWS.costs = () => { if (isDesk()) deskCosts(); else { costsWas(); topLine(); } };
