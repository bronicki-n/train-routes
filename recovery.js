/* Log Editor's Recovery tab (25 Dec 2026): what riders and others pay back. The sums, the rules and the edits are recovery.py's, in the
   owner's private repository and shared with the Mac; here is only the page. */
'use strict';
const RV = {by: 'trips', gain: false, trip: '', q: '', open: {}, all: false, from: '', to: '', add: ''};

document.head.insertAdjacentHTML('beforeend', `<style>
.rv-fares{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,330px),1fr));gap:6px 22px;margin:10px 0}
.rv-g{grid-column:1/-1;margin:12px 0 0;font-size:16px}.rv-g small{color:var(--ink2);font-weight:400;font-size:13px;margin-left:6px}
.rv-f{display:flex;gap:10px;align-items:center}.rv-f>span{flex:1;min-width:0}.rv-f b{display:block;font-weight:600;font-size:14.5px;line-height:1.25}.rv-f small{color:var(--ink2);font-size:12.5px}
.rv-f input{width:92px;flex:none;text-align:right}.rv-f input.need{border-color:var(--gold);background:rgba(255,197,61,.14)}.rv-f select{flex:none;max-width:142px}
.rv-w{border-top:1px solid var(--line);padding:8px 0}.rv-w label{display:flex;gap:10px;align-items:center;font-weight:600}.rv-w label input{width:22px;height:22px;min-height:0;flex:none}
.rv-l{display:flex;flex-wrap:wrap;gap:6px;margin:7px 0 2px 32px}.rv-l button{min-height:36px;padding:4px 10px;border-radius:9px;border:1px solid var(--line);background:none;color:var(--ink2);font-size:13px;cursor:pointer}
.rv-l button[aria-pressed=true]{background:var(--green,#2e7d5b);border-color:transparent;color:#fff}
.rv-j{border-top:1px solid var(--line);padding:9px 0}.rv-j .r{display:flex;gap:12px;justify-content:space-between}.rv-j .r b:last-child{white-space:nowrap}.rv-j p{margin:3px 0 0;font-size:13.5px}
tr:has(.rv-up)>td{background:rgba(61,220,151,.18)}.rv-l button.up{background:rgba(61,220,151,.18);border-color:#3ddc97;color:inherit}
body:not(.desk) .per-t td.n{font-size:13px;letter-spacing:-.01em}body:not(.desk) .per-t :is(th,td){padding-left:3px;padding-right:3px}body:not(.desk) .per-t :is(th,td):first-child{padding-left:0}body:not(.desk) .per-t th{font-size:12.5px}
.rv-key{display:flex;gap:9px;align-items:center;margin:0 0 8px}.rv-key i{width:16px;height:16px;border-radius:4px;background:rgba(61,220,151,.25);border:1px solid #3ddc97;flex:none}.rv-key input,.rv-f input[type=checkbox]{width:22px;height:22px;min-height:0;flex:none}
#v-recovery details.panel>summary{min-height:44px;display:flex;align-items:center;font-weight:600;cursor:pointer}
</style>`);

function renderRecovery() {
  const box = $('#v-recovery'); if (!box.innerHTML) box.innerHTML = '<p class="muted">Working it out…</p>';
  slowly('recovery', drawRecovery);
}
function drawRecovery() {
  const box = $('#v-recovery'), d = J('recovery_all', RV.by), top = window.scrollY;
  if (!d) { box.innerHTML = '<p class="muted">Recovery comes with the next update on the Mac: apply it in Publish, Sync, Code updates, then press Send.</p>'; return; }
  const money = v => v == null ? '—' : (v < 0 ? '−$' : '$') + Math.abs(v).toLocaleString('en-US', {minimumFractionDigits: 2, maximumFractionDigits: 2});
  const pan = (k, title, body) => `<details class="panel" data-rvo="${k}"${RV.open[k] ? ' open' : ''}><summary>${title}</summary>${body}</details>`;
  const grouped = d.pairs.some(r => r.group), shown = RV.all || grouped || isDesk() ? d.pairs : d.pairs.slice(0, 12), opts = [['', ''], ...d.stations.map(([c, n]) => [c, `${n} (${c})`])];
  const groupHead = g => { const mine = d.pairs.filter(r => r.group === g), need = mine.filter(r => r.fare == null).length; return `<h3 class="rv-g">${esc(g)}${need ? ` <small>${need} of ${mine.length} needed</small>` : ''}</h3>`; };
  box.innerHTML = `<div class="fu-tiles">${d.tiles.map(([w, v, s]) => `<div><span>${esc(w)}</span><b>${esc(v)}</b><span>${esc(s)}</span></div>`).join('')}</div>
    ${d.notes.map(n => `<p class="warn" style="margin:6px 0">${esc(n)}</p>`).join('')}
    ${pan('fares', d.blank ? `Fares (${d.blank} needed)` : 'Fares', `<p class="muted">One fare a pair, good both ways, for one rider. The most used come first${grouped ? ' in each group' : ''}; an empty box is priced by the mile.</p>
      <div class="rv-fares">${shown.map((r, i) => `${r.group && r.group !== (shown[i - 1] || {}).group ? groupHead(r.group) : ''}<label class="rv-f"><span><b>${esc(r.name)}</b><small>${r.riders ? `${r.riders} ticket${r.riders === 1 ? '' : 's'} · ${Math.round(r.miles).toLocaleString()} mi` : r.judy ? 'weighed against the car-miles' : 'not used yet'}${r.fare == null ? ` · ${money(r.guess)} for now` : ''}</small></span>
        <input data-rvf="${esc(r.a)}|${esc(r.b)}" inputmode="decimal" placeholder="$" class="${r.fare == null ? 'need' : ''}" value="${r.fare ?? ''}"></label>`).join('')}</div>
      ${shown.length < d.pairs.length ? `<button class="btn ghost" id="rv_more">Show all ${d.pairs.length}</button>` : ''}
      <h3 style="margin:12px 0 6px">Another pair</h3><div class="form"><label>From${pickSel('id="rv_a"', opts, RV.from)}</label><label>To${pickSel('id="rv_b"', opts, RV.to)}</label><label>Fare<input id="rv_n" inputmode="decimal" placeholder="$" value="${esc(RV.add)}"></label></div>
      <div class="row" style="margin-top:10px"><button class="btn" id="rv_save">Save fares</button></div>`)}
    ${pan('people', 'Who pays', `<p class="muted">${esc(d.who_pays || '')} For single legs, pick a trip below.</p>
      <div class="rv-fares">${d.people.map(p => `<label class="rv-f"><span><b>${esc(p.name)}</b><small>${esc(p.word)} · pays on ${p.pays} of ${p.legs} legs</small></span>${pickSel(`data-rvp="${esc(p.name)}"`, Object.entries(d.rules), p.rule)}</label>`).join('')}</div>`)}
    ${d.lodging ? pan('rooms', 'Room rates', `<p class="muted">${esc(d.lodging.source)}. A night costs the average of two rates: at the last place before nightfall and the first after daybreak. These are the places in use; change the area if one is wrong.</p>
      <div class="rv-fares">${d.spots.map(z => `<label class="rv-f"><span><b>${esc(z.place)}</b><small>${esc(z.label)} · ${z.rates.map(v => '$' + v).join(', ')}</small></span>${pickSel(`data-rva="${esc(z.place)}"`, [['', 'By the table'], ['standard', 'Standard rate'], ...d.lodging.choices.filter(c => c[0])], d.areas[z.place] || '')}</label>`).join('')}</div>`) : ''}
    ${pan('rates', d.lodging ? 'Other rates' : 'Rates', `<div class="form">${d.labels.map(([k, w]) => `<label>${esc(w)}<input data-rvr="${k}" inputmode="decimal" value="${d.settings[k]}"></label>`).join('')}</div>
      <div class="row" style="margin-top:10px"><button class="btn" id="rv_rs">Save</button><button class="btn ghost" id="rv_rf">Back to the first figures</button></div>`)}
    <div class="row" style="margin:12px 0 8px">${segs('rv_by', ['trips', 'months', 'functions', 'legs'].map(k => [k, d.exports[k]]), RV.by)}
      ${pickSel('id="rv_x" aria-label="Export figures"', [['', 'Export figures…'], ...Object.entries(d.exports)], '')}</div>
    <label class="rv-key"><i></i><span id="rv_gn"></span><input type="checkbox" id="rv_g"${RV.gain ? ' checked' : ''}>Show only these</label>
    <div class="panel wide per-t" id="rv_t"></div><div id="rv_trip"></div>`;
  box.querySelectorAll('[data-rvo]').forEach(x => x.addEventListener('toggle', () => { RV.open[x.dataset.rvo] = x.open; }));
  const up = d.rows.filter(r => r.net < 0); $('#rv_gn').textContent = `${up.length} of ${d.rows.length} turn a profit`; $('#rv_g').onchange = e => { RV.gain = e.target.checked; drawRecovery(); };
  const base = RV.gain ? up : d.rows, rows = ['trips', 'legs'].includes(RV.by) ? [...base].reverse() : base, m = k => r => money(r[k]), n = k => r => r[k] ? money(r[k]) : '';
  const first = [d.exports[RV.by].slice(3).replace(/^./, c => c.toUpperCase()), r => r.label, {html: r => RV.by === 'trips' ? `<button class="lnk" data-rvt="${esc(r.id)}">${esc(r.label)}</button>` : RV.by === 'legs' ? legLink(r.id) + `<div class="muted">${esc(r.route)}</div>` : esc(r.label)}];
  { const h = first[2].html; first[2].html = r => h(r) + perMiles(r); }
  const back = ['Comes back', r => r.recovered, {n: 1, html: r => (r.net < 0 ? `<b class="rv-up">${money(r.recovered)}</b>` : money(r.recovered)) + perSub(r, 'recovered')}], net = ['Left to pay', r => r.net, {n: 1, html: r => money(r.net) + perSub(r, 'net')}], cost = ['Cost', r => r.cost, {n: 1, html: r => money(r.cost) + perSub(r, 'cost')}];
  grid($('#rv_t'), isDesk() ? [first, cost, ...d.parts.map(([k, w]) => [w, r => r[k], {n: 1, html: n(k)}]), back, net, ...perCols(d.per || [])] : [first, cost, back, net], rows, {page: isDesk() ? 15 : 10});
  onSeg('rv_by', k => { RV.by = k; drawRecovery(); });
  $('#rv_x').onchange = e => { const k = e.target.value; e.target.value = ''; if (k) giveFile(`cost_recovery_${d.exports[k].toLowerCase().replace(/ /g, '_')}.csv`, '\ufeff' + J('recovery_csv', k)); };
  if ($('#rv_more')) $('#rv_more').onclick = () => { RV.all = true; drawRecovery(); };
  $('#rv_save').onclick = async () => {
    const bad = v => v !== '' && !(+v >= 0), clean = v => v.replace(/[$,\s]/g, ''), was = Object.fromEntries(d.pairs.map(r => [`${r.a}|${r.b}`, r.fare == null ? '' : String(r.fare)]));
    const fares = [...box.querySelectorAll('[data-rvf]')].map(x => [...x.dataset.rvf.split('|'), clean(x.value)]).filter(([a, b, v]) => v !== was[`${a}|${b}`]);
    const a = val('#rv_a'), b = val('#rv_b'), v = clean(val('#rv_n'));
    if (a || b || v) { if (!a || !b || v === '') { toast('The new pair needs both stations and a fare.', true); return; } fares.push([a, b, v]); }
    if (fares.some(x => bad(x[2]))) { toast('Every fare has to be a number, 0 or more.', true); return; }
    if (!fares.length) { toast('Nothing changed.'); return; }
    RV.from = RV.to = RV.add = '';
    await edit('fares', {fares}, `${fares.length} fare${fares.length === 1 ? '' : 's'} saved.`);
  };
  $('#rv_a').onchange = e => { RV.from = e.target.value; }; $('#rv_b').onchange = e => { RV.to = e.target.value; }; $('#rv_n').oninput = e => { RV.add = e.target.value; };
  box.querySelectorAll('[data-rvp]').forEach(x => { x.onchange = () => edit('payer', {name: x.dataset.rvp, rule: x.value}, `${x.dataset.rvp}: ${d.rules[x.value].toLowerCase()}.`); });
  box.querySelectorAll('[data-rva]').forEach(x => { x.onchange = () => edit('fare_area', {place: x.dataset.rva, area: x.value}, 'Saved.'); });
  $('#rv_rs').onclick = () => { const o = {}; let bad = false; box.querySelectorAll('[data-rvr]').forEach(x => { const v = x.value.replace(/[$,\s]/g, ''); if (v === '' || !(+v >= 0)) bad = true; o[x.dataset.rvr] = +v; });
    if (bad) toast('Every figure has to be a number, 0 or more.', true); else edit('recovery', {new: o}, 'Saved.'); };
  $('#rv_rf').onclick = () => box.querySelectorAll('[data-rvr]').forEach(x => { x.value = d.first[x.dataset.rvr]; });
  $('#rv_t').addEventListener('click', e => { const x = e.target.closest('[data-rvt]'); if (x) { RV.trip = x.dataset.rvt; recoveryTrip(true); } });
  if (RV.by === 'trips') { if (!rows.some(r => r.id === RV.trip)) RV.trip = rows.length ? rows[0].id : ''; recoveryTrip(false); }
  window.scrollTo(0, top);
}
function recoveryTrip(jump) {
  const box = $('#rv_trip'), d = RV.trip && J('recovery_trip', RV.trip); if (!d) { box.innerHTML = ''; return; }
  const usd = v => '$' + v.toLocaleString('en-US', {minimumFractionDigits: 2, maximumFractionDigits: 2}), t = d.sum;
  const words = [['fares', 'fares'], ['rooms', 'rooms'], ['meals', 'meals'], ['cars', 'Senate, by the car-mile'], ['campaign', 'campaign']].filter(([k]) => t[k]).map(([k, w]) => `${w} ${usd(t[k])}`).join(' · ');
  box.innerHTML = `<div class="panel"><h2>${esc(d.label)}</h2><p>Cost ${usd(t.cost)} · comes back <b>${usd(t.recovered)}</b>${words ? `<br><span class="muted">${esc(words)}</span>` : ''}${d.per_line ? `<br><span class="muted">${esc(d.per_line)}</span>` : ''}</p>
    ${d.runs.map(r => `<p class="muted">Campaign, ${esc(r.text)}: ${r.hours.toFixed(1)} hours, paid as ${r.paid_h}: ${usd(r.usd)}.</p>`).join('')}
    ${d.legs && d.legs.length && d.legs[0].gain != null ? `<h3 style="margin:14px 0 4px">Legs</h3><div class="rv-l" style="margin-left:0">${d.legs.map(x => `<button type="button" data-leg="${esc(x.id)}" class="${x.gain > 0 ? 'up' : ''}" title="${esc(x.route)}: cost ${usd(x.cost)}, comes back ${usd(x.total)}">${esc(x.no)} ${x.gain > 0 ? '+' : '−'}${usd(Math.abs(x.gain))}</button>`).join('')}</div>` : ''}
    ${d.journeys.length ? `<h3 style="margin:14px 0 4px">Fares</h3>${d.journeys.map(j => `<div class="rv-j"><div class="r"><b>${esc(j.route)}</b><b>${j.n} × ${usd(j.usd)}</b></div>
      <p class="${j.blank ? 'warn' : 'muted'}">${esc(j.how)}</p><p class="muted">${esc(j.legs)}${j.skipped ? ` · skipped ${esc(j.skipped)}` : ''} · ${esc(j.who)}</p></div>`).join('')}` : ''}
    ${d.stops.length ? `<h3 style="margin:16px 0 4px">Where fares break</h3><p class="muted">Check a stop to end one fare there and start the next. Those over ${d.stop_min || 30} minutes come checked.</p><div class="rv-fares">${d.stops.map(x => `<label class="rv-f"><span><b>${esc(x.place)}, ${x.minutes} min</b><small>after ${esc(legNo(x.after))} · ${x.new_fare ? 'starts a new fare' : 'skipped'}</small></span><input type="checkbox" data-rvs="${esc(x.after)}" data-auto="${x.auto ?? x.minutes > 30 ? 1 : ''}"${x.new_fare ? ' checked' : ''}> New fare</label>`).join('')}</div>` : ''}
    ${(d.judy || []).map(x => `<p class="muted" style="margin:10px 0 0">${esc(x)}</p>`).join('')}
    ${d.rooms && d.rooms.length ? `<h3 style="margin:16px 0 4px">Rooms</h3>${d.rooms.map(r => `<div class="rv-j"><div class="r"><b>${esc(r.when)} · ${esc(r.route)}</b><b>${r.n} × ${usd(r.usd)}</b></div><p class="muted">${esc(r.how)}</p><p class="muted">${esc(r.who)}</p></div>`).join('')}` : ''}
    ${d.who.length ? `<h3 style="margin:16px 0 4px">Who pays</h3><p class="muted">The box covers every leg of the trip that person rode. A leg's button changes that leg only.</p>${d.who.map((w, i) => `<div class="rv-w"><label><input type="checkbox" data-rvw="${i}" ${w.pays.length === w.legs.length ? 'checked' : ''}>${esc(w.name)}${w.assumed ? ` <span class="warn" style="font-weight:400">not listed on ${w.assumed}</span>` : ''}${[['awake', 'awake'], ['day', 'by day']].map(([k, t]) => w[k] && w[k].length ? ` <span class="muted" style="font-weight:400">${t}${w[k].length === w.legs.length ? '' : ' ' + esc(w[k].join(', '))}</span>` : '').join('')}</label>
      <div class="rv-l">${w.legs.map(l => `<button type="button" data-rvl="${i}|${esc(l)}" aria-pressed="${w.pays.includes(l)}">${esc(legNo(l))}</button>`).join('')}${w.by_hand ? `<button type="button" data-rvb="${i}">Back to the rules</button>` : ''}</div></div>`).join('')}` : ''}</div>`;
  box.querySelectorAll('[data-rvw]').forEach(x => { x.onchange = () => { const w = d.who[+x.dataset.rvw]; edit('pays', {legs: w.legs, name: w.name, pays: x.checked}, `${w.name} ${x.checked ? 'pays' : 'does not pay'} on this trip.`); }; });
  box.querySelectorAll('[data-rvl]').forEach(x => { x.onclick = () => { const [i, l] = x.dataset.rvl.split('|'), w = d.who[+i], now = x.getAttribute('aria-pressed') !== 'true'; edit('pays', {legs: [l], name: w.name, pays: now}, `${w.name} ${now ? 'pays' : 'does not pay'} on ${legNo(l)}.`); }; });
  box.querySelectorAll('[data-rvb]').forEach(x => { x.onclick = () => { const w = d.who[+x.dataset.rvb]; edit('pays', {legs: w.legs, name: w.name, pays: null}, `${w.name}: back to the rules.`); }; });
  box.querySelectorAll('[data-rvs]').forEach(x => { x.onchange = () => edit('fare_stop', {leg: x.dataset.rvs, value: x.checked === !!x.dataset.auto ? '' : x.checked ? 'yes' : 'no'}, 'Saved.'); });
  if (jump) box.scrollIntoView({behavior: 'smooth', block: 'start'});
}
VIEWS.recovery = renderRecovery;

// ---------------------------------------------------------------- Rooms: legs short of bodyguards, put on here a leg or a trip at a time
const roomLegsWas = roomLegs;
roomLegs = function () {
  roomLegsWas();
  let box = $('#rguards'); if (!box) { $('#rorphans').insertAdjacentHTML('afterend', '<div id="rguards"></div>'); box = $('#rguards'); }
  const sets = [['guards', J('guards_short') || [], 'with too few bodyguards'], ['porters', J('porters_short') || [], 'catered overnight without porters']];
  box.innerHTML = sets.map(([key, ts, words]) => { const n = ts.reduce((a, t) => a + t.legs.length, 0);
    return n ? `<details class="panel" data-rvk="${key}"${RV.open[key] ? ' open' : ''}><summary>${n} leg${n === 1 ? '' : 's'} ${words}</summary><p class="muted">A leg's button adds the ones it lacks, as extra people. The costs already count them.</p>
    ${ts.map((t, i) => `<div class="rv-w"><b>${esc(t.label)}</b><div class="rv-l" style="margin-left:0"><button type="button" data-rvg="${key}|${i}" aria-pressed="true">Whole trip</button>${t.legs.map((x, j) => `<button type="button" data-rvg="${key}|${i}|${j}" title="${esc(x.date)} · ${esc(x.route)}: ${esc(x.missing.join(', '))}">${esc(x.no)}</button>`).join('')}</div></div>`).join('')}</details>` : ''; }).join('');
  box.querySelectorAll('details').forEach(d => { d.ontoggle = () => { RV.open[d.dataset.rvk] = d.open; }; });
  box.onclick = e => { const b = e.target.closest('[data-rvg]'); if (!b) return; const [key, i, j] = b.dataset.rvg.split('|'), t = sets.find(x => x[0] === key)[1][+i]; edit(key, {legs: j == null ? t.legs.map(x => x.id) : [t.legs[+j].id]}); };
};

// ---------------------------------------------------------------- Virtual people from one leg to another, and porters on and off by leg
const porterRow = (row, here = '') => !row || !row.length ? '' : `<div class="rv-l pt-row" style="margin:8px 0 0"><span class="muted">Porters on:</span>${row.map(x => `<button type="button" data-ptl="${esc(x.id)}|${x.on ? '' : 1}" aria-pressed="${x.on}" title="${esc(x.text)}"${x.id === here ? ' class="here"' : ''}>${esc(x.no)}</button>`).join('')}
  ${row.length > 1 && row.some(x => !x.on && x.live !== false) ? `<button type="button" class="lnk" data-ptl="${esc(row.filter(x => !x.on && x.live !== false).map(x => x.id).join(','))}|1">Whole trip</button>` : ''}${row.length > 1 && row.some(x => x.on) ? `<button type="button" class="lnk" data-ptl="${esc(row.filter(x => x.on).map(x => x.id).join(','))}|">None</button>` : ''}</div>`;
document.addEventListener('click', e => {
  const p = e.target.closest('[data-ptl]'); if (p) { const [ids, on] = p.dataset.ptl.split('|'); p.disabled = true; edit('porters_set', {legs: ids.split(','), on: !!on}).then(ok => { if (!ok) p.disabled = false; }); }
  const v = e.target.closest('[data-vsy]'); if (v) { v.disabled = true; edit('virtual_sync', JSON.parse(v.dataset.vsy)); }
  const o = e.target.closest('[data-vsync]'); if (o) openSync(o.dataset.vsync);
});
const vsy = (leg, names) => esc(JSON.stringify({leg, names}));
const roomPlanWas = roomPlan;
roomPlan = function () {
  roomPlanWas();
  const d = RLEG && $('#rplan .panel') && J('leg_extras', RLEG); if (!d) return;
  $('#rplan .panel').insertAdjacentHTML('beforeend', `<div id="rsync" style="margin-top:8px">${d.missing.length ? `<b>On ${esc(legNo(d.from))}, not here:</b> ${d.missing.map(n => `<button class="chip sugchip" data-vsy="${vsy(RLEG, [n])}" title="Add ${esc(n)} to this leg">+ ${esc(n)}</button>`).join('')}
    ${d.missing.length > 1 ? `<button class="btn ghost" data-vsy="${vsy(RLEG, d.missing)}">Add all ${d.missing.length}</button>` : ''}` : ''}
    <button class="btn ghost" data-vsync="${esc(RLEG)}">Sync from another leg…</button>${porterRow(d.porters, RLEG)}</div>`);
};
function openSync(to) {
  const S = {b: to, a: '', off: new Set(), said: ''};
  const draw = () => {
    const d = J('leg_extras', S.b, S.a); if (!d) return; S.a = d.from;
    const cur = LEGS.find(l => l.id === S.b), trip = cur && cur.trip ? LEGS.filter(l => l.trip === cur.trip).map(l => l.id) : [S.b], next = trip[trip.indexOf(S.b) + 1];
    const name = id => { const l = LEGS.find(x => x.id === id); return l ? `${legNo(id)} · ${l.date} · ${l.from} → ${l.to}` : legNo(id); }, on = d.missing.filter(n => !S.off.has(n));
    $('#formbody').oninput = null;
    $('#formbody').innerHTML = `<h2>Sync virtual people</h2>
      <label style="display:block;margin-top:8px">From leg${pickSel('id="vs_a" style="display:block;width:100%;box-sizing:border-box"', [...(d.from ? [] : [['', 'Pick a leg']]), ...(d.from && !d.from_legs.some(x => x[0] === d.from) ? [[d.from, `${name(d.from)} (0)`]] : []), ...d.from_legs.map(([i, n]) => [i, `${name(i)} (${n})`])], S.a)}</label>
      <label style="display:block;margin-top:8px">To leg${pickSel('id="vs_b" style="display:block;width:100%;box-sizing:border-box"', [...LEGS].reverse().map(l => [l.id, name(l.id)]), S.b)}</label>
      <div style="margin:12px 0">${S.a === S.b ? '<p class="muted">Pick two different legs.</p>' : d.missing.length ? `<p>Virtual on ${esc(legNo(S.a))}, not on ${esc(legNo(S.b))}:</p>${d.missing.map(n => `<label style="display:flex;gap:10px;align-items:center;padding:6px 0"><input type="checkbox" data-vsn="${esc(n)}"${S.off.has(n) ? '' : ' checked'}>${esc(n)}</label>`).join('')}`
        : S.a ? `<p class="muted">Everybody virtual on ${esc(legNo(S.a))} is on ${esc(legNo(S.b))}.</p>` : '<p class="muted">Pick the leg to bring them from.</p>'}</div>
      ${S.said ? `<p class="ok">${esc(S.said)}</p>` : ''}
      <div class="row"><button class="btn" id="vs_go"${on.length ? '' : ' disabled'}>${on.length ? `Add ${manyR(on.length, 'person', 'people')} to ${esc(legNo(S.b))}` : 'Nobody to add'}</button>${next ? `<button class="btn ghost" id="vs_next">Next: ${esc(legNo(S.b))} to ${esc(legNo(next))}</button>` : ''}<button class="btn ghost" id="vs_x">Close</button></div>`;
    $('#vs_a').onchange = e => { S.a = e.target.value; S.off.clear(); S.said = ''; draw(); };
    $('#vs_b').onchange = e => { S.b = e.target.value; S.off.clear(); S.said = ''; draw(); };
    document.querySelectorAll('[data-vsn]').forEach(x => { x.onchange = () => { x.checked ? S.off.delete(x.dataset.vsn) : S.off.add(x.dataset.vsn); draw(); }; });
    $('#vs_go').onclick = async () => { $('#vs_go').disabled = true; if (await edit('virtual_sync', {leg: S.b, names: on})) S.said = `${on.join(', ')} added to ${legNo(S.b)}.`; draw(); };
    if (next) $('#vs_next').onclick = () => { S.a = S.b; S.b = next; S.off.clear(); S.said = ''; draw(); };
    $('#vs_x').onclick = () => $('#formdlg').close();
  };
  draw(); if (!$('#formdlg').open) $('#formdlg').showModal();
}

// ---------------------------------------------------------------- Trips: a run that only carries the trip before it on
const tripViewWas = tripView;
tripView = function (id) {
  tripViewWas(id);
  const d = J('trip_joins', id), box = $('#tripview'); if (!d || !box || !(d.parts.length || d.before)) return;
  box.insertAdjacentHTML('beforeend', `<div class="panel" id="tr_join">${d.parts.map(p => `<p>${esc(p.text)} counts as the end of this trip.</p><button class="btn ghost" data-tj="${esc(p.leg)}|">Make it its own trip</button>`).join('')}
    ${d.before ? `<button class="btn ghost" data-tj="${esc(d.before.leg)}|1" title="This trip is the rest of the one before it">Join to ${esc(d.before.label)}</button>` : ''}</div>`);
  $('#tr_join').onclick = e => { const b = e.target.closest('[data-tj]'); if (!b) return; const [leg, on] = b.dataset.tj.split('|'); edit('trip_join', {leg, join: !!on}, on ? 'Joined to the trip before it.' : 'A trip of its own now.'); };
};
