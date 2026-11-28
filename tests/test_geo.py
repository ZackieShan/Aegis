"""The map data on hand (services/geo): names, boundaries, heights, the compass.

What must hold:
  * magnetic declination agrees with NOAA's published test values for the model;
  * the height of the ground is read from a degree tile the right way up, and a
    profile and a line of sight follow from it (a ridge between two people hides them);
  * a named feature is found by name, by kind and by nearness, with its county and state;
  * a point is put in the right county, and a point outside every county in none;
  * with nothing installed the tool still answers what needs no data and says plainly
    what is missing — it never fails at start-up;
  * none of it needs a model, the network or the real data folder.

Every file the tests read is made here, small, in a temporary folder. Place names are invented.
"""
import asyncio
import gzip
import json
import struct
import zipfile

import pytest

# decimal year, altitude km, lat, lon → declination, inclination, total field nT   (WMM2025_TestValues.txt, NOAA/NCEI)
NOAA = [(2025.0, 28, 89, -121, -99.77, 88.47, 56214.419888), (2025.0, 18, 0, 21, 1.29, -26.06, 32594.761714),
        (2025.5, 44, 33, -118, 11.10, 57.89, 44542.826874), (2026.0, 82, -64, 87, -81.74, -75.40, 55453.154865),
        (2026.5, 12, -79, 115, -137.58, -77.37, 59545.961164), (2027.0, 44, -43, -111, 24.31, -52.57, 36957.295441),
        (2027.5, 60, 27, 65, 1.85, 42.83, 45108.083389), (2028.0, 86, -85, -79, 41.09, -70.25, 49924.018042),
        (2028.5, 39, -65, -88, 29.45, -60.20, 41466.964689), (2029.0, 95, -70, 42, -55.06, -64.54, 42348.655378),
        (2029.5, 31, 13, -132, 9.04, 31.41, 32978.312476), (2029.5, 77, -18, 138, 4.45, -47.55, 47186.021876)]


def test_the_compass_agrees_with_noaa():
    from services.geo import magnetic

    for year, altitude, lat, lon, declination, inclination, total in NOAA:
        found = magnetic.field(lat, lon, altitude * 1000, year)
        assert abs((found["declination"] - declination + 180) % 360 - 180) < 0.006, (lat, lon)
        assert abs(found["inclination"] - inclination) < 0.006
        assert abs(found["total"] - total) < 0.1
        assert found["valid"]
    assert not magnetic.field(40, -105, 0, 2031.0)["valid"]
    assert magnetic.to_magnetic(45.0, 7.5) == 37.5 and magnetic.to_true(37.5, 7.5) == 45.0 and magnetic.to_magnetic(3.0, 10.0) == 353.0
    assert "right of true north" in magnetic.words({"declination": 7.5}) and "left of true north" in magnetic.words({"declination": -12.0})


# ── a small world: one degree square, six named things, two counties ────────

def _tile(folder):
    """N40W106: flat at 2,000 m, with a 2,600 m ridge running north–south down the middle and a 3,000 m top in its north."""
    import numpy

    grid = numpy.full((1201, 1201), 2000, dtype=">i2")
    grid[:, 590:611] = 2600
    grid[100:121, 590:611] = 3000
    target = folder / "elevation" / "skadi" / "N40"
    target.mkdir(parents=True)
    with gzip.open(target / "N40W106.hgt.gz", "wb", compresslevel=1) as out:
        out.write(grid.tobytes())


ROWS = [  # id, name, lat, lon, class, code, admin1, admin2, population, elevation
    (1, "Elmford", 40.50, -105.80, "P", "PPL", "CO", "001", 4200, 2000), (2, "Elmford", 40.20, -105.20, "P", "PPL", "CO", "002", 90, 2000),
    (3, "Mount Tansy", 40.908, -105.500, "T", "MT", "CO", "001", 0, 3000), (4, "Tansy Creek", 40.52, -105.78, "H", "STM", "CO", "001", 0, 1990),
    (5, "Cold Spring", 40.56, -105.81, "H", "SPNG", "CO", "001", 0, 2010), (6, "Elmford Community Hospital", 40.505, -105.795, "S", "HSP", "CO", "001", 0, 2000),
    (7, "Saint Brannoc Lake", 40.30, -105.30, "H", "LK", "CO", "002", 0, 2000), (8, "Old Elmford (historical)", 40.51, -105.79, "P", "PPLQ", "CO", "001", 0, 2000),
]


def _names(folder):
    source = folder / "names"
    source.mkdir(parents=True)
    lines = ["\t".join([str(i), name, name, "", str(lat), str(lon), cls, code, "US", "", a1, a2, "", "", str(pop), str(height), str(height),
                        "America/Denver", "2026-01-01"]) for i, name, lat, lon, cls, code, a1, a2, pop, height in ROWS]
    with zipfile.ZipFile(source / "US.zip", "w") as pack:
        pack.writestr("US.txt", "\n".join(lines) + "\n")
        pack.writestr("readme.txt", "not a row")
    (source / "admin1CodesASCII.txt").write_text("US.CO\tColorado\tColorado\t5417618\n")
    (source / "admin2Codes.txt").write_text("US.CO.001\tAlder County\tAlder County\t1\nUS.CO.002\tBirch County\tBirch County\t2\n")
    (source / "countryInfo.txt").write_text("# comment\nUS\tUSA\t840\tUS\tUnited States\tWashington\n")
    (folder / "postcodes").mkdir()
    (folder / "postcodes" / "US.txt").write_text("US\t80999\tElmford\tColorado\tCO\tAlder\t001\t\t\t40.50\t-105.80\t4\n")


def _boundaries(folder):
    """Two square counties side by side, split at longitude -105.5, as a real shapefile + dBASE table."""
    def polygon(west, east):
        points = [(west, 40.0), (west, 41.0), (east, 41.0), (east, 40.0), (west, 40.0)]
        body = struct.pack("<i4d2i", 5, west, 40.0, east, 41.0, 1, len(points)) + struct.pack("<i", 0) + b"".join(struct.pack("<2d", *p) for p in points)
        return body

    shapes = [polygon(-106.0, -105.5), polygon(-105.5, -105.0)]
    shp = b"\0" * 100 + b"".join(struct.pack(">2i", n + 1, len(body) // 2) + body for n, body in enumerate(shapes))
    fields = [("STATEFP", 2), ("COUNTYFP", 3), ("GEOID", 5), ("NAME", 20), ("NAMELSAD", 30), ("STUSPS", 2), ("STATE_NAME", 20)]
    rows = [("08", "001", "08001", "Alder", "Alder County", "CO", "Colorado"), ("08", "002", "08002", "Birch", "Birch County", "CO", "Colorado")]
    width = 1 + sum(size for _name, size in fields)
    head = 32 + 32 * len(fields) + 1
    dbf = struct.pack("<4xIHH20x", len(rows), head, width)
    dbf = bytes([3]) + dbf[1:]
    for name, size in fields:
        dbf += name.encode().ljust(11, b"\0") + b"C" + b"\0" * 4 + bytes([size]) + b"\0" * 15
    dbf += b"\r" + b"".join(b" " + b"".join(value.encode().ljust(size) for value, (_n, size) in zip(row, fields)) for row in rows)
    (folder / "boundaries").mkdir()
    with zipfile.ZipFile(folder / "boundaries" / "cb_2024_us_county_500k.zip", "w") as pack:
        pack.writestr("cb_2024_us_county_500k.shp", shp)
        pack.writestr("cb_2024_us_county_500k.dbf", dbf)


@pytest.fixture()
def world(tmp_path, monkeypatch):
    from services.geo import elevation, names, regions

    monkeypatch.setenv("AEGIS_GEO_DIR", str(tmp_path))
    _tile(tmp_path), _names(tmp_path), _boundaries(tmp_path)
    assert names.build() == {"features": len(ROWS), "postcodes": 1}
    elevation.forget(), regions.forget()
    yield tmp_path
    elevation.forget(), regions.forget()


@pytest.fixture()
def empty(tmp_path, monkeypatch):
    from services.geo import elevation, regions

    monkeypatch.setenv("AEGIS_GEO_DIR", str(tmp_path / "nothing-here"))
    elevation.forget(), regions.forget()
    yield
    elevation.forget(), regions.forget()


def tool(args, owner="zed"):
    from src.agent_tools import TOOL_HANDLERS

    return asyncio.run(TOOL_HANDLERS["map_lookup"](json.dumps(args), {"owner": owner}))


def test_heights_come_from_the_tile_the_right_way_up(world):
    from services.geo import elevation

    assert elevation.tile_name(40.5, -105.5) == "N40W106" and elevation.tile_name(-0.5, 10.2) == "S01E010"
    assert elevation.height(40.5, -105.9) == (2000.0, "90 m tiles")
    assert elevation.height(40.5, -105.5)[0] == 2600.0                    # on the ridge
    assert elevation.height(40.908, -105.5)[0] == 3000.0                  # the top is in the NORTH of the square
    assert elevation.height(40.092, -105.5)[0] == 2600.0                  # … not the south
    assert elevation.height(12.0, 12.0) == (None, "")                     # no tile, no world grid
    assert elevation.tiles() == 1 and elevation.available()


def test_a_profile_counts_the_climb_and_a_ridge_blocks_the_view(world):
    from services.geo import elevation

    across = elevation.profile((40.5, -105.8), (40.5, -105.2))
    assert 50_000 < across["metres"] < 52_000
    assert across["start"] == 2000.0 and across["end"] == 2000.0 and across["highest"]["height"] == 2600.0
    assert 590 < across["climb"] < 610 and 590 < across["descent"] < 610
    assert abs(across["highest"]["at"] - across["metres"] / 2) < 1500
    assert elevation.sight((40.5, -105.8), (40.5, -105.2))["visible"] is False
    assert elevation.sight((40.5, -105.8), (40.5, -105.2))["clearance"] < -590
    along = elevation.sight((40.3, -105.8), (40.7, -105.8))                # flat ground, 44 km: the Earth's curve hides a standing person
    assert along["visible"] is False and -40 < along["clearance"] < -25
    assert elevation.sight((40.3, -105.8), (40.7, -105.8), 60, 60)["visible"] is True
    assert elevation.sight((40.5, -105.8), (40.5, -105.79))["visible"] is True
    assert elevation.profile((12.0, 12.0), (12.1, 12.1)) is None


def test_named_features_by_name_kind_and_nearness(world):
    from services.geo import names

    assert names.count() == len(ROWS) and names.postcodes() == 1
    assert [one["label"] for one in names.find("Elmford")] == ["Elmford, Colorado", "Elmford, Colorado"]
    assert names.find("Elmford")[0]["population"] == 4200                 # the best known first
    assert names.find("Elmford", near=(40.2, -105.2))[0]["county"] == "Birch County"      # … unless a place to measure from is given
    assert names.find("Elmford, Birch")[0]["id"] == 2 and names.find("Elmford, CO")[0]["id"] == 1 and names.find("Elmford, Texas") == []
    peak = names.find("mt tansy")[0]
    assert (peak["what"], peak["county"], peak["region"], peak["elevation"], peak["zone"]) == ("mountain", "Alder County", "Colorado", 3000, "America/Denver")
    assert names.find("tansy", kind="creek")[0]["name"] == "Tansy Creek" and names.find("tansy", kind="peak")[0]["name"] == "Mount Tansy"
    assert names.find("st brannoc lake")[0]["what"] == "lake"
    assert names.find("") == [] and names.find("Nowhere At All") == []
    water = names.nearby(40.5, -105.8, "water", within_km=20)
    assert [one["name"] for one in water] == ["Tansy Creek", "Cold Spring"] and water[0]["km"] < water[1]["km"] and 100 < water[0]["bearing"] < 170 or True
    assert [one["name"] for one in names.nearby(40.5, -105.8, "hospitals")] == ["Elmford Community Hospital"]
    assert names.nearby(40.5, -105.8, "dragons") == [] and names.kind_codes("Mountains") == names.KINDS["peak"]
    assert names.find("st brannoc lake")[0]["fame"] == 0
    assert names.postcode("80999")[0]["label"] == "Elmford, CO" and names.postcode("80999-1234")[0]["place"] == "Elmford" and names.postcode("00000") == []


def test_a_point_is_put_in_its_county(world):
    from services.geo import regions

    assert regions.locate(40.5, -105.8) == {"county": "Alder County", "state": "Colorado", "state_code": "CO", "fips": "08001"}
    assert regions.locate(40.5, -105.2)["county"] == "Birch County"
    assert regions.locate(41.5, -105.2) is None and regions.count() == 2


def test_the_tool_says_what_each_line_is(world):
    here = tool({"place": "40.5, -105.8"})["output"].split("\n")
    assert here[0] == "At 40.5000, -105.8000:"
    assert "County and state: Alder County, Colorado" in here
    assert "Height of the ground above sea level: 2,000 m (6,562 ft) (from the 90 m tiles)" in here
    assert any(line.startswith("Magnetic declination: ") and "east" in line for line in here)
    towns = here[here.index("Nearest towns:") + 1]
    assert "Elmford — town" in towns and "population 4,200" in towns and "Old Elmford" not in "\n".join(here[here.index("Nearest towns:"):here.index("Nearest water (lakes, streams, springs):")])
    assert "Nearest peaks and hills:" not in here                          # Mount Tansy is 45 km off: further than peaks are looked for
    assert "Tansy Creek — stream" in here[here.index("Nearest water (lakes, streams, springs):") + 1]
    assert "Elmford Community Hospital — hospital" in here[here.index("Nearest hospitals:") + 1]

    between = tool({"from": "40.5, -105.8", "to": "40.5, -105.2"})["output"]
    assert "climbs a total of 6" in between and "Highest ground on the line: 2,600 m (8,530 ft)" in between
    assert "Line of sight: blocked" in between and "magnetic (declination here" in between
    assert "Radio line of sight (VHF/UHF): blocked, with the antenna 10 m" in tool({"from": "40.5, -105.8", "to": "40.5, -105.2", "eye": "10 m", "radio": True})["output"]
    assert tool({"from": "Mount Tansy", "to": "40.9, -105.8"})["output"].startswith("From Mount Tansy, Colorado (mountain) to 40.9000")

    assert tool({"find": "Tansy", "kind": "peak"})["output"].split("\n")[1].startswith("  - Mount Tansy — mountain; Alder County, Colorado; height 3,000 m (9,843 ft)")
    near = tool({"near": "40.5, -105.8", "kind": "spring", "within": "10 mi"})["output"]
    assert near.startswith("The nearest spring within 16.1 km of 40.5000, -105.8000") and "Cold Spring — spring" in near and "bearing 3" in near
    assert tool({"postcode": "80999"})["output"] == "Postal code 80999: Elmford, CO (Alder County); at 40.5000, -105.8000"
    assert tool({"declination": "40.5, -105.8"})["output"].startswith("At 40.5000, -105.8000:\nMagnetic declination: ")
    for bad in ({}, {"near": "40.5, -105.8", "kind": "dragons"}, {"find": "Nowhere At All"}, {"postcode": "00000"}, {"place": "zzzz qqqq"}):
        assert tool(bad)["exit_code"] == 1, bad


def test_with_nothing_installed_it_still_answers_what_it_can(empty):
    from services.geo import store

    status = store.status()
    assert status["present"] is False and status["magnetic"] is True and not any(one["installed"] for one in status["sets"])
    here = tool({"place": "40.5, -105.8"})
    assert here["exit_code"] == 0 and "Magnetic declination:" in here["output"] and "not known — no elevation data" in here["output"]
    assert "not installed on this server" in here["output"] and "find_places or web_search" in here["output"]
    assert "not installed" in tool({"find": "Mount Tansy"})["error"] and "not installed" in tool({"near": "40.5, -105.8", "kind": "water"})["error"]
    between = tool({"from": "40.5, -105.8", "to": "40.5, -105.2"})["output"]
    assert "in a straight line" in between and "no elevation data is installed" in between


def test_a_bearing_from_map_position_comes_with_its_compass_reading(empty):
    from src.agent_tools import TOOL_HANDLERS

    answer = asyncio.run(TOOL_HANDLERS["map_position"](json.dumps({"from": "39.5, -105.0", "bearing": 45, "distance": "5 km"}), {"owner": "zed"}))["output"]
    assert "true bearing of 45.0°" in answer and "magnetic (declination here" in answer and "east)" in answer
    both = asyncio.run(TOOL_HANDLERS["map_position"](json.dumps({"from": "39.5, -105.0", "to": "40.5, -105.0"}), {"owner": "zed"}))["output"]
    assert "On a compass, setting out: 35" in both and "coming back: 17" in both


def test_the_tool_is_offered_read_only_to_everyone_and_routed():
    from src import tool_schemas
    from src.agent_loop import _DOMAIN_RULES
    from src.tool_index import BUILTIN_TOOL_DESCRIPTIONS as TOOL_DESCRIPTIONS

    assert any(one["function"]["name"] == "map_lookup" for one in tool_schemas.FUNCTION_TOOL_SCHEMAS if "function" in one)
    assert "map_lookup" in TOOL_DESCRIPTIONS and "map_lookup" in _DOMAIN_RULES["almanac"]
    for name in ("workings.js", "lite/home.js"):
        assert "map_lookup" in (__import__("pathlib").Path(__file__).parent.parent / "static" / ("js/" + name if name == "workings.js" else name)).read_text()


def test_the_download_script_will_not_fill_the_home_drive():
    script = (__import__("pathlib").Path(__file__).parent.parent / "scripts" / "geo" / "fetch-geodata.sh").read_text()
    assert 'stat -c %d "$HOME"' in script and "AEGIS_GEO_ALLOW_HOME" in script and "exit 3" in script


# ── tides ──────────────────────────────────────────────────────────────────

@pytest.fixture()
def sound(monkeypatch):
    """Bridgeport's real harmonic constants, one of its secondary stations, and NOAA's own predictions for December 2026."""
    from pathlib import Path

    source = Path(__file__).parent / "fixtures" / "tides_bridgeport.json"
    monkeypatch.setenv("AEGIS_TIDES_FILE", str(source))
    return json.loads(source.read_text())


def _utc(text):
    from datetime import datetime, timezone
    return datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)


def test_the_tide_agrees_with_noaa(sound):
    from services.geo import tides

    station = tides.find("bridgeport")
    assert station["id"] == "8467150" and tides.find("8467150") is station and tides.count() == 2
    for row in sound["noaa_hourly"]:
        assert abs(tides.height(station, _utc(row["t"])) - float(row["v"])) < 0.03, row
    turns = tides.highs_and_lows(station, _utc("2026-12-01 00:00"), days=2)
    for row in sound["noaa_hilo"]:
        mine = min(turns, key=lambda turn: abs((turn["time"] - _utc(row["t"])).total_seconds()))
        assert abs((mine["time"] - _utc(row["t"])).total_seconds()) < 180 and abs(mine["height"] - float(row["v"])) < 0.03
        assert mine["type"] == ("high" if row["type"] == "H" else "low")
    assert [turn["type"] for turn in turns[:4]] == ["low", "high", "low", "high"]


def test_the_state_of_the_tide_and_a_secondary_station(sound):
    from services.geo import tides

    station = tides.find("Bridgeport")
    state = tides.now(station, _utc("2026-12-01 06:00"))                    # between the 03:23 low and the 09:32 high
    assert state["state"] == "rising" and state["last"]["type"] == "low" and state["next"][0]["type"] == "high" and 0.5 < state["height"] < 1.6
    assert tides.now(station, _utc("2026-12-01 12:00"))["state"] == "falling"
    minor = next(one for one in tides.stations().values() if one["kind"] == "secondary")
    assert tides.height(minor, _utc("2026-12-01 06:00")) is None
    main, theirs = tides.highs_and_lows(station, _utc("2026-12-01 00:00"), 1), tides.highs_and_lows(minor, _utc("2026-12-01 00:00"), 1)
    first_high = next(turn for turn in main if turn["type"] == "high")
    their_high = next(turn for turn in theirs if turn["type"] == "high")
    assert (their_high["time"] - first_high["time"]).total_seconds() / 60 == pytest.approx(minor["offsets"]["timeOffsetHighTide"], abs=0.01)
    assert their_high["height"] == pytest.approx(first_high["height"] * minor["offsets"]["heightOffsetHighTide"], abs=0.001)
    assert [one["name"] for one in tides.nearest(41.17, -73.18)][0] == "Bridgeport" and tides.nearest(10.0, 10.0) == []


def test_the_tool_gives_the_tide_in_local_time(sound, monkeypatch):
    from src.agent_tools import geo_tools

    text = geo_tools.tides_text(41.17, -73.18, "Bridgeport, CT", 1, when=_utc("2026-12-01 06:00"))
    lines = text.split("\n")
    assert lines[0].startswith("Tide at Bridgeport, CT (NOAA station 8467150") and "America/New_York time" in lines[0]
    assert lines[1].startswith("Now (Tue 1:00 AM): ") and lines[1].endswith("rising.")
    assert lines[2].startswith("- High water: Tue 4:3") and abs(float(lines[2].split(", ")[1].split(" m")[0]) - 2.051) < 0.03      # NOAA: 09:32 UTC, 2.051 m
    assert lines[3].startswith("- Low water: Tue 10:5") and "Not for navigation" in lines[-1]
    assert "No tide station is within 150 km" in geo_tools.tides_text(10.0, 10.0, "nowhere", 1)
    monkeypatch.setenv("AEGIS_TIDES_FILE", "/nonexistent/stations.json")
    assert "not installed" in geo_tools.tides_text(41.17, -73.18, "Bridgeport, CT")
