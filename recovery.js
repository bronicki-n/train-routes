/* Log Editor's Recovery tab (25 Dec 2026): what riders and others pay back. The sums, the rules and the edits are recovery.py's, in the
   owner's private repository and shared with the Mac; here is only the page. */
'use strict';
const RV = {by: 'trips', trip: '', q: '', open: {}, all: false, from: '', to: '', add: ''};

document.head.insertAdjacentHTML('beforeend', `<style>
.rv-fares{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,330px),1fr));gap:6px 22px;margin:10px 0}
.rv-f{display:flex;gap:10px;align-items:center}.rv-f>span{flex:1;min-width:0}.rv-f b{display:block;font-weight:600;font-size:14.5px;line-height:1.25}.rv-f small{color:var(--ink2);font-size:12.5px}
.rv-f input{width:92px;flex:none;text-align:right}.rv-f input.need{border-color:var(--gold);background:rgba(255,197,61,.14)}.rv-f select{flex:none;max-width:142px}
.rv-w{border-top:1px solid var(--line);padding:8px 0}.rv-w label{display:flex;gap:10px;align-items:center;font-weight:600}.rv-w label input{width:22px;height:22px;min-height:0;flex:none}
.rv-l{display:flex;flex-wrap:wrap;gap:6px;margin:7px 0 2px 32px}.rv-l button{min-height:36px;padding:4px 10px;border-radius:9px;border:1px solid var(--line);background:none;color:var(--ink2);font-size:13px;cursor:pointer}
.rv-l button[aria-pressed=true]{background:var(--green,#2e7d5b);border-color:transparent;color:#fff}
.rv-j{border-top:1px solid var(--line);padding:9px 0}.rv-j .r{display:flex;gap:12px;justify-content:space-between}.rv-j .r b:last-child{white-space:nowrap}.rv-j p{margin:3px 0 0;font-size:13.5px}
#v-recovery details.panel>summary{min-height:44px;display:flex;align-items:center;font-weight:600;cursor:pointer}
</style>`);

function renderRecovery() {
  const box = $('#v-recovery'); if (!box.innerHTML) box.innerHTML = '<p class="muted">Working it out…</p>';
  later(drawRecovery);
}
function drawRecovery() {
  const box = $('#v-recovery'), d = J('recovery_all', RV.by), top = window.scrollY;
  if (!d) { box.innerHTML = '<p class="muted">Recovery comes with the next update on the Mac: apply it in Publish, Sync, Code updates, then press Send.</p>'; return; }
  const money = v => v == null ? '—' : (v < 0 ? '−$' : '$') + Math.abs(v).toLocaleString('en-US', {minimumFractionDigits: 2, maximumFractionDigits: 2});
  const pan = (k, title, body) => `<details class="panel" data-rvo="${k}"${RV.open[k] ? ' open' : ''}><summary>${title}</summary>${body}</details>`;
  const shown = RV.all || isDesk() ? d.pairs : d.pairs.slice(0, 12), opts = [['', ''], ...d.stations.map(([c, n]) => [c, `${n} (${c})`])];
  box.innerHTML = `<div class="fu-tiles">${d.tiles.map(([w, v, s]) => `<div><span>${esc(w)}</span><b>${esc(v)}</b><span>${esc(s)}</span></div>`).join('')}</div>
    ${d.notes.map(n => `<p class="warn" style="margin:6px 0">${esc(n)}</p>`).join('')}
    ${pan('fares', d.blank ? `Fares (${d.blank} needed)` : 'Fares', `<p class="muted">One fare a pair, good both ways, for one rider. The most used come first; an empty box is priced by the mile.</p>
      <div class="rv-fares">${shown.map(r => `<label class="rv-f"><span><b>${esc(r.name)}</b><small>${r.riders ? `${r.riders} ticket${r.riders === 1 ? '' : 's'} · ${Math.round(r.miles).toLocaleString()} mi` : 'not used yet'}${r.fare == null ? ` · ${money(r.guess)} for now` : ''}</small></span>
        <input data-rvf="${esc(r.a)}|${esc(r.b)}" inputmode="decimal" placeholder="$" class="${r.fare == null ? 'need' : ''}" value="${r.fare ?? ''}"></label>`).join('')}</div>
      ${shown.length < d.pairs.length ? `<button class="btn ghost" id="rv_more">Show all ${d.pairs.length}</button>` : ''}
      <h3 style="margin:12px 0 6px">Another pair</h3><div class="form"><label>From${pickSel('id="rv_a"', opts, RV.from)}</label><label>To${pickSel('id="rv_b"', opts, RV.to)}</label><label>Fare<input id="rv_n" inputmode="decimal" placeholder="$" value="${esc(RV.add)}"></label></div>
      <div class="row" style="margin-top:10px"><button class="btn" id="rv_save">Save fares</button></div>`)}
    ${pan('people', 'Who pays', `<p class="muted">On Senate business everyone pays except Judy's family; on every other leg only the bodyguards do. Pets never pay. For single legs, pick a trip below.</p>
      <div class="rv-fares">${d.people.map(p => `<label class="rv-f"><span><b>${esc(p.name)}</b><small>${esc(p.word)} · pays on ${p.pays} of ${p.legs} legs</small></span>${pickSel(`data-rvp="${esc(p.name)}"`, Object.entries(d.rules), p.rule)}</label>`).join('')}</div>`)}
    ${pan('rates', 'Rates', `<div class="form">${d.labels.map(([k, w]) => `<label>${esc(w)}<input data-rvr="${k}" inputmode="decimal" value="${d.settings[k]}"></label>`).join('')}</div>
      <div class="row" style="margin-top:10px"><button class="btn" id="rv_rs">Save</button><button class="btn ghost" id="rv_rf">Back to the first figures</button></div>`)}
    <div class="row" style="margin:12px 0 8px">${segs('rv_by', ['trips', 'months', 'functions', 'legs'].map(k => [k, d.exports[k]]), RV.by)}
      ${pickSel('id="rv_x" aria-label="Export figures"', [['', 'Export figures…'], ...Object.entries(d.exports)], '')}</div>
    <div class="panel wide" id="rv_t"></div><div id="rv_trip"></div>`;
  box.querySelectorAll('[data-rvo]').forEach(x => x.addEventListener('toggle', () => { RV.open[x.dataset.rvo] = x.open; }));
  const rows = ['trips', 'legs'].includes(RV.by) ? [...d.rows].reverse() : d.rows, m = k => r => money(r[k]), n = k => r => r[k] ? money(r[k]) : '';
  const first = [d.exports[RV.by].slice(3).replace(/^./, c => c.toUpperCase()), r => r.label, {html: r => RV.by === 'trips' ? `<button class="lnk" data-rvt="${esc(r.id)}">${esc(r.label)}</button>` : RV.by === 'legs' ? legLink(r.id) + `<div class="muted">${esc(r.route)}</div>` : esc(r.label)}];
  const back = ['Comes back', r => r.recovered, {n: 1, html: m('recovered')}], net = ['Left to pay', r => r.net, {n: 1, html: m('net')}], cost = ['Cost', r => r.cost, {n: 1, html: m('cost')}];
  grid($('#rv_t'), isDesk() ? [first, cost, ...d.parts.map(([k, w]) => [w, r => r[k], {n: 1, html: n(k)}]), back, net] : [first, cost, back], rows, {page: isDesk() ? 15 : 10});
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
  const words = [['fares', 'fares'], ['rooms', 'rooms'], ['cars', 'Senate, by the car-mile'], ['campaign', 'campaign']].filter(([k]) => t[k]).map(([k, w]) => `${w} ${usd(t[k])}`).join(' · ');
  box.innerHTML = `<div class="panel"><h2>${esc(d.label)}</h2><p>Cost ${usd(t.cost)} · comes back <b>${usd(t.recovered)}</b>${words ? `<br><span class="muted">${esc(words)}</span>` : ''}</p>
    ${d.runs.map(r => `<p class="muted">Campaign, ${esc(r.text)}: ${r.hours.toFixed(1)} hours, paid as ${r.paid_h}: ${usd(r.usd)}.</p>`).join('')}
    ${d.journeys.length ? `<h3 style="margin:14px 0 4px">Fares</h3>${d.journeys.map(j => `<div class="rv-j"><div class="r"><b>${esc(j.route)}</b><b>${j.n} × ${usd(j.usd)}</b></div>
      <p class="${j.blank ? 'warn' : 'muted'}">${esc(j.how)}</p><p class="muted">${esc(j.legs)}${j.skipped ? ` · skipped ${esc(j.skipped)}` : ''} · ${esc(j.who)}</p></div>`).join('')}` : ''}
    ${d.who.length ? `<h3 style="margin:16px 0 4px">Who pays</h3><p class="muted">The box covers every leg of the trip that person rode. A leg's button changes that leg only.</p>${d.who.map((w, i) => `<div class="rv-w"><label><input type="checkbox" data-rvw="${i}" ${w.pays.length === w.legs.length ? 'checked' : ''}>${esc(w.name)}</label>
      <div class="rv-l">${w.legs.map(l => `<button type="button" data-rvl="${i}|${esc(l)}" aria-pressed="${w.pays.includes(l)}">${esc(legNo(l))}</button>`).join('')}${w.by_hand ? `<button type="button" data-rvb="${i}">Back to the rules</button>` : ''}</div></div>`).join('')}` : ''}
    ${d.stops.length ? `<h3 style="margin:16px 0 4px">Stops</h3><div class="rv-fares">${d.stops.map(x => `<label class="rv-f"><span><b>${esc(x.place)}, ${x.minutes} min</b><small>after ${esc(legNo(x.after))} · ${x.new_fare ? 'starts a new fare' : 'skipped'}</small></span>${pickSel(`data-rvs="${esc(x.after)}"`, [['', 'By its length'], ['yes', 'New fare'], ['no', 'Ride on']], d.choices[x.after] || '')}</label>`).join('')}</div>` : ''}</div>`;
  box.querySelectorAll('[data-rvw]').forEach(x => { x.onchange = () => { const w = d.who[+x.dataset.rvw]; edit('pays', {legs: w.legs, name: w.name, pays: x.checked}, `${w.name} ${x.checked ? 'pays' : 'does not pay'} on this trip.`); }; });
  box.querySelectorAll('[data-rvl]').forEach(x => { x.onclick = () => { const [i, l] = x.dataset.rvl.split('|'), w = d.who[+i], now = x.getAttribute('aria-pressed') !== 'true'; edit('pays', {legs: [l], name: w.name, pays: now}, `${w.name} ${now ? 'pays' : 'does not pay'} on ${legNo(l)}.`); }; });
  box.querySelectorAll('[data-rvb]').forEach(x => { x.onclick = () => { const w = d.who[+x.dataset.rvb]; edit('pays', {legs: w.legs, name: w.name, pays: null}, `${w.name}: back to the rules.`); }; });
  box.querySelectorAll('[data-rvs]').forEach(x => { x.onchange = () => edit('fare_stop', {leg: x.dataset.rvs, value: x.value}, 'Saved.'); });
  if (jump) box.scrollIntoView({behavior: 'smooth', block: 'start'});
}
VIEWS.recovery = renderRecovery;
