"""Every named place and feature, offline: towns, peaks, lakes, springs, passes, mines, airports…

The names are GeoNames' full list (https://www.geonames.org, CC BY 4.0) — about
thirteen million of them when ``allCountries.zip`` is installed; a single
country's file works the same. ``scripts/aegis-geo build names`` reads whatever
is in ``<geo>/names`` (and postcodes from ``<geo>/postcodes``) into
``<geo>/index/names.db``. The almanac's own town list (``services/almanac/
gazetteer``) stays the quick way to turn a town into a position; this is the
deep list behind it.

    find("Mount Elbert")                      the best-known feature of that name
    find("Twin Lakes, CO", kind="lake")       by kind, narrowed by state or country
    find("Clear Creek", near=(39.7, -105.5))  the nearest of many
    nearby(39.12, -106.45, kind="water")      what is around a point, nearest first
    postcode("80461")                         a postal code's town and position
"""

from __future__ import annotations

import io
import math
import sqlite3
import zipfile
from pathlib import Path
from typing import Dict, Iterable, Iterator, List, Optional, Sequence, Tuple

from services.almanac.gazetteer import _CANADA, _COUNTRY_WORDS, _SHORT, fold, kilometres
from services.geo import store

# What a person calls it → GeoNames feature codes (a single letter is a whole class).
KINDS: Dict[str, Tuple[str, ...]] = {
    "town": ("P",), "peak": ("MT", "PK", "HLL", "VLC", "BUTE", "MESA", "RDGE"), "pass": ("PASS", "GAP"),
    "lake": ("LK", "LKS", "RSV", "PND", "LKI", "LKN"), "stream": ("STM", "STMI", "STMS", "CNL", "DTCH"),
    "spring": ("SPNG", "WLL", "WLLS"), "waterfall": ("FLLS", "RPDS"), "water": ("LK", "LKS", "RSV", "PND", "STM", "STMI", "SPNG", "WLL", "FLLS"),
    "valley": ("VAL", "CNYN", "GRGE", "BSN"), "cave": ("CAVE",), "island": ("ISL", "ISLS", "ISLT"), "glacier": ("GLCR",),
    "swamp": ("SWMP", "MRSH", "BOG"), "beach": ("BCH",), "cape": ("CAPE", "PT"), "bay": ("BAY", "COVE", "INLT", "HBR"),
    "forest": ("FRST", "RESF", "WOOD"), "park": ("PRK", "RESF", "RESN", "RESW", "RES"), "trail": ("TRL",), "camp": ("CMP", "CMPQ", "RECG"),
    "hospital": ("HSP", "HSPC", "CTRM"), "airport": ("AIRP", "AIRF", "AIRH", "AIRB"), "mine": ("MN", "MNAU", "MNC", "MNCU", "MNFE", "MNQ", "MNQR"),
    "dam": ("DAM",), "bridge": ("BDG",), "tunnel": ("TNL", "TNLRD", "TNLRR"), "church": ("CH",), "school": ("SCH", "SCHC", "UNIV"),
    "cemetery": ("CMTY",), "tower": ("TOWR", "TOWRT"), "farm": ("FRM", "RNCH"), "station": ("RSTN", "RSTP", "MTRO"), "port": ("PRT", "MAR", "LDNG"),
    "library": ("LIBR",), "post office": ("PO",), "fire station": ("PSTB",), "police": ("PP",), "locale": ("LCTY", "AREA"),
}
_ALSO = {"mountain": "peak", "summit": "peak", "hill": "peak", "volcano": "peak", "ridge": "peak", "river": "stream", "creek": "stream",
         "canal": "stream", "reservoir": "lake", "pond": "lake", "well": "spring", "falls": "waterfall", "canyon": "valley", "gorge": "valley",
         "city": "town", "village": "town", "settlement": "town", "marsh": "swamp", "harbor": "bay", "harbour": "bay", "campground": "camp",
         "campsite": "camp", "clinic": "hospital", "airfield": "airport", "airstrip": "airport", "quarry": "mine", "ranch": "farm",
         "reserve": "park", "wood": "forest", "woods": "forest", "university": "school", "college": "school", "marina": "port", "gap": "pass"}
_WORD = {"MT": "mountain", "PK": "peak", "HLL": "hill", "VLC": "volcano", "BUTE": "butte", "MESA": "mesa", "RDGE": "ridge", "MTS": "mountain range",
         "PASS": "pass", "GAP": "gap", "LK": "lake", "LKS": "lakes", "RSV": "reservoir", "PND": "pond", "STM": "stream", "STMI": "seasonal stream",
         "CNL": "canal", "DTCH": "ditch", "SPNG": "spring", "WLL": "well", "FLLS": "waterfall", "RPDS": "rapids", "VAL": "valley", "CNYN": "canyon",
         "GRGE": "gorge", "BSN": "basin", "CAVE": "cave", "ISL": "island", "GLCR": "glacier", "SWMP": "swamp", "MRSH": "marsh", "BCH": "beach",
         "CAPE": "cape", "PT": "point", "BAY": "bay", "COVE": "cove", "HBR": "harbour", "FRST": "forest", "RESF": "forest reserve", "PRK": "park",
         "RESN": "nature reserve", "RESW": "wildlife reserve", "TRL": "trail", "CMP": "camp", "RECG": "golf course", "HSP": "hospital",
         "HSPC": "clinic", "AIRP": "airport", "AIRF": "airfield", "AIRH": "heliport", "MN": "mine", "MNQ": "quarry", "DAM": "dam", "BDG": "bridge",
         "TNL": "tunnel", "CH": "church", "SCH": "school", "UNIV": "university", "CMTY": "cemetery", "TOWR": "tower", "FRM": "farm",
         "RNCH": "ranch", "RSTN": "railway station", "PRT": "port", "MAR": "marina", "LIBR": "library", "PO": "post office", "LCTY": "locality",
         "AREA": "area", "BLDG": "building", "HTL": "hotel", "FLD": "field", "PLN": "plain", "SLP": "slope", "CLF": "cliff", "RK": "rock",
         "ADM1": "state or province", "ADM2": "county", "ADMD": "district", "PPLX": "neighbourhood", "PPLQ": "abandoned settlement"}
_CLASS = {"A": "region", "H": "water", "L": "area", "P": "town", "R": "road or railway", "S": "site", "T": "landform", "U": "undersea feature", "V": "vegetation"}


class Feature(dict):
    """One named thing. A dict, so it goes straight out as JSON; ``label`` and ``what`` are filled in."""


def path() -> Path:
    return store.index() / "names.db"


def _connect() -> Optional[sqlite3.Connection]:
    target = path()
    if not target.is_file():
        return None
    connection = sqlite3.connect(f"file:{target}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def _one(sql: str) -> int:
    connection = _connect()
    if connection is None:
        return 0
    try:
        return int(connection.execute(sql).fetchone()[0])
    except sqlite3.Error:
        return 0
    finally:
        connection.close()


def count() -> int:
    return _one("SELECT value FROM about WHERE name = 'features'")


def postcodes() -> int:
    return _one("SELECT value FROM about WHERE name = 'postcodes'")


def kind_codes(kind: str) -> Tuple[str, ...]:
    """The feature codes for a loose word ("mountains", "Creek", "campground"); empty when it means nothing here."""
    word = fold(kind)
    for candidate in (word, word.rstrip("s"), word[:-2] if word.endswith("es") else word):
        candidate = _ALSO.get(candidate, candidate)
        if candidate in KINDS:
            return KINDS[candidate]
    return ()


def what(cls: str, code: str) -> str:
    if cls == "P":
        return _WORD.get(code, "town")
    return _WORD.get(code) or _CLASS.get(cls, "place")


# ── building ───────────────────────────────────────────────────────────────

def _lines(source: Path, wanted: str = "") -> Iterator[str]:
    if source.suffix == ".zip":
        with zipfile.ZipFile(source) as pack:
            for member in pack.namelist():
                if member.lower().startswith("readme") or not member.endswith(".txt"):
                    continue
                with pack.open(member) as handle:
                    yield from io.TextIOWrapper(handle, encoding="utf-8", newline="")
    else:
        with open(source, encoding="utf-8", newline="") as handle:
            yield from handle


def _number(text: str) -> Optional[int]:
    try:
        return int(text)
    except ValueError:
        return None


def build(source: Optional[Path] = None, postal: Optional[Path] = None, target: Optional[Path] = None, progress=None) -> Dict[str, int]:
    """Read the GeoNames files into the index. Returns how many features and postcodes went in."""
    source, postal, target = source or store.folder("names"), postal or store.folder("postcodes"), target or path()
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(".part")
    part.unlink(missing_ok=True)
    db = sqlite3.connect(part)
    db.executescript("""
        PRAGMA journal_mode = OFF; PRAGMA synchronous = OFF;
        CREATE TABLE features (id INTEGER PRIMARY KEY, name TEXT, key TEXT, lat REAL, lon REAL, cls TEXT, code TEXT, country TEXT,
                               admin1 TEXT, admin2 TEXT, population INTEGER, elevation INTEGER, zone TEXT, fame INTEGER);
        CREATE VIRTUAL TABLE spot USING rtree(id, south, north, west, east);
        CREATE TABLE admin (code TEXT PRIMARY KEY, name TEXT, key TEXT);
        CREATE TABLE postcodes (country TEXT, code TEXT, key TEXT, place TEXT, region TEXT, region_code TEXT, district TEXT, lat REAL, lon REAL);
        CREATE TABLE about (name TEXT PRIMARY KEY, value INTEGER);
    """)
    for name in ("admin1CodesASCII.txt", "admin2Codes.txt"):
        if (source / name).is_file():
            db.executemany("INSERT OR REPLACE INTO admin VALUES (?, ?, ?)",
                           ((row[0], row[1], fold(row[1])) for row in (line.rstrip("\n").split("\t") for line in _lines(source / name)) if len(row) >= 2))
    if (source / "countryInfo.txt").is_file():
        db.executemany("INSERT OR REPLACE INTO admin VALUES (?, ?, ?)",
                       ((row[0], row[4], fold(row[4])) for row in (line.rstrip("\n").split("\t") for line in _lines(source / "countryInfo.txt")
                                                                   if not line.startswith("#")) if len(row) > 4))
    features = 0
    packs = sorted(found for found in source.glob("*.zip")) + sorted(found for found in source.glob("*.txt")
                                                                  if found.name not in ("admin1CodesASCII.txt", "admin2Codes.txt", "countryInfo.txt"))
    if any(found.name == "allCountries.zip" for found in packs):
        packs = [found for found in packs if found.name == "allCountries.zip"]      # the whole world already holds each country

    def rows(pack: Path):
        for line in _lines(pack):
            row = line.rstrip("\n").split("\t")
            if len(row) < 18:
                continue
            try:
                lat, lon = float(row[4]), float(row[5])
            except ValueError:
                continue
            yield (int(row[0]), row[1], fold(row[1]) or fold(row[2]), lat, lon, row[6], row[7], row[8], row[10], row[11],
                   _number(row[14]) or 0, _number(row[15]) if row[15] else _number(row[16]), row[17],
                   row[3].count(",") + 1 if row[3] else 0)       # how many other names it goes by: the nearest thing to how well known it is

    for pack in packs:
        batch: List[tuple] = []
        for row in rows(pack):
            batch.append(row)
            if len(batch) >= 50000:
                features += _put(db, batch)
                batch = []
                if progress:
                    progress(features)
        features += _put(db, batch)
    codes = 0
    if postal.is_dir():
        for pack in sorted(postal.glob("*.zip")) + sorted(postal.glob("*.txt")):
            found = []
            for line in _lines(pack):
                row = line.rstrip("\n").split("\t")
                if len(row) < 11:
                    continue
                try:
                    found.append((row[0], row[1], fold(row[1]).replace(" ", ""), row[2], row[3], row[4], row[5], float(row[9]), float(row[10])))
                except ValueError:
                    continue
            db.executemany("INSERT INTO postcodes VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", found)
            codes += len(found)
    db.executescript("CREATE INDEX features_key ON features (key); CREATE INDEX postcodes_key ON postcodes (key);")
    db.executemany("INSERT OR REPLACE INTO about VALUES (?, ?)", [("features", features), ("postcodes", codes)])
    db.commit()
    db.close()
    part.replace(target)
    return {"features": features, "postcodes": codes}


def _put(db: sqlite3.Connection, batch: Sequence[tuple]) -> int:
    if not batch:
        return 0
    before = db.total_changes
    db.executemany("INSERT OR IGNORE INTO features VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", batch)
    added = db.total_changes - before
    db.executemany("INSERT OR IGNORE INTO spot VALUES (?, ?, ?, ?, ?)", ((row[0], row[3], row[3], row[4], row[4]) for row in batch))
    return added


# ── looking up ─────────────────────────────────────────────────────────────

def _feature(connection: sqlite3.Connection, row: sqlite3.Row, origin: Optional[Sequence[float]] = None) -> Feature:
    def named(code: str) -> str:
        found = connection.execute("SELECT name FROM admin WHERE code = ?", (code,)).fetchone()
        return found[0] if found else ""

    region = named(f"{row['country']}.{row['admin1']}") if row["admin1"] else ""
    county = named(f"{row['country']}.{row['admin1']}.{row['admin2']}") if row["admin2"] else ""
    country = named(row["country"]) or row["country"] or ""
    parts = [row["name"]]
    if region and region != row["name"]:
        parts.append(region)
    if country and (row["country"] != "US" or not region):
        parts.append(country)
    found = Feature(id=row["id"], name=row["name"], what=what(row["cls"], row["code"]), label=", ".join(parts), lat=row["lat"], lon=row["lon"],
                    region=region, region_code=row["admin1"] or "", county=county, country=country, country_code=row["country"] or "",
                    population=row["population"] or 0, elevation=row["elevation"], zone=row["zone"] or "", code=row["code"] or "", cls=row["cls"] or "",
                    fame=(row["fame"] if "fame" in row.keys() else 0) or 0)
    if origin is not None:
        found["km"] = kilometres(origin[0], origin[1], row["lat"], row["lon"])
        found["bearing"] = _bearing(origin[0], origin[1], row["lat"], row["lon"])
    return found


def _bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2, dl = math.radians(lat1), math.radians(lat2), math.radians(lon2 - lon1)
    return math.degrees(math.atan2(math.sin(dl) * math.cos(p2), math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl))) % 360


def _kind_sql(codes: Sequence[str]) -> Tuple[str, List[str]]:
    classes, others = [code for code in codes if len(code) == 1], [code for code in codes if len(code) > 1]
    parts, values = [], []
    if classes:
        parts.append(f"cls IN ({','.join('?' * len(classes))})")
        values += classes
    if others:
        parts.append(f"code IN ({','.join('?' * len(others))})")
        values += others
    return ("(" + " OR ".join(parts) + ")") if parts else "1", values


def _spellings(key: str) -> List[str]:
    found = [key]
    words = key.split()
    for short, long in _SHORT:
        for one, other in ((short, long), (long, short)):
            if one in words:
                found.append(" ".join(other if word == one else word for word in words))
    return list(dict.fromkeys(found))


def _matches(connection: sqlite3.Connection, row: sqlite3.Row, qualifier: str) -> bool:
    q = fold(qualifier)
    if not q:
        return True
    country = _COUNTRY_WORDS.get(q, "")
    if country and row["country"] == country:
        return True
    if q == (row["country"] or "").lower() or q == (row["admin1"] or "").lower():
        return True
    q = _CANADA.get(q, q) if row["country"] == "CA" else q
    for code in (row["country"], f"{row['country']}.{row['admin1']}", f"{row['country']}.{row['admin1']}.{row['admin2']}"):
        found = connection.execute("SELECT key FROM admin WHERE code = ?", (code,)).fetchone()
        if found and (found[0] == q or found[0] == f"{q} county" or found[0].removesuffix(" county") == q):
            return True
    return False


_RANK = {"P": 3, "A": 2, "T": 2, "H": 2, "L": 1, "V": 1, "S": 0, "R": 0, "U": 0}


def find(query: str, kind: str = "", near: Optional[Sequence[float]] = None, limit: int = 5, within_km: float = 0.0) -> List[Feature]:
    """Features by name. ``kind`` narrows ("peak", "lake"…); ``near`` puts the closest first, otherwise the best known."""
    connection = _connect()
    name, *qualifiers = [part.strip() for part in str(query or "").split(",")]
    key = fold(name)
    if connection is None or not key:
        return []
    codes = kind_codes(kind) if kind else ()
    clause, values = _kind_sql(codes)
    try:
        rows: List[sqlite3.Row] = []
        for spelling in _spellings(key):
            rows += connection.execute(f"SELECT * FROM features WHERE key = ? AND {clause} LIMIT 4000", [spelling, *values]).fetchall()
        if not rows and len(key) >= 4:                      # "elbert" finds "Mount Elbert"; "twin lakes" finds "Twin Lakes Reservoir"
            rows = connection.execute(f"SELECT * FROM features WHERE key >= ? AND key < ? AND {clause} LIMIT 4000", [key + " ", key + "!", *values]).fetchall()
            rows += connection.execute(f"SELECT * FROM features WHERE key IN (?, ?, ?) AND {clause} LIMIT 400",
                                       [f"mount {key}", f"lake {key}", f"{key} peak", *values]).fetchall()
        rows = [row for row in rows if all(_matches(connection, row, qualifier) for qualifier in qualifiers)]
        found = [_feature(connection, row, near) for row in {row["id"]: row for row in rows}.values()]
    finally:
        connection.close()
    if near is not None:
        if within_km:
            found = [one for one in found if one["km"] <= within_km]
        found.sort(key=lambda one: one["km"])
    else:
        found.sort(key=lambda one: (-(one["population"] > 0), -one["population"], -one["fame"], -_RANK.get(one["cls"], 0), -(one["elevation"] or 0)))
    return found[:limit]


def nearby(lat: float, lon: float, kind: str = "", within_km: float = 25.0, limit: int = 8) -> List[Feature]:
    """What is around a point, nearest first."""
    connection = _connect()
    if connection is None:
        return []
    codes = kind_codes(kind) if kind else ()
    if kind and not codes:
        return []
    clause, values = _kind_sql(codes)
    dlat = within_km / 111.2
    dlon = within_km / (111.2 * max(0.05, math.cos(math.radians(lat))))
    try:
        rows = connection.execute(
            f"SELECT f.* FROM spot s JOIN features f ON f.id = s.id WHERE s.north >= ? AND s.south <= ? AND s.east >= ? AND s.west <= ? AND {clause} LIMIT 20000",
            [lat - dlat, lat + dlat, lon - dlon, lon + dlon, *values]).fetchall()
        rows = sorted(rows, key=lambda row: kilometres(lat, lon, row["lat"], row["lon"]))
        found = [_feature(connection, row, (lat, lon)) for row in rows[:limit * 3]]
    finally:
        connection.close()
    return [one for one in found if one["km"] <= within_km][:limit]


def postcode(code: str, country: str = "") -> List[Dict[str, object]]:
    """A postal code's town and position. Without a country, the United States first."""
    connection = _connect()
    key = fold(code).replace(" ", "")
    if connection is None or not key:
        return []
    try:
        rows = connection.execute("SELECT * FROM postcodes WHERE key = ?", (key,)).fetchall()
        if not rows and len(key) > 5 and key[:5].isdigit():      # ZIP+4
            rows = connection.execute("SELECT * FROM postcodes WHERE key = ? AND country = 'US'", (key[:5],)).fetchall()
        if not rows and " " in str(code).strip():                # a British or Canadian code is on file by its first half only
            rows = connection.execute("SELECT * FROM postcodes WHERE key = ?", (fold(str(code).split()[0]),)).fetchall()
    finally:
        connection.close()
    wanted = (_COUNTRY_WORDS.get(fold(country)) or country.upper()) if country else ""
    found = [dict(row) for row in rows if not wanted or row["country"] == wanted]
    found.sort(key=lambda row: row["country"] != "US")
    return [{"code": row["code"], "place": row["place"], "region": row["region"], "region_code": row["region_code"], "district": row["district"],
             "country_code": row["country"], "lat": row["lat"], "lon": row["lon"],
             "label": ", ".join(part for part in (row["place"], row["region_code"] or row["region"], "" if row["country"] == "US" else row["country"]) if part)}
            for row in found]
