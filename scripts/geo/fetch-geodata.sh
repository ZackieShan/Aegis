#!/usr/bin/env bash
# Download map data into the geo folder (scripts/aegis-geo root — by default /data/geodata)
# and build the lookups. Resumable: run it again after an interruption.
#
#   fetch-geodata.sh small                      names, postcodes, boundaries, natural-earth, relief  (~3.5 GB)
#   fetch-geodata.sh elevation W S E N          30 m height tiles for a box, e.g. the lower 48:  -125 24 -66 50  (~13 GB)
#   fetch-geodata.sh streets                    OpenStreetMap extract of the United States (12 GB)
#   fetch-geodata.sh basemap                    the whole-planet street map in one file (140 GB)
#   fetch-geodata.sh address-search             the Photon address index (101 GB)
#   fetch-geodata.sh names postcodes …          any of the sets by name
#
# The data is bulk and belongs on the data drive: this refuses to write to the
# drive that holds your home folder unless AEGIS_GEO_ALLOW_HOME=1.
set -u
HERE="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
PY="$REPO/venv/bin/python"; [ -x "$PY" ] || PY=python3
GEO="$("$PY" "$REPO/scripts/aegis-geo" root)" || exit 2
[ $# -ge 1 ] || { sed -n '2,13p' "$0"; exit 2; }

parent="$GEO"; while [ ! -e "$parent" ]; do parent="$(dirname "$parent")"; done
if [ "$(stat -c %d "$parent")" = "$(stat -c %d "$HOME")" ] && [ "${AEGIS_GEO_ALLOW_HOME:-0}" != "1" ]; then
  echo "refusing: $GEO is on the same drive as $HOME. Mount the data drive (or set geo_dir), or AEGIS_GEO_ALLOW_HOME=1." >&2; exit 3
fi
mkdir -p "$GEO" || exit 2
note() { echo "$(date '+%F %T') $*" | tee -a "$GEO/fetch-status.txt"; }
get() { # get <folder> <url> [name]
  mkdir -p "$GEO/$1"
  local name="${3:-$(basename "$2")}"
  if [ -f "$GEO/$1/$name" ] && [ ! -f "$GEO/$1/$name.aria2" ]; then return 0; fi
  note "START $1/$name"
  if aria2c --dir="$GEO/$1" --out="$name" --continue=true --max-connection-per-server=4 --split=4 --min-split-size=64M \
       --file-allocation=none --auto-file-renaming=false --console-log-level=warn --summary-interval=120 "$2"; then
    note "OK    $1/$name $(du -h "$GEO/$1/$name" | cut -f1)"
  else note "FAIL  $1/$name"; return 1; fi
}

build_names=0
while [ $# -gt 0 ]; do
  case "$1" in
    small) set -- small-done names postcodes boundaries natural-earth relief "${@:2}" ;;
    names)
      get names https://download.geonames.org/export/dump/allCountries.zip
      for f in admin1CodesASCII.txt admin2Codes.txt countryInfo.txt; do get names "https://download.geonames.org/export/dump/$f"; done
      build_names=1 ;;
    postcodes) get postcodes https://download.geonames.org/export/zip/allCountries.zip; build_names=1 ;;
    boundaries)
      get boundaries https://www2.census.gov/geo/tiger/GENZ2024/shp/cb_2024_us_county_500k.zip
      get boundaries https://www2.census.gov/geo/tiger/GENZ2024/shp/cb_2024_us_state_500k.zip ;;
    natural-earth)
      get natural-earth https://naciscdn.org/naturalearth/packages/natural_earth_vector.gpkg.zip
      get natural-earth https://naciscdn.org/naturalearth/10m/raster/NE1_HR_LC_SR_W_DR.zip ;;
    relief)
      get elevation https://www.ngdc.noaa.gov/thredds/fileServer/global/ETOPO2022/30s/30s_surface_elev_netcdf/ETOPO_2022_v1_30s_N90W180_surface.nc \
        && { [ -f "$GEO/elevation/world.i16" ] || { note "building the world relief grid"; (cd "$REPO" && uv run --quiet --with h5py --with numpy python scripts/aegis-geo build relief "$GEO/elevation/ETOPO_2022_v1_30s_N90W180_surface.nc") | tee -a "$GEO/fetch-status.txt"; }; } ;;
    streets) get streets https://download.geofabrik.de/north-america/us-latest.osm.pbf ;;
    basemap) get basemap https://build.protomaps.com/20261120.pmtiles planet.pmtiles ;;
    address-search) get photon https://download1.graphhopper.com/public/photon-db-latest.tar.bz2 ;;
    elevation)
      [ $# -ge 5 ] || { echo "elevation needs a box: W S E N (whole degrees)" >&2; exit 2; }
      w=$2; s=$3; e=$4; n=$5; shift 4
      list="$GEO/elevation/skadi/.wanted.txt"; mkdir -p "$GEO/elevation/skadi"; : > "$list"; wanted=0
      for ((lat=s; lat<n; lat++)); do for ((lon=w; lon<e; lon++)); do
        a=$([ $lat -ge 0 ] && printf 'N%02d' $lat || printf 'S%02d' $((-lat))); o=$([ $lon -ge 0 ] && printf 'E%03d' $lon || printf 'W%03d' $((-lon)))
        [ -f "$GEO/elevation/skadi/$a/$a$o.hgt.gz" ] && [ ! -f "$GEO/elevation/skadi/$a/$a$o.hgt.gz.aria2" ] && continue
        printf 'https://s3.amazonaws.com/elevation-tiles-prod/skadi/%s/%s%s.hgt.gz\n  dir=%s\n' "$a" "$a" "$o" "$GEO/elevation/skadi/$a" >> "$list"; wanted=$((wanted+1))
      done; done
      note "START elevation tiles: $wanted to fetch for $w $s $e $n"
      # Sea-only squares do not exist on the server; those 404s are expected.
      aria2c -i "$list" --continue=true --max-concurrent-downloads=6 --auto-file-renaming=false --console-log-level=error --summary-interval=300 >/dev/null 2>&1
      note "OK    elevation tiles: $(find "$GEO/elevation/skadi" -name '*.hgt.gz' | wc -l) on hand" ;;
    small-done) : ;;
    *) echo "unknown set: $1" >&2; exit 2 ;;
  esac
  shift
done
if [ "$build_names" = 1 ]; then note "building the name lookup"; (cd "$REPO" && "$PY" scripts/aegis-geo build names) 2>&1 | tail -n 4 | tee -a "$GEO/fetch-status.txt"; fi
note "DONE"; "$PY" "$REPO/scripts/aegis-geo" status
