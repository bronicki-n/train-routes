// Train Routes offline: the page, its engine and data, and the Python runtime are kept on the device after the first
// visit. Own files: shown from the cache at once and refreshed in the background. The Python runtime: from the cache.
const CACHE = 'train-routes-v1';
const OWN = ['./', 'index.html', 'sb_api.py', 'manifest.webmanifest', 'icon-180.png', 'icon-512.png'];
self.addEventListener('install', e => { e.waitUntil(caches.open(CACHE).then(c => c.addAll(OWN))); self.skipWaiting(); });
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', e => {
  const req = e.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  const own = url.origin === self.location.origin;
  if (!own && !url.href.startsWith('https://cdn.jsdelivr.net/pyodide/') && !url.href.startsWith('https://fonts.')) return;
  e.respondWith(caches.open(CACHE).then(async c => {
    const hit = await c.match(req, {ignoreSearch: true});
    const fresh = fetch(req).then(r => { if (r && r.ok) c.put(req, r.clone()); return r; }).catch(() => null);
    if (hit) { if (own) e.waitUntil(fresh); return hit; }
    const r = await fresh;
    return r || new Response('Offline and not saved yet', {status: 503});
  }));
});
