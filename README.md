# Train Routes

A train routing sandbox for phone and iPad: type a trip leg by leg, steer it (via points, prefer or avoid a railroad,
follow a line), and see the route on a map with miles, line-speed running time and who owns the track.

It runs Log Studio's own routing engine (`py/logkit.py`, `py/logmap.py`) in the browser with
[Pyodide](https://pyodide.org), over the North American Rail Network (USDOT/FRA, public domain), Natural Earth and
Amtrak station data, with Log Studio's saved places. No logged trips or people.

Open it at https://bronicki-n.github.io/train-routes/ and add it to the home screen: after the first visit it works offline.

- `log.html` **Log Editor** (Log Studio Lite until 23 Dec 2026): the owner's log away from the Mac: the iPad, the Fold's
  app and any browser. Reads it, and edits it as change records that the private repository takes in by itself (the Mac
  decides clashes). Dressed like Log Helper; `touch.js` is the Touch layout, `desk.js` Desktop (chosen in Settings),
  `more.js` what both share. This public site holds no log data and no Log Studio code: the page fetches both from the
  owner's private repository with their token (kept in the browser) and keeps a copy on the device for offline use.
  `lite_api.py` and `lite_more.py` are its bridge to the engine. Saved settings keep their old `lite.` names.
  It opens from the copy on the device and looks at GitHub meanwhile (`takeIn`); Python comes back from a memory snapshot
  taken after the engine's code was loaded (`startPython`, `freeze`; Pyodide's `_makeSnapshot`, experimental: one is kept
  per version of the code, and a start from it that doesn't finish throws it away).
- **Publishing**: raise `CACHE` in `sw.js` with every change to the site, map data included, or devices keep the old files.
- `index.html` the page · `sb_api.py` the bridge to the engine · `sw.js` offline cache · `data/` rail data
- `helper/` **Log Helper**: the screens and the packed rail data of the owner's Android reference app (a sidecar for a
  phone: Navigator, waypoints, trains, and the log read-only). The app carries a copy and takes newer ones from here by
  `helper/manifest.json`. It isn't a web page: opened in a browser it shows no log. `rail.js` is `py/logmap.py`'s routing
  in JavaScript. After changing `helper/`, `data/` or `py/`, run `python3 tools/make_helper.py` (or `... manifest` when only
  the pages changed) so the version goes up.
- Updating the data: rebuild `Train Routes data.zip` in Log Studio's folder and copy its files into `data/`.
