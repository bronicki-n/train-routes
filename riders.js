/* Log Editor's Riders section (beside Log), 25 Dec 2026: people and packages onto a trip, a tap each. The work, the board, the chips and what a tap means are the
   engine's (riders.py), in the owner's private repository and shared with the Mac; here is only the page around them. What stays on the page is built once and a tap
   changes only the parts that differ (`set`), so nothing jumps. */
'use strict';
const RD = {done: null, put: {}, d: null};
let CANRIDE = null;
const canRiders = () => { if (CANRIDE === null && api) try { CANRIDE = !!J('has_riders'); } catch { return false; } return !!CANRIDE; };
document.head.insertAdjacentHTML('beforeend', `<style>
#v-riders{--rd-bg:var(--bg);--rd-row:42px;--rd-nm:212px;--rd-do:34px;--rd-dir:column;--rd-cp:8px 13px;--rd-ch:178px;--rd-sh:46px;--rd-bw:90px;--rd-sg:31px}body.desk #v-riders{--rd-bg:var(--plat);--rd-dir:row;--rd-row:30px;--rd-nm:290px;--rd-do:26px;--rd-h:64vh;--rd-cp:5px 12px;--rd-ch:112px;--rd-sh:34px;--rd-bw:150px;--rd-sg:25px}#v-riders .rd-b{margin:8px 0}
.rd-q{display:flex;gap:4px 14px;flex-wrap:wrap;align-items:center;margin:4px 0}#v-riders button:disabled{opacity:.45}
.rd-src{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin:8px 0}.rd-src>div{min-width:0}#rd_q{width:100%;box-sizing:border-box}
</style>`);
function renderRiders() {
  const box = $('#v-riders');
  if (canRiders()) { drawRiders(); return; }
  box.innerHTML = '<p class="muted">Riders needs the newest Log Studio code: open Log Editor once with a connection.</p>';
}
const rdSoon = f => requestAnimationFrame(() => setTimeout(f, 0));                 // what was tapped shows first, then the work
let rdLine = Promise.resolve();                                                    // taps are worked off one after another, however fast they come
function rdTap(what) {
  if (/^(leg|whole|from|clear)\b/.test(what)) { rdLine = rdLine.then(() => drawRiders({tap: what})); return; }
  rdLine = rdLine.then(() => new Promise(ok => rdSoon(async () => {
    try {
      const r = JSON.parse(more.apply('riders', JSON.stringify({what})));
      if (r.error) toast(r.error, true); else { if (r.records.length) RD.done = await record(r.records); if (r.note) toast(r.note); }
      RD.put.board = RD.put.chips = null;                                          // the square or name tapped changed ahead of the log: show how it is
      if ($('#rd_board')) drawRiders();
    } catch (e) { toast(String(e.message || e), true); } finally { ok(); }
  })));
}
function rdBuild(box) {
  const l = (k, w) => `<button type="button" class="lnk" data-rdt="${k}">${w}</button>`;
  RD.put = {};
  box.innerHTML = `<style id="rd_css"></style>
    <div class="row" style="flex-wrap:nowrap;margin-bottom:10px"><button type="button" class="btn ghost" id="rd_prev" aria-label="The trip before">‹</button><div id="rd_tripbox" style="flex:1;min-width:0"></div><button type="button" class="btn ghost" id="rd_next" aria-label="The next trip">›</button></div>
    <div class="panel"><div class="row" style="justify-content:space-between"><h2 style="margin:0" id="rd_where"></h2><button type="button" class="btn ghost" id="rd_undo">Undo</button></div>
      <div class="rd-q">${l('whole', 'Whole trip')}<button type="button" class="lnk" data-rdt="from" id="rd_from"></button></div>
      <input id="rd_q" type="search" placeholder="Add somebody, or a package" autocomplete="off" autocapitalize="words" enterkeyhint="done">
      <div class="rd-src"><div id="rd_srct"></div><div id="rd_srcl"></div></div>
      <p class="muted" id="rd_of" style="margin:4px 0"></p><div id="rd_chips" class="rd-chips rd-in"></div>
      <div class="rd-q" style="margin-top:8px"><button type="button" class="lnk" id="rd_packs">Make or change a package…</button></div></div>
    <div class="panel"><div id="rd_strip"></div><div id="rd_board" class="rd-b rd-in"></div>
      <div class="rd-q"><span class="muted" id="rd_hand"></span>${l('hand|next', 'the next leg')}${l('hand|rest', 'the rest of the trip')}${l('hand|trip', 'the whole trip')}</div>
      <p class="muted" id="rd_how"></p><div class="row"><button type="button" class="btn ghost" id="rd_toroom">Rooms on this leg</button><button type="button" class="btn ghost" id="rd_way">On the way: who gets on or off…</button></div></div>`;
  box.addEventListener('rd', e => rdTap(e.detail), true);
  $('#rd_prev').onclick = () => drawRiders({leg: RD.d.prev}); $('#rd_next').onclick = () => drawRiders({leg: RD.d.next}); $('#rd_undo').onclick = rdUndo;
  box.querySelectorAll('[data-rdt]').forEach(b => { b.onclick = () => rdTap(b.dataset.rdt); });
  let t = 0; const q = $('#rd_q'), look = () => { clearTimeout(t); if (q.value !== RD.d.q) drawRiders({q: q.value, src: ''}); };
  q.oninput = () => { clearTimeout(t); t = setTimeout(look, 130); };
  q.onkeydown = e => { if (e.key !== 'Enter') return; e.preventDefault(); look(); if (q.value.trim() && RD.d.first) rdTap(RD.d.first); };
}
async function rdUndo() {
  const have = new Set(await dbKeys('queue')), paths = RD.done; RD.done = null;
  if (paths && paths.every(x => have.has(x))) { for (const x of paths) await dbDel('queue', x); await refreshAll(); toast('Put back.'); } else toast('Already committed: do the opposite instead.', true);
  if ($('#rd_board')) drawRiders({undone: true});
}
function drawRiders(change = {}) {
  const box = $('#v-riders'), ids = LEGS.map(l => l.id);
  if (!ids.length) { box.innerHTML = '<p class="muted">No legs yet.</p>'; return; }
  if (!RD.d && !change.leg) change = {...change, leg: (typeof fdRecent === 'function' && (fdRecent() || []).find(x => ids.includes(x))) || ids[ids.length - 1]};
  if (!$('#rd_board')) rdBuild(box);
  const d = RD.d = J('riders_page', JSON.stringify(change));
  if (!window.__rdOn) (0, eval)(d.js);
  if (change.leg || change.tap === 'clear') $('#rd_q').value = '';
  const set = (id, h) => { if (RD.put[id] === h) return false; RD.put[id] = h; $('#rd_' + id).innerHTML = h; return true; }, able = (id, on) => { $('#rd_' + id).disabled = !on; };
  const pick = (id, kind, title, empty, opts, value, go) => {
    if (!set(id, pickSel(`id="rd_s_${id}" aria-label="${esc(title)}" style="width:100%"`, opts, value))) return;
    const s = $('#rd_s_' + id); s.onchange = () => go(s.value); if (typeof fdField === 'function') fdField(s, {kind, title, empty, value: () => value, onPick: go}); };
  const first = v => (d.groups.find(g => g[0] === v) || [])[2] || v;
  set('css', d.css); set('how', esc(d.how)); able('prev', d.prev); able('next', d.next); able('undo', RD.done);
  pick('tripbox', 'trip', 'Which trip?', d.label, d.groups.map(([i, w]) => [i, w]), d.trip, v => drawRiders({leg: first(v)}));
  pick('srct', 'trip', 'Whose people?', 'From another trip', [['', 'From another trip'], ...d.groups.map(([i, w]) => [i, w])], d.src_trip, v => drawRiders({src: v}));
  pick('srcl', 'leg', 'Whose people?', 'From another leg', [['', 'From another leg'], ...[...LEGS].reverse().map(l => [l.id, `${legNo(l.id)} · ${l.date} · ${l.from} → ${l.to}`])], d.src_leg, v => drawRiders({src: v}));
  set('where', `Add to ${esc(d.where)}`); set('from', `From ${esc(d.no)} on`); set('of', esc(d.from ? `On ${d.from}, and not here yet:` : 'Tap to add, tap again to take back. V: virtual.'));
  if (set('chips', d.chips) && (change.q !== undefined || change.src !== undefined || change.leg)) $('#rd_chips').scrollTop = 0;
  set('strip', d.strip); set('hand', `Put everybody on ${esc(d.no)} on:`);
  $('#rd_toroom').dataset.roomsof = d.leg; $('#rd_way').dataset.wayof = d.leg; $('#rd_way').hidden = !canWay('way'); $('#rd_packs').dataset.packs = d.leg;
  const t = k => $(`#v-riders [data-rdt="${k}"]`); t('whole').disabled = !d.ticked; t('hand|next').disabled = !d.after; t('hand|rest').disabled = d.after < 2; t('hand|trip').disabled = !d.many;
  set('board', d.board);
}
VIEWS.riders = () => renderRiders();
document.addEventListener('click', e => { const b = e.target.closest('[data-ridersof]'); if (!b) return; show('riders'); drawRiders({leg: b.dataset.ridersof}); });
const roomPlanRide = roomPlan;
roomPlan = function () { roomPlanRide(); if (RLEG && $('#rsync') && canRiders()) $('#rsync').insertAdjacentHTML('beforeend', `<div style="margin-top:8px"><button class="btn ghost" data-ridersof="${esc(RLEG)}">Riders: add people to this trip…</button></div>`); };
