# The store map's own files

Everything is served from Smako, so no map service sees who looks at the map.

| File | From | Licence |
| --- | --- | --- |
| `lib/maplibre-gl*` | MapLibre GL JS 6.22.0 | BSD-3-Clause (`maplibre-gl-LICENSE.txt`) |
| `lib/pmtiles.js` | PMTiles 4.5.0 | BSD-3-Clause (`pmtiles-LICENSE.txt`) |
| `fonts/*` | Noto Sans glyphs from protomaps/basemaps-assets | SIL OFL 1.1 (`OFL.txt`) |
| `lund-malmo-20261214.pmtiles` | Protomaps daily build 2026-12-14, cut to Lund and Malmö | OpenStreetMap data, ODbL: "© OpenStreetMap" must be visible on the map |
| `logos/*` | Wikimedia Commons | The chains' trademarks. Owner decision 2026-12-15: used for now; set `LOGOS = false` in `../map.js` to show names instead |

A new area needs a new cut of the map file. Outside it the map is blank but the shops are still shown.
