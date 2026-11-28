"""Which US state and county a position is in.

Read from the Census Bureau's cartographic boundary files (public domain) in
``<geo>/boundaries``: ``cb_*_us_county_500k.zip`` (preferred — it names the
state too) or ``cb_*_us_state_500k.zip``. The shapefiles are read directly, a
couple of seconds the first time, then kept in memory.

    locate(39.25, -106.29)   {"county": "Lake County", "state": "Colorado", "state_code": "CO", "fips": "08065"}
"""

from __future__ import annotations

import struct
import zipfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from services.geo import store

_shapes: Optional[List[Tuple[Tuple[float, float, float, float], list, Dict[str, str]]]] = None


def _pack() -> Optional[Path]:
    base = store.folder("boundaries")
    if not base.is_dir():
        return None
    for pattern in ("cb_*_us_county_*.zip", "cb_*_us_state_*.zip"):
        found = sorted(base.glob(pattern))
        if found:
            return found[-1]
    return None


def _records(dbf: bytes) -> List[Dict[str, str]]:
    total, head, width = struct.unpack("<IHH", dbf[4:12])
    fields, at = [], 32
    while dbf[at] != 0x0D:
        fields.append((dbf[at:at + 11].split(b"\0", 1)[0].decode("ascii", "replace"), dbf[at + 16]))
        at += 32
    rows = []
    for number in range(total):
        start = head + number * width + 1
        row = {}
        for name, size in fields:
            row[name] = dbf[start:start + size].decode("utf-8", "replace").strip()
            start += size
        rows.append(row)
    return rows


def _load():
    global _shapes
    if _shapes is not None:
        return _shapes
    _shapes = []
    pack = _pack()
    if pack is None:
        return _shapes
    import numpy
    with zipfile.ZipFile(pack) as files:
        shp = files.read(next(name for name in files.namelist() if name.endswith(".shp")))
        rows = _records(files.read(next(name for name in files.namelist() if name.endswith(".dbf"))))
    at, number = 100, 0
    while at + 8 <= len(shp):
        size = struct.unpack(">i", shp[at + 4:at + 8])[0] * 2
        body = shp[at + 8:at + 8 + size]
        at += 8 + size
        row = rows[number] if number < len(rows) else {}
        number += 1
        if len(body) < 44 or struct.unpack("<i", body[:4])[0] not in (5, 15, 25):
            continue
        west, south, east, north = struct.unpack("<4d", body[4:36])
        parts, points = struct.unpack("<2i", body[36:44])
        starts = list(struct.unpack(f"<{parts}i", body[44:44 + 4 * parts])) + [points]
        xy = numpy.frombuffer(body, dtype="<f8", count=points * 2, offset=44 + 4 * parts).reshape(points, 2)
        _shapes.append(((west, south, east, north), [xy[starts[i]:starts[i + 1]] for i in range(parts)], row))
    return _shapes


def forget() -> None:
    global _shapes
    _shapes = None


def count() -> int:
    return len(_load()) if _pack() is not None else 0


def _inside(rings: list, lon: float, lat: float) -> bool:
    crossings = 0
    for ring in rings:
        x, y = ring[:, 0], ring[:, 1]
        x2, y2 = x[1:], y[1:]
        x1, y1 = x[:-1], y[:-1]
        spans = (y1 > lat) != (y2 > lat)
        if spans.any():
            meets = x1[spans] + (lat - y1[spans]) * (x2[spans] - x1[spans]) / (y2[spans] - y1[spans])
            crossings += int((meets > lon).sum())
    return crossings % 2 == 1


def locate(lat: float, lon: float) -> Optional[Dict[str, str]]:
    """The county and state around a point; None outside the United States or without the files."""
    for (west, south, east, north), rings, row in _load():
        if west <= lon <= east and south <= lat <= north and _inside(rings, lon, lat):
            if "COUNTYFP" in row:
                return {"county": row.get("NAMELSAD") or row.get("NAME", ""), "state": row.get("STATE_NAME", ""), "state_code": row.get("STUSPS", ""),
                        "fips": row.get("GEOID", "")}
            return {"county": "", "state": row.get("NAME", ""), "state_code": row.get("STUSPS", ""), "fips": row.get("GEOID", "")}
    return None
