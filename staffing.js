/* Log Editor's Staffing tab (Trip logistics) and Room graphics (Publish), 25 Dec 2026. Who is on a leg is the engine's (staffing.py), in the owner's private
   repository and shared with the Mac; here are only the pages. While the Mac's code has no staffing.py, Catering and Recovery keep what they had. */
'use strict';
const SF = {trip: '', open: {}, more: {}}, PX = {ym: '', leg: ''};
document.head.insertAdjacentHTML('beforeend', `<style>
.sf-b{overflow-x:auto;margin:10px 0;padding-bottom:4px}.sf-g{display:grid;gap:4px;align-items:center;width:max-content}.sf-g .nm{position:sticky;left:0;background:var(--plat);z-index:1;font-size:13.5px;padding-right:8px;white-space:nowrap;align-self:stretch;display:flex;align-items:center}
.sf-g .hd{font-size:12px;padding:4px 0;min-height:0;background:none;border:0;color:var(--ink2);text-decoration:underline;cursor:pointer}.sq{height:40px;width:44px;border-radius:8px;border:1px solid var(--line);background:none;color:inherit;font-weight:700;font-size:13px;cursor:pointer;padding:0}
body.desk .sq{height:30px}.sq.room,.sq.on{background:#2e7d5b;color:#fff;border-color:transparent}.sq.bed{background:#c98a1b;color:#fff;border-color:transparent}.sq.awake{border:2px solid #5b9bd5;color:#5b9bd5}.sq.day{border:2px solid #2a9d92;color:#2a9d92}
.sq.gone{border:2px dashed #d99a00;color:#d99a00}.sq.dead{border:2px dashed #9575cd;color:#9575cd}.sq:disabled{cursor:default;opacity:.85}.sf-k{display:flex;flex-wrap:wrap;gap:6px 14px;font-size:12.5px;color:var(--ink2);align-items:center}.sf-k span{display:flex;gap:6px;align-items:center}.sf-k i{font-style:normal;display:inline-flex;align-items:center;justify-content:center;width:20px;height:20px;border-radius:5px;font-size:11px}
#v-staffing details.panel>summary{min-height:44px;display:flex;align-items:center;font-weight:600;cursor:pointer}
#rx_list button{display:block;width:100%;text-align:left}
</style>`);

function renderStaffing() {
  const box = $('#v-staffing'); if (!box.innerHTML) box.innerHTML = '<p class="muted">Working it out…</p>';
  slowly('staffing', drawStaffing);
}
const sfFields = (d, which) => d.labels.filter(x => x[0] === which).map(([w, head, ls]) => `<h3 style="margin:12px 0 4px">${esc(head)}</h3><div class="form">${ls.map(([k, t]) => `<label>${esc(t)}<input data-sfr="${w}|${k}" inputmode="decimal" value="${d.now[w][k]}"></label>`).join('')}</div>`).join('');
function drawStaffing() {
  const box = $('#v-staffing'), d = J('staffing_all'), top = $('main').scrollTop;
  if (!d) { box.innerHTML = '<p class="muted">Staffing comes with the next update on the Mac: apply it in Publish, Sync, Code updates, then press Send. Until then, porters and cooks are in Catering and bodyguards in Recovery.</p>'; return; }
  const rows = [...d.rows].reverse(), z = k => r => r[k] || '';
  if (!rows.some(r => r.id === SF.trip)) SF.trip = (rows.find(r => r.todo) || rows[0] || {}).id || '';
  const pan = (k, title, body) => `<details class="panel" data-sfo="${k}"${SF.open[k] ? ' open' : ''}><summary>${title}</summary>${body}</details>`;
  box.innerHTML = `${bigTiles(d.tiles)}<p class="muted">${esc(d.rules)}</p>
    ${pan('rates', 'Minimums and pay', `${sfFields(d, 'guards')}${sfFields(d, 'crew')}<div class="row" style="margin-top:10px"><button class="btn" id="sf_rs">Save</button><button class="btn ghost" id="sf_rf">Back to the first figures</button></div>`)}
    ${pan('places', `Where cooks and bodyguards get on and off: ${d.stops.filter(x => x.on).length} places`, `<p class="muted">${esc(d.change)}</p>${stopLists(d.stops)}`)}
    <div class="row" style="margin:10px 0"><button class="btn ghost" id="sf_csv">Export staffing</button></div><div class="panel wide" id="sf_t"></div><div id="sf_trip"></div>`;
  box.querySelectorAll('[data-sfo]').forEach(x => x.addEventListener('toggle', () => { SF.open[x.dataset.sfo] = x.open; }));
  box.querySelectorAll('[data-ctz]').forEach(x => { x.onchange = () => edit('catering_stop', {code: x.dataset.ctz, on: x.checked}, 'Saved.'); });
  $('#sf_csv').onclick = () => giveFile('staffing.csv', '\ufeff' + J('staffing_csv'));
  $('#sf_rs').onclick = () => { const o = {guards: {}, crew: {}}; let bad = false;
    box.querySelectorAll('[data-sfr]').forEach(x => { const [w, k] = x.dataset.sfr.split('|'), v = x.value.replace(/[$,\s]/g, ''); if (v === '' || !(+v >= 0)) bad = true; o[w][k] = +v; });
    if (bad) toast('Every figure has to be a number, 0 or more.', true); else edit('staff_rates', o, 'Saved.'); };
  $('#sf_rf').onclick = () => box.querySelectorAll('[data-sfr]').forEach(x => { const [w, k] = x.dataset.sfr.split('|'); x.value = d.first[w][k]; });
  const crew = r => [r.guards && `${r.guards} bodyguards`, r.awake && `${r.awake} awake`, r.day && `${r.day} by day`, r.porters && `${r.porters} porters`, r.cooks && `cooks ${r.cooks} h`].filter(Boolean).join(', ');
  const first = ['Trip', r => r.label, {html: r => `<button class="lnk" data-sft="${esc(r.id)}">${esc(r.label)}</button>${isDesk() ? '' : `<div class="muted">${esc(crew(r))}</div>`}`}], pay = ['Labor', r => r.labor, {n: 1, html: r => r.labor ? usd2(r.labor) : ''}], todo = ['To do', r => r.todo, {n: 1, html: z('todo')}];
  grid($('#sf_t'), isDesk() ? [first, ...[['Bodyguards', 'guards'], ['Awake', 'awake'], ['By day', 'day'], ['Porters', 'porters'], ['Cook hours', 'cooks']].map(([w, k]) => [w, r => r[k], {n: 1, html: z(k)}]), pay, todo] : [first, pay, todo], rows, {page: isDesk() ? 10 : 8});
  $('#sf_t').addEventListener('click', e => { const x = e.target.closest('[data-sft]'); if (x) { SF.trip = x.dataset.sft; staffTrip(d, true); } });
  staffTrip(d, false); $('main').scrollTop = top;
}
function staffTrip(d, jump) {
  const box = $('#sf_trip'), t = SF.trip && J('staffing_trip', SF.trip); if (!t) { box.innerHTML = ''; return; }
  const canAw = t.people.some(p => p.awake_hand), aw = canAw && SF.mode === 'awake', hand = (p, l) => (p.awake_hand || []).includes(l);           // awake by hand
  const live = t.legs.filter(x => x.live).map(x => x.id), on = v => ['room', 'on', 'bed'].includes(v), nAdd = Object.values(t.add).reduce((a, x) => a + x.length, 0);
  const people = [...t.people, ...(SF.more[t.id] || []).filter(n => !t.people.some(p => p.name === n)).map(n => ({name: n, cells: {}, fixed: []}))], wide = $('.sf-b', box), left = wide ? wide.scrollLeft : 0;
  box.innerHTML = `<div class="panel"><h2>${esc(t.label)}</h2>
    <div class="row" style="gap:6px">${nAdd ? `<button class="btn" id="sf_add">Add the ${nAdd} missing</button>` : ''}${t.dead && Object.keys(t.dead).length ? `<button class="btn ghost" id="sf_dead">Add the ${new Set(Object.values(t.dead).flat()).size} who deadhead</button>` : ''}${t.beds.length ? `<button class="btn ghost" data-roomsof="${esc(t.beds[0])}">Give rooms: ${esc(t.beds.slice(0, 5).map(legNo).join(', '))}</button>` : ''}</div>
    ${canAw ? `<div class="row" style="gap:8px;align-items:center;margin:8px 0">A tap sets: <div class="seg" role="group" aria-label="What a tap sets"><button type="button" data-sfa="" aria-pressed="${!aw}">Aboard</button><button type="button" data-sfa="awake" aria-pressed="${aw}">Awake</button></div></div>` : ''}
    ${people.length ? `<div class="sf-b"><div class="sf-g" style="grid-template-columns:auto repeat(${t.legs.length},44px) auto"><span class="nm"></span>${t.legs.map(x => `<button type="button" class="hd" data-leg="${esc(x.id)}" title="${esc(`${x.date} · ${x.route} · ${x.time}${x.need ? ` · needs ${x.need}` : ''}`)}">${esc(x.no)}</button>`).join('')}<span></span>
      ${people.map((p, i) => { const have = live.filter(l => (aw ? hand(p, l) : on(p.cells[l]) || hand(p, l)) && !p.fixed.includes(l)), lack = live.filter(l => aw ? !hand(p, l) && !p.fixed.includes(l) : !on(p.cells[l]));
        return `<span class="nm">${esc(p.name)}</span>${t.legs.map(x => { const v = p.cells[x.id] || '', fix = p.fixed.includes(x.id), w = `${d.states[v] || 'not there'}${hand(p, x.id) ? ', by hand' : ''}`; return `<button type="button" class="sq ${v}" data-sfc="${i}|${esc(x.id)}" ${fix ? 'disabled' : ''} aria-label="${esc(`${p.name} on ${x.no}: ${w}`)}" title="${esc(`${p.name}, ${x.no}: ${w}${fix ? '. In the manifest: change it in the leg editor' : ''}`)}">${esc(d.marks[v] || '')}</button>`; }).join('')}
        <span class="rv-l" style="margin:0;flex-wrap:nowrap">${lack.length ? `<button type="button" data-sfw="${i}|1">All</button>` : ''}${have.length ? `<button type="button" data-sfw="${i}|">None</button>` : ''}</span>`; }).join('')}</div></div>
      <div class="sf-k">${[['room', 'aboard'], ['bed', 'aboard, needs a room'], ['awake', 'awake, no room'], ['day', 'by day, no room'], ['gone', 'counted, not added yet'], ...(d.states.dead ? [['dead', d.states.dead]] : [])].map(([k, w]) => `<span><i class="sq ${k}">${esc(d.marks[k])}</i>${w}</span>`).join('')}</div>` : ''}
    <div class="row" style="gap:6px;margin-top:8px">${t.next.filter(n => !(SF.more[t.id] || []).includes(n)).map(n => `<button class="btn ghost" data-sfm="${esc(n)}">+ ${esc(n)}</button>`).join('')}${canPack() && live.length ? `<button class="btn ghost" data-packs="${esc(live[0])}" data-whole="1">Packages…</button>` : ''}</div>
    ${porterRow(t.porters)}
    ${(t.hops || []).length ? `<h3 style="margin:16px 0 4px">With Judy off the train</h3>${t.hops.map(x => `<p class="muted">${esc(x)}</p>`).join('')}` : ''}
    ${t.labor ? `<h3 style="margin:16px 0 4px">Porters and cooks: ${usd2(t.labor)}</h3>${t.runs.map(r => `<p class="muted">${esc(r)}</p>`).join('')}` : ''}
    ${(t.gaps || []).length ? `<h3 style="margin:16px 0 4px">Ride through or get off</h3><p class="muted">${esc(d.gaps)}</p>${t.gaps.map((g, i) => `<div class="ct-l"><div>${esc(g.text)}<small>${esc(g.gap)} · ${esc(g.cost)}${g.by_hand ? ' · set by hand' : ''}</small></div>
      <div class="seg" role="group" aria-label="Ride through or get off" style="flex:0 0 auto"><button type="button" data-rt="${i}|through" aria-pressed="${g.through}">Ride through</button><button type="button" data-rt="${i}|break" aria-pressed="${!g.through}">Get off</button></div></div>`).join('')}` : ''}
    <h3 style="margin:16px 0 4px">Leg by leg</h3>${t.legs.map(x => `<div class="ct-l"><div><b>${legLink(x.id)}</b> ${esc(x.date)} · ${esc(x.route)} · ${esc(x.time)} · ${esc(x.function)}<small>${esc([x.guards && `Bodyguards: ${x.guards}${x.need ? ` (rule: ${x.need})` : ''}`, x.day && `day crew ${x.day}`, x.staff].filter(Boolean).join(' · '))}</small></div>
      ${pickSel(`data-cts="${esc(x.id)}" aria-label="Staff"`, Object.entries(d.staff).map(([k, w]) => [k, k ? w : 'Staff: automatic']), x.staff_hand)}<b>${x.labor ? usd2(x.labor) : ''}</b></div>`).join('')}</div>`;
  if ($('.sf-b', box)) $('.sf-b', box).scrollLeft = left;
  if ($('#sf_dead')) $('#sf_dead').onclick = () => { $('#sf_dead').disabled = true; edit('staff_missing', {add: t.dead}); };
  if ($('#sf_add')) $('#sf_add').onclick = () => edit('staff_missing', {add: t.add});
  box.querySelectorAll('[data-sfc]').forEach(x => { x.onclick = async () => { const [i, l] = x.dataset.sfc.split('|'), p = people[+i], yes = aw ? !hand(p, l) : !on(p.cells[l]), was = [p.awake_hand, p.cells[l], x.className, x.textContent];
    const as = k => { x.className = `sq ${k}`; x.textContent = d.marks[k] || ''; p.cells[l] = k; };                                          // the square at once; the rest of the page once the taps stop
    if (aw) p.awake_hand = yes ? [...(p.awake_hand || []), l] : (p.awake_hand || []).filter(z => z !== l);
    as(yes ? (aw ? 'awake' : 'on') : aw ? 'on' : ''); x.disabled = true;
    await new Promise(r => requestAnimationFrame(() => setTimeout(r, 0)));
    if (!await edit(aw ? 'staff_awake' : 'staff_on', {legs: [l], names: [p.name], on: yes})) { [p.awake_hand, p.cells[l], x.className, x.textContent] = was; } x.disabled = false; }; });
  box.querySelectorAll('[data-sfa]').forEach(x => { x.onclick = () => { SF.mode = x.dataset.sfa; staffTrip(d, false); }; });
  box.querySelectorAll('[data-sfw]').forEach(x => { x.onclick = () => { const [i, y] = x.dataset.sfw.split('|'), p = people[+i]; x.disabled = true; edit(aw ? 'staff_awake' : 'staff_on', {legs: y ? live : live.filter(l => (aw ? hand(p, l) : on(p.cells[l]) || hand(p, l)) && !p.fixed.includes(l)), names: [p.name], on: !!y}); }; });
  box.querySelectorAll('[data-rt]').forEach(x => { x.onclick = () => { const [i, v] = x.dataset.rt.split('|'), g = t.gaps[+i]; if ((v === 'through') !== g.through) edit('ride_through', {key: g.key, value: (v === 'through') === g.auto ? '' : v}, 'Saved.'); }; });
  box.querySelectorAll('[data-sfm]').forEach(x => { x.onclick = () => { (SF.more[t.id] = SF.more[t.id] || []).push(x.dataset.sfm); staffTrip(d, false); }; });
  box.querySelectorAll('[data-cts]').forEach(x => { x.onchange = () => edit('catering_leg', {legs: [x.dataset.cts], staff: x.value}, 'Saved.'); });
  if (jump) box.scrollIntoView({behavior: 'smooth', block: 'start'});
}
VIEWS.staffing = renderStaffing;
const canStaff = () => !!J('has_staffing');
document.addEventListener('click', e => {                          // Rooms: awake, or a room needed after all
  const b = e.target.closest('[data-awake]'); if (!b || b.disabled) return;
  b.disabled = true; edit('staff_awake', {legs: [RLEG], names: [b.dataset.awake], on: !!b.dataset.on}).then(ok => { if (!ok) b.disabled = false; });
});
document.addEventListener('click', e => {                          // "Staffing" buttons elsewhere: that leg's trip
  const b = e.target.closest('[data-staffof]'); if (!b) return;
  SF.trip = J('trip_id', b.dataset.staffof) || SF.trip; delete rendered.staffing; show('staffing');
});

// ---------------------------------------------------------------- Rooms (Trip logistics): legs short of staff are one line here, filled in on Staffing
const roomLegsBefore = roomLegs;
roomLegs = function () {
  roomLegsBefore(); if (!canStaff()) return;
  const box = $('#rguards'), sets = [['bodyguards', J('guards_short') || []], ['porters', J('porters_short') || []]].map(([w, ts]) => [w, ts.flatMap(t => t.legs)]).filter(x => x[1].length);
  if (box) box.innerHTML = sets.map(([w, ls]) => `<div class="panel" style="border-color:var(--amber)"><div class="row" style="justify-content:space-between;align-items:center"><span>${manyR(ls.length, 'leg')} short of ${w}: ${esc(ls.slice(0, 12).map(x => x.no).join(', '))}${ls.length > 12 ? ' …' : ''}</span><button class="btn ghost" data-staffof="${esc(ls[0].id)}">Staffing</button></div></div>`).join('');
};
const roomPlanBefore = roomPlan;
roomPlan = function () { roomPlanBefore(); if (RLEG && $('#rsync') && canStaff()) $('#rsync').insertAdjacentHTML('beforeend', `<div style="margin-top:8px"><button class="btn ghost" data-staffof="${esc(RLEG)}">Staffing for this trip</button></div>`); };

// ---------------------------------------------------------------- Publish: Room graphics, the floor plan pictures a period at a time
function renderPics() {
  const box = $('#v-roompics'), per = JSON.parse(api.room_periods());
  if (!per.length) { box.innerHTML = '<p class="muted">No overnight legs yet.</p>'; return; }
  if (!per.some(p => p.key === PX.ym)) PX.ym = per[per.length - 1].key;
  const ids = JSON.parse(api.fp_legs(PX.ym)); if (!ids.includes(PX.leg)) PX.leg = ids[0] || '';
  const r = PX.leg && JSON.parse(api.fp_leg(PX.leg)), name = id => { const l = LEGS.find(x => x.id === id); return l ? [`${legNo(id)} · ${l.date}`, `${l.from} → ${l.to}`] : [legNo(id), '']; };
  box.innerHTML = `<div class="chips" role="group" aria-label="Period">${per.map(p => `<button data-rxp="${esc(p.key)}" aria-pressed="${p.key === PX.ym}">${esc(p.label)}</button>`).reverse().join('')}</div>
    ${ids.length ? `<div class="row" style="margin:10px 0">${pickSel('id="rx_leg" aria-label="Leg" style="flex:1;min-width:200px"', ids.map(i => [i, name(i).join(' · ')]), PX.leg)}<button class="btn" id="rx_one">Save PNG</button><button class="btn ghost" id="rx_all">Save all ${ids.length}</button><button class="btn ghost" data-roomsof="${esc(PX.leg)}">Change rooms</button></div>
      ${r.missing ? '<p class="warn">The floor plans haven\'t come from the Mac yet: they arrive with its next send after the code update.</p>' : ''}
      <div style="background:#fff;border-radius:8px;overflow:auto">${r.svg.replace('<svg ', '<svg style="width:100%;height:auto;display:block" ')}</div><p class="muted">${esc(r.file)} · ${r.w} × ${r.h}</p>`
      : '<p class="muted">No leg in this period has rooms yet. Give them out in Trip logistics, Rooms.</p>'}`;
  box.querySelectorAll('[data-rxp]').forEach(b => { b.onclick = () => { PX.ym = b.dataset.rxp; PX.leg = ''; renderPics(); }; });
  if (!ids.length) return;
  $('#rx_leg').onchange = e => { PX.leg = e.target.value; renderPics(); };
  $('#rx_one').onclick = () => fpSave([PX.leg]); $('#rx_all').onclick = () => fpSave(ids);
}
VIEWS.roompics = renderPics;

// ---------------------------------------------------------------- Packages: people who come together, on a leg or legs at once (packages.py)
const canPack = () => !!J('has_packages');
const packSay = (p, n) => { const size = p.people.length, here = size - ((Object.values(p.missing)[0] || []).length);
  return n === 1 ? (here === size ? 'all aboard' : here ? `${here} of ${size} aboard` : 'not aboard') : [p.whole && `whole on ${p.whole}`, p.part && `partly on ${p.part}`, p.none && `not on ${p.none}`].filter(Boolean).join(', ') + ` of ${n} legs`; };
const roomPlanPack = roomPlan;
roomPlan = function () {
  roomPlanPack(); if (!RLEG || !$('#rsync') || !canPack()) return;
  $('#rsync').insertAdjacentHTML('afterbegin', `<div style="margin-bottom:8px"><b>Packages:</b> ${J('packages_on', [RLEG]).map(p => { const gone = p.missing[RLEG] || [];
    return gone.length ? `<button class="chip sugchip" data-packgo="${esc(p.name)}" title="Adds ${esc(gone.join(', '))}">+ ${esc(p.name)}${p.part ? `: the other ${gone.length}` : ''}</button>` : `<span class="chip" title="${esc(p.people.join(', '))}">✓ ${esc(p.name)}</span>`; }).join('')}
    <button class="btn ghost" data-packs="${esc(RLEG)}">Packages…</button></div>`);
};
document.addEventListener('click', e => {
  const g = e.target.closest('[data-packgo]'); if (g) { g.disabled = true; edit('package_add', {name: g.dataset.packgo, legs: [RLEG]}); return; }
  const b = e.target.closest('[data-packs]'); if (b) openPackages(b.dataset.packs, !!b.dataset.whole);
});
function openPackages(leg, whole) {
  const S = {leg, sel: [leg], edit: null, name: '', people: [], said: ''};
  const trip = () => { const c = LEGS.find(l => l.id === S.leg); return c && c.trip ? LEGS.filter(l => l.trip === c.trip).map(l => l.id) : [S.leg]; }, live = () => J('live_legs', trip());
  if (whole) S.sel = live();
  const name = id => { const l = LEGS.find(x => x.id === id); return l ? `${legNo(id)} · ${l.date} · ${l.from} → ${l.to}` : legNo(id); };
  const form = () => `<div class="card" style="margin:8px 0"><label style="display:block">Name<input id="pk_n" value="${esc(S.name)}" placeholder="e.g. Spox team" autocomplete="off" style="display:block;width:100%;box-sizing:border-box"></label>
    <div style="margin:8px 0">${S.people.map((n, i) => `<span class="chip">${esc(n)}<button type="button" data-pkrm="${i}" aria-label="Remove ${esc(n)}">×</button></span>`).join('') || '<span class="muted">Nobody yet.</span>'}</div>
    <div class="row"><input id="pk_p" placeholder="Add somebody" autocomplete="off" style="flex:1"><button type="button" class="btn ghost" id="pk_pa">Add</button></div>
    <div class="row" style="margin-top:10px"><button type="button" class="btn" id="pk_s">Save</button><button type="button" class="btn ghost" id="pk_c">Cancel</button>${S.edit ? '<button type="button" class="btn ghost" id="pk_d">Delete the package</button>' : ''}</div></div>`;
  const run = async (op, args, said) => { if (await edit(op, args)) S.said = said || ''; draw(); };
  const draw = () => {
    const ids = trip(), n = S.sel.length, ps = J('packages_on', S.sel);
    $('#formbody').oninput = null;
    $('#formbody').innerHTML = `<h2>Packages</h2><label style="display:block">Leg${pickSel('id="pk_l" style="display:block;width:100%;box-sizing:border-box"', [...LEGS].reverse().map(l => [l.id, name(l.id)]), S.leg)}</label>
      ${ids.length > 1 ? `<div class="rv-l" style="margin:10px 0">${ids.map(i => `<button type="button" data-pkl="${esc(i)}" aria-pressed="${S.sel.includes(i)}">${esc(legNo(i))}</button>`).join('')}<button type="button" id="pk_w">Whole trip</button><button type="button" id="pk_r">From this leg on</button></div>` : ''}
      ${ps.map((p, i) => `<div class="ct-l"><div><b>${esc(p.name)}</b><small>${esc(p.people.join(', '))}</small>${n ? `<small class="${p.part ? 'warn' : ''}">${esc(packSay(p, n))}${Object.keys(p.missing).length && p.real.length ? ` · ${esc(p.real.join(' and '))} goes in the manifest` : ''}</small>` : ''}</div>
        <div class="row" style="flex:0 0 auto;gap:6px">${p.fill.length && n > 1 ? `<button type="button" class="btn ghost" data-pk="fill|${i}">Fill in on ${p.fill.length}</button>` : ''}${Object.keys(p.missing).length ? `<button type="button" class="btn" data-pk="add|${i}">${n === 1 && p.part ? 'Add the rest' : 'Add'}</button>` : ''}
        ${p.whole || p.part ? `<button type="button" class="btn ghost" data-pk="off|${i}">Take off</button>` : ''}<button type="button" class="btn ghost" data-pk="edit|${i}">Edit</button></div></div>${S.edit === p.name ? form() : ''}`).join('')}
      ${S.edit === '' ? form() : ''}<div class="row" style="margin-top:12px">${S.edit === null ? '<button type="button" class="btn ghost" id="pk_new">New package</button>' : ''}<button type="button" class="btn ghost" id="pk_x">Close</button></div>`;
    const sel = f => { S.sel = f; draw(); }, on = (id, f) => { if ($(id)) $(id).onclick = f; };
    $('#pk_l').onchange = e => { S.leg = e.target.value; sel([S.leg]); };
    document.querySelectorAll('[data-pkl]').forEach(b => { b.onclick = () => sel(ids.filter(i => S.sel.includes(i) !== (i === b.dataset.pkl))); });
    on('#pk_w', () => sel(live())); on('#pk_r', () => sel(live().filter(i => ids.indexOf(i) >= ids.indexOf(S.leg))));
    document.querySelectorAll('[data-pk]').forEach(b => { b.onclick = () => { const [a, i] = b.dataset.pk.split('|'), p = ps[+i]; b.disabled = true;
      if (a === 'edit') { Object.assign(S, {edit: p.name, name: p.name, people: [...p.people]}); draw(); }
      else run(a === 'off' ? 'package_off' : 'package_add', {name: p.name, legs: a === 'fill' ? p.fill : a === 'add' ? Object.keys(p.missing) : S.sel}); }; });
    on('#pk_new', () => { Object.assign(S, {edit: '', name: '', people: []}); draw(); }); on('#pk_x', () => $('#formdlg').close());
    if (S.edit === null) return;
    const plus = () => { const v = $('#pk_p').value.trim(); S.name = $('#pk_n').value; if (v && !S.people.includes(v)) S.people.push(v); draw(); $('#pk_p').focus(); };
    if (typeof quick === 'function') quick($('#pk_p'), () => TI.people);
    $('#pk_n').oninput = e => { S.name = e.target.value; }; on('#pk_pa', plus); on('#pk_c', () => { S.edit = null; draw(); });
    document.querySelectorAll('[data-pkrm]').forEach(b => { b.onclick = () => { S.people.splice(+b.dataset.pkrm, 1); draw(); }; });
    on('#pk_s', async () => { if (await edit('package_save', {name: S.name, people: S.people, old: S.edit})) S.edit = null; draw(); });
    on('#pk_d', async () => { if (confirm(`Delete the package ${S.edit}? Everybody stays on their legs.`) && await edit('package_delete', {name: S.edit})) S.edit = null; draw(); });
  };
  draw(); if (!$('#formdlg').open) $('#formdlg').showModal();
}
