// Train Routes and Log Editor offline and quick to open (the Editor's log and code are kept by the page itself, in
// IndexedDB; GitHub's API is never cached here). Everything comes from the device once it's there, without asking the
// network, so ANY change to the site (pages, code, map data) needs a new CACHE name here: the browser looks at this file
// at each opening, and a new one fetches the pages afresh and takes over. 'log-editor-engine' is Log Editor's saved Python.
const CACHE = 'train-routes-v75';
const PY = 'pyodide-v0.28.3';           // the Python runtime (its address holds the version): kept when the pages change
const OWN = ['./', 'index.html', 'sb_api.py', 'manifest.webmanifest', 'icon-180.png', 'icon-512.png',
             'log.html', 'lite_api.py', 'lite_more.py', 'more.js', 'desk.js', 'touch.js', 'finder.js', 'recovery.js', 'catering.js', 'staffing.js', 'riders.js', 'way.js', 'virtuals.js', 'orgchart.js', 'still.js', 'manifest-lite.webmanifest', 'icon-editor-180.png', 'icon-editor-512.png'];
self.addEventListener('install', e => { e.waitUntil(caches.open(CACHE).then(c => c.addAll(OWN.map(f => new Request(f, {cache: 'reload'}))))); self.skipWaiting(); });
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE && k !== PY && k !== 'log-editor-engine').map(k => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', e => {
  const req = e.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  const own = url.origin === self.location.origin;
  if (own && url.pathname.includes('/helper/')) return;            // Log Helper's files: the Android app keeps its own copies
  if (!own && !url.href.startsWith('https://cdn.jsdelivr.net/pyodide/') && !url.href.startsWith('https://fonts.')) return;
  const code = own && (req.mode === 'navigate' || /\.(html|py|js|webmanifest)$/.test(url.pathname) || url.pathname.endsWith('/'));
  if (code) {                       // this version's own files, from the cache: a new sw.js brings the new ones all at once
    e.respondWith(caches.open(CACHE).then(async c => (await c.match(req, {ignoreSearch: true})) || fetch(req).then(r => { if (r && r.ok) c.put(req, r.clone()); return r; }).catch(() => new Response('Offline and not saved yet', {status: 503}))));
    return;
  }
  e.respondWith(caches.open(own ? CACHE : PY).then(async c => {
    const hit = await c.match(req, {ignoreSearch: true});
    if (hit) return hit;
    const fresh = fetch(req).then(r => { if (r && r.ok) c.put(req, r.clone()); return r; }).catch(() => null);
    const r = await fresh;
    return r || new Response('Offline and not saved yet', {status: 503});
  }));
});
