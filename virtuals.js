/* Log Editor: virtual people with their miles, and making them real on many legs at once (owner, 27 Dec 2026). Who they are and what changes is the
   engine's (virtuals.py, in the owner's private repository, shared with the Mac); here are only the panel and the lines on the People page.
   The panel is built once and changed in place: the list, the legs and the button each keep their own room. */
'use strict';
const VP = {rows: [], on: new Set(), one: '', off: new Set(), legs: [], done: null, line: Promise.resolve(), top: 0};
document.head.insertAdjacentHTML('beforeend', `<style>
#vpdlg{width:min(720px,96vw);height:min(820px,94dvh);max-height:94dvh;padding:0;border:1px solid var(--line);border-radius:14px;background:var(--plat);color:inherit;overflow:hidden}#vpdlg[open]{display:flex!important;flex-direction:column;padding:0!important}
#vpdlg .vp-in,#rndlg .vp-in{padding:0 14px;flex:none}#vp_q{width:100%}#vp_list{flex:1;min-height:0;overflow:auto;overscroll-behavior:contain;margin:8px 14px 0;border-top:1px solid var(--line)}
#vp_legs{flex:none;height:30dvh;overflow:auto;overscroll-behavior:contain;margin:0 14px;border-top:1px solid var(--line);padding:6px 0}#vp_foot{flex:none;padding:8px 14px calc(12px + env(safe-area-inset-bottom));border-top:1px solid var(--line)}#vp_foot{display:flex;gap:8px}#vp_go{flex:1}#vp_rn{flex:none}#rndlg{width:min(520px,94vw);padding:0 0 14px;border:1px solid var(--line);border-radius:14px;background:var(--plat);color:inherit}#rn_n,#rn_go{width:100%}#rn_w{min-height:66px;margin:10px 0}#rndlg button:disabled{opacity:.45}#cmsg{background:none;border:0;color:inherit;font:inherit;text-align:left;text-decoration:underline;text-underline-offset:3px;padding:8px 0;cursor:pointer}#vpdlg button:disabled{opacity:.45}
.vp-r{display:flex;gap:10px;align-items:center;min-height:44px;padding:4px 2px;border-bottom:1px solid var(--line);cursor:pointer}body.desk .vp-r{min-height:34px}.vp-r input{width:20px;height:20px;min-height:0;flex:none}.vp-r .t{flex:1;min-width:0}.vp-r small{display:block;color:var(--ink2)}.vp-r b.n{white-space:nowrap;font-variant-numeric:tabular-nums}
@media (max-width:640px){#vpdlg{max-width:100vw;width:100vw;height:100dvh;max-height:100dvh;border-radius:0;margin:0;border:0}}
</style>`);
document.body.insertAdjacentHTML('beforeend', `<dialog id="vpdlg" aria-label="Virtual people"><div class="wy-t"><h2>Virtual people</h2><button class="btn ghost" id="vp_undo">Undo</button><button class="btn ghost" id="vp_close">Close</button></div>
  <div class="vp-in"><p class="muted" id="vp_about" style="margin:0 0 8px"></p><input id="vp_q" type="search" placeholder="Find a name" aria-label="Find a name"></div>
  <div id="vp_list"></div><div id="vp_legs"></div><div id="vp_foot"><button class="btn ghost" id="vp_rn">Rename…</button><button class="btn" id="vp_go"></button></div></dialog>
<dialog id="rndlg" aria-label="Rename"><div class="wy-t"><h2 id="rn_t"></h2><button class="btn ghost" id="rn_undo">Undo</button><button class="btn ghost" id="rn_close">Close</button></div>
  <div class="vp-in"><input id="rn_n" autocomplete="off" autocapitalize="words" spellcheck="false" aria-label="New name"><p id="rn_w"></p><p class="muted">Changes it everywhere at once: passenger lists, threads' participants, virtual people, rooms, packages and the family tree. Text you wrote stays as it is, and a picture goes by its file's name.</p><button class="btn" id="rn_go">Rename</button></div></dialog>`);
const vpData = () => (more && more.virtual_rows ? J('virtual_rows') : null);
const vpMap = () => { const d = vpData(); return new Map((d ? d.rows : []).map(r => [r.name, r])); };
const vpLegs = n => manyR(n, 'leg');
function vpCount() { return VP.one ? VP.legs.length - VP.off.size : VP.rows.filter(r => VP.on.has(r.name)).reduce((a, r) => a + r.legs, 0); }
function vpWord() {
  const n = vpCount(), who = [...VP.on];
  $('#vp_go').textContent = !who.length || !n ? 'Make real' : `Make ${who.length === 1 ? who[0] : who.length + ' people'} real on ${vpLegs(n)}`; $('#vp_go').disabled = !who.length || !n; $('#vp_undo').disabled = !VP.done; $('#vp_rn').disabled = who.length !== 1;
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
document.addEventListener('click', e => { const b = e.target.closest('[data-virtuals]'); if (b) openVirtuals(b.dataset.virtuals); const r = e.target.closest('[data-rename]'); if (r) openRename(r.dataset.rename); });

// ---------------------------------------------------------------- a name changed everywhere, real or virtual (owner, 27 Dec 2026)
const RN = {old: '', done: null, line: Promise.resolve(), t: 0};
const canRename = () => !!(more && more.rename_check && J('rename_check', '', ''));
function rnWord() {
  const v = $('#rn_n').value, c = J('rename_check', RN.old, v), w = $('#rn_w'), on = [c.legs && `real on ${vpLegs(c.legs)}`, c.virtual && `virtual on ${vpLegs(c.virtual)}`, c.threads && `in ${manyR(c.threads, 'thread')}`].filter(Boolean).join(', ');
  w.className = c.both.length ? 'warn' : ''; $('#rn_go').disabled = !!c.why; $('#rn_go').textContent = c.exists && !c.why ? `Make them one: ${c.new}` : 'Rename';
  w.textContent = c.why === 'That is the name now.' || c.why === 'Type the new name.' ? `${RN.old}: ${on || 'on no leg'}.` : c.why || (c.both.length ? `${c.new} is somebody already, and both are aboard ${c.both.length > 6 ? `${c.both.length} legs (${c.both.slice(0, 5).join(', ')}…)` : c.both.join(', ')}. They become one person there, so those legs lose somebody, and may show one person in two rooms.`
    : c.exists ? `${c.new} is somebody already. The two become one person.` : `${on.replace(/^./, x => x.toUpperCase())}.`);
}
function openRename(name) { if (!canRename()) { toast('This needs the newest Log Studio code: open Log Editor once with a connection.', true); return; } rnSet(name); RN.done = null; $('#rn_undo').disabled = true; if (!$('#rndlg').open) $('#rndlg').showModal(); $('#rn_n').focus(); }
function rnSet(name) { RN.old = name; $('#rn_t').textContent = `Rename ${name}`; $('#rn_n').value = name; rnWord(); }
function rnAfter(from, to) {                                  // whatever was showing them goes on under the new name
  if (VP.on.delete(from)) VP.on.add(to); if (localStorage.getItem('lite.person') === from) localStorage.setItem('lite.person', to);
  if ($('#vpdlg').open) vpFill(); if (viewNow() === 'people' && $('#personview') && $('#personview').childElementCount) personView(to); rnSet(to);
}
$('#rn_n').oninput = () => { clearTimeout(RN.t); $('#rn_go').disabled = true; RN.t = setTimeout(rnWord, 250); }; $('#rn_n').onkeydown = e => { if (e.key === 'Enter' && !$('#rn_go').disabled) $('#rn_go').click(); }; $('#rn_close').onclick = () => $('#rndlg').close();
$('#rn_go').onclick = () => { const from = RN.old, to = J('rename_check', from, $('#rn_n').value).new; $('#rn_go').disabled = true; $('#rn_go').textContent = 'Working…'; wyDo(RN, 'rename_person', {old: from, new: to}, ok => { if (ok) { RN.back = [to, from]; $('#rn_undo').disabled = false; rnAfter(from, to); } else rnWord(); }); };
$('#rn_undo').onclick = async () => { $('#rn_undo').disabled = true; await wyUndo(RN); if (RN.back) rnAfter(...(J('rename_check', RN.back[1], '').legs + J('rename_check', RN.back[1], '').virtual ? RN.back : [RN.old, RN.old])); };
$('#vp_rn').onclick = () => openRename([...VP.on][0]);

// ---------------------------------------------------------------- the People page: a button, and a virtual person's own miles and legs
const vpButton = () => { const m = vpMap(); return m.size ? `<button class="btn ghost" data-virtuals="">Virtual people (${m.size})…</button>` : ''; };
function rnButton(name) { const box = $('#personview'), h = box && box.querySelector('h2'); if (h && !box.querySelector('[data-rename]') && canRename()) h.insertAdjacentHTML('beforeend', ` <button class="lnk" style="font-size:14px;font-weight:400;margin-left:8px" data-rename="${esc(name)}">Rename…</button>`); }
function vpPerson(name) {
  rnButton(name);
  const r = vpMap().get(name), box = $('#personview'); if (!r || !box || box.querySelector('#vp_me')) return;
  const legs = J('virtual_legs', name), h = `<div class="panel" id="vp_me"><div class="row" style="justify-content:space-between;align-items:center"><div><b>Virtual: ${num(r.miles)} mi on ${vpLegs(r.legs)}</b></div><button class="btn ghost" data-virtuals="${esc(name)}">Make real…</button></div>
    <details style="margin-top:8px"><summary>Legs (${legs.length})</summary>${table(['Leg', 'Date', 'Route', 'Miles'], legs.map(l => [legLink(l.id), esc(l.date), `${esc(l.from)} → ${esc(l.to)}${l.part ? `<div class="muted">${esc(l.part)}</div>` : ''}`, num(l.miles)]), [3])}</details></div>`;
  const bar = box.querySelector('.bar'); if (bar) bar.insertAdjacentHTML('afterend', h); else box.insertAdjacentHTML('afterbegin', h);
}
const vpTouchWas = touchPerson; touchPerson = function (n) { vpTouchWas(n); vpPerson(n); };
const vpDeskWas = deskPerson; deskPerson = function (n) { vpDeskWas(n); vpPerson(n); };
