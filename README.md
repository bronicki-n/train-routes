# Train Routes

A train routing sandbox for phone and iPad: type a trip leg by leg, steer it (via points, prefer or avoid a railroad,
follow a line), and see the route on a map with miles, line-speed running time and who owns the track.

It runs Log Studio's own routing engine (`py/logkit.py`, `py/logmap.py`) in the browser with
[Pyodide](https://pyodide.org), over the North American Rail Network (USDOT/FRA, public domain), Natural Earth and
Amtrak station data, with Log Studio's saved places. No logged trips or people.

Open it at https://bronicki-n.github.io/train-routes/ and add it to the home screen: after the first visit it works offline.

- `index.html` the page · `sb_api.py` the bridge to the engine · `sw.js` offline cache · `data/` rail data
- Updating the data: rebuild `Train Routes data.zip` in Log Studio's folder and copy its files into `data/`.
