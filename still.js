/* Log Editor: pages that don't jump (owner, 25 Dec 2026: "fix throughout"). After an edit every page is drawn again (refreshAll), most of them from nothing. This puts
   back, before the browser shows it, what the reader had: the page's place and height, the place of every list that scrolls by itself, and a picture that is being
   drawn anew stays until the new one is there instead of "Drawing…". Pages need do nothing for it. A touch, a key or the wheel ends it: from then on the reader decides.
   Within a page, a redraw after a tap keeps the lists that are still as long as they were. */
'use strict';
const STILL = {at: new Map(), all: 0, lists: 0, sec: null, y: 0, off: 0};
const stSec = () => document.querySelector('main > section:not([hidden])');
const stPath = (e, sec) => { const p = []; for (; e && e !== sec; e = e.parentElement) { if (e.id) { p.push('#' + e.id); break; } p.push([...e.parentElement.children].indexOf(e)); } return p.reverse().join('/'); };
const stFind = (path, sec) => path.split('/').reduce((e, k) => e && (k[0] === '#' ? document.getElementById(k.slice(1)) : e.children[+k]), sec);
document.addEventListener('scroll', e => {
  const el = e.target, sec = el.closest && el.closest('main > section'); if (!sec || el === sec) return;
  STILL.at.set(sec.id + '|' + stPath(el, sec), {el, top: el.scrollTop, left: el.scrollLeft, h: el.scrollHeight, w: el.scrollWidth});
}, true);
const stEnd = e => { if (e.isTrusted) { STILL.all = 0; if (STILL.sec) STILL.sec.style.minHeight = ''; } };
for (const k of ['pointerdown', 'wheel', 'touchmove', 'keydown']) document.addEventListener(k, stEnd, {capture: true, passive: true});
document.addEventListener('click', () => { STILL.lists = Date.now() + 1500; }, true);
document.addEventListener('change', () => { STILL.lists = Date.now() + 1500; }, true);
function stillStart() {                                       // refreshAll is about to draw the page in view again
  const sec = stSec(); if (!sec) return;
  const M = document.querySelector('main'), full = M.scrollHeight - sec.offsetTop - parseFloat(getComputedStyle(M).paddingBottom);       // with the last panel's margin, which stands out below
  Object.assign(STILL, {all: Date.now() + 6000, sec, y: M.scrollTop}); sec.style.minHeight = full + 'px'; stRelease();
}
function stRelease() {                                        // the height is let go once nothing has changed for a while
  clearTimeout(STILL.off); STILL.off = setTimeout(() => { if (STILL.sec) STILL.sec.style.minHeight = ''; STILL.all = 0; }, 900);
}
const stWaits = p => p.parentElement && p.parentElement.children.length === 1 && /…( \(.*\))?$/.test(p.textContent.trim()) && p.textContent.length < 120;
new MutationObserver(list => {
  const sec = stSec(), now = Date.now(), all = now < STILL.all && sec === STILL.sec; if (!sec || !(all || now < STILL.lists)) return;
  if (all) {
    stRelease();
    for (const m of list) {
      if (!m.addedNodes.length || !m.removedNodes.length) continue;
      const gone = [...m.removedNodes], waits = [...m.addedNodes].filter(n => n.nodeType === 1 && n.isConnected).flatMap(n => [n, ...n.querySelectorAll('p,div')]).filter(stWaits);
      for (const p of waits) {
        const host = p.parentElement, old = host === m.target ? gone : [...(gone.filter(n => n.nodeType === 1).map(n => (n.id && n.id === host.id ? n : host.id && n.querySelector('#' + CSS.escape(host.id)))).find(Boolean) || {childNodes: []}).childNodes];
        if (old.length && !old.some(n => n.nodeType === 1 && stWaits({parentElement: {children: [n]}, textContent: n.textContent}))) host.replaceChildren(...old);
      }
    }
    const M = document.querySelector('main'); if (Math.abs(M.scrollTop - STILL.y) > 1) M.scrollTop = STILL.y;
  }
  for (const [k, s] of STILL.at) {
    const [id, path] = k.split('|'); if (id !== sec.id || s.el.isConnected) continue;
    const el = stFind(path, sec); if (!el || el.scrollHeight <= el.clientHeight && el.scrollWidth <= el.clientWidth) continue;
    if (!all && (Math.abs(el.scrollHeight - s.h) > s.h * .15 || Math.abs(el.scrollWidth - s.w) > s.w * .15)) { STILL.at.delete(k); continue; }
    el.scrollTop = s.top; el.scrollLeft = s.left; s.el = el;
  }
}).observe(document.querySelector('main'), {childList: true, subtree: true});
