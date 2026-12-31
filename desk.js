/* Log Editor, the Desktop layout's half (22 Dec 2026): the tabs and tools the Mac has and Lite didn't (Fleet, Sandbox,
   Links, Find) and the full Costs, Trips, Layovers, Cars, People, Family, PV forms, Hooks, Tracker and Consist details. The
   Touch layout keeps its own simpler tabs, but has the Sandbox (30 Dec 2026). Loaded after more.js; the work is done by lite_more.py. No log data, no Log
   Studio code. */
'use strict';

document.head.insertAdjacentHTML('beforeend', `<style>
.paper{background:#fff;color:#222;border-radius:10px;padding:10px;overflow:auto;color-scheme:light}.paper a{color:#1565c0}body.desk .paper input,body.desk .paper select{background:#fff;color:#222;border-color:#c5cae9;min-height:28px;padding:2px 6px}.paper table td{border-top:0}.paper th{color:#555}.paper .muted{color:#777}
body.desk .legsplit.calm{grid-template-columns:minmax(0,1.5fr) minmax(360px,1fr)}
.fleet-pick{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px;margin-bottom:14px}.fleet-pick .pick{margin:0}.fleet-pick img{width:100%;height:auto;display:block;background:#fff;border-radius:6px;margin-top:6px}
.gauge{height:9px;border-radius:5px;background:var(--deep);overflow:hidden;margin:4px 0}.gauge i{display:block;height:100%;background:var(--belt)}.gauge.soon i{background:var(--amber)}.gauge.over i{background:var(--red)}.gauge.unknown i{background:var(--ink3)}
.cal{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:4px}.cal .dow{color:var(--ink2);font-size:12px;text-align:center}.cal .day{background:var(--deep);border-radius:8px;min-height:84px;padding:4px 6px}.cal .day.out{opacity:.35}.cal .dn{font-size:12px;color:var(--ink2)}
.cal .leg{display:block;width:100%;text-align:left;background:var(--coach);border:1px solid var(--cline);border-radius:6px;color:var(--ink);font-size:12px;line-height:1.3;padding:3px 6px;margin-top:3px;cursor:pointer;overflow:hidden}.cal .leg:hover{border-color:var(--gold)}.cal .leg b{color:var(--gold)}
.heat td{text-align:center;min-width:34px;padding:4px!important;font-variant-numeric:tabular-nums}.heat th.v{writing-mode:vertical-rl;transform:rotate(180deg);height:120px;font-weight:500;font-size:12px}
.ftwrap{height:calc(100vh - 260px);min-height:420px;overflow:auto;background:#fff;border-radius:10px;touch-action:none}.ftwrap svg{max-width:none}.fam{display:grid;grid-template-columns:230px minmax(0,1fr) 330px;gap:14px;align-items:start}.fam>div{max-height:calc(100vh - 230px);overflow:auto}
@media(max-width:1100px){.fam{grid-template-columns:200px minmax(0,1fr)}.fam>div:last-child{grid-column:1/-1;max-height:none}}
.frow2{display:flex;gap:6px;align-items:center;width:100%;background:none;border:0;border-radius:6px;padding:4px 6px;color:var(--ink);cursor:pointer;text-align:left;font-size:13px}.frow2:hover{background:var(--raised)}.frow2[aria-current=true]{background:var(--bluef)}.dot{width:9px;height:9px;border-radius:5px;flex:none}
.rel{display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin:6px 0}.rel>.muted{width:62px}body.desk .rel select{font-size:12px;min-height:26px;padding:1px 4px}body.desk .rel input{width:110px;min-height:28px;font-size:13px}
.loco{background:#f6f3ec;color:#222;border-radius:10px;padding:8px 10px}.loco .muted{color:#666}.loco svg{width:100%;height:48px;display:block}.locos{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:10px}
#jumpdlg{width:min(680px,94vw);margin-top:9vh;padding:14px}#jumplist button{display:flex;gap:10px;align-items:baseline;width:100%;text-align:left;background:none;border:0;border-radius:8px;padding:8px 10px;color:var(--ink);cursor:pointer}#jumplist button[aria-selected=true]{background:var(--bluef)}#jumplist .bd{min-width:88px;color:var(--gold);font-size:12px;font-weight:600}#jumplist [aria-selected=true] .muted{color:#dbe7f6}
.bulk{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:8px 0}
body.desk .costs td select{min-height:28px;padding:2px 4px;font-size:13px;max-width:170px}
</style>`);
const deskOr = (view, f) => { const was = VIEWS[view]; VIEWS[view] = () => (isDesk() ? f() : was()); };
const byDate = l => l.date.slice(6) + l.date.slice(0, 5);          // 07.09.25 -> 2507.09, so dates sort
const dur = v => typeof v === 'number' ? `${Math.floor(v / 60)} h ${pad(Math.round(v % 60))}` : '—';
const tiles = a => `<div class="tiles">${a.map(([l, v]) => `<div class="tile"><div class="l">${l}</div><div class="v" style="font-size:18px;white-space:normal;line-height:1.25">${v}</div></div>`).join('')}</div>`;

// ---------------------------------------------------------------- Costs
const CO = {tab: 'legs', q: '', cls: '', fn: '', set: null, label: '', pick: new Set()};
function deskCosts() {
  const d = J('costs_full'), t = d.totals, cls = d.classes, inSet = CO.set ? new Set(CO.set) : null;
  $('#v-costs').innerHTML = `${tiles([['Total', money(t.total)], ['Legs', num(t.legs)], ['Miles', num(t.miles)], ['Saved by daily caps', money(t.cap_saved)], ['Not priced', num(t.unpriced)]])}
    <div class="row" style="margin-bottom:10px">${segs('co_tab', [['legs', 'Legs'], ['trips', 'By trip'], ['months', 'By month'], ['functions', 'By function'], ['kinds', 'By kind'], ['rates', 'Rates']], CO.tab)}
      ${['legs', 'trips', 'months', 'functions'].includes(CO.tab) ? '<button class="btn ghost" id="co_csv">Save as CSV</button>' : ''}</div><div id="co_body" class="costs"></div>`;
  onSeg('co_tab', k => { CO.tab = k; if (k !== 'legs') CO.set = null; deskCosts(); });
  if ($('#co_csv')) $('#co_csv').onclick = () => giveFile(`costs by ${CO.tab.replace(/s$/, '')}.csv`, more.costs_csv(CO.tab));
  const b = $('#co_body');
  if (CO.tab === 'legs') {
    b.innerHTML = `${CO.set ? `<p>Showing <b>${esc(CO.label)}</b> <button class="btn ghost" id="co_all">Show every leg</button></p>` : ''}<div class="row"><input id="co_q" type="search" placeholder="Search: leg, place, train, trip, note" value="${esc(CO.q)}" style="flex:1;min-width:220px">
        ${pickSel('id="co_cls" aria-label="Kind"', [['', 'Every kind'], ['?', 'Not priced'], ...d.order.map(k => [k, cls[k]])], CO.cls)}${pickSel('id="co_fn" aria-label="Function"', [['', 'Every function'], ...d.function_names.concat(d.not_set).map(x => [x, x])], CO.fn)}</div>
      <div class="bulk"><span class="muted" id="co_sum"></span><button class="btn ghost" id="co_tick">Tick them all</button><button class="btn ghost" id="co_untick">Untick</button>
        <span id="co_n" class="muted"></span>${pickSel('id="co_setfn" aria-label="Function for the ticked legs"', [['-', 'Set the ticked legs\' function…'], ...d.function_names.map(x => [x, x]), ['', 'Clear it']], '-')}</div><div class="panel" id="co_t"></div>`;
    const kinds = [['', 'Automatic'], ...d.order.map(k => [k, cls[k]])]; let rows = [];
    const cnt = () => { $('#co_n').textContent = CO.pick.size ? `${CO.pick.size} ticked` : ''; };
    const draw = () => {
      const q = CO.q.toLowerCase();
      rows = d.legs.filter(l => (!inSet || inSet.has(l.leg_id)) && (!CO.cls || (CO.cls === '?' ? l.cost == null : l.cls === CO.cls)) && (!CO.fn || l.function === CO.fn) && (!q || [l.leg_id, l.date, l.service, l.route, l.trip, l.basis, d.notes[l.leg_id]].join(' ').toLowerCase().includes(q))).reverse();
      $('#co_sum').textContent = `${rows.length} legs · ${money(rows.reduce((a, l) => a + (l.cost || 0), 0))}`; cnt();
      grid($('#co_t'), [['', l => +CO.pick.has(l.leg_id), {html: l => `<input type="checkbox" data-cop="${esc(l.leg_id)}" ${CO.pick.has(l.leg_id) ? 'checked' : ''} aria-label="Tick" ${tick}>`}], ['Leg', l => l.leg_id, {html: l => legLink(l.leg_id)}], ['Date', byDate, {html: l => esc(l.date)}],
        ['Move', l => l.route, {html: l => `${esc(l.route)}<div class="muted">${esc(l.service)} · ${esc(l.cars)}${l.trip ? ' · ' + esc(l.trip) : ''}</div>`}], ['Miles', l => l.miles, {n: 1, html: l => num(l.miles)}],
        ['Kind', l => l.cls, {html: l => pickSel(`data-cok="${esc(l.leg_id)}" aria-label="Kind"`, l.overridden ? kinds : [['', `Auto: ${cls[l.cls] || 'needs a kind'}`], ...kinds.slice(1)], l.overridden ? l.cls : '') + (l.overridden ? ` <button class="wsb" data-con="${esc(l.leg_id)}">${d.notes[l.leg_id] ? '✎ ' + esc(d.notes[l.leg_id]) : '+ note'}</button>` : '')}],
        ['Function', l => l.function, {html: l => pickSel(`data-cof="${esc(l.leg_id)}" aria-label="Function"`, [['', d.not_set], ...d.function_names.map(x => [x, x])], l.function === d.not_set ? '' : l.function)}],
        ['How it adds up', l => l.basis, {html: l => `<span class="muted">${esc(l.basis || l.reason || '')}${l.flags.length ? `<div class="warn">${esc(l.flags.join(' · '))}</div>` : ''}</span>`}], ['Cost', l => l.cost, {n: 1, html: l => money(l.cost)}]], rows, {page: 60});
    };
    draw();
    if ($('#co_all')) $('#co_all').onclick = () => { CO.set = null; deskCosts(); };
    let tm = 0; $('#co_q').oninput = e => { CO.q = e.target.value; clearTimeout(tm); tm = setTimeout(draw, 150); };
    $('#co_cls').onchange = e => { CO.cls = e.target.value; draw(); }; $('#co_fn').onchange = e => { CO.fn = e.target.value; draw(); };
    $('#co_tick').onclick = () => { rows.forEach(l => CO.pick.add(l.leg_id)); draw(); }; $('#co_untick').onclick = () => { CO.pick.clear(); draw(); };
    $('#co_setfn').onchange = async e => { const v = e.target.value; if (v === '-') return; if (!CO.pick.size) { toast('Tick some legs first.', true); e.target.value = '-'; return; }
      const legs = [...CO.pick]; CO.pick.clear(); await edit('cost_function', {legs, function: v}, `Set for ${legs.length} leg${legs.length === 1 ? '' : 's'}.`); };
    $('#co_t').onchange = async e => { const x = e.target.dataset; if (x.cop) { if (e.target.checked) CO.pick.add(x.cop); else CO.pick.delete(x.cop); cnt(); }
      if (x.cok) await edit('cost_class', {leg: x.cok, category: e.target.value, note: e.target.value ? d.notes[x.cok] || '' : ''}); if (x.cof) await edit('cost_function', {legs: [x.cof], function: e.target.value}); };
    $('#co_t').addEventListener('click', async e => { const n = e.target.closest('[data-con]'); if (!n) return; const l = d.legs.find(x => x.leg_id === n.dataset.con), v = prompt(`Note for ${l.leg_id}:`, d.notes[l.leg_id] || ''); if (v !== null) await edit('cost_class', {leg: l.leg_id, category: l.cls, note: v}); });
  } else if (CO.tab === 'kinds') {
    b.innerHTML = `<div class="panel">${table(['Kind', 'Legs', 'Cost'], d.order.map(k => [k, d.legs.filter(l => l.cls === k)]).filter(([, l]) => l.length).map(([k, l]) => [`<button class="lnk" data-cs="${esc(k)}">${esc(cls[k])}</button>`, l.length, money(t.by_cls[k])]), [1, 2])}</div>`;
    b.onclick = e => { const x = e.target.closest('[data-cs]'); if (x) { CO.cls = x.dataset.cs; CO.fn = CO.q = ''; CO.tab = 'legs'; deskCosts(); } };
  } else if (CO.tab === 'rates') {
    b.innerHTML = `<div class="panel" style="max-width:760px"><h2>Rates</h2><div class="form">${d.rate_labels.filter(([k]) => !d.choices.includes(k)).map(([k, l]) => `<label class="w2">${esc(l)}${d.bools.includes(k) ? `<input type="checkbox" data-rate="${esc(k)}" ${d.rates[k] ? 'checked' : ''} ${tick}>` : `<input data-rate="${esc(k)}" value="${esc(d.rates[k])}" inputmode="decimal">`}</label>`).join('')}
        <label class="w2">Hours of a Special from${pickSel('data-rate="special_hours_from"', Object.entries(d.hours_from), d.rates.special_hours_from)}</label><label class="w2">Rounded${pickSel('data-rate="special_hour_rounding"', Object.entries(d.rounding), d.rates.special_hour_rounding)}</label></div>
      <div class="row" style="margin-top:12px"><button class="btn" id="co_save">Save the rates</button><span class="muted">Every leg is priced again with them, here and on the Mac.</span></div></div>`;
    $('#co_save').onclick = async () => { const r = {}; let bad = ''; b.querySelectorAll('[data-rate]').forEach(x => { const k = x.dataset.rate, v = x.type === 'checkbox' ? x.checked : x.value.trim(); if (!d.choices.includes(k) && x.type !== 'checkbox' && (v === '' || isNaN(+v))) bad = v || 'an empty box'; r[k] = v; });
      if (bad) { toast(`"${bad}" isn't a number.`, true); return; } await edit('cost_rates', {rates: r}, 'Rates saved.'); };
  } else {
    const list = CO.tab === 'months' ? d.months : CO.tab === 'functions' ? d.functions : [...d.trips].reverse();
    b.innerHTML = '<div class="panel" id="co_r"></div>';
    grid($('#co_r'), [[{trips: 'Trip', months: 'Month', functions: 'Function'}[CO.tab], r => (CO.tab === 'months' ? r.id : r.label), {html: r => `<button class="lnk" data-cg="${esc(r.id)}">${esc(r.label)}</button>`}], ['Legs', r => r.legs, {n: 1}], ['Miles', r => r.miles, {n: 1, html: r => num(r.miles)}],
      ...d.order.filter(k => list.some(r => r.by_cls[k])).map(k => [cls[k], r => r.by_cls[k], {n: 1, html: r => r.by_cls[k] ? money(r.by_cls[k]) : ''}]), ['Total', r => r.total, {n: 1, html: r => `<b>${money(r.total)}</b>`}]], list);
    $('#co_r').addEventListener('click', e => { const x = e.target.closest('[data-cg]'); if (x) { const r = list.find(y => String(y.id) === x.dataset.cg); CO.set = r.legs_in; CO.label = r.label; CO.cls = CO.fn = CO.q = ''; CO.tab = 'legs'; deskCosts(); } });
  }
}
deskOr('costs', deskCosts);

// ---------------------------------------------------------------- Trips
const _tripView = tripView;
tripView = function (id) { if (isDesk()) deskTrip(id); else _tripView(id); };
function deskTrip(id) {
  localStorage.setItem('lite.trip', id);
  const t = JSON.parse(api.trip(id)); if (!t || !$('#tripview')) return; const px = paxOf(t);
  $('#tripview').innerHTML = `<div class="panel"><div class="row" style="justify-content:space-between"><h2 style="margin:0">${esc(t.id)}${t.name ? ' · ' + esc(t.name) : ''}</h2>
      <div class="row"><input id="tr_name" value="${esc(t.name)}" placeholder="Name this trip" style="width:240px"><button class="btn" id="tr_save">${t.name ? 'Rename' : 'Name it'}</button></div></div>
    <p class="muted">${esc(t.first)} – ${esc(t.last)} · ${num(t.miles)} mi · ${px == null ? '' : num(px) + ' pax-miles · '}${money(t.total)}${t.status ? ' · ' + esc(t.status) : ''}</p><p>${esc(t.people)}</p>${tripPeople(t)}<div id="tr_more">${working('Working out track and layovers…')}</div>
    ${table(['Leg', 'Date', 'Route', 'Miles', ...(px == null ? [] : ['Pax-miles']), 'Cost'], t.legs.map(l => [legLink(l.id), esc(l.date), `${esc(l.from)} → ${esc(l.to)}<div class="muted">${esc(l.dep)}–${esc(l.arr)} · ${esc(l.service)}</div>`, esc(l.miles), ...(px == null ? [] : [num(l.pax)]), money(l.cost)]), [3, 4, 5])}</div>
    <div class="row" style="margin-bottom:6px"><button class="btn ghost" id="tr_png">Save the map</button><button class="btn ghost" id="tr_big">Open in Maps</button></div><div class="map" id="tripmap">${working('Drawing…')}</div>`;
  $('#tr_save').onclick = async () => { const v = val('#tr_name').trim(); if (v !== t.name) await edit('trip_name', {trip: id, name: v}, v ? 'Trip named.' : 'Name taken off.'); };
  $('#tr_name').onkeydown = e => { if (e.key === 'Enter') $('#tr_save').click(); };
  let svg = ''; $('#tr_png').onclick = () => svg && svgPng(svg, `Trip ${id}.png`);
  $('#tr_big').onclick = () => { MAPST.layer = 'legs'; MAPST.scope = t.scope; MAPST.view = null; mSave(); $('#mapctl').innerHTML = ''; delete rendered.map; show('map'); };
  later(() => {
    const m = J('trip_more', id); if (!$('#tr_more') || localStorage.getItem('lite.trip') !== id) return;
    $('#tr_more').innerHTML = `<div class="kv" style="margin:8px 0">${[['Time moving', `${m.time}${m.mph ? `, ${m.mph.toFixed(1)} mph` : ''}`], ['Places', m.places.join(' → ')], ['Consist', m.consists.map(([l, c, w], i) => i ? `${c} from ${w} (${legNo(l)})` : c).join(', then ')], ['Rare mileage', m.rare.total > .05 ? `${m.rare.total.toFixed(1)} mi off Amtrak's routes, on ${m.rare.legs} leg${m.rare.legs === 1 ? '' : 's'}` : 'none'],
        ['Fallen flags', m.flags.map(([n, mi]) => `${n} ${num(mi)}`).join(' · ')]].map(([k, v]) => v ? `<div>${k}</div><div>${esc(v)}</div>` : '').join('')}</div>
      ${m.layovers.length ? `<details><summary>${m.layovers.length} layover${m.layovers.length === 1 ? '' : 's'} on the way</summary>${table(['Between', '', 'Counts'], m.layovers.map(x => [legLink(x.from) + ' → ' + legLink(x.to), esc(x.text), x.counts ? 'yes' : 'no']))}</details>` : ''}`;
    svg = api.map_svg(t.scope, mini(), '', !!MAPST.arrows); $('#tripmap').innerHTML = svg;
  });
}

// ---------------------------------------------------------------- Layovers: count, don't count, or only some people
const LY = {tab: 'lay', f: 'all', q: ''};
function deskLayovers() {
  const d = J('layovers_full'), board = JSON.parse(api.layovers()).board;
  $('#v-layovers').innerHTML = `<div class="row" style="margin-bottom:10px">${segs('ly_tab', [['lay', 'Layovers'], ['board', 'Leaderboard']], LY.tab)}${LY.tab === 'lay' ? segs('ly_f', [['all', 'All'], ['yes', 'Counted'], ['no', 'Not counted'], ['hand', 'Set by hand']], LY.f) + `<input id="ly_q" type="search" placeholder="Search: place, leg, person" value="${esc(LY.q)}" style="flex:1;min-width:200px">` : ''}</div><div class="panel" id="ly_t"></div>`;
  onSeg('ly_tab', k => { LY.tab = k; deskLayovers(); }); onSeg('ly_f', k => { LY.f = k; deskLayovers(); });
  if (LY.tab === 'board') { grid($('#ly_t'), [['#', r => r.rank, {n: 1}], ['Person', r => r.name, {html: r => `<a href="#" data-person="${esc(r.name)}">${esc(r.name)}</a>`}], ['Total', r => r.total, {n: 1, html: r => dur(r.total)}], ['Moving', r => r.transit, {n: 1, html: r => dur(r.transit)}], ['Layovers', r => r.layover, {n: 1, html: r => dur(r.layover)}], ['Miles', r => r.miles, {n: 1, html: r => num(r.miles)}], ['Legs', r => r.legs, {n: 1}], ['Trips', r => r.trips, {n: 1}]], board, {page: 200}); return; }
  const key = x => esc(`${x.from}|${x.to}`), find = s => { const [a, b] = s.split('|'); return d.find(x => x.from === a && x.to === b); };
  const draw = () => {
    const q = LY.q.toLowerCase(), rows = d.filter(x => (LY.f === 'all' || (LY.f === 'hand' ? x.override != null || x.only.length : x.counts === (LY.f === 'yes'))) && (!q || JSON.stringify(x).toLowerCase().includes(q))).reverse();
    grid($('#ly_t'), [['Counts', x => +x.counts, {html: x => `<input type="checkbox" data-ly="${key(x)}" ${x.counts ? 'checked' : ''} ${tick} aria-label="Counts">`}], ['Between', x => x.from, {html: x => legLink(x.from) + ' → ' + legLink(x.to)}], ['Where', x => x.where], ['Arrived', x => x.arr.slice(6, 8) + x.arr, {html: x => esc(x.arr)}], ['Left', x => x.dep.slice(6, 8) + x.dep, {html: x => esc(x.dep)}], ['How long', x => x.minutes, {n: 1, html: x => esc(x.time)}],
      ['Who', x => x.credited.length, {html: x => esc((x.counts ? x.credited : x.people).join(', ')) + (x.only.length ? ' <span class="badge pend">only these</span>' : '')}],
      ['', x => +(x.override != null), {html: x => (x.override != null || x.only.length ? `<span class="badge new">by hand</span> <button class="btn ghost" data-lyauto="${key(x)}">Automatic</button> ` : '') + (x.people.length > 1 ? `<button class="btn ghost" data-lywho="${key(x)}">Who…</button>` : '') + (x.note ? `<div class="muted">${esc(x.note)}</div>` : '')}]], rows, {page: 80});
  };
  let t = 0; $('#ly_q').oninput = e => { LY.q = e.target.value; clearTimeout(t); t = setTimeout(draw, 150); }; draw();
  $('#ly_t').onchange = async e => { const k = e.target.dataset.ly; if (!k) return; const x = find(k), on = e.target.checked; await edit('layover', {a: x.from, b: x.to, counts: on === x.auto ? null : on, people: x.only, note: x.note}); };
  $('#ly_t').addEventListener('click', async e => {
    const a = e.target.closest('[data-lyauto]'), w = e.target.closest('[data-lywho]');
    if (a) { const x = find(a.dataset.lyauto); await edit('layover', {a: x.from, b: x.to}, 'Back to automatic.'); }
    if (w) { const x = find(w.dataset.lywho); dialog(`<h2>Who gets credit · ${esc(x.where)}</h2><p class="muted">${esc(x.arr)} to ${esc(x.dep)} · ${esc(x.time)}. Untick anyone who stayed off the car.</p><div class="checks">${x.people.map(p => `<label><input type="checkbox" value="${esc(p)}" ${!x.only.length || x.only.includes(p) ? 'checked' : ''}> ${esc(p)}</label>`).join('')}</div>
        <label class="muted">Note<input id="ly_note" value="${esc(x.note)}" style="width:100%"></label><div class="row" style="margin-top:12px"><button class="btn" id="ly_save">Save</button><button class="btn ghost" id="ly_no">Cancel</button></div>`);
      $('#ly_no').onclick = closeDlg; $('#ly_save').onclick = async () => { const p = [...$('#formbody').querySelectorAll('.checks input:checked')].map(y => y.value), all = p.length === x.people.length, note = val('#ly_note'); if (!p.length) { toast('If nobody gets it, untick Counts instead.', true); return; } closeDlg(); await edit('layover', {a: x.from, b: x.to, counts: x.override == null ? null : !!x.override, people: all ? [] : p, note}); }; }
  });
}
deskOr('layovers', deskLayovers);

// ---------------------------------------------------------------- Cars
const CR = {tab: 'cars', month: '', ordered: false, car: ''};
function deskCars() {
  const d = J('cars_full');
  $('#v-cars').innerHTML = `<div class="row" style="margin-bottom:10px">${segs('cr_tab', [['cars', 'Cars'], ['consists', 'Consists'], ['locos', 'Locomotives']], CR.tab)}</div><div id="cr_body"></div>`;
  onSeg('cr_tab', k => { CR.tab = k; deskCars(); });
  const b = $('#cr_body');
  if (CR.tab === 'cars') {
    const c = d.cars.find(x => x.code === CR.car) || d.cars[0];
    b.innerHTML = `${d.jumps.length ? `<div class="panel"><h2 class="warn">Cars that jump</h2>${table(['Car', 'Left at', 'Next leaves from'], d.jumps.map(j => [esc(j.car), `${esc(j.at)} (${legLink(j.a)})`, `${esc(j.from)} (${legLink(j.b)})`]))}</div>` : ''}
      <div class="fleet-pick">${d.cars.map(x => `<button class="pick" data-cr="${esc(x.code)}" aria-current="${x === c}"><b>${esc(x.name)}</b><div class="muted">${num(x.miles)} mi · ${x.legs} legs${x.mph ? ` · ${x.mph.toFixed(1)} mph` : ''}</div><div>At ${esc(x.where)}</div>${x.pic ? `<img src="${x.pic}" alt="">` : ''}</button>`).join('')}</div>
      <div class="panel"><h2>${esc(c.name)}: every leg</h2><p class="muted">${num(c.miles)} mi · ${esc(c.time)} · first ${esc(c.first_date)} · at ${esc(c.where)} since ${esc(c.since)} · <button class="lnk" id="cr_dos">Open its dossier</button></p><div id="cr_h"></div></div>`;
    b.onclick = e => { const x = e.target.closest('[data-cr]'); if (x) { CR.car = x.dataset.cr; deskCars(); } }; $('#cr_dos').onclick = () => openCar(c.code);
    grid($('#cr_h'), [['Leg', l => l.leg, {html: l => legLink(l.leg)}], ['Date', byDate, {html: l => esc(l.date)}], ['Route', l => l.from, {html: l => `${esc(l.from)} → ${esc(l.to)}`}], ['Service', l => l.service], ['Consist', l => l.cars], ['Miles', l => +l.miles || null, {n: 1}]], c.history, {page: 40});
  } else if (CR.tab === 'consists') {
    b.innerHTML = `<div class="row" style="margin-bottom:8px">${pickSel('id="cr_m" aria-label="Month"', [['', 'All months'], ...d.months], CR.month)}<label class="row muted"><input type="checkbox" id="cr_o" ${CR.ordered ? 'checked' : ''} ${tick}> FC and CF apart</label></div><div class="panel" id="cr_c"></div>`;
    $('#cr_m').onchange = e => { CR.month = e.target.value; deskCars(); }; $('#cr_o').onchange = e => { CR.ordered = e.target.checked; deskCars(); };
    grid($('#cr_c'), [['#', r => r.rank, {n: 1}], ['Consist', r => r.consist, {html: r => `<b>${esc(r.consist)}</b> <span class="muted">${esc(r.names)}</span>`}], ['Time together', r => r.minutes, {n: 1, html: r => esc(r.time)}], ['Share', r => r.share, {n: 1, html: r => Math.round(r.share * 100) + '%'}], ['Legs', r => r.legs, {n: 1}], ['Miles', r => r.miles, {n: 1, html: r => num(r.miles)}]], J('consists', CR.month, CR.ordered));
  } else {
    b.innerHTML = working('Drawing the roster…');
    later(() => { const r = J('roster'); b.innerHTML = `<p class="muted">Every locomotive the studio can draw, and how many legs it has pulled. Pick one for a leg in its Consist details.</p><div class="locos">${r.sort((x, y) => y.legs - x.legs).map(x => `<div class="loco">${x.svg}<b>${esc(x.name)}</b><div class="muted">${x.legs} leg${x.legs === 1 ? '' : 's'}</div></div>`).join('')}</div>`; });
  }
}
deskOr('cars', deskCars);
function openCar(code) { FT.tab = 'dossier'; FT.car = code; delete rendered.fleet; show('fleet'); }

// ---------------------------------------------------------------- Fleet: the live map, dossiers, the calendar
const FT = {tab: 'map', scope: 'all', car: '', month: '', who: 'hosts', cell: ''};
let fleetCode = false;
window.emitEvent = window.emitEvent || ((name, v) => { if (name === 'fleet_open_leg') openLeg(v); });
function useFleetCode(r) {                                  // the studio's own player and table styles, once
  if (fleetCode) return; fleetCode = true;
  document.head.insertAdjacentHTML('beforeend', `<style>${r.css}</style>`);
  const s = document.createElement('script'); s.textContent = r.js; document.body.appendChild(s);
}
const logMonths = () => SCOPES.filter(s => /^\d{4}-\d\d$/.test(s[0])).map(s => [s[0], s[1]]);
function renderFleet() {
  const old = $('#v-fleet .fleet-map'); if (old && old.__fleetStop) old.__fleetStop();
  $('#v-fleet').innerHTML = `<div class="row" style="margin-bottom:10px">${segs('ft_tab', [['map', 'Live map'], ['dossier', 'Dossiers'], ['cal', 'Calendar']], FT.tab)}<span id="ft_ctl" class="row"></span></div><div id="ft_body">${working('Working…')}</div>`;
  onSeg('ft_tab', k => { FT.tab = k; renderFleet(); });
  const f = {map: fleetMap, dossier: fleetDossier, cal: fleetCal}[FT.tab], was = FT.tab;
  later(() => { if (FT.tab === was && $('#ft_body')) f(); });
}
function fleetMap() {
  $('#ft_ctl').innerHTML = pickSel('id="ft_scope" aria-label="Map of"', [['all', 'The whole log'], ...logMonths()], FT.scope);
  $('#ft_scope').onchange = e => { FT.scope = e.target.value; window.__fleetT = 0; renderFleet(); };
  const r = J('fleet_map', FT.scope); useFleetCode(r);
  const act = [['first', '⏮', 'Start'], ['prev', '◀ move', 'The arrival or departure before'], ['-day', '−1 day'], ['-hr', '−1 hr'], ['play', '▶ Play'], ['+hr', '+1 hr'], ['+day', '+1 day'], ['next', 'move ▶', 'The next arrival or departure'], ['last', '⏭', 'End']];
  $('#ft_body').innerHTML = `<div class="paper"><div class="fleet-map"><div class="fleet-controls"><span class="fleet-time"></span>${act.map(([a, l, t]) => `<button data-act="${a}" title="${t || ''}">${l}</button>`).join('')}
      <select class="fleet-speed" aria-label="Speed"><option value="3600">1 hr / sec</option><option value="21600" selected>6 hrs / sec</option><option value="86400">1 day / sec</option><option value="259200">3 days / sec</option></select><label style="font-size:13px">Jump to <input type="date" class="fleet-date"></label></div>
      <input type="range" class="fleet-slider" aria-label="Time">${r.svg}<div class="fleet-panel"></div></div></div><p class="muted">Times in ${esc(r.tz.split('/').pop().replace('_', ' '))} time. Cars move along their mapped routes, stopping where Waypoint studio timing says. Dashed: no track route found.</p>`;
  const el = $('#ft_body .fleet-map'); el.setAttribute('data-fleet', JSON.stringify(r.data)); if (!el.dataset.init) window.FleetMap.init(el);
}
function fleetDossier() {
  const cars = J('fleet_cars'); FT.car = cars.some(c => c.code === FT.car) ? FT.car : cars[0].code;
  const D = J('fleet_dossier', FT.car);
  $('#ft_body').innerHTML = `<div class="fleet-pick">${cars.map(c => `<button class="pick" data-fc="${esc(c.code)}" aria-current="${c.code === FT.car}"><b>${esc(c.name)}</b>${c.pic ? `<img src="${c.pic}" alt="">` : ''}</button>`).join('')}</div>
    <div class="split" style="grid-template-columns:minmax(300px,400px) minmax(0,1fr)"><div><div class="panel"><h2>${esc(D.name)}</h2>${D.rails.map(x => `<p style="margin:4px 0">${esc(x)}</p>`).join('')}<div class="kv" style="margin-top:8px">${D.stats.map(([k, v]) => `<div>${esc(k)}</div><div><b>${esc(v)}</b></div>`).join('')}</div></div>
      <div class="panel"><h2>Maintenance due, by miles</h2>${D.maint.map(m => `<div style="margin-bottom:12px"><div class="row" style="justify-content:space-between"><b>${esc(m.item)}</b><button class="btn ghost" data-mdone="${esc(m.item)}">Done…</button></div><div class="gauge ${m.level}"><i style="width:${Math.round(m.share * 100)}%"></i></div><div class="muted">${esc(m.text)}</div></div>`).join('')}
        ${D.history.length ? `<details><summary>History (${D.history.length})</summary>${table(['Date', 'Item', 'Miles', ''], D.history.map((h, i) => [esc(h.date), esc(h.item) + (h.note ? `<div class="muted">${esc(h.note)}</div>` : ''), num(h.miles), `<button class="wsb" data-mdel="${i}" aria-label="Remove">✕</button>`]), [2])}</details>` : ''}</div>
      <div class="panel"><h2>Miles by month</h2>${table(['', ''], D.months.map(([m, v]) => [esc(m), num(v)]), [1])}</div></div>
    <div><div class="panel"><h2>Who slept aboard</h2><div id="ft_sl"></div><p class="muted">"Maybe" is a night on a longer consist with no room recorded for them.</p></div>
      <div class="panel"><h2>Nights (${D.nights.length})</h2><div id="ft_n"></div></div><div class="panel"><h2>Trips (${D.trips.length})</h2><div id="ft_t"></div></div>
      ${D.places.length ? `<div class="panel"><h2>Most visited</h2><p>${D.places.map(([p, n]) => `${esc(p)} (${n})`).join(' · ')}</p></div>` : ''}
      ${D.threads.length ? `<div class="panel"><h2>Threads set aboard</h2>${D.threads.map(t => `<p style="margin:4px 0">${esc(t.date)} · ${t.url ? `<a href="${esc(t.url)}" target="_blank" rel="noopener">${esc(t.title || t.id)}</a>` : esc(t.title || t.id)}</p>`).join('')}</div>` : ''}</div></div>`;
  grid($('#ft_sl'), [['Person', r => r.name, {html: r => `<a href="#" data-person="${esc(r.name)}">${esc(r.name)}</a>`}], ['Nights', r => r.nights, {n: 1}], ['Maybe', r => r.maybe || '', {n: 1}]], D.sleepers, {page: 15});
  grid($('#ft_n'), [['Night of', r => r.night.slice(-2) + r.night.slice(4, 9), {html: r => esc(r.night)}], ['Where', r => r.what], ['Aboard', r => r.who]], [...D.nights].reverse(), {page: 12, key: r => r.leg, pick: id => openLeg(id)});
  grid($('#ft_t'), [['Trip', r => r.label], ['Dates', r => r.dates.slice(6, 8) + r.dates, {html: r => esc(r.dates)}], ['Places', r => r.route], ['Legs', r => r.legs, {n: 1}], ['Miles', r => r.miles, {n: 1, html: r => num(r.miles)}]], [...D.trips].reverse(), {page: 12, key: r => r.id, pick: id => { localStorage.setItem('lite.trip', id); delete rendered.trips; show('trips'); }});
  $('#ft_body').onclick = async e => {
    const c = e.target.closest('[data-fc]'), m = e.target.closest('[data-mdone]'), x = e.target.closest('[data-mdel]');
    if (c) { FT.car = c.dataset.fc; renderFleet(); }
    if (x && confirm('Remove this maintenance entry?')) await edit('maint_delete', {row: D.history[+x.dataset.mdel]}, 'Removed.');
    if (m) {
      dialog(`<h2>${esc(m.dataset.mdone)}: done on ${esc(D.name)}</h2><div class="form">${field('Date (MM.DD.YY)', 'mt_d', D.today)}${field('Note (optional)', 'mt_n', '', '', 'w2')}</div><p class="muted">The odometer reading is worked out from the log for that date.</p><div class="row"><button class="btn" id="mt_save">Save</button><button class="btn ghost" id="mt_no">Cancel</button></div>`);
      $('#mt_no').onclick = closeDlg; $('#mt_save').onclick = async () => { if (await edit('maint', {car: FT.car, item: m.dataset.mdone, date: normDate(val('#mt_d')), note: val('#mt_n')}, 'Saved.')) closeDlg(); };
    }
  };
}
function fleetCal() {
  const ms = logMonths(); FT.month = FT.month || (ms[0] || [''])[0];
  $('#ft_ctl').innerHTML = pickSel('id="fc_m" aria-label="Month"', ms, FT.month) + segs('fc_who', [['hosts', 'Hosts'], ['all', 'Everyone']], FT.who);
  $('#fc_m').onchange = e => { FT.month = e.target.value; FT.cell = ''; renderFleet(); }; onSeg('fc_who', k => { FT.who = k; renderFleet(); });
  if (!fleetCode) useFleetCode(J('fleet_map', FT.month));
  const d = J('fleet_calendar', FT.month, FT.who), errs = d.clashes.filter(c => c.level === 'error').length;
  let prev = '';
  $('#ft_body').innerHTML = `<div class="paper"><table class="fleet-cal"><tr><th></th>${d.days.map(([, w, n, we]) => `<th class="${we ? 'we' : ''}">${w}<br>${n}</th>`).join('')}</tr>${d.rows.map(r => { const sep = prev === 'car' && r.kind === 'person' ? ' class="sep"' : ''; prev = r.kind;
      return `<tr${sep}><td class="lab">${r.kind === 'car' ? `<span class="fleet-dot" style="background:${esc(r.colour)};width:18px;height:18px;line-height:18px;font-size:11px">${esc(r.code)}</span> <b>${esc(r.label)}</b>` : r.host ? `<b>${esc(r.label)}</b>` : esc(r.label)}</td>${d.days.map(([iso]) => { const c = r.cells[iso], k = `${r.key}|${iso}`; return `<td class="c ${c.cls} ${c.flag || ''}${FT.cell === k ? ' sel' : ''}" data-fcell="${esc(k)}" title="${esc(c.title)}">${esc(c.text)}${c.flag ? '⚠' : ''}</td>`; }).join('')}</tr>`; }).join('')}</table></div>
    <p class="muted">Cars: where each spent the night (🌙 rolling overnight). Blue: it moved. Green: a night at home. People: 🚆 on a leg, 💬 in a thread. Red frame: two places at once. Orange: check it.</p>
    <div class="grid2"><div class="panel" id="fc_day"><p class="muted">Click a day to see what happened.</p></div>
      <div class="panel"><h2>${errs} clash${errs === 1 ? '' : 'es'}, ${d.clashes.length - errs} to check</h2>${d.clashes.length ? d.clashes.map(c => `<p style="margin:6px 0"><span class="${c.level === 'error' ? 'err' : 'warn'}">⚠ ${esc(c.dayt)}</span> ${esc(c.text)} ${c.legs.map(legLink).join(' ')}</p>`).join('') : '<p class="ok">Nothing clashes this month.</p>'}</div></div>`;
  const day = k => {
    const i = k.lastIndexOf('|'), row = k.slice(0, i), iso = k.slice(i + 1), r = d.rows.find(x => x.key === row); if (!r || !r.cells[iso]) return;
    const c = r.cells[iso], x = J('fleet_day', row, iso), th = JSON.parse(api.threads_list());
    $('#fc_day').innerHTML = `<h2>${esc(x.title)}</h2>${x.places.map(p => `<p style="margin:4px 0">📍 ${esc(p)}</p>`).join('')}${(c.legs || []).map(id => { const l = LEGS.find(y => y.id === id) || {}; return `<p style="margin:4px 0">🚆 ${legLink(id)} ${esc(l.service)} · ${esc(l.from)} (${esc(l.dep)}) → ${esc(l.to)} (${esc(l.arr)})</p>`; }).join('')}
      ${(c.threads || []).map(id => { const t = th.find(y => y.thread_id === id) || {}; return `<p style="margin:4px 0">💬 ${esc(t.time || '')} ${t.url ? `<a href="${esc(t.url)}" target="_blank" rel="noopener">${esc(t.title || id)}</a>` : esc(t.title || id)} · ${esc(t.location || '')}</p>`; }).join('')}
      ${d.clashes.filter(y => y.day === iso && y.rows.includes(row)).map(y => `<p class="warn">${esc(y.text)}</p>`).join('')}${(c.legs || []).length || (c.threads || []).length || x.places.length ? '' : '<p class="muted">Nothing that day.</p>'}`;
  };
  $('#ft_body').onclick = e => { const c = e.target.closest('[data-fcell]'); if (!c) return; FT.cell = c.dataset.fcell; $('#ft_body').querySelectorAll('td.sel').forEach(x => x.classList.remove('sel')); c.classList.add('sel'); day(FT.cell); };
  if (FT.cell) day(FT.cell);
}
VIEWS.fleet = renderFleet;

// ---------------------------------------------------------------- People: dossiers and pairs
const PP = {tab: 'who', q: '', mode: 'legs', view: null, name: '', kinds: ''};
function deskPeople() {
  $('#v-people').innerHTML = `<div class="row" style="margin-bottom:10px">${segs('pp_tab', [['who', 'Dossiers'], ['pairs', 'Pairs']], PP.tab)}</div><div id="pp_body"></div>`;
  onSeg('pp_tab', k => { PP.tab = k; deskPeople(); });
  if (PP.tab === 'pairs') {
    const d = J('pairs', PP.mode);
    $('#pp_body').innerHTML = `<div class="row" style="margin-bottom:8px">${segs('pp_mode', [['legs', 'Shared legs'], ['rooms', 'Shared rooms'], ['threads', 'Shared threads']], PP.mode)}</div><div class="grid2" style="grid-template-columns:minmax(0,2fr) minmax(280px,1fr)"><div class="panel wide"><table class="heat"><thead><tr><th></th>${d.names.map(n => `<th class="v">${esc(n)}</th>`).join('')}</tr></thead><tbody>
      ${d.names.map(a => `<tr><th><a href="#" data-person="${esc(a)}">${esc(a)}</a></th>${d.names.map(b => { const n = a === b ? '' : (d.matrix[a] || {})[b] || 0; return `<td title="${esc(a)} and ${esc(b)}${n === '' ? '' : ': ' + n}" style="${n ? `background:rgba(218,165,32,${(.12 + .6 * n / d.max).toFixed(2)})` : ''}">${n || ''}</td>`; }).join('')}</tr>`).join('')}</tbody></table></div>
      <div class="panel"><h2>Closest pairs</h2>${table(['Pair', ''], d.pairs.map(([a, b, n]) => [`${esc(a)} and ${esc(b)}`, n]), [1])}</div></div>`;
    onSeg('pp_mode', k => { PP.mode = k; deskPeople(); }); return;
  }
  const vm = vpMap(), all = J('cast').map(p => p.miles == null && vm.has(p.name) ? {...p, miles: vm.get(p.name).miles, legs: vm.get(p.name).legs, virtual: true} : p), cur = localStorage.getItem('lite.person') || (all[0] || {}).name;
  $('#pp_body').innerHTML = `<div class="split"><div><input id="pp_q" type="search" placeholder="Find someone" value="${esc(PP.q)}" style="width:100%;margin-bottom:8px"><div style="margin-bottom:8px">${vpButton()}</div><div class="panel" id="pp_list" style="max-height:calc(100vh - 260px);overflow:auto"></div></div><div id="personview"></div></div>`;
  const draw = () => { const q = PP.q.toLowerCase(); $('#pp_list').innerHTML = table(['#', 'Person', 'Miles', 'Legs'], all.filter(p => !q || (p.name + ' ' + p.shown).toLowerCase().includes(q)).map(p => [p.rank || (p.virtual ? '<span class="muted" title="Virtual">V</span>' : ''), `<a href="#" data-person="${esc(p.name)}">${esc(p.shown)}</a>`, p.miles == null ? '' : num(p.miles), p.legs || '']), [2, 3]); };
  $('#pp_q').oninput = e => { PP.q = e.target.value; draw(); }; draw(); if (cur) deskPerson(cur);
}
function deskPerson(name) {
  if (!$('#pp_list')) { PP.tab = 'who'; deskPeople(); return; }
  if (PP.name !== name) { PP.name = name; PP.view = null; }
  const p = J('person_more', name), r = JSON.parse(api.person(name)).row || {}, icon = {leg: '🚆', layover: '🌙', thread: '💬'}, who = n => `<a href="#" data-person="${esc(n)}">${esc(n)}</a>`;
  MSET = MSET || JSON.parse(api.map_setup());
  $('#personview').innerHTML = `<div class="panel"><h2>${esc(p.shown)}</h2><p class="muted">${[p.born && `born ${p.born}`, p.died ? `died ${p.died}` : p.age != null && `${p.age} now`, p.last_seen && `last seen at ${p.last_seen[0]}, ${p.last_seen[1]}`, r.rank && `#${r.rank} by miles`].filter(Boolean).map(esc).join(' · ')}</p>
      ${tiles([['Miles', num(r.miles)], ['Legs', num(r.legs)], ['Trips', num(r.trips)], ['Moving', dur(r.transit)], ['Layovers', dur(r.layover)], ['Rare miles', p.rare ? num(p.rare.unique) : '—']])}
      <div class="row" style="margin-bottom:8px"><span class="muted">Career map by</span>${segs('pp_mm', Object.entries(MSET.modes), mini())}${arrowsBox('pp_arrows', MAPST.arrowsPe)}<button class="btn ghost" id="pp_fit">Fit</button><button class="btn ghost" id="pp_png">Save the map</button></div>
      <div class="map zoomable" id="personmap" data-zoom="person">${working('Drawing…')}</div></div>
    <div class="grid2"><div class="panel"><h2>Closest to</h2>${ridesWith(name) || table(['Person', 'Legs', 'Miles'], p.companions.slice(0, 12).map(([n, l, m]) => [who(n), l, num(m)]), [1, 2])}</div>
      <div class="panel"><h2>Shares a room with</h2>${p.roommates.length ? table(['Person', 'Nights', 'Mostly'], p.roommates.map(([n, k, w]) => [who(n), k, esc(w)]), [1]) : '<p class="muted">Nobody yet.</p>'}${p.rooms.length ? `<p class="muted">Usual rooms: ${p.rooms.map(([c, x, n]) => `${esc(c)} ${esc(x)} (${n})`).join(', ')}${p.beds ? `<br>Beds: ${esc(p.beds)}` : ''}</p>` : ''}</div>
      <div class="panel"><h2>Threads with</h2>${p.co_threads.length ? table(['Person', 'Threads'], p.co_threads.map(([n, k]) => [who(n), k]), [1]) : '<p class="muted">No shared threads.</p>'}</div>
      <div class="panel"><h2>Family</h2>${p.family.length ? table(['', ''], p.family.map(([k, n]) => [`<span class="muted">${esc(k)}</span>`, who(n)])) : '<p class="muted">Nobody in the family tree.</p>'}<p><button class="lnk" id="pp_fam">Open in the family tree</button></p></div>
      <div class="panel"><h2>Miles by car</h2>${table(['Car', 'Miles'], p.car_miles.map(([c, m]) => [esc(c), num(m)]), [1])}</div><div class="panel"><h2>Most visited</h2>${table(['Place', ''], p.places.map(([c, m]) => [esc(c), m]), [1])}</div></div>
    <div class="panel"><div class="row" style="justify-content:space-between;margin-bottom:8px"><h2 style="margin:0">Timeline</h2>${segs('pp_k', [['', 'Everything'], ['leg', 'Legs'], ['layover', 'Layovers'], ['thread', 'Threads']], PP.kinds)}</div><div id="pp_tl"></div></div>`;
  const tl = () => grid($('#pp_tl'), [['Date', byDate, {html: x => esc(x.date)}], ['Age', x => x.age, {n: 1}], ['What', x => x.title, {html: x => `${icon[x.kind] || ''} ${x.kind === 'thread' && x.detail ? `<a href="${esc(x.detail)}" target="_blank" rel="noopener">${esc(x.title)}</a>` : `<b>${esc(x.title)}</b>`}${x.kind === 'leg' ? ' ' + legLink(x.id) : ''}<div class="muted">${esc([x.subtitle, x.kind === 'thread' ? '' : x.detail, x.room && 'in ' + x.room].filter(Boolean).join(' · '))}</div>`}],
    ['With', x => x.others.length, {html: x => esc(x.others.slice(0, 6).join(', ')) + (x.others.length > 6 ? ` and ${x.others.length - 6} more` : '')}]], p.timeline.filter(x => !PP.kinds || x.kind === PP.kinds), {page: 40});
  const press = (id, k) => document.querySelectorAll(`#${id} button`).forEach(b => b.setAttribute('aria-pressed', b.dataset.k === k));
  tl(); onSeg('pp_k', k => { PP.kinds = k; press('pp_k', k); tl(); });
  let mode = mini(), svg = '';
  const map = () => { if (PP.name !== name || !$('#personmap')) return; svg = more.person_map(name, mode, PP.view ? JSON.stringify(PP.view) : '', !!MAPST.arrowsPe); $('#personmap').innerHTML = svg; };
  ZOOM.person = v => { PP.view = v; map(); }; onSeg('pp_mm', k => { mode = k; press('pp_mm', k); map(); });
  if ($('#pp_arrows')) $('#pp_arrows').onchange = e => { MAPST.arrowsPe = e.target.checked; mSave(); map(); };
  $('#pp_fit').onclick = () => { PP.view = null; map(); }; $('#pp_png').onclick = () => svg && svgPng(svg, `Career ${name}`.replace(/[^\w -]+/g, '') + '.png'); $('#pp_fam').onclick = () => { FM.sel = name; delete rendered.family; show('family'); };
  later(map);
}
deskOr('people', deskPeople);

// ---------------------------------------------------------------- Family tree
const FM = {view: 0, sel: '', zoom: 1, f: 'all', q: '', sg: false, ag: false};
const fam = (args, say) => edit('family', {view: FM.view, ...args}, say);
function deskFamily() {
  const d = J('family', FM.view, FM.sel, FM.zoom); FM.view = d.view; FM.sel = d.sel;
  $('#v-family').innerHTML = `<div class="row" style="margin-bottom:8px">${pickSel('id="fm_v" aria-label="View"', d.views.map((v, i) => [i, v]), d.view)}<button class="btn ghost" data-fm="new">New view</button><button class="btn ghost" data-fm="rename">Rename</button><button class="btn ghost" data-fm="del">Delete</button>
      <label class="row muted"><input type="checkbox" id="fm_auto" ${d.auto ? 'checked' : ''} ${tick}> Everyone with a relation</label><button class="btn ghost" data-fm="arrange">Auto-arrange</button>
      <button class="btn ghost" data-fm="out" aria-label="Zoom out">−</button><button class="btn ghost" data-fm="in" aria-label="Zoom in">+</button><input id="fm_add" placeholder="Add someone not in the log" style="width:220px"><button class="btn ghost" data-fm="add">Add</button></div>
    ${d.suggest.length ? `<details class="panel" id="fm_sg" ${FM.sg ? 'open' : ''}><summary>Suggested from names (${d.suggest.length})</summary><p><button class="btn ghost" data-sga="*">Add all ${d.suggest.length}</button></p>${d.suggest.map(s => `<div class="row" style="margin:4px 0"><span style="flex:1">${esc(s.text)}</span><button class="btn ghost" data-sga="${esc(s.key)}">Add</button><button class="btn ghost" data-sgn="${esc(s.key)}">No</button></div>`).join('')}</details>` : ''}
    <details class="panel" id="fm_ag" ${FM.ag ? 'open' : ''}><summary>Ages, as of ${esc(d.on)}</summary><div class="row" style="margin:8px 0"><label class="muted">Ages as of (blank: the latest leg) <input id="fm_as" value="${esc(d.as_of)}" placeholder="07/09/2025" style="width:140px"></label></div><div id="fm_ages"></div></details>
    <div class="fam"><div><input id="fm_q" type="search" placeholder="Find someone" value="${esc(FM.q)}" style="width:100%;margin-bottom:6px">${pickSel('id="fm_f" style="width:100%" aria-label="Show"', [['all', 'Everyone'], ['in', 'In this view'], ['out', 'Without relations'], ['log', 'In the log'], ['virtual', 'Virtual'], ['thread', 'Threads'], ['tree', 'Tree only']], FM.f)}<div id="fm_list" style="margin-top:6px"></div></div>
      <div class="ftwrap" id="fm_canvas">${d.svg || '<p style="color:#666;padding:20px">Nobody in this view yet. Pick someone on the left and add them.</p>'}</div><div class="panel" id="fm_one"></div></div>`;
  const list = () => { const q = FM.q.toLowerCase(); $('#fm_list').innerHTML = d.people.filter(p => (!q || (p.name + p.shown).toLowerCase().includes(q)) && (FM.f === 'all' || (FM.f === 'in' ? p.in : FM.f === 'out' ? !p.rel : p.source === FM.f))).map(p => `<button class="frow2" data-fp="${esc(p.name)}" aria-current="${p.name === FM.sel}"><span class="dot" style="background:${p.pet ? '#2e7d32' : esc(d.colours[p.source] || '#607d8b')}"></span><span style="flex:1">${esc(p.shown)}</span><span class="muted">${p.rel || ''}${p.in ? ' ◈' : ''}</span></button>`).join(''); };
  list(); $('#fm_q').oninput = e => { FM.q = e.target.value; list(); }; $('#fm_f').onchange = e => { FM.f = e.target.value; list(); };
  $('#fm_v').onchange = e => { FM.view = +e.target.value; deskFamily(); }; $('#fm_auto').onchange = e => fam({do: 'auto', value: e.target.checked});
  if ($('#fm_sg')) $('#fm_sg').ontoggle = e => { FM.sg = e.target.open; };
  $('#fm_as').onchange = e => fam({do: 'as_of', value: e.target.value});
  const ages = () => grid($('#fm_ages'), [['Person', p => p.shown], ['Born (year or date)', p => p.born, {html: p => `<input data-born="${esc(p.name)}" value="${esc(p.born)}" style="width:130px" aria-label="Born">`}], ['', p => p.life]], d.people.filter(p => p.source !== 'thread' || p.born), {page: 60});
  $('#fm_ag').ontoggle = e => { FM.ag = e.target.open; if (FM.ag) ages(); }; if (FM.ag) ages();
  $('#fm_ages').onchange = e => { if (e.target.dataset.born) fam({do: 'info', name: e.target.dataset.born, key: 'born', value: e.target.value}); };
  famOne(d);
  $('#v-family').onclick = async e => {
    const x = e.target.closest('[data-fm],[data-fp],[data-sga],[data-sgn]'); if (!x) return; const k = x.dataset;
    if (k.fp) { FM.sel = k.fp; const c = $('#fm_canvas'), a = [c.scrollLeft, c.scrollTop]; deskFamily(); $('#fm_canvas').scrollTo(...a); return; }
    if (k.sga) { await fam({do: 'suggest', keys: k.sga === '*' ? d.suggest.map(s => s.key) : [k.sga]}); return; }
    if (k.sgn) { await fam({do: 'suggest_no', keys: [k.sgn]}); return; }
    if (k.fm === 'in' || k.fm === 'out') { FM.zoom = Math.max(.3, Math.min(2, FM.zoom + (k.fm === 'in' ? .15 : -.15))); deskFamily(); }
    if (k.fm === 'arrange' && confirm('Arrange this view automatically? The places you dragged people to go.')) await fam({do: 'arrange'});
    if (k.fm === 'add') { const n = val('#fm_add').trim(); if (n) { FM.sel = n; await fam({do: 'add_person', name: n}); } }
    if (k.fm === 'rename') { const n = prompt('Rename this view:', d.views[d.view]); if (n) await fam({do: 'view_rename', value: n}); }
    if (k.fm === 'del' && confirm(`Delete the view "${d.views[d.view]}"? People and relations stay.`)) await fam({do: 'view_delete'});
    if (k.fm === 'new') {
      dialog(`<h2>New view</h2><div class="form">${field('Name', 'fv_n', '', '', 'w2')}<label class="w2">Start from${pickSel('id="fv_h"', [['empty', 'Empty'], ...(FM.sel ? [['family', `${FM.sel}'s family`]] : []), ['copy', 'A copy of this view']], 'empty')}</label></div><div class="row" style="margin-top:12px"><button class="btn" id="fv_ok">Make it</button><button class="btn ghost" id="fv_no">Cancel</button></div>`);
      $('#fv_no').onclick = closeDlg; $('#fv_ok').onclick = async () => { const a = {do: 'view_new', value: val('#fv_n'), how: val('#fv_h'), name: FM.sel}; closeDlg(); if (await fam(a)) { FM.view = 99; deskFamily(); } };
    }
  };
  famDrag($('#fm_canvas'));
}
function famOne(d) {
  const o = d.one, box = $('#fm_one'); if (!o) { box.innerHTML = '<p class="muted">Click someone in the tree or the list.</p>'; return; }
  const names = () => d.people.filter(p => p.name !== o.name).map(p => [p.name, p.shown + (p.source === 'log' ? '' : ' · ' + d.sources[p.source]), [], p.rel]);
  const chips = (title, items, kind, first, types) => `<div class="rel"><span class="muted">${title}</span>${items.map(([n, s, t]) => `<span class="chip"><button class="hchip-lbl" data-fp="${esc(n)}">${esc(s)}</button>${types ? pickSel(`data-fty="${esc(n)}|${first ? 1 : 0}" aria-label="Kind"`, d.types.map(x => [x, x]), t) : ''}<button data-fun="${kind}|${first ? 1 : 0}|${esc(n)}" aria-label="Remove">✕</button></span>`).join('')}<input data-fadd="${kind}|${first ? 1 : 0}" placeholder="Add…" aria-label="Add to ${title}"></div>`;
  box.innerHTML = `<h2>${esc(o.shown)}</h2><p class="muted">${esc(d.sources[o.source] || '')}${o.pet ? ' · pet' : ''}${o.legal !== o.shown ? ` · legal name ${esc(o.legal)}` : ''}${o.life ? ' · ' + esc(o.life) : ''}</p>
    <div class="row"><button class="btn ghost" data-fd="${o.in ? 'view_out' : 'view_in'}">${o.in ? 'Take out of this view' : 'Add to this view'}</button>${o.source === 'tree' ? '<button class="btn ghost" data-fd="rename">Rename</button>' : ''}<button class="btn ghost" data-fd="forget">Remove from the tree</button><button class="btn ghost" data-person="${esc(o.name)}">Dossier</button></div>
    <div class="form" style="margin-top:10px;grid-template-columns:1fr 1fr">${field('Born (year or date)', 'fo_born', o.info.born || '', 'data-fi="born"')}${field('Died', 'fo_died', o.info.died || '', 'data-fi="died"')}<label>Sex${pickSel('data-fi="sex"', [['', '—'], ['F', 'Female'], ['M', 'Male'], ['X', 'Other']], o.info.sex || '')}</label>
      ${o.pet_fixed ? '' : `<label>Pet<input type="checkbox" data-fi="pet" ${o.info.pet ? 'checked' : ''} ${tick}></label>`}<label class="w4">Notes<textarea data-fi="note" style="min-height:52px">${esc(o.info.note || '')}</textarea></label></div>
    ${chips('Parents', o.parents, 'parent', false, true)}<div class="rel"><span class="muted">Partners</span>${o.partners.map(([n, s, t]) => `<span class="chip"><button class="hchip-lbl" data-fp="${esc(n)}">${esc(s)}</button>${pickSel(`data-fst="${esc(n)}" aria-label="Status"`, d.statuses.map(x => [x, x]), t)}<button data-fun="partner|1|${esc(n)}" aria-label="Remove">✕</button></span>`).join('')}<input data-fadd="partner|1" placeholder="Add…" aria-label="Add a partner"></div>
    ${chips('Children', o.children, 'parent', true, true)}${o.sync.length ? `<button class="btn ghost" id="fo_sync">Sync children with partner (${o.sync.length} to add)</button>` : ''}${chips('Siblings', o.siblings, 'sibling', true)}${o.via.length ? `<p class="muted">Also through a parent: ${esc(o.via.join(', '))}</p>` : ''}${o.pet || o.owners.length ? chips('Owners', o.owners, 'pet', false) : chips('Pets', o.pets, 'pet', true)}`;
  box.querySelectorAll('[data-fadd]').forEach(i => {
    const [kind, first] = i.dataset.fadd.split('|'); let done = false;
    const go = v => { done = true; fam({do: 'link', name: o.name, other: v, kind, me_first: first === '1'}); };
    quick(i, names, {onPick: it => go(it[0])});
    i.addEventListener('blur', () => setTimeout(() => { const v = i.value.trim(); if (done || !v || !i.isConnected) return; const hit = d.people.find(p => p.name === v || p.shown === v); if (hit) go(hit.name); else if (confirm(`"${v}" isn't in the list. Add them to the tree?`)) go(v); else i.value = ''; }, 250));
  });
  box.onchange = e => { const k = e.target.dataset; if (k.fi) fam({do: 'info', name: o.name, key: k.fi, value: e.target.type === 'checkbox' ? e.target.checked : e.target.value}); if (k.fst) fam({do: 'status', name: o.name, other: k.fst, value: e.target.value});
    if (k.fty) { const i = k.fty.lastIndexOf('|'); fam({do: 'child_type', name: o.name, other: k.fty.slice(0, i), me_first: k.fty.slice(i + 1) === '1', value: e.target.value}); } };
  box.onclick = async e => {
    const u = e.target.closest('[data-fun]'), x = e.target.closest('[data-fd]');
    if (u) { const [kind, first, ...n] = u.dataset.fun.split('|'); await fam({do: 'unlink', name: o.name, other: n.join('|'), kind, me_first: first === '1'}); }
    if (x) { const k = x.dataset.fd; if (k === 'forget' && !confirm(`Take ${o.name} out of the family tree? Their relations and details go${o.source === 'log' ? '; they stay in the log' : ''}.`)) return;
      if (k === 'rename') { const n = prompt('New name:', o.name); if (n && await fam({do: 'rename', name: o.name, value: n})) { FM.sel = n.trim(); deskFamily(); } return; } await fam({do: k, name: o.name}); }
    if (e.target.id === 'fo_sync') {
      dialog(`<h2>Sync children with partner</h2><p class="muted">Birth: the child of both. Step: the partner's child from another relationship.</p>${o.sync.map((r, i) => `<div class="row" style="margin:6px 0"><input type="checkbox" data-sy="${i}" ${r.on ? 'checked' : ''} ${tick}><span style="flex:1">${esc(r.child_shown)} → child of ${esc(r.parent_shown)} <span class="muted">${esc(r.status)}</span></span>${pickSel(`data-syt="${i}" aria-label="Kind"`, d.types.map(t => [t, t]), r.type)}</div>`).join('')}<div class="row" style="margin-top:12px"><button class="btn" id="sy_ok">Sync</button><button class="btn ghost" id="sy_no">Cancel</button></div>`);
      $('#sy_no').onclick = closeDlg; $('#sy_ok').onclick = async () => { const rows = o.sync.map((r, i) => ({parent: r.parent, child: r.child, type: $(`[data-syt="${i}"]`).value, on: $(`[data-sy="${i}"]`).checked})).filter(r => r.on); closeDlg(); if (rows.length) await fam({do: 'sync', rows}); };
    }
  };
}
function famDrag(box) {                                     // drag anyone to move them; a click picks them
  let g = null;
  box.onpointerdown = e => { const n = e.target.closest('.ft-node'); if (!n) return; const svg = n.ownerSVGElement, at = ev => { const p = svg.createSVGPoint(); p.x = ev.clientX; p.y = ev.clientY; return p.matrixTransform(svg.getScreenCTM().inverse()); };
    const p = at(e); g = {n, at, sx: p.x, sy: p.y, x: +n.dataset.x, y: +n.dataset.y, moved: false}; n.setPointerCapture(e.pointerId); e.preventDefault(); };
  box.onpointermove = e => { if (!g) return; const p = g.at(e), dx = p.x - g.sx, dy = p.y - g.sy; if (Math.abs(dx) + Math.abs(dy) > 3) g.moved = true; if (g.moved) g.n.setAttribute('transform', `translate(${g.x + dx},${g.y + dy})`); };
  box.onpointerup = async e => { if (!g) return; const d = g, p = d.at(e), a = [box.scrollLeft, box.scrollTop]; g = null; if (d.moved) await fam({do: 'move', name: d.n.dataset.name, value: [d.x + p.x - d.sx, d.y + p.y - d.sy]}); else { FM.sel = d.n.dataset.name; deskFamily(); } $('#fm_canvas').scrollTo(...a); };
  box.onpointercancel = () => { g = null; };
}
deskOr('family', deskFamily);

// ---------------------------------------------------------------- PV forms: contacts, cars, settings
function deskPV() {
  renderPV();
  const d = J('pv_data');
  $('#v-pv').insertAdjacentHTML('afterbegin', `<details class="panel" id="pv_set" ${DS.pvopen ? 'open' : ''}><summary>Contacts, cars and form settings</summary><div class="form" style="margin:10px 0">
      <label class="w2">New form after a stop at home of (hours)<input data-pvs="home_break_hours" value="${esc(d.settings.home_break_hours)}" inputmode="numeric"></label><label class="w2">Dated this many days before the first train<input data-pvs="lead_days" value="${esc(d.settings.lead_days)}" inputmode="numeric"></label>
      <label class="w2">Layover with nobody aboard${pickSel('data-pvs="unoccupied_layover"', [['Dead', 'Dead'], ['Pwr', 'Pwr']], d.settings.unoccupied_layover)}</label><label class="w2">Passengers paid<input type="checkbox" data-pvs="passengers_paid" ${d.settings.passengers_paid ? 'checked' : ''} ${tick}></label></div>
    <h2>Contacts</h2><p class="muted">Point of contact: ${esc(d.order.join(' > '))}.</p><div class="wide">${table(['', ...d.labels.map(l => l[1])], Object.entries(d.contacts).map(([n, r]) => [`<b>${esc(n)}</b>`, ...d.labels.map(([k, l]) => `<input data-pvc="${esc(n)}|${k}" value="${esc(r[k] || '')}" aria-label="${esc(l)}" style="width:${{state: 60, zip: 80, street: 190, email: 190}[k] || 130}px">`)]))}</div>
    <h2 style="margin-top:14px">Cars</h2><div class="wide">${table(['', 'Amtrak car no.', 'UMLER no.', 'Brake system', 'Car cell phone', 'Person in charge'], d.cars.map(r => [`<b>${esc(r.name)}</b>`, ...['amtrak_no', 'umler', 'brake', 'cell'].map(k => `<input data-pvk="${esc(r.car)}|${k}" value="${esc(r[k] || '')}" aria-label="${k}" style="width:140px">`),
      `<input data-pvk="${esc(r.car)}|in_charge" value="${esc(r.in_charge || '')}" placeholder="(point of contact)" aria-label="Person in charge" style="width:180px">`]))}</div></details>`);
  document.querySelectorAll('#pv_set [data-pvk$="in_charge"]').forEach(i => quick(i, () => TI.people));
  $('#pv_set').ontoggle = e => { DS.pvopen = e.target.open; dsave(); };
  $('#pv_set').onchange = async e => { const k = e.target.dataset, v = e.target.type === 'checkbox' ? e.target.checked : e.target.value.trim();
    if (k.pvs) { const n = ['home_break_hours', 'lead_days'].includes(k.pvs); if (n && (v === '' || isNaN(+v))) { toast('That needs a number.', true); return; } await edit('pv_settings', {values: {[k.pvs]: n ? +v : v}}, 'Saved.'); }
    if (k.pvc) { const [n, f] = k.pvc.split('|'); await edit('pv_contact', {name: n, values: {[f]: v}}, 'Saved.'); } if (k.pvk) { const [c, f] = k.pvk.split('|'); await edit('pv_car', {car: c, values: {[f]: v}}, 'Saved.'); } };
}
deskOr('pv', deskPV);

// ---------------------------------------------------------------- Hooks and yearbook
const HK = {tab: 'hooks', kind: '', gone: false, month: '', top: 5, sections: null, spoiler: false, dohtml: false, picture: true};
function deskHooks() {
  const d = J('hooks_full'), live = d.hooks.filter(h => !h.dismissed);
  $('#v-hooks').innerHTML = `<div class="row" style="margin-bottom:10px">${segs('hk_tab', [['hooks', 'Plot hooks'], ['year', 'Yearbook']], HK.tab)}</div><div id="hk_b"></div>`;
  onSeg('hk_tab', k => { HK.tab = k; deskHooks(); });
  const b = $('#hk_b');
  if (HK.tab === 'hooks') {
    const rows = d.hooks.filter(h => (HK.gone || !h.dismissed) && (!HK.kind || h.kind === HK.kind));
    b.innerHTML = `<div class="chips" id="hk_k"><button data-hk="" aria-pressed="${!HK.kind}">All (${live.length})</button>${d.kinds.map(([k, l]) => [k, l, live.filter(h => h.kind === k).length]).filter(x => x[2]).map(([k, l, n]) => `<button data-hk="${esc(k)}" aria-pressed="${k === HK.kind}">${esc(l)} (${n})</button>`).join('')}</div>
      <label class="row muted" style="margin-bottom:8px"><input type="checkbox" id="hk_g" ${HK.gone ? 'checked' : ''} ${tick}> Show dismissed (${d.hooks.length - live.length})</label>
      <details class="panel"><summary>Hook settings</summary><div class="form" style="margin:10px 0">${field('Story date (MM.DD.YY, blank: latest in the log)', 'hs_as_of', d.settings.as_of, 'data-hs="as_of"', 'w2')}${d.labels.map(([k, l]) => field(l, 'hs_' + k, d.settings[k], `data-hs="${esc(k)}" inputmode="numeric"`)).join('')}</div><div class="row"><button class="btn" id="hs_save">Save settings</button><button class="btn ghost" id="hs_def">Back to the defaults</button></div></details>
      <div class="panel">${rows.map(h => `<div class="change" style="${h.dismissed ? 'opacity:.55' : ''}"><span class="badge new">${esc(h.label)}</span><div><b>${esc(h.text)}</b>${h.detail ? `<div class="muted">${esc(h.detail)}</div>` : ''}<div>${(h.legs || []).slice(0, 3).map(legLink).join(' ')}</div></div><button class="btn ghost" data-hd="${d.hooks.indexOf(h)}">${h.dismissed ? 'Bring back' : 'Dismiss'}</button></div>`).join('') || '<p class="muted">No hooks to show.</p>'}</div>`;
    b.onclick = async e => { const k = e.target.closest('[data-hk]'), x = e.target.closest('[data-hd]'); if (k) { HK.kind = k.dataset.hk; deskHooks(); } if (x) { const h = d.hooks[+x.dataset.hd]; await edit('hook', {key: h.key, text: h.text, on: !h.dismissed}); }
      if (e.target.id === 'hs_save') { const v = {}; b.querySelectorAll('[data-hs]').forEach(i => { v[i.dataset.hs] = i.value; }); await edit('hook_settings', {values: v}, 'Saved.'); } if (e.target.id === 'hs_def') b.querySelectorAll('[data-hs]').forEach(i => { i.value = d.defaults[i.dataset.hs]; }); };
    $('#hk_g').onchange = e => { HK.gone = e.target.checked; deskHooks(); }; return;
  }
  HK.month = HK.month || (d.months[0] || [''])[0]; HK.sections = HK.sections || d.sections.map(s => s[0]);
  const r = HK.month ? J('yearbook_full', JSON.stringify(HK)) : {text: '', html: '', bytes: 0};
  b.innerHTML = `<div class="row">${pickSel('id="yb_m" aria-label="Month"', d.months, HK.month)}<label class="row muted">Leaders <input id="yb_t" value="${HK.top}" inputmode="numeric" style="width:56px"></label>${[['spoiler', 'In a spoiler'], ['dohtml', 'As [dohtml]'], ['picture', 'Car picture']].map(([k, l]) => `<label class="row muted"><input type="checkbox" data-yb="${k}" ${HK[k] ? 'checked' : ''} ${tick}> ${l}</label>`).join('')}</div>
    <div class="row" style="margin:8px 0">${d.sections.map(([k, l]) => `<label class="row muted"><input type="checkbox" data-ybs="${esc(k)}" ${HK.sections.includes(k) ? 'checked' : ''} ${tick}> ${esc(l)}</label>`).join('')}</div>${r.note ? `<p class="warn">${esc(r.note)}</p>` : ''}<p class="muted">${r.bytes.toLocaleString('en-US')} bytes${r.limit ? ` of ${r.limit.toLocaleString('en-US')}` : ''}</p>${copyBox('yb_text', r.text)}${forumView(r.html)}`;
  b.onclick = null; b.onchange = e => { const k = e.target.dataset; if (e.target.matches('textarea')) return; if (e.target.id === 'yb_m') HK.month = e.target.value; if (e.target.id === 'yb_t') HK.top = Math.max(1, Math.min(20, +e.target.value || 5)); if (k.yb) HK[k.yb] = e.target.checked; if (k.ybs) HK.sections = d.sections.map(s => s[0]).filter(x => x === k.ybs ? e.target.checked : HK.sections.includes(x)); deskHooks(); };
}
const forumView = h => `<p class="muted" style="margin:12px 0 4px">Forum preview</p><iframe class="preview" sandbox="allow-popups" srcdoc="${esc('<base target="_blank"><body style="background:#1c1c1c;color:#ddd;font-family:Verdana,sans-serif;font-size:12px"><style>a{color:#8ab4f8}</style>' + h)}"></iframe>`;
deskOr('hooks', deskHooks);

// ---------------------------------------------------------------- Tracker: one period, several together, everything
const TK = {mode: 'one', keys: [], pv: false};
const _renderPost = renderPost;
function deskPosts() {
  const m = $('#pmore'), one = TK.mode === 'one', front = (JSON.parse(api.info_data()).posts || []).find(p => p.group === 'tracker'); m.hidden = false;
  m.innerHTML = `<div class="row" style="margin-bottom:10px">${segs('tk_m', [['one', 'One period'], ['some', 'Several together'], ['split', 'Everything, in parts'], ['all', 'Everything, one post']], TK.mode)}${front ? '<button class="btn ghost" id="tk_front">Front post…</button>' : ''}</div><div id="tk_o"></div>`;
  onSeg('tk_m', k => { TK.mode = k; deskPosts(); }); if (front) $('#tk_front').onclick = () => { localStorage.setItem('lite.info', front.id); delete rendered.info; show('info'); };
  _renderPost();
  for (const s of ['#period', '#plen', '#copy', '#post']) $(s).style.display = one || (s === '#plen' && TK.mode === 'some') ? '' : 'none';
  if (one) { $('#tk_o').innerHTML = `<label class="row muted"><input type="checkbox" id="tk_pv" ${TK.pv ? 'checked' : ''} ${tick}> Show the forum preview</label>${TK.pv ? forumView(more.to_html($('#post').value)) : ''}`; $('#tk_pv').onchange = e => { TK.pv = e.target.checked; deskPosts(); }; return; }
  $('#pnote').textContent = '';
  const ps = JSON.parse(api.periods());
  $('#tk_o').innerHTML = `${TK.mode === 'some' ? `<div class="row" style="margin-bottom:8px">${ps.map(p => `<label class="row muted"><input type="checkbox" data-tk="${esc(p.key)}" ${TK.keys.includes(p.key) ? 'checked' : ''} ${tick}> ${esc(p.label)}</label>`).join('')}</div>` : ''}<div id="tk_p">${working('Writing…')}</div>`;
  $('#tk_o').onchange = e => { const k = e.target.dataset.tk; if (k) { TK.keys = ps.map(p => p.key).filter(x => x === k ? e.target.checked : TK.keys.includes(x)); deskPosts(); } };
  later(() => { const r = J('tracker', JSON.stringify({mode: TK.mode, keys: TK.keys, only: $('#onlythreads').checked, length: $('#plen').value || 'auto'})); if (!$('#tk_p')) return;
    $('#tk_p').innerHTML = `${r.note ? `<p class="muted">${esc(r.note)}</p>` : ''}${r.parts.map((p, i) => `<div class="panel"><p class="${p.bytes > r.limit ? 'err' : 'muted'}">${r.parts.length > 1 ? `Part ${i + 1} of ${r.parts.length} · ` : ''}${p.bytes.toLocaleString('en-US')} of ${r.limit.toLocaleString('en-US')} bytes${p.bytes > r.limit ? ': too long for one post' : ''}</p>${copyBox('tkp' + i, p.text)}</div>`).join('')}`; });
}
renderPost = function () { if (isDesk()) deskPosts(); else { $('#pmore').hidden = true; for (const s of ['#period', '#plen', '#copy', '#post']) $(s).style.display = ''; _renderPost(); } };
$('#plen').onchange = () => renderPost(); $('#onlythreads').onchange = () => renderPost();

// ---------------------------------------------------------------- Links (links.csv)
const LK = {q: '', w: 'all'};
function renderLinks() {
  const all = J('links'), nm = {service: 'Train', place: 'Place', any: 'Anywhere'};
  $('#v-links').innerHTML = `<p class="muted">The words the posts turn into links. Trains apply to service names; places to where legs start, end and pass.</p><div class="row" style="margin-bottom:8px"><button class="btn" id="lk_new">+ New link</button>${segs('lk_w', [['all', 'All'], ['service', 'Trains'], ['place', 'Places'], ['any', 'Anywhere']], LK.w)}<input id="lk_q" type="search" placeholder="Search: words or address" value="${esc(LK.q)}" style="flex:1;min-width:200px"></div><div class="panel" id="lk_t"></div>`;
  const draw = () => grid($('#lk_t'), [['Words', r => r.text, {html: r => `<b>${esc(r.text)}</b>`}], ['Address', r => r.url, {html: r => `<a href="${esc(r.url)}" target="_blank" rel="noopener">${esc(r.url)}</a>`}], ['For', r => nm[r.where] || r.where], ['Legs', r => r.uses, {n: 1}], ['', () => '', {html: r => `<button class="btn ghost" data-lke="${all.indexOf(r)}">Edit</button> <button class="btn ghost" data-lkd="${all.indexOf(r)}">Delete</button>`}]],
    all.filter(r => (LK.w === 'all' || r.where === LK.w) && (!LK.q || (r.text + ' ' + r.url).toLowerCase().includes(LK.q.toLowerCase()))), {sort: 3, up: false, page: 100});
  const form = r => {
    dialog(`<h2>${r ? 'Edit the link' : 'New link'}</h2><div class="form">${field('Words to link', 'lk_text', r ? r.text : '', '', 'w4')}${field('Address', 'lk_url', r ? r.url : '', 'inputmode="url" placeholder="https://"', 'w4')}<label class="w2">For${pickSel('id="lk_where"', [['service', 'Train or service names'], ['place', 'Places and stations'], ['any', 'Anywhere']], r ? r.where : 'service')}</label></div>
      <div class="row" style="margin-top:12px"><button class="btn" id="lk_save">Save</button><button class="btn ghost" id="lk_wiki">Search Wikipedia</button><button class="btn ghost" id="lk_no">Cancel</button></div>`);
    $('#lk_no').onclick = closeDlg; $('#lk_wiki').onclick = () => window.open('https://en.wikipedia.org/w/index.php?search=' + encodeURIComponent(val('#lk_text') + (val('#lk_where') === 'service' ? ' Amtrak train' : '')), '_blank', 'noopener');
    $('#lk_save').onclick = async () => { if (await edit('link', {text: val('#lk_text'), url: val('#lk_url'), where: val('#lk_where'), old: r ? r.text : ''}, 'Link saved.')) closeDlg(); };
  };
  $('#lk_new').onclick = () => form(null); onSeg('lk_w', k => { LK.w = k; renderLinks(); }); $('#lk_q').oninput = e => { LK.q = e.target.value; draw(); }; draw();
  $('#lk_t').addEventListener('click', async e => { const a = e.target.closest('[data-lke]'), b = e.target.closest('[data-lkd]'); if (a) form(all[+a.dataset.lke]); if (b && confirm(`Delete the link for "${all[+b.dataset.lkd].text}"?`)) await edit('link_delete', {text: all[+b.dataset.lkd].text}, 'Deleted.'); });
}
VIEWS.links = renderLinks;

// ---------------------------------------------------------------- Maps: save the picture, and where places are
VIEWS.map = () => {
  renderMap(); if (!isDesk()) { if ($('#mplaces')) $('#mplaces').remove(); return; }
  if (!$('#mplaces')) $('#v-map').insertAdjacentHTML('beforeend', '<div id="mplaces" style="grid-column:1/-1"></div>');
  $('#mplaces').innerHTML = `<div class="row" style="margin-bottom:8px"><button class="btn ghost" id="mp_png">Save this map as a picture</button></div><details class="panel" id="mp_d" ${DS.mpopen ? 'open' : ''}><summary>Places on this map</summary><p class="muted">A place in the wrong spot? Paste its position as "lat, lon". Its legs are routed again here and on the Mac.</p><div id="mp_t"></div></details>`;
  $('#mp_png').onclick = () => { const s = $('#bigmap svg'); if (s) svgPng(s.outerHTML, 'Pace railcars map.png'); };
  const fill = () => { const rows = J('places', MAPST.layer === 'legs' ? MAPST.scope : 'all'); if (!$('#mp_t')) return;
    grid($('#mp_t'), [['Place', r => r.name, {html: r => `<b class="${r.lon == null ? 'err' : ''}">${esc(r.name)}</b>`}], ['From', r => r.source], ['Position', r => r.lat, {html: r => `<input data-mp="${esc(r.name)}" value="${r.lon == null ? '' : `${r.lat.toFixed(5)}, ${r.lon.toFixed(5)}`}" placeholder="lat, lon" aria-label="Position" style="width:190px">`}]], rows, {page: 60});
    $('#mp_t').onchange = e => { const n = e.target.dataset.mp; if (n && e.target.value.trim()) edit('place', {name: n, text: e.target.value}, `Moved ${n}.`); }; };
  $('#mp_d').ontoggle = e => { DS.mpopen = e.target.open; dsave(); if (DS.mpopen) fill(); }; if (DS.mpopen) later(fill);
};

// ---------------------------------------------------------------- Legs: a month at a time, and more to do with a leg
const LV = {mode: 'list', month: ''};
const _list = renderLegs;
renderLegs = function () {
  const s = $('#lv_seg'); if (!isDesk()) { if (s) s.remove(); $('.legsplit').classList.remove('calm'); _list(); return; }
  if (!s) { $('#lfbtn').insertAdjacentHTML('beforebegin', `<span id="lv_seg">${segs('lv_m', [['list', 'List'], ['cal', 'Calendar']], LV.mode)}</span>`); onSeg('lv_m', k => { LV.mode = k; document.querySelectorAll('#lv_m button').forEach(b => b.setAttribute('aria-pressed', b.dataset.k === k)); renderLegs(); }); }
  $('.legsplit').classList.toggle('calm', LV.mode === 'cal'); _list(); if (LV.mode === 'cal') legCal();
};
const legDate = l => { const [m, d, y] = l.date.split('.'); return `20${y}-${m}-${d}`; };
function legCal() {
  const q = val('#q').trim().toLowerCase(), hits = q && typeof fdHits === 'function' && fdHits(val('#q')), legs = LEGS.filter(l => flMatch(l) && (hits ? hits.has(l.id) : !q || [l.id, l.old, l.from, l.to, l.service, l.people, l.date, l.trip, l.trip_name].join(' ').toLowerCase().includes(q)));
  const ms = [...new Set(LEGS.map(l => legDate(l).slice(0, 7)))].sort(); if (!ms.includes(LV.month)) LV.month = ms[ms.length - 1];
  const [y, m] = LV.month.split('-').map(Number), first = new Date(y, m - 1, 1), n = new Date(y, m, 0).getDate(), i = ms.indexOf(LV.month), cells = Array(first.getDay()).fill('<div class="day out"></div>');
  for (let d = 1; d <= n; d++) { const iso = `${LV.month}-${pad(d)}`; cells.push(`<div class="day"><div class="dn">${d}</div>${legs.filter(l => legDate(l) === iso).map(l => `<button class="leg" data-leg="${esc(l.id)}" title="${esc(`${l.service} · ${l.from} → ${l.to} · ${l.dep}–${l.arr} · ${l.miles} mi`)}"><b>${esc(legNo(l.id))}</b> ${esc(l.dep)}<br>${esc(l.from_city.split(',')[0])} → ${esc(l.to_city.split(',')[0])}</button>`).join('')}</div>`); }
  $('#leglist').innerHTML = `<div class="row" style="margin-bottom:8px"><button class="btn ghost" id="lc_p" ${i ? '' : 'disabled'} aria-label="The month before">←</button><b style="min-width:150px;text-align:center">${first.toLocaleDateString('en-US', {month: 'long', year: 'numeric'})}</b><button class="btn ghost" id="lc_n" ${i < ms.length - 1 ? '' : 'disabled'} aria-label="The next month">→</button></div>
    <div class="cal">${['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'].map(x => `<div class="dow">${x}</div>`).join('')}${cells.join('')}</div>`;
  $('#lc_p').onclick = () => { LV.month = ms[i - 1]; legCal(); }; $('#lc_n').onclick = () => { LV.month = ms[i + 1]; legCal(); };
}
const _open = openLeg;
openLeg = function (id) {
  _open(id);
  if (!isDesk() || !$('#legbody .row')) return;
  $('#legbody .row').insertAdjacentHTML('beforeend', [['next', 'Continue from here'], ['consist', 'Consist details'], ['nav', 'Navigator'], ['copy', 'Duplicate'], ['sand', 'To the Sandbox']].map(([k, l]) => `<button class="btn ghost" data-lx="${k}" data-lid="${esc(id)}">${l}</button>`).join(''));
};
document.addEventListener('click', async e => {
  const b = e.target.closest('[data-lx]'); if (!b) return; const id = b.dataset.lid, f = JSON.parse(api.leg_form(id)), k = b.dataset.lx, s = legNo(id);
  if (k === 'next') { const [m, d, y] = f.date.split('.').map(Number), t = new Date(2000 + y, m - 1, d + (+f.d_day || 0)); openLegForm('', {title: `New leg, on from ${s}`, form: {date: `${pad(t.getMonth() + 1)}.${pad(t.getDate())}.${pad(t.getFullYear() % 100)}`, o_name: f.d_name, people: wyOnward(f.people), consist: f.consist}}); $('#f_service').focus(); }
  if (k === 'copy') openLegForm('', {title: `New leg, a copy of ${s}`, form: {...f, people: wyPlain(f.people), date: '', asm_date: ''}});
  if (k === 'nav') { Object.assign(DS.nav, {o: f.o_name, d: f.d_name, via: f.via.split(';').map(x => x.replace(/\(.*?\)/g, '').trim()).filter(Boolean), steer: f.map_via.split(';').map(x => x.trim()).filter(Boolean).join('\n'), service: f.service}); dsave(); delete rendered.nav; show('nav'); navFind(); }
  if (k === 'consist') consistDlg(id);
  if (k === 'sand' && sbDo('copy_legs', JSON.stringify([id]))) { await sbKeep(); delete rendered.sandbox; toast(`Copied ${s} into the Sandbox scenario "${SBX.name}".`); }
});

// ---------------------------------------------------------------- Consist details: locomotives and freight cars of a leg
function consistDlg(id) {
  const d = J('consist', id), off = d.fixed ? '' : 'disabled', act = `class="btn ghost" ${off}`;
  dialog(`<h2>Consist details · ${esc(legNo(id))}</h2><p class="muted">${esc(d.title)} · Pace cars: ${esc(d.code || 'none')} · ${d.assets} in the train</p>${d.svg}
    ${d.fixed ? '' : '<p class="warn">This leg is new. Commit it first: these settings are kept by its final number.</p>'}${d.info ? `<p class="muted">${esc(d.info)}</p>` : ''}${d.warnings.map(w => `<p class="warn">${esc(w)}</p>`).join('')}
    <div class="row" style="margin-top:10px"><label class="muted">Lead locomotive ${pickSel(`data-cd="loco" ${off}`, [['', 'Automatic, by operator'], ['none', 'No locomotive (Trackmobile)'], ...d.locos], d.pin)}</label>${d.can_roll ? `<button ${act} data-cdb="reroll">Roll again</button>` : ''}</div>
    ${d.dh ? `<div class="row" style="margin-top:10px"><label class="row"><input type="checkbox" data-cd="double_head" ${d.double_head ? 'checked' : ''} ${off} ${tick}> Two locomotives</label>${d.double_head ? pickSel(`data-cd="loco2" aria-label="Second locomotive" ${off}`, d.loco2s, d.loco2) : ''}</div>` : ''}
    ${d.freight ? `<div class="row" style="margin-top:12px"><span class="muted">Freight train</span><div class="seg">${d.ftypes.map(([k, l]) => `<button data-cdb="freight_type|${esc(k)}" aria-pressed="${k === d.ftype}" ${off}>${esc(l)}</button>`).join('')}</div>${d.ftype === 'intermodal' ? `<label class="row"><input type="checkbox" data-cd="priority" ${d.priority ? 'checked' : ''} ${off} ${tick}> Priority (all trailers on flatcars)</label>` : ''}</div>
      ${d.ftype === 'manifest' ? `<div class="row" style="margin-top:10px">${d.slots.map((s, i) => `<label class="muted">Car ${i + 1}${i === 0 ? ' (by the Pace cars)' : i === d.slots.length - 1 ? ' (at the front)' : ''}<br>${pickSel(`data-cds="${i}" ${off}`, d.options.map(([k, l]) => [k, k ? l : `Auto (${s.auto})`]), s.pin)}</label>`).join('')}</div><div class="row" style="margin-top:8px"><button ${act} data-cdb="manifest_reroll">Roll the cars again</button>${d.slots.some(s => s.pin) ? `<button ${act} data-cdb="manifest_auto">Back to automatic</button>` : ''}</div>` : ''}` : ''}
    <div class="row" style="margin-top:16px"><button class="btn" id="cd_done">Done</button><button class="btn ghost" id="cd_hdr">Open in Post headers</button></div>`);
  const go = async (what, value = null) => { await edit('consist', {leg: id, what, value}); consistDlg(id); };
  $('#cd_done').onclick = closeDlg; $('#cd_hdr').onclick = () => { closeDlg(); hOpenConsistForLeg(id); };
  $('#formbody').onclick = e => { const b = e.target.closest('[data-cdb]'); if (!b) return; const [w, v] = b.dataset.cdb.split('|'); if (w === 'manifest_auto') go('manifest'); else go(w, v); };
  $('#formbody').onchange = e => { const k = e.target.dataset; if (k.cd) go(k.cd, e.target.type === 'checkbox' ? e.target.checked : e.target.value); if (k.cds) go('manifest', d.slots.map((s, i) => i === +k.cds ? e.target.value : s.pin)); };
}

// ================================================================ Sandbox: legs in a vacuum, on this device only
const SBX = {name: DS.sb || '', mode: 'kind', view: null, svg: ''};
const sbKeep = () => dbPut('meta', 'sandbox', more.sb_dump());
function sbDo(what, arg = '') {
  try { if (!SBX.name) SBX.name = J('sb_view', '', 'kind', '').name; SBX.name = more.sb_do(SBX.name, what, arg); DS.sb = SBX.name; dsave(); return true; }
  catch (e) { toast(String(e.message).split('\n').filter(Boolean).pop().replace(/^\w+Error: /, ''), true); return false; }
}
const sbLook = () => J('sb_view', SBX.name, SBX.mode, SBX.view ? JSON.stringify(SBX.view) : '', !!MAPST.arrowsSb);
function sbMap() { if ($('#sb_map')) $('#sb_map').innerHTML = SBX.svg = sbLook().svg; }      // another colouring or view: only the map is drawn again
function renderSandbox() {
  const d = sbLook(); SBX.name = d.name; SBX.svg = d.svg; const s = d.stats, left = d.legs.filter(l => !l.added), box = $('#v-sandbox');
  const side = box.querySelector('.split>:last-child'), at = side ? side.scrollTop : 0, open = !!box.querySelector('details[open]');
  const names = pickSel('id="sb_s" aria-label="Scenario"' + (isDesk() ? '' : ' style="flex:1;min-width:0"'), d.names.map(n => [n, n]), d.name), all = left.length ? `<button class="btn ghost" data-sb="promote">Add ${left.length > 1 ? `all ${left.length}` : 'it'} to the log</button>` : '';
  const acts = '<button class="btn ghost" data-sb="new">New</button><button class="btn ghost" data-sb="copy">Duplicate</button><button class="btn ghost" data-sb="rename">Rename</button><button class="btn ghost" data-sb="delete">Delete</button>', add = '<button class="btn" data-sb="leg">+ Leg</button>';
  box.innerHTML = `${isDesk() ? `<div class="row" style="margin-bottom:10px">${names}${acts}<span style="flex:1"></span>${add}${all}</div>`
      : `<div class="bar">${names}${add}</div><details${open ? ' open' : ''}><summary>This scenario: new, rename, add to the log</summary><div class="row" style="margin:4px 0 8px">${acts}${all}</div></details>`}
    <p class="muted">Try legs out without touching the log. Scenarios stay on this device: they aren't sent to the Mac, and the Mac's own scenarios don't come here.</p>
    <div class="split"${isDesk() ? ' style="grid-template-columns:minmax(340px,1fr) minmax(0,1.3fr)"' : ''}><div>${d.legs.map(l => `<div class="card" style="margin-bottom:8px"><div class="row" style="justify-content:space-between"><b style="color:var(--gold)">${esc(l.id)}</b><span class="muted">${esc(l.date)} · ${esc(l.dep)}–${esc(l.arr)}</span></div><b>${esc(l.from)} → ${esc(l.to)}</b><div>${esc(l.service)}</div>
        <div class="muted">${esc(l.miles)} mi · ${esc(l.time)} · ${esc(l.cars)} · ${esc(l.people)}</div><div class="muted">${money(l.cost)} · ${esc(l.kind)}${l.basis ? ' · ' + esc(l.basis) : ''}</div>
        <div class="row" style="margin-top:6px"><button class="btn ghost" data-sbe="${esc(l.id)}">Edit</button><button class="btn ghost" data-sbx="${esc(l.id)}">Delete</button>${l.added ? '<span class="ok">Added to the log</span>' : `<button class="btn ghost" data-sbp="${esc(l.id)}">Add to the log</button>`}</div></div>`).join('') || '<p class="muted">No legs yet. Add one, or open a real leg and choose To the Sandbox.</p>'}</div>
      <div>${d.legs.length ? `${tiles([['Miles', num(s.miles)], ['Moving', esc(s.moving)], ['Start to end', esc(s.span)], ['Average', s.mph ? s.mph.toFixed(1) + ' mph' : '—'], ['Cost', money(d.totals.total)]])}
        <div class="row" style="margin-bottom:6px">${segs('sb_m', Object.entries(d.modes), SBX.mode)}${arrowsBox('sb_arrows', MAPST.arrowsSb)}<button class="btn ghost" id="sb_fit">Fit</button><button class="btn ghost" id="sb_png">Save the map</button></div><div class="map zoomable" id="sb_map" data-zoom="sand">${d.svg}</div>
        <div class="grid2" style="margin-top:12px"><div class="panel"><h2>Whose track</h2>${table(['', 'Miles'], s.owners.map(([n, m]) => [esc(n), num(m)]), [1])}</div><div class="panel"><h2>Operators</h2>${table(['', 'Legs', 'Miles'], s.operators.map(o => [esc(o.operator), o.legs, num(o.miles)]), [1, 2])}<p class="muted">Aboard: ${esc(s.people.join(', ') || 'nobody')}</p></div></div>` : ''}</div></div>`;
  const after = async () => { await sbKeep(); renderSandbox(); };
  $('#sb_s').onchange = e => { SBX.name = DS.sb = e.target.value; SBX.view = null; dsave(); renderSandbox(); };
  if (d.legs.length) { onSeg('sb_m', k => { SBX.mode = k; for (const x of $('#sb_m').children) x.setAttribute('aria-pressed', x.dataset.k === k); sbMap(); }); if ($('#sb_arrows')) $('#sb_arrows').onchange = e => { MAPST.arrowsSb = e.target.checked; mSave(); sbMap(); }; $('#sb_fit').onclick = () => { SBX.view = null; sbMap(); }; $('#sb_png').onclick = () => svgPng(SBX.svg, `Sandbox ${d.name}.png`); }
  if (at) box.querySelector('.split>:last-child').scrollTop = at;
  const legForm = id => openLegForm('', {title: id ? `Sandbox ${id}` : 'New sandbox leg', form: id ? JSON.parse(more.sb_leg(d.name, id)) : {}, save: async f => { more.sb_save(d.name, id || '', f); SBX.view = null; await after(); }});
  const promote = async ids => {
    if (!confirm(`Add ${ids.length} leg${ids.length === 1 ? '' : 's'} to the real log? ${ids.length === 1 ? 'It goes' : 'They go'} in with your next Commit.`)) return;
    const was = new Set(LEGS.map(l => l.id)); more.sb_do(d.name, 'mark', JSON.stringify(Object.fromEntries(ids.map(i => [i, 'log'])))); await sbKeep();
    await record(JSON.parse(more.sb_records(d.name, JSON.stringify(ids), provId()))); const got = LEGS.filter(l => !was.has(l.id)).map(l => legNo(l.id));
    toast((got.length ? `Added as ${got.join(', ')}. ` : '') + (got.length < ids.length ? 'One that looks like a leg already in the log waits for you to decide on the Mac (Publish > Sync).' : ''), got.length < ids.length);
  };
  $('#v-sandbox').onclick = async e => {
    const b = e.target.closest('[data-sb],[data-sbe],[data-sbx],[data-sbp]'); if (!b) return; const k = b.dataset;
    if (k.sbe) legForm(k.sbe); if (k.sbp) await promote([k.sbp]); if (k.sbx && confirm(`Delete ${k.sbx} from this scenario?`) && sbDo('delete_leg', k.sbx)) await after();
    if (k.sb === 'leg') legForm(''); if (k.sb === 'promote') await promote(left.map(l => l.id));
    if (['new', 'copy', 'rename'].includes(k.sb)) { const n = prompt({new: 'Name of the new scenario:', copy: 'Name of the copy:', rename: 'New name:'}[k.sb], k.sb === 'copy' ? d.name + ' copy' : k.sb === 'rename' ? d.name : ''); if (n !== null && sbDo(k.sb, n)) { SBX.view = null; await after(); } }
    if (k.sb === 'delete' && confirm(`Delete the scenario "${d.name}" and its ${d.legs.length} leg${d.legs.length === 1 ? '' : 's'} from this device? This can't be undone.`) && sbDo('delete')) { SBX.view = null; await after(); }
  };
}
ZOOM.sand = v => { SBX.view = v; sbMap(); };
VIEWS.sandbox = () => { $('#v-sandbox').innerHTML = working('Drawing the scenario…'); later(renderSandbox); };

// ================================================================ Find anything (⌘K), as the Mac's
document.body.insertAdjacentHTML('beforeend', '<dialog id="jumpdlg" aria-label="Find anything"><input id="jumpq" type="search" placeholder="A leg, person, thread, trip, car, station or tab" autocomplete="off" style="width:100%"><div id="jumplist" role="listbox" style="margin-top:8px;max-height:56vh;overflow:auto"></div><p class="muted" style="margin:8px 0 0">Start with L: T: P: C: or S: for only legs, threads, people, cars or stations; &gt; for tabs.</p></dialog>');
const JP = {items: [], i: 0, t: 0};
function jumpTabs() {
  const t = supersNow().flatMap(g => subsNow(g).map(([id, l]) => ({kind: 'tab', badge: 'Tab', color: '', label: l, group: g.label, id})));
  return JSON.stringify(t.concat([['new_leg', 'New leg', 'Open a blank leg form', 'add create'], ['commit', 'Commit', 'Send your changes', 'save send'], ['shortcuts', 'Keyboard shortcuts', '', 'keys help']].map(([id, label, group, keywords]) => ({kind: 'action', badge: 'Do', color: '', label, group, id, keywords}))));
}
function jumpDraw() {
  clearTimeout(JP.t); JP.t = 0; JP.items = J('jump', jumpTabs(), val('#jumpq')); JP.i = 0;
  $('#jumplist').innerHTML = JP.items.map((x, i) => `<button role="option" data-j="${i}" aria-selected="${!i}"><span class="bd">${esc(String(x.badge).split('_')[0])}</span><span>${esc(x.title)}<span class="muted"> ${esc(x.sub)}</span></span></button>`).join('') || '<p class="muted">Nothing matches.</p>';
}
function openJump() { if (!api || !isDesk()) return; $('#jumpq').value = ''; jumpDraw(); if (!$('#jumpdlg').open) $('#jumpdlg').showModal(); $('#jumpq').focus(); }
function jumpGo(x) {
  if (!x) return; $('#jumpdlg').close();
  if (x.kind === 'tab') show(x.id); if (x.kind === 'leg') openLeg(x.id); if (x.kind === 'person') personView(x.id); if (x.kind === 'car') { CR.tab = 'cars'; CR.car = x.id; delete rendered.cars; show('cars'); }
  if (x.kind === 'trip') { localStorage.setItem('lite.trip', x.id); delete rendered.trips; show('trips'); }
  if (x.kind === 'station') { $('#q').value = x.id; delete rendered.legs; show('legs'); }
  if (x.kind === 'thread') { const t = JSON.parse(api.threads_list()).find(y => y.thread_id === x.id) || {}; show('threads'); LEGDLG = t.leg_id ? JSON.parse(api.leg(t.leg_id)) : null; openThreadForm(t.leg_id || '', x.id); }
  if (x.id === 'new_leg') openLegForm(); if (x.id === 'commit') $('#commit').click(); if (x.id === 'shortcuts') { document.activeElement.blur(); document.dispatchEvent(new KeyboardEvent('keydown', {key: '?'})); }
}
$('#jumpq').oninput = () => { clearTimeout(JP.t); JP.t = setTimeout(jumpDraw, 90); };
$('#jumpq').onkeydown = e => {
  if (e.key === 'Enter') { e.preventDefault(); if (JP.t) jumpDraw(); jumpGo(JP.items[JP.i]); }
  if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); if (JP.t) jumpDraw(); const n = JP.items.length; if (!n) return; JP.i = (JP.i + (e.key === 'ArrowDown' ? 1 : n - 1)) % n; $('#jumplist').querySelectorAll('button').forEach((b, i) => { b.setAttribute('aria-selected', i === JP.i); if (i === JP.i) b.scrollIntoView({block: 'nearest'}); }); }
};
$('#jumplist').onclick = e => { const b = e.target.closest('[data-j]'); if (b) jumpGo(JP.items[+b.dataset.j]); };
$('#jumpdlg').onclick = e => { if (e.target === $('#jumpdlg')) $('#jumpdlg').close(); };
$('#jumpbtn').onclick = openJump;
document.addEventListener('keydown', e => { if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k' && isDesk()) { e.preventDefault(); openJump(); } });
