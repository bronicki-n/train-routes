/* Log Editor, the Touch layout (23 Dec 2026): Log Helper's way of showing things, for editing. A list with its details
   beside it, or on a page of their own on a phone; Back; and the Touch versions of Home, Legs, Threads, Trips, People,
   Cars, Waypoints and the Navigator's results. Loaded last; draws what lite_api.py and lite_more.py work out. The first
   part (panes, Back) serves the Desktop layout too. Holds no log data and no Log Studio code. */
'use strict';

// ---------------------------------------------------------------- lists and their details; where Back goes
const narrow = () => innerWidth < 600, viewNow = () => localStorage.getItem('lite.view') || 'home', secOf = v => $('#v-' + v);
const TRAIL = [], LISTAT = {};                  // the tabs jumped from; where each list was scrolled to
const paneOpen = v => !isDesk() && secOf(v) && secOf(v).classList.contains('open');
const tabName = v => { const x = SUPER.flatMap(g => g.subs).find(y => y[0] === v); return x ? x[1] : ''; };
function paneBar() {                            // the Back line takes the tabs' place while details are on their own page
  const v = viewNow(), on = narrow() && paneOpen(v), from = TRAIL.length && TRAIL[TRAIL.length - 1].to === v ? TRAIL[TRAIL.length - 1].from : v;
  $('#backbar').hidden = !on; $('#back').textContent = '‹ ' + tabName(from);
}
function openPane(v, same) {
  const s = secOf(v); if (!s) return; const was = s.classList.contains('open'), M = $('main');
  if (narrow() && !isDesk() && !was) LISTAT[v] = M.scrollTop;
  s.classList.add('open'); paneBar(); if (api) drawNav(viewNow());
  if (narrow() && !isDesk() && v === viewNow() && !(same && was)) M.scrollTop = 0;
  const p = s.querySelector('.split>:last-child,.legsplit>:last-child'); if (p && !same) p.scrollTop = 0;
}
function closePane() {
  const v = viewNow(), s = secOf(v); if (!s || !s.classList.contains('open')) return;
  s.classList.remove('open'); paneBar(); drawNav(v); if (narrow() && !isDesk()) $('main').scrollTop = LISTAT[v] || 0;
}
function jumpTo(v) { const from = viewNow(); if (from !== v) { TRAIL.push({from, to: v}); if (TRAIL.length > 20) TRAIL.shift(); } show(v); }
function goBack() {                             // what Back does; false when there is nothing to go back to
  const v = viewNow(), t = TRAIL[TRAIL.length - 1];
  if (t && t.to === v) { TRAIL.pop(); secOf(v).classList.remove('open'); show(t.from); return true; }
  if (narrow() && paneOpen(v)) { closePane(); return true; }
  return false;
}
$('#back').onclick = goBack;
for (const v of ['legs', 'rooms', 'flags', 'trips', 'pv', 'people', 'waypoints', 'threads']) secOf(v).classList.add('two');
document.addEventListener('click', e => {       // a list Lite already had: picking from it opens its details
  const b = e.target.closest('.split .pick'); if (b && !isDesk()) openPane(viewNow());
  if (e.target.closest('#tabs button,#subtabs button')) TRAIL.length = 0;
  const t = e.target.closest('#tabs [aria-selected=true]'); if (t && narrow() && paneOpen(viewNow())) closePane();
}, true);
addEventListener('resize', () => { if (api) { paneBar(); drawNav(viewNow()); } });
/* Large text on the phone: the section names shrink just enough to stay apart */
const navWas = drawNav;
drawNav = function (v) {
  navWas(v); const n = $('#tabs'); n.style.fontSize = ''; if (n.hidden) return; let k = 1; const r = document.createRange();
  for (const b of n.children) { const t = [...b.childNodes].find(x => x.nodeType === 3); if (!t) continue; r.selectNodeContents(t); const w = r.getBoundingClientRect().width; if (w > b.clientWidth - 5) k = Math.min(k, (b.clientWidth - 5) / w); }
  if (k < 1) { const px = parseFloat(getComputedStyle(n).fontSize); n.style.fontSize = '10px'; const real = parseFloat(getComputedStyle(n).fontSize) || 10; n.style.fontSize = px * k * 10 / real + 'px'; }
};
/* Android's Back (the app's shim asks LogLite.back): a dialog first, then the details, then the tab before */
if (window.LogLite) {
  const dialogs = LogLite.back, seen = []; const showWas = show;
  show = function (v) { const was = viewNow(); showWas(v); const now = viewNow(); if (was !== now && !show.quiet) { seen.push(was); if (seen.length > 20) seen.shift(); } };
  LogLite.back = () => {
    if (document.querySelector('dialog[open]')) return dialogs();
    show.quiet = true; try { if (goBack()) return 'closed'; while (seen.length && seen[seen.length - 1] === viewNow()) seen.pop(); if (seen.length) { show(seen.pop()); return 'tab'; } } finally { show.quiet = false; }
    return 'leave';
  };
}
/* The Android app up to 1.1 put its own styles on the header and tabs: this page has them right by itself */
addEventListener('DOMContentLoaded', () => { for (const s of document.querySelectorAll('style')) if (s.textContent.includes('nav.scrolls.end')) s.remove(); });

// ---------------------------------------------------------------- pictures the Mac sent: portraits and consists
const PICS = new Map();
function pic(path) {
  if (!PICS.has(path)) PICS.set(path, dbGet('files', 'snapshot/' + path).then(r => r ? URL.createObjectURL(new Blob([r.data], {type: path.endsWith('.png') ? 'image/png' : 'image/jpeg'})) : '').catch(() => ''));
  return PICS.get(path);
}
let FACES = null; const faces = () => FACES ||= dbGet('files', 'snapshot/portraits/index.json').then(r => r ? dec(r) : {}).catch(() => ({}));
const initials = n => n.replace(/["“”].*?["“”]/g, '').split(/\s+/).map(w => w[0] || '').filter(c => /\p{L}/u.test(c)).slice(0, 2).join('');
const face = (n, big = '') => `<span class="face ${big}" data-face="${esc(n)}" aria-hidden="true">${esc(initials(n))}</span>`;
const consistPic = code => code ? `<img class="carpic" data-pic="consists/${esc(code)}.png" alt="" hidden>` : '';
async function pictures(root) {
  const f = root.querySelector('[data-face]') ? await faces() : {};
  for (const e of root.querySelectorAll('[data-face]')) { const file = f[e.dataset.face]; if (!file) continue; const u = await pic('portraits/' + file); if (!u || !e.isConnected) continue; const i = document.createElement('img'); i.className = e.className; i.src = u; i.alt = ''; e.replaceWith(i); }
  for (const e of root.querySelectorAll('[data-pic]')) { const u = await pic(e.dataset.pic); if (u) { e.src = u; e.hidden = false; } else e.remove(); }
}

// ---------------------------------------------------------------- small parts
const touchOr = (v, f) => { const was = VIEWS[v]; VIEWS[v] = () => (isDesk() ? was() : f()); };
const kvs = rows => `<div class="kv">${rows.filter(r => r[1]).map(([k, v]) => `<div>${k}</div><div>${v}</div>`).join('')}</div>`;
const legItem = l => `<button class="item" data-leg="${esc(l.id)}"><span class="t"><b>${esc(l.from)} → ${esc(l.to)}</b><span class="s">${esc(legNo(l.id))} · ${esc(l.date)} · ${esc(l.service)}</span></span><span class="r">${esc(l.dep || '')}${l.dep ? '<br>' : ''}<span class="s">${esc(l.miles || '')} mi</span></span></button>`;
const whoChips = names => names.length ? `<div class="chips">${names.map(n => `<button data-person="${esc(n)}">${esc(n)}</button>`).join('')}</div>` : '<p class="s2">Nobody.</p>';
const search = (id, hint, val = '') => `<div class="bar"><input id="${id}" type="search" placeholder="${hint}" aria-label="${hint}" value="${esc(val)}" autocomplete="off"></div>`;
const manyOf = (n, one, more = one + 's') => `${num(n)} ${n === 1 ? one : more}`;
const mark = (box, sel) => box.querySelectorAll('[aria-current]').forEach(x => x.setAttribute('aria-current', x.matches(sel)));
/* A long list, a screenful at a time as it scrolls */
function rowsIn(box, rows, html, n = 40, after) {
  if (box._io) box._io.disconnect(); let i = 0; box.innerHTML = rows.length ? '' : '<div class="empty">Nothing matches.</div>'; if (!rows.length) return;
  const end = document.createElement('div'); box.append(end);
  const add = () => { const t = document.createElement('template'); t.innerHTML = rows.slice(i, i + n).map(html).join(''); end.before(t.content); i += n; if (after) after(box); if (i >= rows.length && box._io) box._io.disconnect(); };
  box._io = new IntersectionObserver(e => { if (e.some(x => x.isIntersecting)) add(); }, {root: $('main'), rootMargin: '700px'}); add(); if (i < rows.length) box._io.observe(end);
}
const typing = (id, f) => { let t = 0; $(id).oninput = () => { clearTimeout(t); t = setTimeout(f, 90); }; };
const drawMap = (id, f) => setTimeout(() => { const e = $(id); if (e) { try { e.innerHTML = f(); } catch (err) { console.error(err); e.innerHTML = '<p class="muted" style="padding:10px">No map for this.</p>'; } } }, 30);
const mapBox = id => `<div class="map" id="${id}"><p class="muted" style="padding:10px">Drawing the map…</p></div>`;

// ---------------------------------------------------------------- Home
touchOr('home', () => {
  const d = JSON.parse(api.home()), k = d.kpis, t = d.todo || {}, lt = d.latest_trip, ll = d.latest_leg && LEGS.find(l => l.id === d.latest_leg.id), cell = (l, v) => `<div class="tile"><div class="l">${l}</div><div class="v">${v}</div></div>`;
  const todo = [['problems', t.problems, manyOf(t.problems || 0, 'problem') + ' in the log', 'Fix or accept'], ['rooms', t.unroomed, manyOf(t.unroomed || 0, 'overnight leg') + ' without rooms', `of ${num(t.overnight)}`], ['changes', PENDING.length, manyOf(PENDING.length, 'change') + ' not taken in yet', 'Sync']].filter(x => x[1]);
  $('#v-home').innerHTML = `<div class="bar"><button class="btn" id="h_new" style="flex:1">New leg</button><button class="btn ghost" data-go="legs">Legs</button><button class="btn ghost" data-go="rooms">Rooms</button><button class="btn ghost" data-go="map">Map</button></div>
    ${todo.length ? `<h3>To do</h3>${todo.map(([v, , a, b]) => `<button class="item" data-go="${v}"><span class="t">${a}</span><span class="r s">${b} ›</span></button>`).join('')}` : ''}
    ${ll ? `<h3>Latest leg</h3>${legItem(ll)}` : ''}
    ${lt ? `<h3>Latest trip</h3><button class="item" data-go="trips"><span class="t"><b>${esc(lt.label)}</b><span class="s">${esc(lt.first)} – ${esc(lt.last)} · ${manyOf(lt.legs, 'leg')}<br>${esc(lt.people)}</span></span><span class="r">${num(lt.miles)} mi</span></button>` : ''}
    <h3>The cars now</h3>${(d.fleet || []).map(c => `<button class="item" data-go="cars"><span class="t"><b>${esc(c.name)}</b><span class="s">${esc(c.where)}${c.since ? ', since ' + esc(c.since) : ''}</span></span><span class="r s">${num(c.miles)} mi</span></button>`).join('')}
    <h3>The log so far${d.story_today ? `, story date ${esc(new Date(d.story_today + 'T12:00').toLocaleDateString([], {dateStyle: 'medium'}))}` : ''}</h3>
    <div class="tiles four">${cell('Miles', num(k.miles))}${cell('Legs', num(k.legs))}${cell('Trips', num(k.trips))}${cell('Hours', num(k.hours))}${cell('Nights', num(k.nights))}${cell('Spend', money(k.spend))}${cell('Threads', num(k.threads))}${cell('People', num(k.people))}</div>
    <h3>Most miles aboard</h3>${(d.board || []).map(r => `<button class="item" data-person="${esc(r.name)}">${face(r.name)}<span class="t"><b>${esc(r.name)}</b><span class="s">${manyOf(r.legs, 'leg')}</span></span><span class="r">${num(r.miles)} mi</span></button>`).join('')}`;
  $('#h_new').onclick = () => $('#newleg').click(); pictures($('#v-home'));
});
document.addEventListener('click', e => { const b = e.target.closest('[data-go]'); if (b) jumpTo(b.dataset.go); });

// ---------------------------------------------------------------- a leg
function touchLeg(id) {
  const d = JSON.parse(api.leg(id)), L = d.leg, c = d.cost || {}, row = LEGS.find(l => l.id === id) || {}, i = LEGS.indexOf(row), rough = JSON.parse(api.leg_form(id)), names = (d.parts ? wyPlain(rough.people || '') : rough.people || '').split(';').map(x => x.trim()).filter(Boolean), partly = names.filter(n => (d.parts || {})[n]), code = row.cars || '';
  const act = (a, t, x = '') => `<button class="btn ghost" data-act="${a}" data-id="${esc(id)}" ${x}>${t}</button>`, st = d.new ? '<span class="badge new">not taken in yet</span>' : d.pending ? '<span class="badge pend">changed, not taken in yet</span>' : '';
  const end = (n, t, hold) => `<tr><td>${esc(n)}</td><td class="n">${esc(t)}${hold ? `<br><span class="s2">train ${esc(hold)}</span>` : ''}</td></tr>`;
  $('#legbody').innerHTML = `<h2 class="ttl">${esc(d.from)} → ${esc(d.to)}</h2><p class="s" style="margin:2px 0 10px">${esc(legNo(id))} · ${esc(L.date)} · ${esc(L.service)}${st}</p>
    <div class="row"><button class="btn" data-act="edit" data-id="${esc(id)}" style="flex:1;min-width:110px">Edit</button>${act('room', '+ Room')}${act('thread', '+ Thread')}${act('studio', `Studio${d.timing_n ? ` (${d.timing_n})` : ''}`)}</div>
    <table style="margin-top:10px"><tbody>${end(d.from, d.dep, rough.o_hold)}${(L.via || '').split(';').filter(x => x.trim()).map(x => `<tr><td colspan="2" class="s">via ${esc(x.trim())}</td></tr>`).join('')}${end(d.to, d.arr, rough.d_hold)}</tbody></table>
    ${kvs([['Miles', esc(L.miles)], ['Time', esc(L.duration)], ['Trip', d.trip ? `<a href="#" data-gotrip="${esc(d.trip.id)}">${esc(d.trip.name || d.trip.id)}</a>` : ''], ['Cost', c.cost != null ? money(c.cost) + (c.reason ? ', ' + esc(c.reason) : '') : ''], ['Billed as', esc(c.basis || '')], ['Assembled', L.asm_date && L.asm_date !== L.date ? esc(L.asm_date) : ''], ['Steering', L.map_via ? `<span class="code">${esc(L.map_via).replace(/;\s*/g, '<br>')}</span>` : ''], ['Notes', esc(L.footnotes)], ['Hidden', L.hidden ? 'yes, left out of posts' : ''], ['Number before', wasNo(id, L.l_old && L.l_old !== id ? L.l_old : '') ? esc(wasNo(id, L.l_old)) : '']])}
    <h3>Consist: ${esc(L.consist || code)}${L.consist ? '' : ' (not recorded)'}</h3>${consistPic(code)}${canBulk() ? `<div class="row" style="margin-top:8px"><button class="btn ghost" data-bulk="${esc(id)}">Cars on several legs…</button></div>` : ''}<div id="legpower"></div>
    <h3>Aboard: ${names.length || 'nobody'}</h3>${names.length ? whoChips(names) : ''}${partly.length ? `<p class="s" style="margin:6px 0 0">${partly.map(n => `${esc(n)} ${esc(d.parts[n])}`).join('<br>')}</p>` : ''}${canWay('way') ? `<div class="row" style="margin-top:8px"><button class="btn ghost" data-wayof="${esc(id)}">On the way: stops, combine, split…</button></div>` : ''}${canPeople() ? `<div class="row" style="margin-top:8px"><button class="btn ghost" data-people="${esc(id)}">People on several legs…</button>${canSync() ? `<button class="btn ghost" data-vsync="${esc(id)}">Sync virtual people…</button>` : ''}${canPack() ? `<button class="btn ghost" data-packs="${esc(id)}">Packages…</button>` : ''}</div>` : ''}
    ${d.rooms.length ? `<h3>Rooms</h3>${d.rooms.map(r => `<button class="item" data-act="room" data-id="${esc(id)}" data-car="${esc(r.car)}" data-room="${esc(r.room)}"><span class="code" style="width:42px">${esc(r.car)} ${esc(r.room)}</span><span class="t">${esc(r.people)}${r.note ? `<br><span class="s">${esc(r.note)}</span>` : ''}</span><span class="r s">Edit</span></button>`).join('')}<div class="row" style="margin-top:8px"><button class="btn ghost" data-roomsof="${esc(id)}">All its rooms</button></div>` : ''}
    ${d.threads.length ? `<h3>Threads</h3>${d.threads.map(t => `<button class="item" data-thr="${esc(t.id)}"><span class="t">${esc(t.title || t.id)}<br><span class="s">${esc([t.people, t.status].filter(Boolean).join(' · '))}</span></span><span class="r s">›</span></button>`).join('')}` : ''}
    <h3>Map</h3>${mapBox('legmap')}
    <div class="row" style="margin-top:12px">${i > 0 ? `<button class="btn ghost" data-leg="${esc(LEGS[i - 1].id)}">‹ ${esc(legNo(LEGS[i - 1].id))}</button>` : ''}${i + 1 < LEGS.length ? `<button class="btn ghost" data-leg="${esc(LEGS[i + 1].id)}">${esc(legNo(LEGS[i + 1].id))} ›</button>` : ''}<span style="flex:1"></span><button class="btn ghost" data-lx="sand" data-lid="${esc(id)}">To the Sandbox</button>${act('header', 'Consist header')}${act('delete', 'Delete', 'style="color:var(--red)"')}</div>`;
  LEGDLG = d; drawPower(id); pictures($('#legbody'));
  drawMap('#legmap', () => api.map_svg('leg:' + id, ['flag', 'operator', 'sun', 'parts'].includes(MAPST.mode) ? MAPST.mode : 'owner', id, !!MAPST.arrows));
}
document.addEventListener('click', e => {
  const t = e.target.closest('[data-gotrip]'), h = e.target.closest('[data-thr]'), r = e.target.closest('[data-roomsof]');
  if (t) { e.preventDefault(); localStorage.setItem('lite.trip', t.dataset.gotrip); delete rendered.trips; jumpTo('trips'); openPane('trips'); }
  if (h) { TH.id = h.dataset.thr; delete rendered.threads; jumpTo('threads'); if (!isDesk()) openPane('threads'); }
  if (r) { const id = r.dataset.roomsof, p = JSON.parse(api.room_periods()).find(x => JSON.parse(api.room_legs(x.key)).some(l => l.id === id)); if (p) localStorage.setItem('lite.rperiod', p.key); RLEG = id; localStorage.setItem('lite.rleg', id); delete rendered.rooms; jumpTo('rooms'); openPane('rooms'); }
});

// ---------------------------------------------------------------- Threads
const TH = {id: '', q: ''};
touchOr('threads', () => {
  const all = JSON.parse(api.threads_list()), st = localStorage.getItem('lite.tstatus') || 'all', key = t => (t.date || '').slice(6) + (t.date || '').slice(0, 5) + (t.time || ''), sorted = all.slice().sort((a, b) => key(a) < key(b) ? 1 : -1);
  $('#v-threads').innerHTML = `${search('th_q', 'Title, person, place', TH.q)}<div class="seg" id="th_s" style="margin-bottom:8px">${['all', ...new Set(all.map(t => t.status).filter(Boolean))].map(x => `<button data-k="${esc(x)}" aria-pressed="${x === st}">${esc(x)}</button>`).join('')}</div><div class="split"><div id="th_l"></div><div id="th_d"></div></div>`;
  const list = () => { TH.q = $('#th_q').value; const q = TH.q.toLowerCase().split(/\s+/).filter(Boolean), s = localStorage.getItem('lite.tstatus') || 'all';
    rowsIn($('#th_l'), sorted.filter(t => (s === 'all' || t.status === s) && q.every(w => JSON.stringify(t).toLowerCase().includes(w))), t => `<button class="item" data-th="${esc(t.thread_id)}" aria-current="${t.thread_id === TH.id}"><span class="t"><b>${esc(t.title || '(untitled)')}</b><span class="s">${esc([t.thread_id, t.date, t.location || t.leg_label, t.status].filter(Boolean).join(' · '))}</span></span></button>`); };
  const det = () => { const t = all.find(x => x.thread_id === TH.id); if (!t) { $('#th_d').innerHTML = '<div class="empty">Pick a thread.</div>'; return; }
    $('#th_d').innerHTML = `<h2 class="ttl">${esc(t.title || '(untitled)')}</h2><p class="s">${esc([t.thread_id, t.date, t.time, t.status].filter(Boolean).join(' · '))}</p>
      <div class="row"><button class="btn" data-tedit="${esc(t.thread_id)}" data-tleg="${esc(t.leg_id)}" style="flex:1">Edit</button>${t.url ? `<a class="btn ghost" style="display:grid;place-items:center;text-decoration:none" href="${esc(t.url)}" target="_blank" rel="noopener">Open the thread</a>` : ''}</div>
      ${kvs([['Where', esc(t.location)], ['Leg', t.leg_id ? legLink(t.leg_id) + (t.leg_label ? '<br>' + esc(t.leg_label) : '') : ''], ['Notes', esc(t.notes)]])}<h3>Who is in it</h3>${whoChips(peopleOf(t.participants))}`; };
  list(); det(); typing('#th_q', list);
  $('#th_s').onclick = e => { const b = e.target.closest('[data-k]'); if (!b) return; localStorage.setItem('lite.tstatus', b.dataset.k); for (const x of $('#th_s').children) x.setAttribute('aria-pressed', x === b); list(); };
  $('#th_l').onclick = e => { const b = e.target.closest('[data-th]'); if (!b) return; TH.id = b.dataset.th; mark($('#th_l'), `[data-th="${CSS.escape(TH.id)}"]`); det(); openPane('threads'); };
});
/* 'Judith & George Pace; Ann Lee' -> full names */
function peopleOf(m) {
  return (m || '').split(';').flatMap(g => { const t = g.trim().replace(/\s+and\s+/g, ' & ').split(/[,&]/).map(x => x.trim()).filter(Boolean); if (!t.length) return []; const w = t[t.length - 1].split(/\s+/), s = w.length >= 3 && /^(de|del|van|von|la|le|da|di|du|der)$/i.test(w[w.length - 2]) ? w.slice(-2).join(' ') : w[w.length - 1];
    return w.length === 1 ? t : t.map((x, i) => i === t.length - 1 || x.split(/\s+/).filter(y => !/^["“”'].*["“”']$/.test(y)).length > 1 ? x : `${x} ${s}`); });
}

// ---------------------------------------------------------------- Problems
touchOr('problems', () => {
  const p = JSON.parse(api.problems()), enc = i => esc(JSON.stringify([i.leg, i.message])), prune = p.active.filter(i => i.action === 'prune_rooms').length;
  const one = (i, act) => `<div class="prob"><div>${i.leg ? legLink(i.leg) + ' ' : ''}<span class="s ${i.level === 'error' ? 'err' : i.level === 'warn' ? 'warn' : ''}">${esc(i.level)}</span></div><div>${esc(i.message)}</div>${act ? `<div class="row" style="margin-top:6px">${act}</div>` : ''}</div>`;
  const acts = i => (i.action === 'prune_rooms' ? `<button class="btn ghost" data-rprune="${esc(i.leg)}">Prune rooms</button>` : '') + (i.fix && i.field ? `<button class="btn ghost" data-fix="${esc(i.leg)}|${esc(i.field)}|${esc(i.fix)}">Set ${esc(i.field)} to ${esc(i.fix)}</button>` : '') + (p.can_accept && i.level !== 'error' ? `<button class="btn ghost" data-accept='${enc(i)}'>Accept</button>` : '');
  $('#v-problems').innerHTML = `${prune ? `<button class="btn" data-rprune="*">Prune all orphaned rooms (${prune})</button>` : ''}${p.active.length ? p.active.map(i => one(i, acts(i))).join('') : '<div class="empty">No problems in the log.</div>'}
    ${p.accepted.length ? `<details style="margin-top:14px"><summary>Accepted (${p.accepted.length}), quiet until their leg changes</summary>${p.accepted.map(i => one(i, p.can_accept ? `<button class="btn ghost" data-unaccept='${enc(i)}'>Take back</button>` : '')).join('')}</details>` : ''}`;
});

// ---------------------------------------------------------------- Trips
touchOr('trips', () => {
  const cur = localStorage.getItem('lite.trip') || (TRIPS[0] || {}).id;
  $('#v-trips').innerHTML = `<div class="split"><div id="tr_l">${TRIPS.map(t => `<button class="item" data-tr="${esc(t.id)}" aria-current="${t.id === cur}"><span class="t"><b>${esc(t.name || `${t.from} → ${t.to}`)}</b><span class="s">${esc(t.id)} · ${esc(t.first)} – ${esc(t.last)} · ${manyOf(t.legs.length, 'leg')}${t.status && t.status !== 'complete' ? ' · ' + esc(t.status) : ''}</span></span><span class="r">${num(t.miles)}<br><span class="s">mi</span></span></button>`).join('')}</div><div id="tripview"></div></div>`;
  $('#tr_l').onclick = e => { const b = e.target.closest('[data-tr]'); if (!b) return; mark($('#tr_l'), `[data-tr="${b.dataset.tr}"]`); tripView(b.dataset.tr); openPane('trips'); };
  if (cur) tripView(cur);
});
const tripWas = tripView;
tripView = function (id) {
  if (isDesk()) return tripWas(id); localStorage.setItem('lite.trip', id); const t = JSON.parse(api.trip(id)); if (!t) return; const px = paxOf(t);
  $('#tripview').innerHTML = `<h2 class="ttl">${esc(t.name || t.id)}</h2><p class="s">${esc(t.id)} · ${esc(t.first)} – ${esc(t.last)}${t.status ? ' · ' + esc(t.status) : ''}</p>${kvs([['Miles', num(t.miles)], ['Pax-miles', px == null ? '' : num(px)], ['Cost', money(t.total)], ['Cars', esc(t.cars)], ['Aboard', esc(t.people)]])}${tripPeople(t)}
    ${mapBox('tripmap')}<h3>${manyOf(t.legs.length, 'leg')}</h3>${t.legs.map(legItem).join('')}${px == null ? '' : `<details style="margin-top:10px"><summary>Pax-miles by leg</summary>${table(['Leg', 'Miles', 'Pax-miles'], t.legs.map(l => [`${legLink(l.id)}<div class="muted">${esc(l.from)} → ${esc(l.to)}</div>`, esc(l.miles), num(l.pax)]), [1, 2])}</details>`}`;
  drawMap('#tripmap', () => api.map_svg(t.scope, mini(), '', !!MAPST.arrows));
};

// ---------------------------------------------------------------- People
const PQ = {q: ''};
touchOr('people', () => {
  const b = JSON.parse(api.people_board()), cur = localStorage.getItem('lite.person') || '';
  $('#v-people').innerHTML = `${search('pe_q', 'Name', PQ.q)}<div class="row" style="margin:0 0 8px">${vpButton()}</div><div class="split"><div id="pe_l"></div><div id="personview"><div class="empty">Pick a person.</div></div></div>`;
  const vm = vpMap(), on = new Set(b.map(r => r.name)), rest = (TI ? TI.people : []).map(p => p[0]).filter(n => !on.has(n)).map(n => ({...(vm.get(n) || {name: n}), virtual: vm.has(n)})).sort((x, y) => (y.miles || 0) - (x.miles || 0));
  const list = () => { PQ.q = $('#pe_q').value; const q = PQ.q.toLowerCase().split(/\s+/).filter(Boolean); rowsIn($('#pe_l'), [...b, ...rest].filter(r => q.every(w => r.name.toLowerCase().includes(w))), r => `<button class="item" data-pe="${esc(r.name)}" aria-current="${r.name === localStorage.getItem('lite.person')}">${face(r.name)}<span class="t"><b>${esc(r.name)}</b><span class="s">${r.legs ? manyOf(r.legs, 'leg') + (r.virtual ? ', virtual' : '') : 'not on a leg'}</span></span><span class="r s">${r.miles ? num(r.miles) + ' mi' : ''}</span></button>`, 40, pictures); };
  list(); typing('#pe_q', list); $('#pe_l').onclick = e => { const x = e.target.closest('[data-pe]'); if (x) { personView(x.dataset.pe); } };
  if (cur && (!narrow() || paneOpen('people'))) touchPerson(cur);
});
function touchPerson(name) {
  localStorage.setItem('lite.person', name); const p = JSON.parse(api.person(name)), r = p.row || {}, last = p.legs[p.legs.length - 1], rode = p.legs.length || p.threads.length ? ridesWith(name) : '';
  $('#personview').innerHTML = `<div class="bar">${face(name, 'big')}<div><h2 class="ttl">${esc(name)}</h2><span class="s">${r.rank ? `No. ${r.rank} by miles` : 'Not a passenger on any leg'}</span></div></div>
    ${kvs([['Miles', r.miles ? num(r.miles) : ''], ['Legs', p.legs.length || ''], ['Trips', r.trips ? num(r.trips) : ''], ['Last seen', last ? `${esc(last.to)}, ${esc(last.date)}` : ''], ['Threads', p.threads.length || '']])}
    ${p.legs.length ? mapBox('personmap') : ''}${rode ? `<h3>Closest to</h3>${rode}` : ''}${p.legs.length ? `<h3>Legs, newest first</h3><div id="pe_legs"></div>` : ''}
    ${p.threads.length ? `<h3>Threads, newest first</h3>${p.threads.slice().reverse().map(t => `<button class="item" data-thr="${esc(t.id)}"><span class="t">${esc(t.title || t.id)}<br><span class="s">${esc([t.date, t.status].filter(Boolean).join(' · '))}</span></span></button>`).join('')}` : ''}`;
  if (p.legs.length) { const legs = p.legs.slice().reverse(), draw = n => { $('#pe_legs').innerHTML = legs.slice(0, n).map(legItem).join('') + (legs.length > n ? `<button class="btn ghost" id="pe_more" style="margin-top:8px">All ${legs.length}</button>` : ''); if ($('#pe_more')) $('#pe_more').onclick = () => draw(1e4); }; draw(8); drawMap('#personmap', () => api.map_svg('person:' + name, mini(), '', !!MAPST.arrows)); }
  pictures($('#personview')); if ($('#pe_l')) mark($('#pe_l'), `[data-pe="${CSS.escape(name)}"]`);
}
const personWas = personView;
personView = function (name) {
  if (isDesk()) return personWas(name); localStorage.setItem('lite.person', name);
  if (viewNow() !== 'people') { delete rendered.people; secOf('people').classList.add('open'); jumpTo('people'); } if ($('#personview')) { touchPerson(name); openPane('people'); }
};

// ---------------------------------------------------------------- Cars
touchOr('cars', () => {
  $('#v-cars').innerHTML = `<div class="grid2">${JSON.parse(api.cars()).map(c => `<div style="margin-bottom:22px"><h2 class="ttl">${esc(c.name)} <span class="code">${esc(c.code)}</span></h2>${consistPic(c.code)}
    ${kvs([['Now at', `<b>${esc(c.where)}</b>${c.since ? ', since ' + esc(c.since) : ''}`], ['Last leg', legLink(c.last_leg)], ['So far', `${num(c.miles)} mi, ${manyOf(c.legs, 'leg')}, ${num(c.hours)} hours, ${manyOf(c.nights, 'night')}`], ['First run', esc(c.first_date || '')]])}</div>`).join('')}</div><div class="row"><button class="btn ghost" data-go="rooms">Who sleeps where: Rooms</button></div>`;
  pictures($('#v-cars'));
});

// ---------------------------------------------------------------- Waypoints
touchOr('waypoints', () => {
  const key = [LEGS.length, PENDING.map(p => p.path).join(), (META.rev || {}).rev].join('|'), box = $('#v-waypoints');
  if (!WPD || WPKEY !== key) {
    if (!WPD) box.innerHTML = working('Reading every station, yard, place and line. The first time takes a few seconds…');
    later(() => { const d = J('wp_data'), obj = (ks, r) => Object.fromEntries(ks.map((k, i) => [k, r[i]])); WPD = {points: d.points.map(r => obj(WPP, r)), lines: d.lines.map(r => obj(WPL, r))};
      for (const r of WPD.points) r.hay = [r.name, r.line, r.city, r.state, r.type, r.rr, r.rights, r.kind, r.also].join(' ').toLowerCase(); for (const r of WPD.lines) r.hay = [r.line, r.near, r.state, r.type, r.rr, r.rights].join(' ').toLowerCase(); WPKEY = key; VIEWS.waypoints(); }); return;
  }
  const w = DS.wp, lines = w.view === 'lines', all = WPD[w.view], uniq = f => [...new Set(all.flatMap(f))].filter(Boolean).sort(), opt = (a, t) => [['', t], ...a.map(x => [x, x])], used = r => (r.legs || 0) + (r.steer || 0);
  box.innerHTML = `${search('wp_q', 'Name, code, town, line, railroad', w.q)}${segs('wp_view', [['points', 'Places'], ['lines', 'Lines']], w.view)}<div class="bar" style="margin-top:8px">${lines ? '' : pickSel('id="wp_kind" aria-label="Kind" style="flex:1"', opt(uniq(r => [r.kind]), 'Every kind'), w.kind)}${pickSel('id="wp_state" aria-label="State" style="flex:1"', opt(uniq(r => r.state.split(' ')), 'Every state'), w.state)}</div>
    <div class="split"><div><div class="s" id="wp_n"></div><div id="wp_t"></div></div><div id="wp_d"><div class="empty">Pick one for how to write it, its track and the legs that use it.</div></div></div>`;
  const list = () => { w.q = $('#wp_q').value; const q = w.q.toLowerCase().split(/\s+/).filter(Boolean), code = w.q.trim().toUpperCase(), score = r => code ? (r.type.toUpperCase() === code ? 1e6 : (r.name || r.line).toUpperCase().startsWith(code) ? 1e5 : 0) + used(r) : used(r);
    const rows = all.filter(r => (!w.state || r.state.split(' ').includes(w.state)) && (lines || !w.kind || r.kind === w.kind) && q.every(x => r.hay.includes(x))).map(r => [r, score(r)]).sort((a, b) => b[1] - a[1]).map(x => x[0]);
    $('#wp_n').textContent = manyOf(rows.length, lines ? 'line' : 'place') + (w.q ? '' : ', the ones your log uses first'); rowsIn($('#wp_t'), rows, r => `<button class="item" data-wp="${esc(r.id)}" aria-current="${r.id === w.id}"><span class="t"><b>${esc(lines ? r.line : r.name)}</b><span class="s">${esc(lines ? [r.rr, r.near && 'near ' + r.near].filter(Boolean).join(' · ') : [[r.city, r.state].filter(Boolean).join(', '), r.kind.replace(' station', '')].filter(Boolean).join(' · '))}</span></span><span class="r">${lines ? `<span class="s">${num(r.miles)} mi</span>` : r.type.length < 6 ? `<span class="code">${esc(r.type)}</span>` : ''}</span></button>`); };
  onSeg('wp_view', k => { Object.assign(w, {view: k, kind: '', state: '', id: ''}); dsave(); VIEWS.waypoints(); }); typing('#wp_q', () => { dsave(); list(); });
  for (const k of ['kind', 'state']) if ($('#wp_' + k)) $('#wp_' + k).onchange = e => { w[k] = e.target.value; dsave(); list(); };
  $('#wp_t').onclick = e => { const b = e.target.closest('[data-wp]'); if (!b) return; w.id = b.dataset.wp; dsave(); mark($('#wp_t'), `[data-wp="${CSS.escape(w.id)}"]`); touchWp(w.id); openPane('waypoints'); };
  list(); if (w.id && (!narrow() || paneOpen('waypoints'))) touchWp(w.id);
});
function touchWp(id) {
  const r = J('wp_one', id), box = $('#wp_d'); if (!r || !box) return; const ids = (a, t) => a.length ? `<h3>${t}</h3><div class="chips">${a.slice().reverse().slice(0, 24).map(x => `<button data-leg="${esc(x)}">${esc(legNo(x))}</button>`).join('')}</div>` : '';
  box.innerHTML = `<h2 class="ttl">${esc(r.is_line ? r.line : r.name)}</h2><p class="s">${esc(r.is_line ? 'Line or subdivision' : [r.kind, r.city, r.state].filter(Boolean).join(', '))}</p>
    <button class="item card" id="wp_copy" style="margin:8px 0"><span class="t"><span class="s">Type this</span><br><span class="code" style="font-size:19px">${esc(r.type)}</span></span><span class="r s">Copy</span></button>
    ${kvs([['Track owner', esc(r.rr_text)], [r.is_line ? 'Also used by' : 'Rights', esc(r.rights_text || '')], ['Line', r.is_line ? '' : esc(r.line)], ['Track', r.is_line ? num(r.miles) + ' mi, ' + esc(r.state || '') : ''], ['Runs near', r.is_line ? esc(r.near) : ''], ['Time zone', esc(r.zone || '')], ['Spot', r.lat != null ? `<span class="code">${(+r.lat).toFixed(5)}, ${(+r.lon).toFixed(5)}</span>` : ''], ['Also matches', esc((r.also || []).join('; '))], ['Also served by', esc((r.shared || []).join(', '))], ])}
    <div class="row">${r.is_line ? '<button class="btn ghost" data-nvuse="steer">Steer the Navigator by it</button>' : '<button class="btn ghost" data-nvuse="o">Navigate from here</button><button class="btn ghost" data-nvuse="d">to here</button><button class="btn ghost" data-nvuse="via">via here</button>'}</div>
    ${r.lat != null ? `<p><a href="https://www.openstreetmap.org/?mlat=${r.lat}&mlon=${r.lon}#map=15/${r.lat}/${r.lon}" target="_blank" rel="noopener">OpenStreetMap</a>${r.wiki ? ` · <a href="${esc(r.wiki)}" target="_blank" rel="noopener">Wikipedia</a>` : ''}</p>` : ''}
    ${(r.train_list || []).length ? `<details><summary>${manyOf(r.train_list.length, 'train')} stop here</summary><p class="s">${esc(r.train_list.join(', '))}</p></details>` : ''}${ids(r.legs_from, 'Legs from or to here, newest first')}${ids(r.legs_steer, 'Steered by it')}${r.legs_from.length || r.legs_steer.length ? '' : '<p class="s2">Not used in the log yet.</p>'}`;
  $('#wp_copy').onclick = () => copyText(r.type, `Copied “${r.type}”`);
  box.onclick = e => { const b = e.target.closest('[data-nvuse]'); if (!b) return; const k = b.dataset.nvuse, n = DS.nav; if (k === 'via') n.via.push(r.type); else if (k === 'steer') n.steer = [n.steer.trim(), r.type].filter(Boolean).join('\n'); else n[k] = r.type; dsave(); delete rendered.nav; jumpTo('nav'); };
}

// ---------------------------------------------------------------- the Navigator's results, as rows
const navOutWas = navOut;
navOut = function () {
  if (isDesk()) return navOutWas();
  const n = DS.nav, ok = NV.rows.filter(r => r.ok), shown = ok.filter(r => r.good || !n.only || n.asked.includes(r.mark)), under = ok.filter(r => !shown.includes(r)), no = NV.rows.filter(r => !r.ok), sw = c => `<span style="width:18px;height:5px;border-radius:2px;flex:none;box-shadow:0 0 0 1px rgba(255,255,255,.45);background:${esc(c)}"></span>`;
  $('#nv_out').innerHTML = `${NV.rows.length ? `<div class="split"><div id="nv_rows">${shown.map(r => `<button class="item" data-nr="${esc(r.key)}" aria-current="${r.key === NV.top}">${sw(r.colour)}<span class="t"><b>${esc(r.label.replace(/^Within | rights$/g, ''))}</b><span class="s">${esc([r.pct != null ? r.pct + (r.flag ? '% on its track' : '% own rights') : '', r.extra, r.note].filter(Boolean).join(' · '))}</span></span><span class="r">${r.miles.toLocaleString('en-US')} mi<br><span class="s"${SPEEDS.length ? ` data-own="${esc(r.key)}" data-line="${esc(r.time.replace(/ hrs?/, 'h').replace(/ mins?/, 'm'))}" style="display:inline-block;min-width:136px"` : ''}>${esc(r.time.replace(/ hrs?/, 'h').replace(/ mins?/, 'm'))}</span></span></button>`).join('')}
      ${under.length ? `<button class="btn ghost" id="nv_more95" style="margin-top:10px">${n.only ? `Show ${under.length} under 95% own rights` : ''}</button>` : !n.only ? '<button class="btn ghost" id="nv_more95" style="margin-top:10px">Only 95% and up on own rights</button>' : ''}${no.length ? `<p class="s2">No route: ${no.map(r => esc(r.label.replace(/^Within | rights$/g, ''))).join(', ')}</p>` : ''}
      <div class="bar" style="margin-top:10px"><input id="nv_mark" placeholder="Try a railroad or fallen flag: CSX, MILW" autocomplete="off"></div></div>
      <div><div class="map zoomable" id="nv_map" data-zoom="nav"></div><div class="row" style="margin:8px 0"><button class="btn" id="nv_leg">Make it a leg</button><button class="btn ghost" id="nv_fit">Fit</button><button class="btn ghost" id="nv_png">Save the map</button></div><div id="nv_det"></div></div></div>` : ''}<div id="nv_ttp">${NV.tt ? ttHtml(NV.tt, 'Follow its stops', 'Steer by it') : ''}</div>`;
  if (NV.rows.length) {
    $('#nv_rows').onclick = e => { const b = e.target.closest('[data-nr]'); if (b) { NV.top = b.dataset.nr; NV.on.add(NV.top); mark($('#nv_rows'), `[data-nr="${CSS.escape(NV.top)}"]`); navMap(); } if (e.target.closest('#nv_more95')) { n.only = !n.only; dsave(); navOut(); } };
    NV.marks = NV.marks || J('nav_marks'); quick($('#nv_mark'), () => NV.marks.map(m => [m[0], m[1], [m[0].replace('flag:', '')], 0]), {onPick: it => navFind(it[0])});
    $('#nv_fit').onclick = () => { NV.view = null; navMap(); }; $('#nv_png').onclick = () => svgPng(NV.svg, `Route ${n.o} to ${n.d}`.replace(/[^\w -]+/g, '') + '.png'); $('#nv_leg').onclick = navLeg; navClock();
    $('#nv_map').innerHTML = working('Drawing…'); later(navMap);
  }
  if (NV.tt) navTimes();
};
applyLayout();
