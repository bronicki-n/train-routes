/* Log Editor: "On the way" (a leg's stops, who gets on or off at them, two legs made one or one made two) and the master room plan, 26 Dec 2026. The panels, their
   looks and what a tap means are the engine's (onway.py, roomplan.py), in the owner's private repository and shared with the Mac; here are only the dialogs around
   them. Each is built once and a tap changes only the parts that differ. */
'use strict';
const WY = {leg: '', put: {}, done: null, line: Promise.resolve()}, MP = {put: {}, done: null, line: Promise.resolve(), d: null};
let CANWAY = null;
const canWay = k => { if (CANWAY === null && api) try { CANWAY = J('has_onway'); } catch { return false; } return !!(CANWAY && CANWAY[k]); };
// Only a Mac without merging.py couldn't read what is changed here. It used to be shut while any update at all waited, so every new one shut it again (27 Dec 2026)
const wyCan = () => !META.macHas || META.macHas.has('merging.py');
const wyShut = () => wyCan() ? '' : 'The Mac has to apply its waiting code updates first (Publish, Sync, Code updates): until then it couldn\'t read what is changed here.';
// Passengers as a leg's form writes them, for another leg: nobody who got off on the way (onward), and without where they got on
const wyPlain = s => s.split(';').map(x => x.trim().replace(/ \((?:from|to) [^()]+\)$/, '')).filter(Boolean).join('; ');
const wyOnward = s => wyPlain(s.split(';').filter(x => !/\((?:from .+ )?to [^()]+\)\s*$/.test(x)).join(';'));
document.head.insertAdjacentHTML('beforeend', `<style>
#wydlg,#mpdlg{padding:0;width:min(780px,100vw);max-height:94dvh}#mpdlg{width:min(1280px,100vw);height:94dvh}#wydlg[open],#mpdlg[open]{display:flex;flex-direction:column}
.wy-t{display:flex;gap:8px;align-items:center;padding:12px 14px 8px;flex:none}.wy-t h2{margin:0;flex:1;min-width:0;font-size:17px}.wy-b{overflow:auto;padding:0 14px 16px;overscroll-behavior:contain;flex:1;min-height:0}
#wydlg{--ow-in:var(--bg);--ow-bg:var(--plat);--ow-h:40px;--ow-max:46dvh}#mpdlg{--mp-ph:190px;--mp-cp:5px 9px;--mp-pw:150px;--mp-rw:150px;--mp-x:34px}body.desk #wydlg{--ow-h:30px}body.desk #mpdlg{--mp-ph:150px;--mp-cp:4px 9px;--mp-pw:205px;--mp-rw:205px;--mp-x:24px}
.mp-top{position:sticky;top:0;background:var(--plat);z-index:3;padding-bottom:6px}#mpdlg button:disabled,#wydlg button:disabled{opacity:.45}.mp-go{display:flex;flex-wrap:wrap;gap:8px;margin:6px 0}
@media (max-width:640px){#wydlg,#mpdlg{max-width:100vw;width:100vw;height:100dvh;max-height:100dvh;border-radius:0;margin:0;border:0}}
</style>`);
document.body.insertAdjacentHTML('beforeend', `<dialog id="wydlg" aria-label="On the way"><style id="wy_css"></style><div class="wy-t"><h2 id="wy_title"></h2><button class="btn ghost" id="wy_undo">Undo</button><button class="btn ghost" id="wy_close">Close</button></div><div class="wy-b rd-in" id="wy_body"></div></dialog>
  <dialog id="mpdlg" aria-label="Master room plan"><style id="mp_css"></style><div class="wy-t"><h2>Master room plan</h2><button class="btn ghost" id="mp_undo">Undo</button><button class="btn ghost" id="mp_close">Close</button></div>
    <div class="wy-b"><div id="mp_trip"></div><div class="mp-go"><button class="btn" id="mp_go"></button><button class="btn ghost" id="mp_keep">Save the plan only</button></div><p class="muted" id="mp_sum" style="height:58px;overflow:auto;margin:4px 0"></p>
      <div class="rd-q"><b>For these overnight legs</b><button type="button" class="lnk" data-mpt="legs|all">All</button><button type="button" class="lnk" data-mpt="legs|none">None</button></div><div id="mp_legs" class="mp rd-in"></div>
      <div class="mp-top"><div class="rd-q" style="margin-top:12px"><b id="mp_left"></b><button type="button" class="lnk" data-mpt="fill">Fill in the rest</button><button type="button" class="lnk" data-mpt="clear">Empty the plan</button></div><div id="mp_people" class="mp rd-in"></div><p class="warn" id="mp_said" style="height:38px;overflow:auto;margin:4px 0 0"></p></div>
      <div id="mp_rooms" class="mp rd-in"></div><p class="muted" id="mp_how"></p></div></dialog>`);
const wySet = (put, pre, id, h) => { if (put[id] === h) return; put[id] = h; $(`#${pre}_${id}`).innerHTML = h; };
const wyJs = js => { if (!window.__rdOn || !window.__owOn) (0, eval)(js); };
async function wyUndo(S) {
  const have = new Set(await dbKeys('queue')), paths = S.done; S.done = null;
  if (paths && paths.every(x => have.has(x))) { for (const x of paths) await dbDel('queue', x); await refreshAll(); toast('Put back.'); } else toast('Already committed: do the opposite instead.', true);
}
// A leg the engine made (a split) gets its number from the Mac or GitHub, as any new leg: until then it goes by a name of this device's own
function wyNewIds(records) {
  const made = records.filter(r => r.file === 'train_log' && r.kind === 'add').map(r => r.row.leg_id).filter(i => /^[A-Z]\w*\d$/.test(i)); if (!made.length) return records;
  let t = JSON.stringify(records); made.forEach((id, n) => { t = t.split(id).join(`${settings().device}-${Math.floor(Date.now() / 1000) + n}`); }); return JSON.parse(t);
}
const wyDo = (S, op, args, after) => { S.line = S.line.then(() => new Promise(ok => requestAnimationFrame(() => setTimeout(async () => {
  try { const r = JSON.parse(more.apply(op, JSON.stringify(args))); if (r.error) toast(r.error, true); else { if (r.records.length) { const recs = wyNewIds(r.records), p = record(recs); actNamed(recs, r.note); S.done = await p; } if (r.note) toast(r.note); } after(!r.error); }
  catch (e) { toast(String(e.message || e), true); after(false); } finally { ok(); } }, 0)))); };

// ---------------------------------------------------------------- On the way
function wyDraw() {
  let d = J('onway_page', WY.leg, wyShut());
  if (!d) { $('#wydlg').close(); return; }
  wyJs(d.js); wySet(WY.put, 'wy', 'css', d.css); wySet(WY.put, 'wy', 'title', esc(d.title)); wySet(WY.put, 'wy', 'body', d.html); $('#wy_undo').disabled = !WY.done;
}
function openWay(id) { Object.assign(WY, {leg: id, was: id, done: null}); WY.put.body = null; wyDraw(); if (!$('#wydlg').open) $('#wydlg').showModal(); $('#wy_body').scrollTop = 0; }
$('#wy_body').addEventListener('rd', e => { const what = e.detail; wyDo(WY, 'onway', {leg: WY.leg, what}, ok => { if (ok) WY.leg = J('onway_leg') || WY.leg; WY.put.body = null; wyDraw(); }); });
$('#wy_undo').onclick = async () => { await wyUndo(WY); if (!LEGS.some(l => l.id === WY.leg)) WY.leg = WY.was; WY.put.body = null; wyDraw(); };
$('#wy_close').onclick = () => $('#wydlg').close();
$('#wydlg').addEventListener('close', () => { if ((localStorage.getItem('lite.view') || '') === 'legs' && legShown() && LEGS.some(l => l.id === WY.leg)) openLeg(WY.leg); if (typeof RD !== 'undefined' && $('#rd_board') && !$('#v-riders').hidden) drawRiders(); });
async function wayNew() {            // a leg was added: one leg with the one before or after, when they are one train. Returns the leg they are, if so
  if (!wyCan() || !canWay('way') || !J('can_merge_new')) return '';
  const r = JSON.parse(more.apply('merge_new', '{}')); if (r.error || !r.records.length) return '';
  await record(r.records); toast(r.note); return J('onway_leg');
}

// ---------------------------------------------------------------- the master room plan
function mpDraw(change = {}) {
  const d = MP.d = J('room_plan_page', JSON.stringify(change)), set = (id, h) => wySet(MP.put, 'mp', id, h);
  wyJs2(d.js); set('css', d.css); set('how', esc(d.how)); set('sum', esc(d.sum)); set('said', esc(d.said)); set('go', esc(d.go)); set('legs', d.legs); set('people', d.people); set('rooms', d.rooms);
  set('left', esc(d.left ? `People: ${d.left} without a room in the plan` : 'People: everybody has a room in the plan'));
  $('#mp_go').disabled = !d.some; $('#mp_keep').disabled = !d.any || d.kept; $('#mp_undo').disabled = !MP.done;
  const h = pickSel('id="mp_s" aria-label="Which trip?" style="width:100%"', d.groups.map(([i, w]) => [i, w]), d.trip);
  if (MP.put.trip !== h) { set('trip', h); const s = $('#mp_s'), go = v => mpDraw({leg: (d.groups.find(g => g[0] === v) || [])[2] || ''}); s.onchange = () => go(s.value); if (typeof fdField === 'function') fdField(s, {kind: 'trip', title: 'Which trip?', empty: d.label, value: () => MP.d.trip, onPick: go}); }
}
const wyJs2 = js => { if (!window.__rdOn) (0, eval)(js); };
function openMaster(leg) { MP.done = null; mpDraw({leg}); if (!$('#mpdlg').open) $('#mpdlg').showModal(); }
for (const id of ['legs', 'people', 'rooms']) $('#mp_' + id).addEventListener('rd', e => mpDraw({tap: e.detail}));
document.querySelectorAll('[data-mpt]').forEach(b => { b.onclick = () => mpDraw({tap: b.dataset.mpt}); });
$('#mp_go').onclick = () => { $('#mp_go').disabled = true; wyDo(MP, 'room_plan', {}, () => mpDraw()); };
$('#mp_keep').onclick = () => { $('#mp_keep').disabled = true; wyDo(MP, 'room_plan_keep', {}, () => mpDraw()); };
$('#mp_undo').onclick = async () => { await wyUndo(MP); mpDraw(); };
$('#mp_close').onclick = () => $('#mpdlg').close();
document.addEventListener('click', e => { const w = e.target.closest('[data-wayof]'), m = e.target.closest('[data-master]'); if (w) openWay(w.dataset.wayof); if (m) openMaster(m.dataset.master); });
const roomPlanWay = roomPlan;
roomPlan = function () { roomPlanWay(); const b = $('#rclear'); if (RLEG && b && canWay('plan')) b.insertAdjacentHTML('beforebegin', `<button class="btn ghost" data-master="${esc(RLEG)}">Master room plan…</button>`); };
