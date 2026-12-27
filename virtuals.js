/* Log Editor: virtual people with their miles, and making them real on many legs at once (owner, 27 Dec 2026). Who they are and what changes is the
   engine's (virtuals.py, in the owner's private repository, shared with the Mac); here are only the panel and the lines on the People page.
   The panel is built once and changed in place: the list, the legs and the button each keep their own room. */
'use strict';
const VP = {rows: [], on: new Set(), one: '', off: new Set(), legs: [], done: null, line: Promise.resolve(), top: 0};
document.head.insertAdjacentHTML('beforeend', `<style>
#vpdlg{width:min(720px,96vw);height:min(820px,94dvh);max-height:94dvh;padding:0;border:1px solid var(--line);border-radius:14px;background:var(--plat);color:inherit;overflow:hidden}#vpdlg[open]{display:flex!important;flex-direction:column;padding:0!important}
#vpdlg .vp-in{padding:0 14px;flex:none}#vp_q{width:100%}#vp_list{flex:1;min-height:0;overflow:auto;overscroll-behavior:contain;margin:8px 14px 0;border-top:1px solid var(--line)}
#vp_legs{flex:none;height:30dvh;overflow:auto;overscroll-behavior:contain;margin:0 14px;border-top:1px solid var(--line);padding:6px 0}#vp_foot{flex:none;padding:8px 14px calc(12px + env(safe-area-inset-bottom));border-top:1px solid var(--line)}#vp_go{width:100%}#vpdlg button:disabled{opacity:.45}
.vp-r{display:flex;gap:10px;align-items:center;min-height:44px;padding:4px 2px;border-bottom:1px solid var(--line);cursor:pointer}body.desk .vp-r{min-height:34px}.vp-r input{width:20px;height:20px;min-height:0;flex:none}.vp-r .t{flex:1;min-width:0}.vp-r small{display:block;color:var(--ink2)}.vp-r b.n{white-space:nowrap;font-variant-numeric:tabular-nums}
@media (max-width:640px){#vpdlg{max-width:100vw;width:100vw;height:100dvh;max-height:100dvh;border-radius:0;margin:0;border:0}}
</style>`);
document.body.insertAdjacentHTML('beforeend', `<dialog id="vpdlg" aria-label="Virtual people"><div class="wy-t"><h2>Virtual people</h2><button class="btn ghost" id="vp_undo">Undo</button><button class="btn ghost" id="vp_close">Close</button></div>
  <div class="vp-in"><p class="muted" id="vp_about" style="margin:0 0 8px"></p><input id="vp_q" type="search" placeholder="Find a name" aria-label="Find a name"></div>
  <div id="vp_list"></div><div id="vp_legs"></div><div id="vp_foot"><button class="btn" id="vp_go"></button></div></dialog>`);
const vpData = () => (more && more.virtual_rows ? J('virtual_rows') : null);
const vpMap = () => { const d = vpData(); return new Map((d ? d.rows : []).map(r => [r.name, r])); };
const vpLegs = n => manyR(n, 'leg');
function vpCount() { return VP.one ? VP.legs.length - VP.off.size : VP.rows.filter(r => VP.on.has(r.name)).reduce((a, r) => a + r.legs, 0); }
function vpWord() {
  const n = vpCount(), who = [...VP.on];
  $('#vp_go').textContent = !who.length || !n ? 'Make real' : `Make ${who.length === 1 ? who[0] : who.length + ' people'} real on ${vpLegs(n)}`; $('#vp_go').disabled = !who.length || !n; $('#vp_undo').disabled = !VP.done;
}
function vpPane() {
  const one = VP.on.size === 1 ? [...VP.on][0] : '';
  if (one !== VP.one || !one) {
    VP.one = one; VP.off = new Set(); VP.legs = one ? J('virtual_legs', one) : []; $('#vp_legs').scrollTop = 0;
    $('#vp_legs').innerHTML = one ? VP.legs.map(l => `<label class="vp-r"><input type="checkbox" data-vpl="${esc(l.id)}" checked><span class="t">${esc(l.no)} · ${esc(l.date)}<small>${esc(l.from)} → ${esc(l.to)}${l.part ? `, ${esc(l.part)}` : ''}</small></span><b class="n">${num(l.miles)} mi</b></label>`).join('')
      : `<p class="muted">${VP.on.size ? 'All the legs of each. Tick one person alone to choose the legs.' : 'Tick somebody to see their legs.'}</p>`;
  }
  vpWord();
}
function vpFill() {
  const d = vpData() || {rows: [], about: ''}; VP.rows = d.rows; $('#vp_about').textContent = d.about; VP.on = new Set([...VP.on].filter(n => d.rows.some(r => r.name === n)));
  const top = $('#vp_list').scrollTop;
  $('#vp_list').innerHTML = d.rows.map(r => `<label class="vp-r" data-n="${esc(r.name.toLowerCase())}"><input type="checkbox" data-vp="${esc(r.name)}" ${VP.on.has(r.name) ? 'checked' : ''}><span class="t">${esc(r.name)}<small>${vpLegs(r.legs)}${r.rooms ? `, ${manyR(r.rooms, 'room')}` : ''}${r.real ? ` · real on ${r.real} more` : ''}</small></span><b class="n">${num(r.miles)} mi</b></label>`).join('') || '<p class="muted">Nobody is virtual.</p>';
  $('#vp_list').scrollTop = top; vpFind(); VP.one = ''; vpPane();
}
function vpFind() { const q = $('#vp_q').value.trim().toLowerCase(); for (const r of $('#vp_list').children) if (r.dataset.n != null) r.hidden = !!q && !r.dataset.n.includes(q) && !r.querySelector('input').checked; }
function openVirtuals(name = '') {
  if (!vpData()) { toast('This needs the newest Log Studio code: open Log Editor once with a connection.', true); return; }
  VP.on = new Set(name ? [name] : []); VP.done = null; $('#vp_q').value = ''; $('#vpdlg').showModal(); vpFill();
  const x = name && $(`#vp_list [data-vp="${CSS.escape(name)}"]`); $('#vp_list').scrollTop = x ? x.closest('.vp-r').offsetTop - $('#vp_list').offsetTop : 0; document.activeElement.blur();
}
$('#vp_q').oninput = vpFind; $('#vp_close').onclick = () => $('#vpdlg').close();
$('#vp_list').onchange = e => { const n = e.target.dataset.vp; if (n == null) return; VP.on[e.target.checked ? 'add' : 'delete'](n); vpPane(); };
$('#vp_legs').onchange = e => { const l = e.target.dataset.vpl; if (l == null) return; VP.off[e.target.checked ? 'delete' : 'add'](l); vpWord(); };
$('#vp_go').onclick = () => {
  const who = {}; for (const n of VP.on) who[n] = VP.one ? VP.legs.map(l => l.id).filter(i => !VP.off.has(i)) : null;
  $('#vp_go').disabled = true; $('#vp_go').textContent = 'Working…'; wyDo(VP, 'make_real', {who}, ok => { if (ok) VP.on = new Set(); vpFill(); });
};
$('#vp_undo').onclick = async () => { $('#vp_undo').disabled = true; await wyUndo(VP); vpFill(); };
document.addEventListener('click', e => { const b = e.target.closest('[data-virtuals]'); if (b) openVirtuals(b.dataset.virtuals); });

// ---------------------------------------------------------------- the People page: a button, and a virtual person's own miles and legs
const vpButton = () => { const m = vpMap(); return m.size ? `<button class="btn ghost" data-virtuals="">Virtual people (${m.size})…</button>` : ''; };
function vpPerson(name) {
  const r = vpMap().get(name), box = $('#personview'); if (!r || !box || box.querySelector('#vp_me')) return;
  const legs = J('virtual_legs', name), h = `<div class="panel" id="vp_me"><div class="row" style="justify-content:space-between;align-items:center"><div><b>Virtual: ${num(r.miles)} mi on ${vpLegs(r.legs)}</b></div><button class="btn ghost" data-virtuals="${esc(name)}">Make real…</button></div>
    <details style="margin-top:8px"><summary>Legs (${legs.length})</summary>${table(['Leg', 'Date', 'Route', 'Miles'], legs.map(l => [legLink(l.id), esc(l.date), `${esc(l.from)} → ${esc(l.to)}${l.part ? `<div class="muted">${esc(l.part)}</div>` : ''}`, num(l.miles)]), [3])}</details></div>`;
  const bar = box.querySelector('.bar'); if (bar) bar.insertAdjacentHTML('afterend', h); else box.insertAdjacentHTML('afterbegin', h);
}
const vpTouchWas = touchPerson; touchPerson = function (n) { vpTouchWas(n); vpPerson(n); };
const vpDeskWas = deskPerson; deskPerson = function (n) { vpDeskWas(n); vpPerson(n); };
