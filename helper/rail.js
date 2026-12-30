/* Log Helper: the rail network and the Navigator. The same search as Log Studio's logmap.py, in JavaScript, so a route
   takes a moment and needs no Python. Runs in a worker, with ref.js in front of it. */
'use strict';
function readBlocks(buf) {
  const n = new DataView(buf).getUint32(0, true), head = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 4, n))), base = 4 + n, out = {};
  for (const [name, kind, count, at, len] of head) {
    if (kind === 'f32') out[name] = new Float32Array(buf, base + at, count);
    else if (kind === 'u16') out[name] = new Uint16Array(buf, base + at, count);
    else if (kind === 'u8') out[name] = new Uint8Array(buf, base + at, count);
    else {
      const b = new Uint8Array(buf, base + at, len), a = new Int32Array(count); let p = 0, prev = 0;
      for (let i = 0; i < count; i++) { let v = 0, s = 0, c; do { c = b[p++]; v |= (c & 127) << s; s += 7; } while (c & 128); v = (v >>> 1) ^ -(v & 1); a[i] = prev = kind === 'dv' ? prev + v : v; }
      out[name] = a;
    }
  }
  return out;
}

class Heap {                                     // by cost with the distance left, then cost, then node: Python's order
  constructor() { this.F = []; this.C = []; this.N = []; }
  clear() { this.F.length = this.C.length = this.N.length = 0; }
  less(a, b) { const {F, C, N} = this; return F[a] !== F[b] ? F[a] < F[b] : C[a] !== C[b] ? C[a] < C[b] : N[a] < N[b]; }
  swap(a, b) { const {F, C, N} = this; let t = F[a]; F[a] = F[b]; F[b] = t; t = C[a]; C[a] = C[b]; C[b] = t; t = N[a]; N[a] = N[b]; N[b] = t; }
  push(f, c, n) { let i = this.F.length; this.F.push(f); this.C.push(c); this.N.push(n); while (i) { const p = (i - 1) >> 1; if (!this.less(i, p)) break; this.swap(i, p); i = p; } }
  pop() {
    const {F, C, N} = this, c = C[0], n = N[0], last = F.length - 1; this.swap(0, last); F.pop(); C.pop(); N.pop();
    for (let i = 0; ;) { const l = 2 * i + 1, r = l + 1; let m = i; if (l < last && this.less(l, m)) m = l; if (r < last && this.less(r, m)) m = r; if (m === i) break; this.swap(i, m); i = m; }
    return [c, n];
  }
}

const CELL = .2, SPEEDLESS = 5;
const FLAG_OFF = 3, BESIDE = .15, BESIDE_JOINED = 2, LEG_GAIN = 15;      // logmap.py's of the same names: keep them alike
class Net {
  constructor(buf, info) {
    Object.assign(this, readBlocks(buf)); this.q = info.q; this.E = this.eu.length; this.N = info.nodes; this.info = info;
    const E = this.E, N = this.N, {eu, ev, glen, gx, gy, q} = this;
    this.goff = new Int32Array(E + 1); for (let e = 0; e < E; e++) this.goff[e + 1] = this.goff[e] + glen[e];
    this.nx = new Float64Array(N); this.ny = new Float64Array(N);
    const deg = new Int32Array(N + 1); this.box = new Int32Array(4 * E);
    for (let e = 0; e < E; e++) {
      const a = this.goff[e], b = this.goff[e + 1] - 1; deg[eu[e] + 1]++; deg[ev[e] + 1]++;
      this.nx[eu[e]] = gx[a] / q; this.ny[eu[e]] = gy[a] / q; this.nx[ev[e]] = gx[b] / q; this.ny[ev[e]] = gy[b] / q;
      let x0 = gx[a], x1 = x0, y0 = gy[a], y1 = y0; for (let k = a + 1; k <= b; k++) { const x = gx[k], y = gy[k]; if (x < x0) x0 = x; else if (x > x1) x1 = x; if (y < y0) y0 = y; else if (y > y1) y1 = y; }
      this.box[4 * e] = x0; this.box[4 * e + 1] = y0; this.box[4 * e + 2] = x1; this.box[4 * e + 3] = y1;
    }
    for (let i = 0; i < N; i++) deg[i + 1] += deg[i];
    this.aoff = deg; this.adj = new Int32Array(2 * E); const at = deg.slice();
    for (let e = 0; e < E; e++) { this.adj[at[eu[e]]++] = e; this.adj[at[ev[e]]++] = e; }
    this.attrs = info.attrs.map(a => { const acc = a[2] ? a[2].split(' ') : [], own = a[3] ? a[3].split(' ') : []; return {net: a[0], pas: a[1], acc: new Set(acc), own: new Set(own), owners: [...(own.length ? own : acc)].sort(), name: a[4]}; });
    this.key = this.attrs.map(a => a.owners.join('/') || '?');
    this.mpm = new Float32Array(E); this.mpmMin = Infinity; for (let e = 0; e < E; e++) { this.mpm[e] = 60 / Math.max(SPEEDLESS, this.mph[e]); if (this.mpm[e] < this.mpmMin) this.mpmMin = this.mpm[e]; }
    this.cost = new Float64Array(N + 1); this.mi = new Float64Array(N + 1); this.pn = new Int32Array(N + 1); this.pe = new Int32Array(N + 1);
    this.stamp = new Int32Array(N + 1); this.done = new Int32Array(N + 1); this.run = 0; this.heap = new Heap(); this.memo = new Map(); this.lineEdges = new Map(); this.navW = new Map();
  }
  geom(e) { const g = []; for (let k = this.goff[e]; k < this.goff[e + 1]; k++) g.push([this.gx[k] / this.q, this.gy[k] / this.q]); return g; }
  edgesIn(x0, y0, x1, y1) {
    const q = this.q, b = this.box, out = []; x0 = Math.trunc(x0 * q); y0 = Math.trunc(y0 * q); x1 = Math.trunc(x1 * q); y1 = Math.trunc(y1 * q);
    for (let e = 0, i = 0; e < this.E; e++, i += 4) if (!(b[i + 2] < x0 || b[i] > x1 || b[i + 3] < y0 || b[i + 1] > y1)) out.push(e);
    return out;
  }
  /* The drawn points of lines (not yards), and of out-of-service and future track, by 0.2 degree cell */
  grids() {
    if (this.grid) return this.grid;
    const qc = this.q * CELL, W = 900, H = 450, X = -900, Y = 0, kind = new Uint8Array(this.E);
    for (let e = 0; e < this.E; e++) { const n = this.attrs[this.eat[e]].net; kind[e] = n === 'X' || n === 'F' ? 2 : (n === 'M' || n === 'O') && this.big[e] ? 1 : 0; }
    const make = want => {
      const off = new Int32Array(W * H + 1), cell = k => (Math.floor(this.gx[k] / qc) - X) * H + Math.floor(this.gy[k] / qc) - Y;
      for (let e = 0; e < this.E; e++) if (kind[e] === want) for (let k = this.goff[e]; k < this.goff[e + 1]; k++) off[cell(k) + 1]++;
      for (let i = 0; i < W * H; i++) off[i + 1] += off[i];
      const E = new Int32Array(off[W * H]), K = new Int32Array(off[W * H]), at = off.slice();
      for (let e = 0; e < this.E; e++) if (kind[e] === want) for (let k = this.goff[e]; k < this.goff[e + 1]; k++) { const i = at[cell(k)]++; E[i] = e; K[i] = k; }
      return {off, E, K, range: (i, j) => { const c = (i - X) * H + j - Y; return i < X || i >= X + W || j < Y || j >= Y + H ? [0, 0] : [off[c], off[c + 1]]; }};
    };
    return this.grid = {in: make(1), out: make(2)};
  }
  nearest(g, lon, lat, rings, amtrak) {
    const cx = Math.floor(lon / CELL), cy = Math.floor(lat / CELL), q = this.q; let best = null;
    for (let r = 0; r < rings; r++) {
      for (let i = cx - r; i <= cx + r; i++) for (let j = cy - r; j <= cy + r; j++) {
        if (Math.max(Math.abs(i - cx), Math.abs(j - cy)) !== r) continue;
        const [a, b] = g.range(i, j);
        for (let k = a; k < b; k++) { let d = hav(lon, lat, this.gx[g.K[k]] / q, this.gy[g.K[k]] / q); if (amtrak) { const p = this.attrs[this.eat[g.E[k]]].pas; if (p !== 'A' && p !== 'B') d += 1.5; } if (!best || d < best[0]) best = [d, g.E[k], g.K[k]]; }
      }
      if (best && best[0] < (r - 1) * CELL * 50) break;
    }
    return best;
  }
  /* The nearest drawn point: {e, f: share of the edge, k: its place in the geometry, d: miles away} */
  snap(lon, lat, amtrak = false) {
    const id = `${lon},${lat},${amtrak}`; if (this.memo.has(id)) return this.memo.get(id);
    const g = this.grids(); let best = this.nearest(g.in, lon, lat, 12, amtrak), out = null;
    if (!best || best[0] > 2) { const alt = this.nearest(g.out, lon, lat, 3, false); if (alt && (!best || alt[0] + 1 < best[0])) best = alt; }
    if (best) { const [, e, k] = best, G = this.geom(e), i = k - this.goff[e]; out = {e, f: this.share(G, i, 0), k: i, d: hav(lon, lat, G[i][0], G[i][1])}; }
    this.memo.set(id, out); return out;
  }
  share(G, i, t) { let a = 0, tot = 0; for (let j = 0; j < G.length - 1; j++) { const s = hav(...G[j], ...G[j + 1]); tot += s; if (j < i) a += s; else if (j === i) a += t * s; } return a / (tot || 1); }
  /* The nearest point on any of these edges, measured to the track itself; pt is the exact spot */
  snapEdges(lon, lat, edges) {
    const kx = Math.cos(lat * Math.PI / 180); let best = null;
    for (const e of edges) {
      const G = this.geom(e);
      for (let i = 0; i < G.length - 1; i++) {
        const [ax, ay] = G[i], [bx, by] = G[i + 1], ux = (bx - ax) * kx, uy = by - ay, vx = (lon - ax) * kx, vy = lat - ay, ll = ux * ux + uy * uy;
        const t = ll === 0 ? 0 : Math.max(0, Math.min(1, (ux * vx + uy * vy) / ll)), px = ax + (bx - ax) * t, py = ay + (by - ay) * t, d = hav(lon, lat, px, py);
        if (!best || d < best.d) best = {e, k: i, t, d, pt: [px, py]};
      }
    }
    if (best) best.f = this.share(this.geom(best.e), best.k, best.t);
    return best;
  }
  linesMatching(text) {
    const want = [...lineTokens(text)]; if (!want.length) return [];
    this.lineTok ??= this.attrs.map(a => a.name ? lineTokens(a.name) : null);
    return this.attrs.map((_, i) => i).filter(i => this.lineTok[i] && want.every(w => this.lineTok[i].has(w)));
  }
  snapLine(lon, lat, text, within = 2) {
    if (!this.lineEdges.has(text)) { const rows = new Set(this.linesMatching(text)), out = []; for (let e = 0; e < this.E; e++) if (rows.has(this.eat[e])) out.push(e); this.lineEdges.set(text, out); }
    const py = within / 69 * this.q, px = within / Math.max(10, 69 * Math.cos(lat * Math.PI / 180)) * this.q, x = lon * this.q, y = lat * this.q, b = this.box;
    const hit = this.snapEdges(lon, lat, this.lineEdges.get(text).filter(e => !(b[4 * e] - px > x || b[4 * e + 2] + px < x || b[4 * e + 1] - py > y || b[4 * e + 3] + py < y)));
    return hit && hit.d <= within ? hit : null;
  }
  edgesNear(lon, lat, radius) {
    const out = new Set(), dy = radius / 69, dx = radius / Math.max(10, 69 * Math.cos(lat * Math.PI / 180)), G = this.grids();
    for (const g of [G.in, G.out]) for (let i = Math.trunc(Math.floor((lon - dx) / CELL)); i <= Math.floor((lon + dx) / CELL); i++) for (let j = Math.floor((lat - dy) / CELL); j <= Math.floor((lat + dy) / CELL); j++) {
      const [a, b] = g.range(i, j); for (let k = a; k < b; k++) if (!out.has(g.E[k]) && hav(lon, lat, this.gx[g.K[k]] / this.q, this.gy[g.K[k]] / this.q) <= radius) out.add(g.E[k]);
    }
    return out;
  }
  /* For each node, the number of the connected piece of track it is on: all track, or only what is in service */
  islands(service) {
    this._isl ??= {}; const k = service ? 's' : 'a'; if (this._isl[k]) return this._isl[k];
    const at = new Int32Array(this.N).fill(-1), todo = [], shut = this.attrs.map(a => service && (a.net === 'X' || a.net === 'F')); let n = 0;
    for (let s = 0; s < this.N; s++) {
      if (at[s] >= 0) continue; at[s] = n; todo.push(s);
      while (todo.length) { const x = todo.pop(); for (let i = this.aoff[x]; i < this.aoff[x + 1]; i++) { const e = this.adj[i], y = this.eu[e] === x ? this.ev[e] : this.eu[e]; if (at[y] < 0 && !shut[this.eat[e]]) { at[y] = n; todo.push(y); } } }
      n++;
    }
    return this._isl[k] = at;
  }
  /* The nodes within so many track miles of a snap, over track in service */
  around(s, limit) {
    const dist = new Map(), done = new Set(), open = [[s.f * this.emi[s.e], this.eu[s.e]], [(1 - s.f) * this.emi[s.e], this.ev[s.e]]];
    while (open.length) {
      let b = 0; for (let i = 1; i < open.length; i++) if (open[i][0] < open[b][0]) b = i; const [d, n] = open.splice(b, 1)[0]; if (done.has(n) || d > limit) continue; done.add(n);
      for (let i = this.aoff[n]; i < this.aoff[n + 1]; i++) { const e = this.adj[i], a = this.attrs[this.eat[e]].net; if (a === 'X' || a === 'F') continue; const m = this.eu[e] === n ? this.ev[e] : this.eu[e], x = d + this.emi[e]; if (!done.has(m) && x <= limit && x < (dist.get(m) ?? 1e9)) { dist.set(m, x); open.push([x, m]); } }
    }
    return done;
  }
  /* What an edge costs a mile: its kind of track, places kept away from, line speed, and a fallen flag preferred */
  coster(w, emul, fast, flag) { const {eat, mpm} = this; return e => { let x = w[eat[e]]; if (emul) x *= emul.get(e) || 1; if (fast) x *= mpm[e]; return flag && !flag[e] ? x * FLAG_OFF : x; }; }
  least(w, fast) { let hk = Infinity; for (const x of w) if (x < hk) hk = x; return .95 * Math.min(1, hk) * (fast ? this.mpmMin : 1); }
  /* [which of the snaps A, which of B, the cost] of the cheapest way from any of A to any of B, each with a cost of its own: one search */
  bestPair(A, aCost, B, bCost, w, emul, fast, flag) {
    const {eu, ev, emi, nx, ny, adj, aoff, cost, pn, stamp, done, heap} = this, run = ++this.run, wt = this.coster(w, emul, fast, flag), hk = this.least(w, fast), tx = nx[eu[B[0].e]], ty = ny[eu[B[0].e]], ends = new Map(); let best = null, slack = 0;
    B.forEach((b, j) => {
      for (const [n, f] of [[eu[b.e], b.f], [ev[b.e], 1 - b.f]]) { if (!ends.has(n)) ends.set(n, []); ends.get(n).push([bCost[j] + wt(b.e) * f * emi[b.e], j]); slack = Math.max(slack, hav(nx[n], ny[n], tx, ty)); }
      A.forEach((a, i) => { if (a.e === b.e && aCost[i] < Infinity) { const x = aCost[i] + bCost[j] + wt(a.e) * Math.abs(a.f - b.f) * emi[a.e]; if (!best || x < best[2]) best = [i, j, x]; } });
    });
    heap.clear(); const push = (n, c, i) => { if (stamp[n] !== run || c < cost[n]) { stamp[n] = run; cost[n] = c; pn[n] = i; heap.push(c + hk * Math.max(0, hav(nx[n], ny[n], tx, ty) - slack), c, n); } };
    A.forEach((a, i) => { if (aCost[i] < Infinity) { const m = wt(a.e) * emi[a.e]; push(eu[a.e], aCost[i] + a.f * m, i); push(ev[a.e], aCost[i] + (1 - a.f) * m, i); } });
    while (heap.F.length) {
      if (best && heap.F[0] >= best[2]) break; const [c, n] = heap.pop(); if (done[n] === run) continue; done[n] = run;
      for (const [x, j] of ends.get(n) || []) if (!best || c + x < best[2]) best = [pn[n], j, c + x];
      for (let i = aoff[n]; i < aoff[n + 1]; i++) { const e = adj[i], m = eu[e] === n ? ev[e] : eu[e]; if (done[m] !== run) push(m, c + wt(e) * emi[e], pn[n]); }
    }
    return best;
  }
  /* A leg's costs per kind of track */
  weights(amtrak, marks, {prefer, avoid, lines, future} = {}) {
    if (prefer && prefer.size) marks = prefer; else prefer = null;
    return this.attrs.map((a, i) => {
      const ab = a.pas === 'A' || a.pas === 'B'; let f = 1;
      if ((a.net === 'X' || a.net === 'F') && !((lines && lines.has(i)) || (future && future.has(i)))) f *= 6; else if (a.net === 'Y' || a.net === 'I' || a.net === 'S') f *= amtrak && ab ? 1.3 : 4;
      if (amtrak && !ab) f *= 2.5;
      if (marks && marks.size && ![...marks].some(m => a.acc.has(m))) f *= prefer ? 1.6 : 1.2;
      if (avoid && a.owners.some(m => avoid.has(m))) f *= 4;
      if (lines && lines.has(i)) f *= .4;
      return f;
    });
  }
  /* The Navigator's: with a mark, track it neither owns nor has rights on costs 40 times as much */
  navWeights(mark) {
    if (!this.navW.has(mark)) this.navW.set(mark, this.attrs.map(a => (a.net === 'X' || a.net === 'F' ? 1e6 : a.net === 'Y' || a.net === 'I' || a.net === 'S' ? 2 : 1) * (mark && !a.acc.has(mark) && !a.own.has(mark) ? 40 : 1)));
    return this.navW.get(mark);
  }
  /* The cheapest path between two snaps: {miles, edges: [[edge, miles, points]...]}, or null */
  path(a, b, w, emul = null, fast = false, flag = null) {
    const {eu, ev, emi, nx, ny, adj, aoff, cost, mi, pn, pe, stamp, done, heap, N} = this, run = ++this.run, DST = N, hk = this.least(w, fast);
    const ea = a.e, eb = b.e, tx = nx[eu[eb]], ty = ny[eu[eb]], wt = this.coster(w, emul, fast, flag);
    heap.clear();
    const push = (n, c, m, p, e) => { if (stamp[n] !== run || c < cost[n]) { stamp[n] = run; cost[n] = c; mi[n] = m; pn[n] = p; pe[n] = e; heap.push(n === DST ? c : c + hk * hav(nx[n], ny[n], tx, ty), c, n === DST ? -2 : n); } };
    const ma = emi[ea], mb = emi[eb], wa = wt(ea), wb = wt(eb);
    push(eu[ea], wa * a.f * ma, a.f * ma, -1, ea); push(ev[ea], wa * (1 - a.f) * ma, (1 - a.f) * ma, -1, ea);
    if (ea === eb) push(DST, wa * Math.abs(a.f - b.f) * ma, Math.abs(a.f - b.f) * ma, -1, ea);
    let ok = false;
    while (heap.F.length) {
      let [c, n] = heap.pop(); if (n === -2) { ok = true; break; }
      if (done[n] === run) continue; done[n] = run;
      if (n === ev[eb]) push(DST, c + wb * (1 - b.f) * mb, mi[n] + (1 - b.f) * mb, n, eb); else if (n === eu[eb]) push(DST, c + wb * b.f * mb, mi[n] + b.f * mb, n, eb);
      for (let i = aoff[n]; i < aoff[n + 1]; i++) { const e = adj[i], m = eu[e] === n ? ev[e] : eu[e]; if (done[m] !== run) push(m, c + wt(e) * emi[e], mi[n] + emi[e], n, e); }
    }
    if (!ok) return null;
    const steps = []; for (let n = DST; n !== -1; n = pn[n]) steps.push([pn[n], pe[n], n]); steps.reverse();
    const tidy = s => s.filter((p, i) => !i || p[0] !== s[i - 1][0] || p[1] !== s[i - 1][1]), edges = [];
    for (const [p, e, n] of steps) {
      const G = this.geom(e); let seq, m;
      if (p === -1 && n === DST) {
        if (a.pt || b.pt) { const A = a.pt || G[a.k], B = b.pt || G[b.k]; seq = tidy([A, ...(a.f <= b.f ? G.slice(a.k + 1, (b.pt ? b.k : b.k - 1) + 1) : G.slice(b.k + 1, (a.pt ? a.k : a.k - 1) + 1).reverse()), B]); }
        else seq = a.k <= b.k ? G.slice(a.k, b.k + 1) : G.slice(b.k, a.k + 1).reverse();
        m = Math.abs(a.f - b.f) * emi[e];
      } else if (p === -1) {
        const back = n === eu[e]; seq = a.pt ? tidy([a.pt, ...(back ? G.slice(0, a.k + 1).reverse() : G.slice(a.k + 1))]) : back ? G.slice(0, a.k + 1).reverse() : G.slice(a.k); m = (back ? a.f : 1 - a.f) * emi[e];
      } else if (n === DST) {
        const on = p === eu[e]; seq = b.pt ? tidy([...(on ? G.slice(0, b.k + 1) : G.slice(b.k + 1).reverse()), b.pt]) : on ? G.slice(0, b.k + 1) : G.slice(b.k).reverse(); m = (on ? b.f : 1 - b.f) * emi[e];
      } else { seq = p === eu[e] ? G : G.reverse(); m = emi[e]; }
      edges.push([e, m, seq]);
    }
    return {miles: mi[DST], edges};
  }
}

const mergeRuns = items => { const out = []; for (const it of items) { if (out.length && out[out.length - 1][0] === it[0]) out[out.length - 1][1] += it[1]; else out.push([...it]); } return out; };
const GOOD = 95, NAV_COLOUR = {shortest: '#1b1b1b', fastest: '#882255', steered: '#6a3d9a'};

class Rail {
  constructor(net, ref, log = {}) {
    this.net = net; this.ref = ref; this.log = log;          // log: {legs (rows of train_log.csv), schedule (rows)}
    for (const [e, name] of net.info.future) { const G = net.geom(e), m = G[Math.floor(G.length / 2)]; ref.future.set((name.toLowerCase().match(/[a-z0-9&]+/g) || []).join(' '), [m[0], m[1], 'future trackage']); }
    this.stops = new Map(ref.ref.trainStops); this.milesMemo = new Map();
    this.logged = {}; for (const l of log.legs || []) { const m = /^No\.\s*(\d+)\s+([^"“(/]+)/.exec(l.service.trim()); if (m && m[2].trim() && !/\bNo\./.test(m[2])) this.logged[m[1]] = m[2].trim(); }
  }
  snapPoint(lon, lat, amtrak) {
    for (const p of Object.values(this.ref.places)) if (p.track && Math.abs((p.lon || 0) - lon) < 1e-6 && Math.abs((p.lat || 0) - lat) < 1e-6) { const s = this.net.snapLine(lon, lat, p.track); if (s) return s; break; }
    return this.net.snap(lon, lat, amtrak);
  }
  edgesBy(lon, lat, within) {
    this._by ??= new Map(); const k = `${lon},${lat},${within}`; if (this._by.has(k)) return this._by.get(k); if (this._by.size > 400) this._by.clear();
    const dy = within / 69, dx = within / Math.max(10, 69 * Math.cos(lat * Math.PI / 180)), r = this.net.edgesIn(lon - dx, lat - dy, lon + dx, lat + dy); this._by.set(k, r); return r;
  }
  mayUse(e, mark) { const a = this.net.attrs[this.net.eat[e]]; return a.net !== 'X' && a.net !== 'F' && !(mark && !a.acc.has(mark) && !a.own.has(mark)); }
  tied(lon, lat) { return Object.values(this.ref.places).some(p => p.track && Math.abs((p.lon || 0) - lon) < 1e-6 && Math.abs((p.lat || 0) - lat) < 1e-6); }
  /* The snaps of the places a route runs through, moved where need be so that track joins them all: the nearest to Denver Union Station is
     the airport line, which nothing joins. tiers: true = by track in service, false = by any. */
  together(pts, snaps, mark = null, tiers = [false], within = 3) {
    if (snaps.length < 2 || snaps.some(s => !s)) return snaps; const net = this.net;
    for (const service of tiers) {
      const at = net.islands(service), of = s => at[net.eu[s.e]]; if (new Set(snaps.map(of)).size === 1) return snaps;
      const choices = pts.map(([x, y], i) => {
        const pools = new Map(), got = new Map([[of(snaps[i]), snaps[i]]]);
        for (const e of this.edgesBy(x, y, within)) if (this.mayUse(e, mark)) { const k = at[net.eu[e]]; if (!pools.has(k)) pools.set(k, [[], []]); pools.get(k)['MO'.includes(net.attrs[net.eat[e]].net) ? 0 : 1].push(e); }
        for (const [k, two] of pools) for (const pool of two) if (pool.length && !got.has(k)) { const h = net.snapEdges(x, y, pool); if (h && h.d <= within) got.set(k, h); }
        return got;
      });
      const far = k => choices.reduce((a, c) => a + c.get(k).d, 0), common = [...choices[0].keys()].filter(k => choices.every(c => c.has(k))).sort((a, b) => far(a) - far(b) || a - b);
      if (common.length) return choices.map(c => c.get(common[0]));
    }
    return snaps;
  }
  /* The snap, and those on other tracks beside it that it doesn't join nearby: Sacramento's nearest is the light rail */
  beside(lon, lat, snap, mark) {
    this._bs ??= new Map(); const id = `${lon},${lat},${snap.e},${mark}`; if (this._bs.has(id)) return this._bs.get(id);
    const net = this.net, reach = snap.d + BESIDE, out = [snap]; let near = [];
    for (const e of this.edgesBy(lon, lat, reach)) if (e !== snap.e && 'MO'.includes(net.attrs[net.eat[e]].net) && this.mayUse(e, mark)) { const h = net.snapEdges(lon, lat, [e]); if (h && h.d <= reach) near.push(h); }
    near.sort((a, b) => a.d - b.d || a.e - b.e);
    while (near.length && out.length < 4) { const last = out[out.length - 1], seen = net.around(last, BESIDE_JOINED); near = near.filter(h => h.e !== last.e && !seen.has(net.eu[h.e]) && !seen.has(net.ev[h.e])); if (near.length) out.push(near[0]); }
    this._bs.set(id, out); return out;
  }
  /* Net.path from each place to the next, by whichever of the tracks beside each costs least over the whole way; null if they aren't joined.
     gain: leave the nearest tracks only to save more than this many miles. */
  paths(pts, snaps, w, {emul = null, fast = false, flag = null, mark = null, gain = 0} = {}) {
    const net = this.net, run = ss => { const out = []; for (let i = 0; i + 1 < ss.length; i++) { const r = net.path(ss[i], ss[i + 1], w, emul, fast, flag); if (!r) return null; out.push(r); } return out; };
    const cands = pts.map(([x, y], i) => this.tied(x, y) ? [snaps[i]] : this.beside(x, y, snaps[i], mark)); if (!cands.some(c => c.length > 1)) return run(snaps);
    const off = c => c.map(s => s.d - c[0].d), froms = []; let cost = off(cands[0]), pick = null;
    for (let k = 1; k < cands.length; k++) {
      const here = cands[k], extra = off(here);
      if (k === cands.length - 1) { const g = net.bestPair(cands[k - 1], cost, here, extra, w, emul, fast, flag); if (!g) return null; pick = [g[1]]; froms.push({[g[1]]: g[0]}); }
      else { const got = here.map((t, j) => net.bestPair(cands[k - 1], cost, [t], [extra[j]], w, emul, fast, flag)); if (!got.some(Boolean)) return null; froms.push(Object.fromEntries(got.map((g, j) => [j, g && g[0]]))); cost = got.map(g => g ? g[2] : Infinity); }
    }
    for (const f of froms.reverse()) pick.push(f[pick[pick.length - 1]]); pick.reverse();
    const better = run(cands.map((c, i) => c[pick[i]])), plain = gain ? run(snaps) : null, len = r => r.reduce((a, x) => a + x.miles, 0);
    return plain && better && len(plain) - len(better) <= gain ? plain : better;
  }
  /* 1 for each edge that was these fallen flags' about 1950; a joint company's track is each owner's */
  flagTrack(codes) {
    this._ft ??= new Map(); const id = [...codes].sort().join(); if (this._ft.has(id)) return this._ft.get(id);
    const joint = this.ref.ref.flagJoint || {}, want = this.net.info.flagCodes.map(c => !!c && (codes.has(c) || (joint[c] || []).some(o => codes.has(o)))), on = new Uint8Array(this.net.E); let any = false;
    for (let e = 0; e < on.length; e++) if (want[this.net.flag[e]]) on[e] = any = 1; const r = any ? on : null; this._ft.set(id, r); return r;
  }
  navSnap(lon, lat, mark, within = 3) {
    const net = this.net;
    const ok = this.edgesBy(lon, lat, within).filter(e => { const a = net.attrs[net.eat[e]]; return a.net !== 'X' && a.net !== 'F' && !(mark && !a.acc.has(mark) && !a.own.has(mark)); });
    for (const pool of [ok.filter(e => 'MO'.includes(net.attrs[net.eat[e]].net)), ok]) { const h = pool.length ? net.snapEdges(lon, lat, pool) : null; if (h && h.d <= within) return h; }
    return null;
  }
  candidates(a, b, within = 3) {
    const net = this.net, near = ([lon, lat]) => { const s = new Set(); for (const e of this.edgesBy(lon, lat, within)) { const t = net.attrs[net.eat[e]]; if (t.net === 'M' || t.net === 'O') { t.acc.forEach(m => s.add(m)); t.own.forEach(m => s.add(m)); } } return s; };
    const A = near(a), B = near(b); return [...A].filter(m => B.has(m)).sort();
  }
  route(pts, mark = null, fast = false) {
    if (mark && mark.startsWith('flag:')) return this.flagRoute(pts, mark.slice(5));
    const snaps = this.together(pts, pts.map(p => this.navSnap(p[0], p[1], mark)), mark, [true, false]), who = mark ? `${mark} track` : 'track in service', bad = snaps.indexOf(null);
    if (bad >= 0) return {ok: false, mark, why: `no ${who} within 3 miles of the ${bad === 0 ? 'start' : bad === pts.length - 1 ? 'end' : 'Via point ' + bad}`};
    const got = this.paths(pts, snaps, this.net.navWeights(mark), {fast, mark}); if (!got) return {ok: false, mark, why: `no connected ${who} between them`};
    return this.pack(got.reduce((a, r) => a + r.miles, 0), got.flatMap(r => r.edges), mark, [snaps[0].d, snaps[snaps.length - 1].d]);
  }
  /* Keeps to what a fallen flag owned about 1950 where that makes sense: other track costs FLAG_OFF times as much */
  flagRoute(pts, code) {
    const mark = 'flag:' + code, steer = this.ref.flagSteer(code), on = this.flagTrack(new Set([code])); if (!on) return {ok: false, mark, flag: code, steer, why: `no track is marked ${code} in the fallen flags yet`};
    const snaps = this.together(pts, pts.map(p => this.navSnap(p[0], p[1], null)), null, [true, false]); if (snaps.includes(null)) return {ok: false, mark, flag: code, steer, why: 'no track in service within 3 miles of one of the places'};
    const got = this.paths(pts, snaps, this.net.navWeights(null), {flag: on}); if (!got) return {ok: false, mark, flag: code, steer, why: 'no connected track in service between them'};
    const miles = got.reduce((a, r) => a + r.miles, 0), edges = got.flatMap(r => r.edges), r = this.pack(miles, edges, null), mine = edges.reduce((a, [e, m]) => a + (on[e] ? m : 0), 0);
    return Object.assign(r, {mark, flag: code, steer, pct: 100 * mine / (miles || 1), off: miles - mine, unknown: Math.max(0, miles - r.flags.reduce((a, f) => a + f[1], 0))});
  }
  pack(miles, edges, mark, ends = [null, null]) {
    const net = this.net, hand = [], lines = [], flags = {}, groups = {}; let on = 0, minutes = 0; const line = [];
    for (const [e, m, seq] of edges) {
      const i = net.eat[e], a = net.attrs[i], key = net.key[i], name = a.name ? titleCase(a.name) : ''; minutes += m * net.mpm[e];
      if (mark && (a.acc.has(mark) || a.own.has(mark))) on += m;
      if (hand.length && hand[hand.length - 1][0] === key) hand[hand.length - 1][1] += m; else hand.push([key, m]);
      const l = lines[lines.length - 1]; if (l && l[0] === name && l[2] === key) l[1] += m; else lines.push([name, m, key]);
      if (m > 0) { const c = net.info.flagCodes[net.flag[e]]; if (c) flags[c] = (flags[c] || 0) + m; groups[key] = (groups[key] || 0) + m; }
      for (let k = line.length ? 1 : 0; k < seq.length; k++) line.push(seq[k][0], seq[k][1]);
    }
    const tot = miles || 1, big = Math.max(1, .01 * tot), sum = Object.values(groups).reduce((a, b) => a + b, 0) || 1, order = Object.entries(groups).sort((a, b) => b[1] - a[1]), col = this.ref.colours(order.map(g => g[0]));
    const over = hand.filter(h => h[1] >= big);
    return {ok: true, mark, miles, minutes, pct: mark ? 100 * on / tot : null, off: mark ? miles - on : 0, ends, line: Float64Array.from(line), edges: edges.map(x => [x[0], x[1]]),
      owners: order.map(([k, m]) => ({key: k, name: k.split('/').map(x => this.ref.names[x] || x).join(' & '), miles: m, pct: 100 * m / sum, colour: col[k]})),
      flags: Object.entries(flags).sort((a, b) => b[1] - a[1]).map(([k, m]) => [net.info.flagNames[k] || k, m]),
      hand: mergeRuns(over.length ? over : hand), lines: mergeRuns(lines.filter(l => l[1] >= big && l[0]))};
  }
  /* ---- the steered route: what a leg with these ends, Via points, steering and train would be drawn along */
  plan(q) {
    const ref = this.ref, errors = [], items = parseSteer(q.steer), ends = {}, seen = new Set(), pts = [];
    for (const it of items) {
      if (it.kind !== 'start' && it.kind !== 'end') continue;
      if (seen.has(it.kind)) { errors.push(`"${it.raw}": only the first ${it.kind}: line is used`); continue; } seen.add(it.kind);
      const c = ref.point(it.text); if (!c) return null; ends[it.kind] = [it.text, ...c];
    }
    const names = [q.o, ...(q.via || []), q.d];
    for (let i = 0; i < names.length; i++) {
      const which = i === 0 ? 'start' : i === names.length - 1 ? 'end' : ''; if (ends[which]) { const [t, x, y, src] = ends[which]; pts.push({n: `${which}: ${t}`, x, y, src, free: !src.includes('Amtrak')}); continue; }
      const c = ref.place(names[i]); if (!c) return null; pts.push({n: names[i], x: c[0], y: c[1], src: c[2]});
    }
    const prefer = new Set(), flags = new Set(), avoid = new Set(), lines = new Set(), keepOff = [], hidden = [];
    for (const it of items) {
      if (it.kind === 'start' || it.kind === 'end') continue;
      if (it.kind === 'prefer') { const r = ref.preferOf(it.text); if (r.marks) r.marks.forEach(m => prefer.add(m)); else if (!r.flags) errors.push(`"${it.raw}": unknown railroad`); else if (!this.flagTrack(r.flags)) errors.push(`"${it.raw}": no track is marked so in the fallen flags yet`); else r.flags.forEach(c => flags.add(c)); continue; }
      if (it.kind === 'avoid') { const r = it.radius == null ? ref.railroad(it.text) : null; if (r) { r.forEach(m => avoid.add(m)); continue; } const c = ref.point(it.text); if (!c) return null; keepOff.push([c[0], c[1], it.radius || 10]); continue; }
      if (it.kind === 'line') { const r = this.net.linesMatching(it.text); if (r.length) r.forEach(x => lines.add(x)); else errors.push(`"${it.raw}": no line by that name`); continue; }
      const c = ref.point(it.text); if (!c) return null; hidden.push({n: it.text, x: c[0], y: c[1], src: c[2]});
    }
    let lo = 1;
    for (const h of hidden) {
      let best = null; for (let i = lo; i < pts.length; i++) { const a = pts[i - 1], b = pts[i], c = hav(a.x, a.y, h.x, h.y) + hav(h.x, h.y, b.x, b.y) - hav(a.x, a.y, b.x, b.y); if (!best || c < best[0]) best = [c, i]; }
      pts.splice(best[1], 0, h); lo = best[1] + 1;
    }
    if (!hidden.length && !(q.via || []).length) { const s = this.stopsBetween(q).map(c => ref.byCode.get(c)).filter(r => r && r.lat && r.lon).map(r => ({n: r.code, x: +r.lon, y: +r.lat, src: 'schedule'})); pts.splice(1, 0, ...s); }
    return {pts, prefer, flags, avoid, lines, keepOff, errors, hidden, ends};
  }
  stopsBetween(q) {
    const nums = trainNumbers(q.service || ''); if (!nums.length) return [];
    const o = this.ref.station(q.o), d = this.ref.station(q.d); if (!o || !d) return [];
    let best = [], found = false; const at = (text, r) => { const c = this.ref.codesOf(text, r); return c.find(x => nums.some(t => (this.stops.get(t) || []).some(s => s.includes(x)))) || r.code; }, from = at(q.o, o), to = at(q.d, d);
    for (const t of nums) { for (const seq of this.stops.get(t) || []) { const i = seq.indexOf(from), j = seq.indexOf(to); if (i >= 0 && i < j && (!found || j - i - 1 > best.length)) { best = seq.slice(i + 1, j); found = true; } } if (found) break; }
    return best;
  }
  steered(q) {
    const p = this.plan(q); if (!p) return {ok: false, why: 'a place in the steering isn’t known', errors: []};
    const net = this.net, op = this.ref.operator(q.service || ''), amtrak = !!trainNumbers(q.service || '').length && op === 'Amtrak', emul = new Map();
    for (const [x, y, r] of p.keepOff) for (const e of net.edgesNear(x, y, r)) emul.set(e, 10);
    const at = p.pts.map(t => [t.x, t.y]), snaps = this.together(at, p.pts.map(t => this.snapPoint(t.x, t.y, amtrak && !t.free))), marks = this.ref.opMarks[op];
    const points = [...p.hidden.map(h => [h.x, h.y, h.n]), ...Object.entries(p.ends).map(([k, v]) => [v[1], v[2], `${k}: ${v[0]}`])];
    if (snaps.includes(null)) return {ok: false, why: 'no track near one of those points', errors: p.errors, points};
    const future = new Set(snaps.map(s => net.eat[s.e]).filter(i => net.attrs[i].net === 'F'));
    const w = net.weights(amtrak, marks ? new Set(marks) : null, {prefer: p.prefer, avoid: p.avoid.size ? p.avoid : null, lines: p.lines.size ? p.lines : null, future: future.size ? future : null});
    const got = this.paths(at, snaps, w, {emul: emul.size ? emul : null, flag: p.flags.size ? this.flagTrack(p.flags) : null, gain: LEG_GAIN}); if (!got) return {ok: false, why: 'no connected track through those points', errors: p.errors, points};
    return Object.assign(this.pack(got.reduce((a, r) => a + r.miles, 0), got.flatMap(r => r.edges), null), {errors: p.errors, points});
  }
  describe(text) {
    const out = [], seen = new Set(), ref = this.ref;
    for (const it of parseSteer(text)) {
      const {kind: k, text: t} = it; if ((k === 'start' || k === 'end') && seen.has(k)) { out.push([false, `“${it.raw}”: only the first ${k}: line is used`]); continue; } seen.add(k);
      if (k === 'prefer') {
        const r = ref.preferOf(t), was = r.marks && ref.flagCodes(t), who = r.flags && [...r.flags].sort().map(c => ref.flagTitle(c)).join(' and '); let ok = !!r.marks, say = `“${t}”: unknown railroad`;
        if (r.flags) { ok = !!this.flagTrack(r.flags); say = ok ? `prefer what was ${who} about 1950` : `${who}: no track is marked so in the fallen flags yet`; }
        else if (ok) say = 'prefer ' + [...r.marks].sort().join(', ') + (was ? ` as it is today (for the ${ref.flagName([...was][0])} of 1950: prefer flag ${[...was][0]})` : '');
        out.push([ok, say]); continue;
      }
      if (k === 'avoid' && it.radius == null && ref.railroad(t)) { out.push([true, `keep off ${[...ref.railroad(t)].sort().join(', ')} lines`]); continue; }
      if (k === 'line') { const n = [...new Set(this.net.linesMatching(t).map(i => titleCase(this.net.attrs[i].name)))].sort(); out.push([!!n.length, n.length ? `follow ${n.slice(0, 3).join(', ')}${n.length > 3 ? ` (+${n.length - 3} more)` : ''}` : `“${t}”: no line by that name`]); continue; }
      const c = ref.point(t), what = {start: 'begin the line at', end: 'end the line at', avoid: 'keep away from', point: 'pass'}[k];
      out.push([!!c, c ? `${what} ${t}: ${c[2]}${k === 'avoid' ? `, ${it.radius || 10} mi` : ''}` : `“${t}”: not a place this app knows`]);
    }
    return out;
  }
  /* ---- everything the Navigator shows. Gives the routes one by one through `give`; `rest` lets a newer question in. */
  async explore(q, give, rest = async () => true) {
    const ref = this.ref, bad = [], find = t => { const c = t ? ref.point(t) : null; if (!c) bad.push(t || 'a place'); return c; };
    q = {...q, o: ref.town(q.o), d: ref.town(q.d), via: (q.via || []).map(v => ref.town(v)).filter(Boolean)};
    const o = find(q.o), d = find(q.d), via = q.via.map(find); if (bad.length) { give({error: `Can’t find ${bad.map(b => `“${b}”`).join(', ')}.`}); return; }
    const pts = [o, ...via, d], pins = [[o[0], o[1], q.o], ...via.map((v, i) => [v[0], v[1], q.via[i]]), [d[0], d[1], q.d]];
    const short = this.route(pts); give({pins, row: this.row('shortest', short, short, q)}); if (!await rest()) return;
    if ((q.steer || '').trim() || (q.service || '').trim()) { const s = this.steered(q); give({row: this.row('steered', s, short, q)}); if (!await rest()) return; }
    const fast = this.route(pts, null, true); if (fast.ok) give({row: this.row('fastest', fast, short, q)}); if (!await rest()) return;
    const marks = this.candidates(o, d); for (const m of q.asked || []) if (!marks.includes(m)) marks.push(m);
    for (let i = 0; i < marks.length; i++) { const r = this.route(pts, marks[i]); give({row: this.row('mark:' + marks[i], r, short, q), left: marks.length - i - 1}); if (!await rest()) return; }
    give({end: true, noCarriers: !marks.length});
  }
  row(key, r, short, q) {
    const n = this.ref.names, m = r.mark, base = short.ok ? short.miles : 0, notes = [];
    const label = {steered: 'Steered, as a leg would be drawn', shortest: 'Shortest', fastest: 'Fastest at line speed'}[key] || (r.flag ? `Preferring ${this.ref.flagTitle(r.flag)}, c. 1950` : n[m] && n[m] !== m ? `${n[m]} (${m})` : m);
    if (!r.ok) notes.push(r.why); else { if (r.ends[0] > .5) notes.push(`starts ${r.ends[0].toFixed(1)} mi from its track`); if (r.ends[1] > .5) notes.push(`ends ${r.ends[1].toFixed(1)} mi from its track`); if (r.flag) { if (r.unknown >= 1) notes.push(`${Math.round(r.unknown)} mi of it isn’t in the fallen flags table`); } else if (m && r.off >= .1) notes.push(`${r.off.toFixed(1)} mi without ${m} rights`); }
    if (r.errors && r.errors.length) notes.push(...r.errors);
    return {key, mark: m || null, flag: r.flag || '', steer: r.steer || (m ? `prefer ${m}` : ''), label, ok: r.ok, note: notes.join('; '), good: !m || (r.pct || 0) >= GOOD, colour: NAV_COLOUR[key] || null, miles: r.miles, minutes: r.minutes, pct: r.pct, more: key === 'shortest' || !base || !r.ok ? null : r.miles - base,
      line: r.line, owners: r.owners, hand: r.hand && r.hand.map(([k, v]) => [k.split('/').map(x => n[x] || x).join('/'), v, k]), lines: r.lines, flags: r.flags, points: r.points, service: key === 'steered' ? q.service : ''};
  }
  /* ---- trains */
  timetable() {
    if (!this.tt) { this.tt = new Map(); for (const r of this.log.schedule || []) { const k = r.train + ' ' + r.code; let v = this.tt.get(k); if (!v) this.tt.set(k, v = {arr: [], dep: []}); v[r.event].push([+(r.day || 1), +r.local_time.slice(0, 2) * 60 + +r.local_time.slice(2)]); } for (const v of this.tt.values()) for (const k of ['arr', 'dep']) v[k].sort((a, b) => a[0] - b[0] || a[1] - b[1]); }
    return this.tt;
  }
  assistStation(text) {
    const t = (text || '').trim(), ref = this.ref; if (!t) return null;
    if (/^[A-Za-z]{3}$/.test(t) && ref.byCode.has(t.toUpperCase())) return ref.byCode.get(t.toUpperCase());
    const r = ref.station(t); if (r) return r; const c = ref.point(t); if (!c) return null;
    let best = null; for (const s of ref.stations) if (s.lat && s.lon) { const d = hav(c[0], c[1], +s.lon, +s.lat); if (d <= 8 && (!best || d < best[0])) best = [d, s]; } return best && best[1];
  }
  cityOf(c) { const r = this.ref.byCode.get(c) || {}; return r.city && r.state ? this.ref.label(r) : c; }
  trainMiles(codes) {
    const id = codes.join(); if (this.milesMemo.has(id)) return this.milesMemo.get(id);
    const net = this.net, snaps = codes.map(c => this.ref.byCode.get(c)).filter(r => r && r.lat && r.lon).map(r => this.snapPoint(+r.lon, +r.lat, true)).filter(Boolean); let tot = snaps.length > 1 ? 0 : null;
    if (tot != null) { const w = this.amW ??= net.weights(true, null); for (let i = 0; i + 1 < snaps.length; i++) { const r = net.path(snaps[i], snaps[i + 1], w); if (!r) { tot = null; break; } tot += r.miles; } }
    this.milesMemo.set(id, tot); return tot;
  }
  /* Every Amtrak train that calls at the first place and later the second (and at Via stations, in order) */
  trainsBetween(q, others = true) {
    const o = this.assistStation(q.o), d = this.assistStation(q.d), miss = [[q.o, o], [q.d, d]].filter(x => !x[1]).map(x => `“${x[0]}”`);
    if (miss.length) return {trains: [], note: `No Amtrak station at or within 8 miles of ${miss.join(' or ')}.`};
    if (o.code === d.code) return {trains: [], note: 'Both ends are the same Amtrak station.'};
    const vias = (q.via || []).map(v => this.assistStation(v)).filter(Boolean).map(r => r.code), tt = this.timetable(), now = new Date(), day = parseDate(q.date) || [now.getFullYear(), now.getMonth() + 1, now.getDate()];
    const off = r => utcOff(r.tz || this.ref.tz(`${r.city}, ${r.state}`), ...day), z = off(o) - off(d), seen = new Set(), rows = [], hm = m => String(Math.floor(m / 60)).padStart(2, '0') + String(m % 60).padStart(2, '0');
    const no = {arr: [], dep: []}, at = (t, c) => tt.get(t + ' ' + c) || no;
    for (const [train, seqs] of this.stops) {
      if (/^\d+$/.test(train) && +train >= 3000) continue;                     // Thruway buses
      for (const seq of seqs) {
        const i = seq.indexOf(o.code), j = seq.indexOf(d.code); if (i < 0 || i >= j) continue;
        const mid = seq.slice(i + 1, j); let k = 0, ok = true; for (const v of vias) { const x = mid.indexOf(v, k); if (x < 0) { ok = false; break; } k = x + 1; } if (!ok) continue;
        const A = at(train, o.code), B = at(train, d.code), deps = A.dep.length ? A.dep : A.arr, arrs = B.arr.length ? B.arr : B.dep; if (!arrs.length) continue;
        deps.forEach(([dd, dm], vi) => {
          const [ad, am] = arrs[Math.min(vi, arrs.length - 1)], mins = ad * 1440 + am - dd * 1440 - dm + z, id = [train, dm, am, ad - dd].join(); if (mins <= 0 || seen.has(id)) return; seen.add(id);
          const name = this.ref.trainName(train, this.logged); rows.push({train, label: `No. ${train}${name ? ' ' + name : ''}`, dep: hm(dm), arr: hm(am), plus: Math.max(0, ad - dd), minutes: mins, codes: seq.slice(i, j + 1), ends: `${this.cityOf(seq[0])} – ${this.cityOf(seq[seq.length - 1])}`, version: vi, stops: mid.length});
        });
      }
    }
    rows.sort((a, b) => a.dep < b.dep ? -1 : a.dep > b.dep ? 1 : a.minutes - b.minutes);
    const pats = new Set(); for (const r of rows) { const id = r.codes.join(); if (this.milesMemo.has(id) || pats.size < 14) { pats.add(id); r.miles = this.trainMiles(r.codes); } }
    if (others) {                                    // a city's name alone: its other stations' trains too, those that skip the main one
      const have = new Set(rows.map(r => r.train)), called = c => this.ref.byCode.get(c).station;
      for (const a of this.ref.codesOf(q.o, o)) for (const b of this.ref.codesOf(q.d, d)) if ((a !== o.code || b !== d.code) && a !== b) {
        const more = this.trainsBetween({...q, o: a, d: b}, false).trains.filter(r => !have.has(r.train)); for (const r of more) { have.add(r.train); r.label += ` (${[[a, o], [b, d]].filter(x => x[0] !== x[1].code).map(x => called(x[0])).join(', ')})`; } rows.push(...more);
      }
      rows.sort((a, b) => a.dep < b.dep ? -1 : a.dep > b.dep ? 1 : a.minutes - b.minutes);
    }
    const any = rows.find(r => r.miles); for (const r of rows) { r.miles ??= any ? any.miles : null; r.mph = r.miles ? r.miles / (r.minutes / 60) : null; }
    return {trains: rows, from: [o.code, this.cityOf(o.code)], to: [d.code, this.cityOf(d.code)], note: rows.length ? '' : `No Amtrak train in the timetable calls at ${o.code} and then ${d.code}${vias.length ? ' by way of the Via stations' : ''}.`};
  }
  /* One train's stops, for each stopping pattern and each version of its timetable */
  train(no) {
    const tt = this.timetable(), out = [], hm = m => String(Math.floor(m / 60)).padStart(2, '0') + String(m % 60).padStart(2, '0'), seen = new Set();
    for (const seq of this.stops.get(no) || []) {
      const first = tt.get(no + ' ' + seq[0]), n = Math.max(1, first ? first.dep.length || first.arr.length : 1);
      for (let v = 0; v < n; v++) {
        const at = (c, ev) => { const x = tt.get(no + ' ' + c), l = x ? x[ev] : []; return l.length ? l[Math.min(v, l.length - 1)] : null; };
        const rows = seq.map(c => { const a = at(c, 'arr'), d = at(c, 'dep'), r = this.ref.byCode.get(c) || {}; return {code: c, city: this.cityOf(c), arr: a ? hm(a[1]) : '', dep: d ? hm(d[1]) : '', day: (a || d || [1])[0], tz: r.tz || ''}; }), id = JSON.stringify(rows); if (!seen.has(id)) { seen.add(id); out.push(rows); }
      }
    }
    return {no, name: this.ref.trainName(no, this.logged), versions: out};
  }
  /* Track in a box, for the map close in: [[owner key, points...]...] */
  tracks([x0, y0, x1, y1]) {
    const net = this.net, out = []; for (const e of net.edgesIn(x0, y0, x1, y1)) { const i = net.eat[e], a = net.attrs[i], g = new Float64Array(2 * net.glen[e]); for (let k = 0, j = net.goff[e]; k < g.length; k += 2, j++) { g[k] = net.gx[j] / net.q; g[k + 1] = net.gy[j] / net.q; } out.push([a.net, net.key[i], a.name, g]); }
    return out;
  }
  /* The track nearest a spot tapped on the map */
  trackAt(lon, lat, within) {
    const net = this.net, dy = within / 69, dx = within / Math.max(10, 69 * Math.cos(lat * Math.PI / 180)), h = net.snapEdges(lon, lat, net.edgesIn(lon - dx, lat - dy, lon + dx, lat + dy)); if (!h || h.d > within) return null;
    const i = net.eat[h.e], a = net.attrs[i], n = this.ref.names, flag = net.info.flagCodes[net.flag[h.e]];
    return {line: a.name ? titleCase(a.name) : '', owners: a.owners.map(m => n[m] && n[m] !== m ? `${n[m]} (${m})` : m), rights: [...a.acc].filter(m => !a.owners.includes(m)).sort(), kind: {M: 'main line', O: 'other line', Y: 'yard', I: 'industrial track', S: 'siding', X: 'out of service', F: 'future track'}[a.net] || '', mph: net.mph[h.e], flag: flag ? net.info.flagNames[flag] || flag : '', pt: h.pt};
  }
}

/* The worker's side: one question at a time; a newer Navigator question stops an older one */
if (typeof WorkerGlobalScope !== 'undefined' && self instanceof WorkerGlobalScope) {
  let rail = null, latest = 0; const queue = [];
  const handle = async m => {
    if (m.op === 'init') { const net = rail ? rail.net : new Net(m.rail, m.net); rail = new Rail(net, new Ref(m.ref, {...m.own, stations: readCsv(m.text.stations)}), {legs: readCsv(m.text.legs), schedule: readCsv(m.text.schedule)}); postMessage({id: m.id, ok: true}); return; }
    if (m.op === 'explore') { await rail.explore(m.q, part => postMessage({id: m.id, part}), async () => { await new Promise(r => setTimeout(r)); return latest === m.id; }); postMessage({id: m.id, ok: true}); return; }
    postMessage({id: m.id, ok: true, value: rail[m.op](...m.args)});
  };
  let busy = Promise.resolve();
  onmessage = e => { const m = e.data; if (m.op === 'explore') latest = m.id; else if (m.op === 'stop') { latest = 0; return; } busy = busy.then(() => handle(m)).catch(err => postMessage({id: m.id, error: String(err && err.message || err)})); };
}
if (typeof module !== 'undefined') Object.assign(globalThis, {Net, Rail, readBlocks});
