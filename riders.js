/* Log Editor's Riders section (beside Log), 25 Dec 2026: who is on a leg, and onto other legs or another trip. The work and the board are the engine's
   (riders.py), in the owner's private repository and shared with the Mac; here is only the page. It shows once the Mac's code has riders.py. */
'use strict';
const RD = {leg: '', to: '', whole: false, names: [], legs: [], done: null};
let CANRIDE = null;
const canRiders = () => { if (CANRIDE === null && api) try { CANRIDE = !!J('has_riders'); } catch { return false; } return !!CANRIDE; };
document.head.insertAdjacentHTML('beforeend', `<style>
#v-riders{--rd-bg:var(--bg);--rd-row:42px;--rd-nm:170px;--rd-dir:column}body.desk #v-riders{--rd-bg:var(--plat);--rd-dir:row;--rd-row:30px;--rd-nm:260px;--rd-h:62vh}#v-riders .rd-b{margin:8px 0}
.rd-top{display:flex;align-items:center;gap:14px;flex-wrap:wrap}.rd-top .big{font-size:30px;font-weight:600;line-height:1}.rd-q{display:flex;gap:4px 14px;flex-wrap:wrap;align-items:center;margin:4px 0}
.rd-p{border-top:1px solid var(--line);padding:8px 0;display:flex;gap:8px;align-items:center;flex-wrap:wrap}.rd-p>div:first-child{flex:1 1 180px;min-width:0}.rd-p small{display:block;color:var(--ink2)}
</style>`);
const rdRun = async (op, args) => {
  const r = JSON.parse(more.apply(op, JSON.stringify(args)));
  if (r.error) { toast(r.error, true); return; }
  RD.done = r.records.length ? await record(r.records) : RD.done;
  if (r.note) toast(r.note);
  if ($('#rd_leg')) drawRiders();
};
function renderRiders() {
  const box = $('#v-riders');
  if (!canRiders()) { box.innerHTML = '<p class="muted">Riders comes with the next update on the Mac: apply it in Publish, Sync, Code updates, then press Send.</p>'; return; }
  drawRiders();
}
function drawRiders() {
  const box = $('#v-riders'), ids = LEGS.map(l => l.id), old = $('.rd-b', box), at = old && [old.scrollLeft, old.scrollTop], top = $('main').scrollTop;
  if (!ids.length) { box.innerHTML = '<p class="muted">No legs yet.</p>'; return; }
  if (!ids.includes(RD.leg)) RD.leg = (typeof fdRecent === 'function' && (fdRecent() || []).find(x => ids.includes(x))) || ids[ids.length - 1];
  const d = J('riders_page', JSON.stringify(RD)); RD.names = d.names; RD.legs = d.ticked;
  const r = d.rooms, go = (o) => { Object.assign(RD, o); drawRiders(); }, q = (k, w) => `<button type="button" class="lnk" data-rdq="${k}">${w}</button>`;
  const jump = v => { const own = J('trip_id', RD.leg); go({leg: v, ...(RD.to && RD.to !== own ? {} : {to: '', legs: []})}); };
  box.innerHTML = `<style>${d.css}</style>
    <div class="row" style="flex-wrap:nowrap;margin-bottom:10px"><button type="button" class="btn ghost" id="rd_prev" aria-label="The leg before"${d.prev ? '' : ' disabled'}>‹</button><div style="flex:1;min-width:0">${pickSel('id="rd_leg" aria-label="Whose riders?" style="width:100%"', [...LEGS].reverse().map(l => [l.id, `${legNo(l.id)} · ${l.date} · ${l.from} → ${l.to}`]), d.leg)}</div><button type="button" class="btn ghost" id="rd_next" aria-label="The next leg"${d.next ? '' : ' disabled'}>›</button></div>
    <div class="panel"><div class="rd-top"><span class="big">${esc(r.short === 'day' ? 'Day leg' : r.short)}</span><div>${esc(d.rooms_text)}${d.bar}<small class="${r.without ? 'warn' : 'muted'}">${esc(d.count)}</small></div><button type="button" class="btn ghost" data-roomsof="${esc(d.leg)}">Rooms</button></div></div>
    <div class="panel"><div class="row"><span class="muted">From</span><div class="seg" role="group" aria-label="Whose people"><button type="button" data-rdw="" aria-pressed="${!RD.whole}">${esc(d.no)}</button><button type="button" data-rdw="1" aria-pressed="${RD.whole}">its whole trip</button></div><span class="muted">to</span>
        <div style="flex:1;min-width:220px">${pickSel('id="rd_to" aria-label="Which trip do they go to?" style="width:100%"', d.groups.map(([i, w]) => [i, i === d.trip ? `${w} (the same trip)` : w]), d.to)}</div></div>
      <p class="muted">${esc(d.how)}</p>
      <div class="rd-q"><span class="muted">People:</span>${q('all', 'All')}${q('real', 'Passengers')}${q('virtual', 'Virtual')}${q('none', 'None')}</div>
      <div class="rd-q"><span class="muted">Legs:</span>${d.after.length ? q('next', 'Next leg') + q('rest', 'Rest of the trip') : ''}${q('trip', 'Whole trip')}${q('nolegs', 'None')}</div>
      <div id="rd_board">${d.board}</div>${d.away ? `<p class="muted">Ticked on other trips too: ${esc(d.away)}</p>` : ''}${d.clash ? `<p class="warn">${esc(d.clash)}</p>` : ''}
      <div class="row"><button type="button" class="btn" id="rd_go"${d.n ? '' : ' disabled'}>${esc(d.button)}</button>${d.off ? `<button type="button" class="btn ghost" id="rd_off">${esc(d.off)}</button>` : ''}${RD.done ? '<button type="button" class="btn ghost" id="rd_undo">Undo</button>' : ''}<button type="button" class="btn ghost" data-people="${esc(d.leg)}">Somebody who isn't here…</button></div></div>
    <div class="panel"><div class="row" style="justify-content:space-between"><h2 style="margin:0">Packages, on ${esc(d.on)}</h2><button type="button" class="btn ghost" data-packs="${esc(d.leg)}">Change the packages…</button></div>
      ${d.packages.map((p, i) => `<div class="rd-p"><div><b>${esc(p.name)}</b><small>${esc(p.people.join(', '))}</small><small class="${p.part ? 'warn' : ''}">${esc(p.say)}</small></div><div class="row" style="gap:6px">
        ${p.fill.length && d.pack_legs.length > 1 ? `<button type="button" class="btn ghost" data-rdp="fill|${i}">Fill in on ${p.fill.length}</button>` : ''}${Object.keys(p.missing).length ? `<button type="button" class="btn" data-rdp="add|${i}">${d.pack_legs.length === 1 && p.part ? 'Add the rest' : 'Add'}</button>` : ''}${p.whole || p.part ? `<button type="button" class="btn ghost" data-rdp="off|${i}">Take off</button>` : ''}</div></div>`).join('')}</div>`;
  const b = $('.rd-b', box); if (b && at) [b.scrollLeft, b.scrollTop] = at; $('main').scrollTop = top;
  $('#rd_prev').onclick = () => jump(d.prev); $('#rd_next').onclick = () => jump(d.next); $('#rd_leg').onchange = e => jump(e.target.value);
  $('#rd_to').onchange = e => go({to: e.target.value});
  if (typeof fdField === 'function') { fdField($('#rd_leg'), {kind: 'leg', title: 'Whose riders?', value: () => RD.leg, onPick: jump}); fdField($('#rd_to'), {kind: 'trip', title: 'Which trip do they go to?', empty: d.to_label, value: () => d.to, onPick: v => go({to: v})}); }
  box.querySelectorAll('[data-rdw]').forEach(x => { x.onclick = () => go({whole: !!x.dataset.rdw}); });
  const here = d.leg_ids, away = RD.legs.filter(i => !here.includes(i)), who = f => ({names: d.people.filter(f).map(p => p.name)}), legs = l => ({legs: [...away, ...l]});
  const Q = {all: () => who(() => true), real: () => who(p => p.kind === 'real'), virtual: () => who(p => p.kind === 'virtual'), none: () => who(() => false), next: () => legs(d.after.slice(0, 1)), rest: () => legs(d.after), trip: () => legs(d.live), nolegs: () => ({legs: []})};
  box.querySelectorAll('[data-rdq]').forEach(x => { x.onclick = () => go(Q[x.dataset.rdq]()); });
  const flip = (l, x) => l.includes(x) ? l.filter(y => y !== x) : [...l, x];
  $('#rd_board').onclick = e => {
    const x = e.target.closest('[data-rd]'); if (!x) return;
    const [what, a, leg] = x.dataset.rd.split('|');
    if (what === 'leg') return go({legs: flip(RD.legs, a)});
    const p = d.people[+a]; if (what === 'who') return go({names: flip(RD.names, p.name)});
    x.disabled = true; rdRun(p.cells[leg] ? 'riders_take' : 'riders_put', p.cells[leg] ? {names: [p.name], legs: [leg]} : {leg: RD.leg, names: [p.name], legs: [leg], whole: RD.whole});
  };
  $('#rd_go').onclick = e => { e.target.disabled = true; rdRun('riders_put', {leg: RD.leg, names: RD.names, legs: RD.legs, whole: RD.whole}); };
  if ($('#rd_off')) $('#rd_off').onclick = e => { e.target.disabled = true; rdRun('riders_take', {names: RD.names, legs: RD.legs}); };
  if ($('#rd_undo')) $('#rd_undo').onclick = async () => { const have = new Set(await dbKeys('queue')), paths = RD.done; RD.done = null;
    if (paths.every(x => have.has(x))) { for (const x of paths) await dbDel('queue', x); await refreshAll(); toast('Put back.'); } else toast('Already committed: do the opposite instead.', true);
    if ($('#rd_leg')) drawRiders(); };
  box.querySelectorAll('[data-rdp]').forEach(x => { x.onclick = () => { const [a, i] = x.dataset.rdp.split('|'), p = d.packages[+i]; x.disabled = true;
    rdRun(a === 'off' ? 'package_off' : 'package_add', {name: p.name, legs: a === 'fill' ? p.fill : a === 'add' ? Object.keys(p.missing) : d.pack_legs}); }; });
}
VIEWS.riders = renderRiders;
document.addEventListener('click', e => { const b = e.target.closest('[data-ridersof]'); if (!b) return; Object.assign(RD, {leg: b.dataset.ridersof, to: '', legs: []}); delete rendered.riders; show('riders'); });
const roomPlanRide = roomPlan;
roomPlan = function () { roomPlanRide(); if (RLEG && $('#rsync') && canRiders()) $('#rsync').insertAdjacentHTML('beforeend', `<div style="margin-top:8px"><button class="btn ghost" data-ridersof="${esc(RLEG)}">Riders: onto other legs…</button></div>`); };
