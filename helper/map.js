/* Log Helper: a small map on a canvas. Land, states and main lines are kept in the app; close in, the worker gives the
   track itself, coloured by owner. Drag, pinch, wheel; a tap asks what track is there. */
'use strict';
const MAPC = {water: '#c9dbe0', land: '#f4f1e8', state: '#c9c3b2', border: '#a39c88', rail: '#b9b3a6', yard: '#cfc9bb', dead: '#d9b9ae', future: '#6aa86a'};
const mx = lon => lon, my = lat => Math.log(Math.tan(Math.PI / 4 + lat * Math.PI / 360)) * 180 / Math.PI, lat_ = y => Math.atan(Math.exp(y * Math.PI / 180)) * 360 / Math.PI - 90;
let BASE = null;
function readBase(buf) {
  const b = readBlocks(buf), out = {};
  for (const k of ['land', 'lakes', 'states', 'borders', 'rail']) { let at = 0; out[k] = [...b[k + 'N']].map(n => { const p = new Float32Array(2 * n); let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9; for (let i = 0; i < n; i++, at++) { const x = p[2 * i] = b[k + 'X'][at] / 1e5, y = p[2 * i + 1] = my(b[k + 'Y'][at] / 1e5); if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; } return {p, b: [x0, y0, x1, y1]}; }); }
  return BASE = out;
}
class MapView {
  /* o: {tracks(box) -> promise, tap(lon, lat, within)} */
  constructor(box, o = {}) {
    this.o = o; this.box = box; this.cv = document.createElement('canvas'); this.cv.className = 'mapcv'; box.append(this.cv); this.g = this.cv.getContext('2d'); this.routes = []; this.pins = []; this.near = null; this.v = null; this.pt = new Map(); this.spot = null;
    this.ro = new ResizeObserver(() => { this.size(); }); this.ro.observe(box); this.size();
    const c = this.cv, at = e => { const r = c.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
    c.onpointerdown = e => { c.setPointerCapture(e.pointerId); this.pt.set(e.pointerId, at(e)); this.moved = this.pt.size > 1 ? 99 : 0; };
    c.onpointermove = e => {
      if (!this.pt.has(e.pointerId) || !this.v) return; const old = [...this.pt.values()], was = this.pt.get(e.pointerId), now = at(e); this.pt.set(e.pointerId, now);
      if (old.length === 1) { this.moved += Math.hypot(now[0] - was[0], now[1] - was[1]); if (this.moved > 6) { this.v.x -= (now[0] - was[0]) / this.v.k; this.v.y += (now[1] - was[1]) / this.v.k; } }
      else { const cur = [...this.pt.values()], mid = p => [(p[0][0] + p[1][0]) / 2, (p[0][1] + p[1][1]) / 2], len = p => Math.hypot(p[0][0] - p[1][0], p[0][1] - p[1][1]) || 1, a = mid(old), b = mid(cur); this.v.x -= (b[0] - a[0]) / this.v.k; this.v.y += (b[1] - a[1]) / this.v.k; this.zoom(len(cur) / len(old), b); }
      this.redraw();
    };
    c.onpointerup = c.onpointercancel = e => { if (!this.pt.delete(e.pointerId)) return; if (e.type === 'pointerup' && this.moved <= 6 && this.pt.size === 0) this.tap(at(e)); if (!this.pt.size) this.settle(); };
    c.onwheel = e => { e.preventDefault(); this.zoom(Math.exp(-e.deltaY / 400), at(e)); this.redraw(); this.settle(); };
    c.ondblclick = e => { this.zoom(2.2, at(e)); this.redraw(); this.settle(); };
  }
  close() { this.ro.disconnect(); this.dead = true; }
  size() { const w = this.box.clientWidth, h = this.box.clientHeight, d = Math.min(3, devicePixelRatio || 1); if (!w || !h) return; const first = !this.w; this.w = w; this.h = h; this.d = d; this.cv.width = Math.round(w * d); this.cv.height = Math.round(h * d); if (first || this.fitted) this.fit(); else this.redraw(); }
  zoom(f, p) { const v = this.v; if (!v) return; const k = Math.max(4, Math.min(120000, v.k * f)); f = k / v.k; v.x += (p[0] - this.w / 2) / v.k * (1 - 1 / f); v.y -= (p[1] - this.h / 2) / v.k * (1 - 1 / f); v.k = k; this.fitted = false; }
  by(f) { this.zoom(f, [this.w / 2, this.h / 2]); this.redraw(); this.settle(); }
  fit(pad = 26) {
    if (!this.w) return; let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9; const add = (x, y) => { if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; };
    for (const r of this.routes) for (let i = 0; i < r.m.length; i += 2) add(r.m[i], r.m[i + 1]); for (const p of this.pins) add(p[0], p[1]);
    if (x0 > x1) { x0 = -125; x1 = -67; y0 = my(25); y1 = my(50); }
    const k = Math.min((this.w - 2 * pad) / Math.max(x1 - x0, .02), (this.h - 2 * pad) / Math.max(y1 - y0, .02)); this.v = {x: (x0 + x1) / 2, y: (y0 + y1) / 2, k: Math.min(k, 6000)}; this.fitted = true; this.redraw(); this.settle();
  }
  set(routes, pins, keep) {
    this.routes = routes.map(r => { if (!r.m) { const m = new Float64Array(r.line.length); for (let i = 0; i < m.length; i += 2) { m[i] = r.line[i]; m[i + 1] = my(r.line[i + 1]); } r.m = m; } return r; });
    this.pins = pins.map(p => [p[0], my(p[1]), p[2]]); this.spot = null; if (keep && this.v) this.redraw(); else this.fit();
  }
  settle() {
    clearTimeout(this.t); if (!this.o.tracks || !this.v) return;
    this.t = setTimeout(async () => { const v = this.v; if (this.dead) return; if (v.k < 110) { if (this.near) { this.near = null; this.redraw(); } return; }
      const hw = this.w / v.k * .75, hh = this.h / v.k * .75, box = [v.x - hw, lat_(v.y - hh), v.x + hw, lat_(v.y + hh)], id = ++this.ask || (this.ask = 1), got = await this.o.tracks(box); if (this.dead || id !== this.ask || !got) return;
      const by = new Map(); for (const [net, key, , g] of got) { for (let i = 1; i < g.length; i += 2) g[i] = my(g[i]); const k = net === 'X' ? 'dead' : net === 'F' ? 'future' : net === 'M' || net === 'O' ? key : 'yard'; if (!by.has(k)) by.set(k, []); by.get(k).push(g); }
      this.near = by; this.nearCol = this.o.colours([...by.keys()]); this.redraw(); }, 160);
  }
  tap(p) { if (!this.o.tap || !this.v) return; const v = this.v, lon = v.x + (p[0] - this.w / 2) / v.k, y = v.y - (p[1] - this.h / 2) / v.k; this.o.tap(lon, lat_(y), Math.min(25, 18 / v.k * 69 * Math.cos(lat_(y) * Math.PI / 180))); }
  redraw() { if (!this.raf) this.raf = requestAnimationFrame(() => { this.raf = 0; if (!this.dead) this.draw(); }); }
  draw() {
    const {g, v, w, h, d} = this; if (!v || !w) return; const X = x => (x - v.x) * v.k + w / 2, Y = y => (v.y - y) * v.k + h / 2, bx = [v.x - w / 2 / v.k, v.y - h / 2 / v.k, v.x + w / 2 / v.k, v.y + h / 2 / v.k];
    g.setTransform(d, 0, 0, d, 0, 0); g.fillStyle = MAPC.water; g.fillRect(0, 0, w, h); g.lineJoin = g.lineCap = 'round';
    const trace = (p, eps = .8) => { let px = X(p[0]), py = Y(p[1]); g.moveTo(px, py); const n = p.length; for (let i = 2; i < n; i += 2) { const x = X(p[i]), y = Y(p[i + 1]); if (i < n - 2 && Math.abs(x - px) < eps && Math.abs(y - py) < eps) continue; g.lineTo(x, y); px = x; py = y; } };
    const layer = (k, fill, stroke, lw) => { g.beginPath(); for (const s of BASE[k]) if (!(s.b[2] < bx[0] || s.b[0] > bx[2] || s.b[3] < bx[1] || s.b[1] > bx[3])) trace(s.p); if (fill) { g.fillStyle = fill; g.fill('evenodd'); } if (stroke) { g.strokeStyle = stroke; g.lineWidth = lw; g.stroke(); } };
    if (BASE) { layer('land', MAPC.land); layer('lakes', MAPC.water); layer('states', null, MAPC.state, .8); layer('borders', null, MAPC.border, 1.1); if (!this.near) layer('rail', null, MAPC.rail, v.k > 30 ? 1.1 : .6); }
    if (this.near) for (const [k, ls] of this.near) { g.beginPath(); for (const p of ls) trace(p, .5); g.strokeStyle = MAPC[k] || this.nearCol[k]; g.globalAlpha = k in MAPC ? 1 : .55; g.lineWidth = k === 'yard' ? .8 : k in MAPC ? 1 : 1.7; g.setLineDash(k === 'dead' || k === 'future' ? [4, 3] : []); g.stroke(); g.setLineDash([]); g.globalAlpha = 1; }
    for (const r of this.routes) { g.beginPath(); trace(r.m, .7); g.strokeStyle = '#fff'; g.lineWidth = r.width + 2.4; g.stroke(); g.strokeStyle = r.colour; g.lineWidth = r.width; g.stroke(); }
    if (this.spot) { g.beginPath(); g.arc(X(this.spot[0]), Y(my(this.spot[1])), 6, 0, 7); g.strokeStyle = '#c2185b'; g.lineWidth = 2.5; g.stroke(); }
    const used = []; g.font = '600 12px system-ui, sans-serif'; g.textBaseline = 'middle';
    for (const [x, y, t] of this.pins) { const a = X(x), b = Y(y); g.beginPath(); g.arc(a, b, 4.5, 0, 7); g.fillStyle = '#fff'; g.fill(); g.lineWidth = 2.5; g.strokeStyle = '#0c4a45'; g.stroke(); if (!t) continue; const s = t.length > 26 ? t.slice(0, 25) + '…' : t, tw = g.measureText(s).width;
      for (const [lx, ly] of [[a + 9, b], [a - 9 - tw, b], [a - tw / 2, b - 14], [a - tw / 2, b + 14]]) { const q = [lx - 2, ly - 8, lx + tw + 2, ly + 8]; if (q[0] < 0 || q[2] > w || q[1] < 0 || q[3] > h || used.some(u => !(u[2] < q[0] || u[0] > q[2] || u[3] < q[1] || u[1] > q[3]))) continue; used.push(q); g.strokeStyle = 'rgba(255,255,255,.92)'; g.lineWidth = 3.5; g.strokeText(s, lx, ly); g.fillStyle = '#16302e'; g.fillText(s, lx, ly); break; } }
    const mi = 69.17 * Math.cos(lat_(v.y) * Math.PI / 180) / v.k; let step = 1; for (const s of [.1, .25, .5, 1, 2, 5, 10, 25, 50, 100, 250, 500]) if (s / mi < 90) step = s; const len = step / mi; g.fillStyle = 'rgba(255,255,255,.75)'; g.fillRect(6, h - 22, len + 12, 17); g.fillStyle = '#16302e'; g.fillRect(12, h - 9, len, 1.5); g.font = '10px system-ui'; g.fillText(`${step} mi`, 12, h - 15);
  }
}
