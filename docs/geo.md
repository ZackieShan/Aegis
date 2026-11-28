# Map data on hand

Place names, boundaries, heights and the compass, read from files on this server. No model, no network.
It answers the assistant (`map_lookup`), the screens (`/api/geo/*`) and any other program on the machine
(`scripts/aegis-geo --json`, or `from services.geo import …`).

## What it answers

| Question | How | Needs |
|---|---|---|
| Which county and state is this point in? | `regions.locate(lat, lon)` | boundaries |
| How high is the ground here? | `elevation.height(lat, lon)` | elevation tiles, or world relief |
| How much climbing between A and B? Highest point? Grade? | `elevation.profile(a, b)` | elevation |
| Can B be seen from A? Will a VHF/UHF radio reach? | `elevation.sight(a, b, eye, target, bend)` | elevation |
| Where is Mount X / Lake Y / Z Creek? | `names.find(name, kind, near)` | names |
| What water / towns / hospitals / peaks are near here? | `names.nearby(lat, lon, kind, within_km)` | names |
| What town is this postal code? | `names.postcode(code)` | postcodes |
| What is the magnetic declination? | `magnetic.field(lat, lon)` | nothing (built in) |
| When is high and low water? Is the tide rising? | `tides.highs_and_lows(station, start, days)`, `tides.now(station)` | tide stations (`<data>/reference/tides/stations.json`, from `fetch-tides.py`; the US Northeast by default) |
| All of it for one point | `here.describe(lat, lon)` | whatever is installed |

Every set is optional. A missing one means that question is answered "not installed", never an error.
`map_position` (the Almanac) now gives the magnetic bearing beside every true bearing.

## Where the data lives

One folder: the setting `geo_dir`, else `$AEGIS_GEO_DIR`, else `/data/geodata`. It is bulk and not private,
so it belongs on the data drive; `scripts/geo/fetch-geodata.sh` refuses to write to the drive that holds
the home folder.

```
<geo>/names/          allCountries.zip (or one country), admin1CodesASCII.txt, admin2Codes.txt, countryInfo.txt
<geo>/postcodes/      allCountries.zip
<geo>/boundaries/     cb_2024_us_county_500k.zip, cb_2024_us_state_500k.zip
<geo>/elevation/skadi/N39/N39W106.hgt.gz     one per degree square
<geo>/elevation/world.i16 + world.json       made from ETOPO 2022 by `aegis-geo build relief`
<geo>/index/names.db                         made by `aegis-geo build names`
<geo>/natural-earth/  streets/  basemap/  photon/     fetched and kept for what comes next (below)
```

```
scripts/geo/fetch-geodata.sh small                    # names, postcodes, boundaries, Natural Earth, world relief (~3.5 GB)
scripts/geo/fetch-geodata.sh elevation -125 24 -66 50 # 30 m heights for the lower 48 (~13 GB)
scripts/geo/fetch-geodata.sh streets basemap address-search
scripts/aegis-geo status
```

## For other programs

```
scripts/aegis-geo here "Leadville, CO" --json
scripts/aegis-geo between "39.25,-106.29" "Mount Elbert" --eye 10 --radio --json
scripts/aegis-geo near "home" --kind water --km 15 --json
```

`GET /api/geo`, `/api/geo/here`, `/find`, `/near`, `/height`, `/between`, `/declination`, `/postcode` return the
same figures to a signed-in screen (see `routes/geo_routes.py`). A place is always a town, a named feature,
coordinates in any notation, or `home`.

## Sources and licences

GeoNames (CC BY 4.0) · US Census cartographic boundaries (public domain) · Mapzen/AWS terrain tiles (SRTM, USGS 3DEP
and others) · NOAA ETOPO 2022 (public domain) · World Magnetic Model 2025, NOAA/NCEI and BGS (public domain; the
coefficients are `services/geo/WMM.COF`, valid to 2030 — replace the file when WMM2030 is issued) · Natural Earth
(public domain) · OpenStreetMap contributors (ODbL) for streets, the basemap and the address index.

## Not built yet

A map on screen (the planet basemap file with a viewer), turn-by-turn routing and address search (from the
streets extract), contour and hill-shade drawing, public-land boundaries, USGS topo sheets, time-zone and world
country polygons. The folders and downloads for the first three are already in the catalogue (`services/geo/store.py`).

## Tides

Computed from NOAA's 37 harmonic constants per station (Schureman's method), so any date works with no network. 250 harmonic and 436
secondary stations from Chesapeake Bay to Maine are installed; `fetch-tides.py S N W E` fetches another box. Against NOAA's own
predictions for December 2026 at Bridgeport, New London, Kings Point, Boston and Portland: within 2 cm and 2 minutes. Heights are above
MLLW (a chart's zero). Weather is not in it. Tidal currents are not built.

## Checks

`tests/test_geo.py`: declination against NOAA's published test values; a made-up degree tile, name list and
two-county shapefile for the rest. Line of sight is over bare ground from a 30 m survey — no trees or buildings.
