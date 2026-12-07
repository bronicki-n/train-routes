# Train Routes

A train routing sandbox for phone and iPad: type a trip leg by leg, steer it (via points, prefer or avoid a railroad,
follow a line), and see the route on a map with miles, line-speed running time and who owns the track.

It runs Log Studio's own routing engine (`py/logkit.py`, `py/logmap.py`) in the browser with
[Pyodide](https://pyodide.org), over the North American Rail Network (USDOT/FRA, public domain), Natural Earth and
Amtrak station data, with Log Studio's saved places. No logged trips or people.

Open it at https://bronicki-n.github.io/train-routes/ and add it to the home screen: after the first visit it works offline.

- `log.html` **Log Studio Lite**: the owner's log on the iPad (and the Fold). Reads it, and edits it as change
  records that the private repository takes in by itself (the Mac decides clashes). Touch or Desktop layout, chosen
  in the header. This public site holds no log data
  and no Log Studio code: the page fetches both from the owner's private repository with their token (kept in the
  browser) and keeps a copy on the device for offline use. `lite_api.py` is its bridge to the engine.
- `index.html` the page · `sb_api.py` the bridge to the engine · `sw.js` offline cache · `data/` rail data
- Updating the data: rebuild `Train Routes data.zip` in Log Studio's folder and copy its files into `data/`.
