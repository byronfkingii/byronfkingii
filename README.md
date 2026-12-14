# byronfkingii

Personal website. Runs on Render via Docker.

Edit `public/index.html` to change the page. Run locally with `node server.js`.

## Home-page globe

`public/earth/` is the paper globe shown on the home page (embedded with `/earth/?embed=1`).
Terrain is static: ETOPO 2022 heights at 1 arc-minute (`g3/`) and 15 arc-seconds over land (`g4/`).

The weather layers replay **yesterday (UTC)**. Every morning at 06:17 UTC the
`Earth globe daily data` workflow runs `earth-pipeline/daily.py`, which fetches and builds:

| File | Layer | Source |
|---|---|---|
| `catlas.webp` | clouds, 24 hourly frames | NOAA GMGSI longwave IR composite |
| `pratlas.webp` | rain / snow / freezing rain, hourly | NOAA GFS 0.25° |
| `windatlas.webp` | 10 m wind, hourly | NOAA GFS 0.25° |
| `curatlas.webp` | ocean currents, last 30 days | HYCOM ESPC-D-V02 |
| `cryo2.png` | snow cover and sea ice | NOAA IMS 4 km, NSIDC Sea Ice Index |
| `meta.json` | date, Kp index for the aurora | GFZ Potsdam |

It force-pushes them to the `earth-data` branch (one commit, so the repo does not grow), and
`server.js` serves `/earth/data/*` from that branch with a one-hour cache. To rebuild a day by hand,
run the workflow from the Actions tab with a date, or locally:
`pip install -r earth-pipeline/requirements.txt && OUT=public/earth/data python earth-pipeline/daily.py 2026-12-13`
(a local `public/earth/data/` copy takes priority over the branch).
