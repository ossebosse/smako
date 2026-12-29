# The store map's own files

Everything is served from Smako, so no map service sees who looks at the map.

| File | From | Licence |
| --- | --- | --- |
| `lib/maplibre-gl*` | MapLibre GL JS 6.22.0 | BSD-3-Clause (`maplibre-gl-LICENSE.txt`) |
| `lib/pmtiles.js` | PMTiles 4.5.0 | BSD-3-Clause (`pmtiles-LICENSE.txt`) |
| `fonts/*` | Noto Sans glyphs from protomaps/basemaps-assets | SIL OFL 1.1 (`OFL.txt`) |
| `lund-malmo-20261214.pmtiles` | Protomaps daily build 2026-12-14, cut to Lund and Malmö | OpenStreetMap data, ODbL: "© OpenStreetMap" must be visible on the map |
| `sverige-20261228.pmtiles` | Protomaps daily build 2026-12-28, cut to 10.5–24.5° E, 55–69.2° N, zoom 0–8 (377 tiles copied unchanged; owner approval 2026-12-29) | OpenStreetMap data, ODbL: "© OpenStreetMap" must be visible on the map |
| `stockholm-20261228.pmtiles` | Protomaps daily build 2026-12-28, cut to 17.76–18.21° E, 59.22–59.44° N, zoom 9–14 (612 tiles copied unchanged) | OpenStreetMap data, ODbL: "© OpenStreetMap" must be visible on the map |
| `logos/*` | Wikimedia Commons | The chains' trademarks. Owner decision 2026-12-15: used for now; set `LOGOS = false` in `../map.js` to show names instead |

The file for Sweden is drawn at every zoom, and from zoom 9 the detailed files on top of it. A place without a detailed file shows the rough map (big roads, water, towns) closer up.

A new area: `python scripts/map_cut.py size` tells how big a cut is, `cut` makes the file. Add its name to `DETAILS` in `../map.js`.
