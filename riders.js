/* Log Editor's Riders section (beside Log), 25 Dec 2026: who is on a leg, and onto other legs or another trip. The work and the board are the engine's
   (riders.py), in the owner's private repository and shared with the Mac; here is only the page. It shows once the Mac's code has riders.py. */
'use strict';
const RD = {leg: '', to: '', whole: false, names: [], legs: [], done: null, rows: [], at: '', put: {}};
let CANRIDE = null;
const canRiders = () => { if (CANRIDE === null && api) try { CANRIDE = !!J('has_riders'); } catch { return false; } return !!CANRIDE; };
document.head.insertAdjacentHTML('beforeend', `<style>
#v-riders{--rd-bg:var(--bg);--rd-row:42px;--rd-nm:170px;--rd-dir:column}body.desk #v-riders{--rd-bg:var(--plat);--rd-dir:row;--rd-row:30px;--rd-nm:260px;--rd-h:62vh}#v-riders .rd-b{margin:8px 0}
.rd-top{display:flex;align-items:center;gap:14px;flex-wrap:wrap}.rd-top .big{font-size:30px;font-weight:600;line-height:1}.rd-q{display:flex;gap:4px 14px;flex-wrap:wrap;align-items:center;margin:4px 0}
.rd-do #rd_go{flex:1 1 100%}body.desk .rd-do #rd_go{flex:none}#v-riders button:disabled{opacity:.45}.rd-p{border-top:1px solid var(--line);padding:8px 0;display:flex;gap:8px;align-items:center;flex-wrap:wrap}.rd-p>div:first-child{flex:1 1 180px;min-width:0}.rd-p small{display:block;color:var(--ink2)}
</style>`);
const rdRun = async (op, args) => {
  const r = JSON.parse(more.apply(op, JSON.stringify(args)));
  if (r.error) toast(r.error, true);
  else { if (r.records.length) RD.done = await record(r.records); if (r.note) toast(r.note); }
  RD.put.board = null;                                             // the square clicked changed ahead of the log: draw the board as it is
  if ($('#rd_board')) drawRiders();
};
function renderRiders() {
  const box = $('#v-riders');
  if (!canRiders()) { box.innerHTML = '<p class="muted">Riders comes with the next update on the Mac: apply it in Publish, Sync, Code updates, then press Send.</p>'; return; }
  drawRiders();
}
/* What stays on the page is built once; a click changes only the parts that differ, so nothing jumps and the board keeps its place (owner, 25 Dec 2026). */
function rdBuild(box) {
  const q = (k, w) => `<button type="button" class="lnk" data-rdq="${k}">${w}</button>`;
  RD.put = {};
  box.innerHTML = `<style id="rd_css"></style>
    <div class="row" style="flex-wrap:nowrap;margin-bottom:10px"><button type="button" class="btn ghost" id="rd_prev" aria-label="The leg before">‹</button><div id="rd_legbox" style="flex:1;min-width:0"></div><button type="button" class="btn ghost" id="rd_next" aria-label="The next leg">›</button></div>
    <div class="panel"><div class="rd-top"><span class="big" id="rd_pct"></span><div id="rd_rooms"></div><button type="button" class="btn ghost" id="rd_toroom">Rooms</button></div></div>
    <div class="panel"><div class="row"><span class="muted">From</span><div class="seg" role="group" aria-label="Whose people"><button type="button" data-rdw="">this leg</button><button type="button" data-rdw="1">its whole trip</button></div><span class="muted">to</span><div id="rd_tobox" style="flex:1;min-width:220px"></div></div>
      <p class="muted" id="rd_how"></p>
      <div class="rd-q"><span class="muted">People:</span>${q('all', 'All')}${q('real', 'Passengers')}${q('virtual', 'Virtual')}${q('none', 'None')}</div>
      <div class="rd-q"><span class="muted">Legs:</span>${q('next', 'Next leg')}${q('rest', 'Rest of the trip')}${q('trip', 'Whole trip')}${q('nolegs', 'None')}</div>
      <div id="rd_board" class="rd-b"></div>
      <div class="row rd-do"><button type="button" class="btn" id="rd_go"></button><button type="button" class="btn ghost" id="rd_off"></button><button type="button" class="btn ghost" id="rd_undo">Undo</button><button type="button" class="btn ghost" id="rd_else">Somebody who isn't here…</button></div><div id="rd_notes"></div></div>
    <div class="panel"><div class="row" style="justify-content:space-between"><h2 style="margin:0" id="rd_on"></h2><button type="button" class="btn ghost" id="rd_packs">Change the packages…</button></div><div id="rd_pl"></div></div>`;
  const go = o => { Object.assign(RD, o); drawRiders(); }, flip = (l, x) => l.includes(x) ? l.filter(y => y !== x) : [...l, x];
  const who = f => ({names: RD.d.people.filter(f).map(p => p.name)}), legs = l => ({legs: [...RD.legs.filter(i => !RD.d.leg_ids.includes(i)), ...l]});
  const Q = {all: () => who(() => true), real: () => who(p => p.kind === 'real'), virtual: () => who(p => p.kind === 'virtual'), none: () => who(() => false), next: () => legs(RD.d.after.slice(0, 1)), rest: () => legs(RD.d.after), trip: () => legs(RD.d.live), nolegs: () => ({legs: []})};
  const soon = f => requestAnimationFrame(() => setTimeout(f, 0));                 // what was clicked shows first, then the work
  const put = (names, ls) => rdRun('riders_put', {leg: RD.leg, names, legs: ls, whole: RD.whole, rows: RD.rows});
  box.onclick = e => {
    const b = e.target.closest('button'); if (!b || b.disabled) return;
    if (b.id === 'rd_prev') rdJump(RD.d.prev); else if (b.id === 'rd_next') rdJump(RD.d.next);
    else if (b.dataset.rdw !== undefined) go({whole: !!b.dataset.rdw}); else if (b.dataset.rdq) go(Q[b.dataset.rdq]());
    else if (b.id === 'rd_go') { b.disabled = true; soon(() => put(RD.names, RD.legs)); }
    else if (b.id === 'rd_off') { b.disabled = true; soon(() => rdRun('riders_take', {names: RD.names, legs: RD.legs})); }
    else if (b.id === 'rd_undo') rdUndo();
    else if (b.dataset.rdp) { const [a, i] = b.dataset.rdp.split('|'), p = RD.d.packages[+i], on = RD.d.pack_legs; b.disabled = true; RD.put.pl = null;
      soon(() => rdRun(a === 'off' ? 'package_off' : 'package_add', {name: p.name, legs: a === 'fill' ? p.fill : a === 'add' ? Object.keys(p.missing) : on})); }
    else if (b.dataset.rd) {
      const [what, a, leg] = b.dataset.rd.split('|'); if (what === 'leg') return go({legs: flip(RD.legs, a)});
      const p = RD.d.people[+a]; if (what === 'who') return go({names: flip(RD.names, p.name)});
      const on = !!p.cells[leg]; b.className = on ? 'c' : 'c ' + p.kind; b.textContent = on ? '' : p.kind === 'real' ? '●' : 'V';
      soon(() => on ? rdRun('riders_take', {names: [p.name], legs: [leg]}) : put([p.name], [leg]));
    }
  };
}
function rdJump(v) { const own = J('trip_id', RD.leg); Object.assign(RD, {leg: v, ...(RD.to && RD.to !== own ? {} : {to: '', legs: []})}); drawRiders(); }
async function rdUndo() {
  const have = new Set(await dbKeys('queue')), paths = RD.done; RD.done = null;
  if (paths && paths.every(x => have.has(x))) { for (const x of paths) await dbDel('queue', x); await refreshAll(); toast('Put back.'); } else toast('Already committed: do the opposite instead.', true);
  if ($('#rd_board')) drawRiders();
}
function drawRiders() {
  const box = $('#v-riders'), ids = LEGS.map(l => l.id);
  if (!ids.length) { box.innerHTML = '<p class="muted">No legs yet.</p>'; return; }
  if (!ids.includes(RD.leg)) RD.leg = (typeof fdRecent === 'function' && (fdRecent() || []).find(x => ids.includes(x))) || ids[ids.length - 1];
  if (!$('#rd_board')) rdBuild(box);
  const at = `${RD.leg}|${RD.whole}`; if (RD.at !== at) { RD.at = at; RD.rows = []; }
  const d = RD.d = J('riders_page', JSON.stringify({leg: RD.leg, to: RD.to, whole: RD.whole, names: RD.names, legs: RD.legs, rows: RD.rows})), r = d.rooms;
  RD.names = d.names; RD.legs = d.ticked; RD.rows = d.people.map(p => [p.name, p.kind]);
  const set = (id, h) => { if (RD.put[id] === h) return false; RD.put[id] = h; $('#rd_' + id).innerHTML = h; return true; }, able = (id, on) => { $('#rd_' + id).disabled = !on; };
  set('css', d.css); set('how', esc(d.how)); able('prev', d.prev); able('next', d.next);
  const field = typeof fdField === 'function';
  if (set('legbox', pickSel('id="rd_leg" aria-label="Whose riders?" style="width:100%"', [...LEGS].reverse().map(l => [l.id, `${legNo(l.id)} · ${l.date} · ${l.from} → ${l.to}`]), d.leg))) {
    $('#rd_leg').onchange = e => rdJump(e.target.value); if (field) fdField($('#rd_leg'), {kind: 'leg', title: 'Whose riders?', value: () => RD.leg, onPick: rdJump}); }
  if (set('tobox', pickSel('id="rd_to" aria-label="Which trip do they go to?" style="width:100%"', d.groups.map(([i, w]) => [i, i === d.trip ? `${w} (the same trip)` : w]), d.to))) {
    const to = v => { RD.to = v; drawRiders(); }; $('#rd_to').onchange = e => to(e.target.value); if (field) fdField($('#rd_to'), {kind: 'trip', title: 'Which trip do they go to?', empty: d.to_label, value: () => RD.d.to, onPick: to}); }
  set('pct', esc(r.short === 'day' ? 'Day leg' : r.short)); set('rooms', `${esc(d.rooms_text)}${d.bar}<small class="${r.without ? 'warn' : 'muted'}">${esc(d.count)}</small>`); $('#rd_toroom').dataset.roomsof = d.leg; $('#rd_else').dataset.people = d.leg; $('#rd_packs').dataset.packs = d.leg;
  box.querySelectorAll('[data-rdw]').forEach(x => x.setAttribute('aria-pressed', !!x.dataset.rdw === RD.whole)); box.querySelectorAll('[data-rdq=next],[data-rdq=rest]').forEach(x => { x.disabled = !d.after.length; });
  set('board', d.board.slice(d.board.indexOf('<table'), d.board.lastIndexOf('</table>') + 8));                   // the box around it stays, with its scrolling
  set('go', esc(d.button)); able('go', d.n); set('off', esc(d.off || 'Take off')); able('off', d.off); able('undo', RD.done);
  set('notes', `${d.away ? `<p class="muted">Ticked on other trips too: ${esc(d.away)}</p>` : ''}${d.clash ? `<p class="warn">${esc(d.clash)}</p>` : ''}`); set('on', `Packages, on ${esc(d.on)}`);
  set('pl', d.packages.map((p, i) => `<div class="rd-p"><div><b>${esc(p.name)}</b><small>${esc(p.people.join(', '))}</small><small class="${p.part ? 'warn' : ''}">${esc(p.say)}</small></div><div class="row" style="gap:6px">
    ${p.fill.length && d.pack_legs.length > 1 ? `<button type="button" class="btn ghost" data-rdp="fill|${i}">Fill in on ${p.fill.length}</button>` : ''}${Object.keys(p.missing).length ? `<button type="button" class="btn" data-rdp="add|${i}">${d.pack_legs.length === 1 && p.part ? 'Add the rest' : 'Add'}</button>` : ''}${p.whole || p.part ? `<button type="button" class="btn ghost" data-rdp="off|${i}">Take off</button>` : ''}</div></div>`).join(''));
}
VIEWS.riders = renderRiders;
document.addEventListener('click', e => { const b = e.target.closest('[data-ridersof]'); if (!b) return; Object.assign(RD, {leg: b.dataset.ridersof, to: '', legs: []}); delete rendered.riders; show('riders'); });
const roomPlanRide = roomPlan;
roomPlan = function () { roomPlanRide(); if (RLEG && $('#rsync') && canRiders()) $('#rsync').insertAdjacentHTML('beforeend', `<div style="margin-top:8px"><button class="btn ghost" data-ridersof="${esc(RLEG)}">Riders: onto other legs…</button></div>`); };
