"""Where the map data is kept, and what is there.

One folder holds it all. It is large and none of it is private, so it lives on
the bulk data drive, not beside the application: the setting ``geo_dir``, else
``$AEGIS_GEO_DIR``, else ``/data/geodata``. Every set is optional — a missing
one means that question cannot be answered, never an error at start-up.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, List

DEFAULT = "/data/geodata"

# name → where it sits, what fetches it, what it is for. Sizes are the downloads, in GB.
SETS: List[Dict[str, object]] = [
    {"name": "names", "folder": "names", "gb": 0.45, "licence": "GeoNames, CC BY 4.0",
     "gives": "every named place and feature in the world — towns, peaks, lakes, springs, passes — with position, height and time zone",
     "files": ["https://download.geonames.org/export/dump/allCountries.zip", "https://download.geonames.org/export/dump/admin1CodesASCII.txt",
               "https://download.geonames.org/export/dump/admin2Codes.txt", "https://download.geonames.org/export/dump/countryInfo.txt"]},
    {"name": "postcodes", "folder": "postcodes", "gb": 0.02, "licence": "GeoNames, CC BY 4.0",
     "gives": "postal codes to towns and positions, about a hundred countries",
     "files": ["https://download.geonames.org/export/zip/allCountries.zip"]},
    {"name": "boundaries", "folder": "boundaries", "gb": 0.02, "licence": "US Census Bureau, public domain",
     "gives": "which US state and county a position is in",
     "files": ["https://www2.census.gov/geo/tiger/GENZ2024/shp/cb_2024_us_county_500k.zip", "https://www2.census.gov/geo/tiger/GENZ2024/shp/cb_2024_us_state_500k.zip"]},
    {"name": "elevation", "folder": "elevation/skadi", "gb": 13.0, "licence": "Mapzen terrain tiles (SRTM, USGS 3DEP and others), public domain / open",
     "gives": "the height of the ground to about 30 m, for profiles, climbs and line of sight (one file per degree square)",
     "files": ["https://s3.amazonaws.com/elevation-tiles-prod/skadi/N39/N39W106.hgt.gz  (pattern; scripts/geo/fetch-geodata.sh takes a region)"]},
    {"name": "world-relief", "folder": "elevation", "gb": 1.7, "licence": "NOAA ETOPO 2022, public domain",
     "gives": "the height of the ground and the depth of the sea anywhere, to about 1 km",
     "files": ["https://www.ngdc.noaa.gov/thredds/fileServer/global/ETOPO2022/30s/30s_surface_elev_netcdf/ETOPO_2022_v1_30s_N90W180_surface.nc"]},
    {"name": "natural-earth", "folder": "natural-earth", "gb": 0.8, "licence": "Natural Earth, public domain",
     "gives": "world countries, coasts, rivers and a shaded-relief picture, for drawing small-scale maps",
     "files": ["https://naciscdn.org/naturalearth/packages/natural_earth_vector.gpkg.zip", "https://naciscdn.org/naturalearth/10m/raster/NE1_HR_LC_SR_W_DR.zip"]},
    {"name": "streets", "folder": "streets", "gb": 12.3, "licence": "OpenStreetMap contributors, ODbL",
     "gives": "the roads, trails and addresses of the United States — the source for routing and address search",
     "files": ["https://download.geofabrik.de/north-america/us-latest.osm.pbf"]},
    {"name": "basemap", "folder": "basemap", "gb": 140.0, "licence": "Protomaps / OpenStreetMap contributors, ODbL",
     "gives": "a zoomable street map of the whole planet in one file, for a map on screen",
     "files": ["https://build.protomaps.com/20261120.pmtiles"]},
    {"name": "address-search", "folder": "photon", "gb": 101.0, "licence": "Photon / OpenStreetMap contributors, ODbL",
     "gives": "finding a street address or business by typing it, worldwide",
     "files": ["https://download1.graphhopper.com/public/photon-db-latest.tar.bz2"]},
]


def root() -> Path:
    chosen = ""
    try:
        from src.settings import load_settings
        chosen = str(load_settings().get("geo_dir") or "").strip()
    except Exception:
        chosen = ""
    return Path(os.path.expanduser(chosen or os.environ.get("AEGIS_GEO_DIR") or DEFAULT))


def folder(name: str) -> Path:
    for one in SETS:
        if one["name"] == name:
            return root() / str(one["folder"])
    return root() / name


def index() -> Path:
    return root() / "index"


def _size(target: Path) -> int:
    total = 0
    if target.is_dir():
        for base, _dirs, files in os.walk(target):
            for name in files:
                try:
                    total += os.path.getsize(os.path.join(base, name))
                except OSError:
                    pass
    return total


def status() -> Dict[str, object]:
    """What is installed, set by set, and what each would add."""
    from services.geo import elevation, names, regions

    base = root()
    ready = {"names": names.count(), "postcodes": names.postcodes(), "boundaries": regions.count(), "elevation": elevation.tiles(),
             "world-relief": 1 if elevation.world_path().is_file() else 0}
    sets = []
    for one in SETS:
        where = base / str(one["folder"])
        have = ready.get(str(one["name"]))
        if have is None:
            have = 1 if (where.is_dir() and any(where.iterdir())) else 0
        sets.append({"name": one["name"], "installed": bool(have), "count": int(have), "gives": one["gives"], "download_gb": one["gb"],
                     "licence": one["licence"], "folder": str(where)})
    from services.geo import tides
    return {"folder": str(base), "present": base.is_dir(), "magnetic": True, "tide_stations": tides.count(), "sets": sets}
