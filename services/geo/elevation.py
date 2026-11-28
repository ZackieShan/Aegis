"""The height of the ground.

Two sources, both optional, the finer one first:

* **Degree tiles** — ``<geo>/elevation/skadi/N39/N39W106.hgt.gz`` (or ``.hgt``):
  one file per degree square, 3601 × 3601 heights a second of arc apart
  (about 30 m), whole metres above sea level. The Mapzen "skadi" set, built
  from SRTM, USGS 3DEP and others.
* **World relief** — ``<geo>/elevation/world.i16`` beside ``world.json``: one
  grid of the whole Earth, land and sea floor, made once from NOAA's ETOPO 2022
  by ``scripts/aegis-geo build relief``.

    height(39.1178, -106.4454)            (4396.5, "30 m tiles")
    profile((39.0, -106.5), (39.2, -106.3))   distance, climb, descent, high and low points
    sight((…), (…), 2, 2)                 whether one point can be seen from the other
"""

from __future__ import annotations

import gzip
import json
import math
import os
from collections import OrderedDict
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from services.geo import store

_EARTH = 6371008.8
_KEEP = 6                                                  # degree squares held in memory (26 MB each)
_tiles: "OrderedDict[str, object]" = OrderedDict()
_world = None


def _np():
    import numpy
    return numpy


def tile_name(lat: float, lon: float) -> str:
    south, west = math.floor(lat), math.floor(lon)
    return f"{'N' if south >= 0 else 'S'}{abs(south):02d}{'E' if west >= 0 else 'W'}{abs(west):03d}"


def _tile_path(name: str) -> Optional[Path]:
    base = store.folder("elevation")
    for candidate in (base / name[:3] / f"{name}.hgt.gz", base / name[:3] / f"{name}.hgt", base / f"{name}.hgt.gz", base / f"{name}.hgt"):
        if candidate.is_file():
            return candidate
    return None


def tiles() -> int:
    base = store.folder("elevation")
    if not base.is_dir():
        return 0
    return sum(1 for _base, _dirs, files in os.walk(base) for name in files if name.endswith((".hgt", ".hgt.gz")))


def _tile(name: str):
    if name in _tiles:
        _tiles.move_to_end(name)
        return _tiles[name]
    found = _tile_path(name)
    grid = None
    if found is not None:
        numpy = _np()
        raw = gzip.open(found, "rb").read() if found.suffix == ".gz" else found.read_bytes()
        side = int(round(math.sqrt(len(raw) / 2)))
        if side * side * 2 == len(raw) and side in (3601, 1201):
            grid = numpy.frombuffer(raw, dtype=">i2").reshape(side, side)
    _tiles[name] = grid
    while len(_tiles) > _KEEP:
        _tiles.popitem(last=False)
    return grid


def world_path() -> Path:
    return store.root() / "elevation" / "world.i16"


def _world_grid():
    global _world
    if _world is None:
        target = world_path()
        about = target.with_suffix(".json")
        if not (target.is_file() and about.is_file()):
            _world = False
        else:
            shape = json.loads(about.read_text())
            _world = (_np().memmap(target, dtype="<i2", mode="r", shape=(int(shape["rows"]), int(shape["columns"]))), shape)
    return _world or None


def forget() -> None:
    """Drop what is held in memory (after the files change, and in tests)."""
    global _world
    _tiles.clear()
    _world = None


def _between(grid, row: float, column: float) -> Optional[float]:
    rows, columns = grid.shape
    r0, c0 = min(int(row), rows - 2), min(int(column), columns - 2)
    fr, fc = row - r0, column - c0
    corner = [float(grid[r0, c0]), float(grid[r0, c0 + 1]), float(grid[r0 + 1, c0]), float(grid[r0 + 1, c0 + 1])]
    if any(value <= -32000 for value in corner):            # a gap in the survey
        good = [value for value in corner if value > -32000]
        return sum(good) / len(good) if good else None
    return (corner[0] * (1 - fc) + corner[1] * fc) * (1 - fr) + (corner[2] * (1 - fc) + corner[3] * fc) * fr


def height(lat: float, lon: float) -> Tuple[Optional[float], str]:
    """Metres above sea level at a point (negative under the sea), and which source said so."""
    lon = (lon + 180) % 360 - 180
    grid = _tile(tile_name(lat, lon))
    if grid is not None:
        side = grid.shape[0] - 1
        found = _between(grid, (math.floor(lat) + 1 - lat) * side, (lon - math.floor(lon)) * side)
        if found is not None:
            return found, "30 m tiles" if side == 3600 else "90 m tiles"
    world = _world_grid()
    if world is not None:
        grid, shape = world
        rows, columns = grid.shape
        row = min(max((90 - lat) / 180 * rows - 0.5, 0), rows - 1.001)
        column = min(max((lon + 180) / 360 * columns - 0.5, 0), columns - 1.001)
        found = _between(grid, row, column)
        if found is not None:
            return found, str(shape.get("label") or "world relief")
    return None, ""


def available() -> bool:
    return tiles() > 0 or world_path().is_file()


def _metres(a: Sequence[float], b: Sequence[float]) -> float:
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    half = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(b[1] - a[1]) / 2) ** 2
    return 2 * _EARTH * math.asin(min(1.0, math.sqrt(half)))


def _along(a: Sequence[float], b: Sequence[float], share: float) -> Tuple[float, float]:
    """A point a share of the way along the great circle from a to b."""
    p1, l1, p2, l2 = math.radians(a[0]), math.radians(a[1]), math.radians(b[0]), math.radians(b[1])
    angle = _metres(a, b) / _EARTH
    if angle < 1e-12:
        return a[0], a[1]
    one, two = math.sin((1 - share) * angle) / math.sin(angle), math.sin(share * angle) / math.sin(angle)
    x = one * math.cos(p1) * math.cos(l1) + two * math.cos(p2) * math.cos(l2)
    y = one * math.cos(p1) * math.sin(l1) + two * math.cos(p2) * math.sin(l2)
    z = one * math.sin(p1) + two * math.sin(p2)
    return math.degrees(math.atan2(z, math.hypot(x, y))), math.degrees(math.atan2(y, x))


def samples(a: Sequence[float], b: Sequence[float], count: int = 0) -> List[Tuple[float, float, float, Optional[float]]]:
    """(metres from a, lat, lon, height) at even steps from a to b — about one every 30 m, at most 4,000."""
    length = _metres(a, b)
    count = count or int(min(4000, max(2, length / 30)))
    found = []
    for step in range(count + 1):
        lat, lon = _along(a, b, step / count)
        found.append((length * step / count, lat, lon, height(lat, lon)[0]))
    return found


def profile(a: Sequence[float], b: Sequence[float]) -> Optional[Dict[str, object]]:
    """The ground along a straight line: how far, how much up and down, the high and low points."""
    line = samples(a, b)
    known = [point for point in line if point[3] is not None]
    if len(known) < 2:
        return None
    step = line[1][0] - line[0][0]
    span = max(1, int(round(90 / max(step, 1))))            # smooth over ~90 m so survey noise is not counted as climbing
    heights = [point[3] for point in known]
    smooth = [sum(heights[max(0, i - span):i + span + 1]) / len(heights[max(0, i - span):i + span + 1]) for i in range(len(heights))]
    climb = sum(max(0.0, smooth[i + 1] - smooth[i]) for i in range(len(smooth) - 1))
    descent = sum(max(0.0, smooth[i] - smooth[i + 1]) for i in range(len(smooth) - 1))
    top, bottom = max(known, key=lambda point: point[3]), min(known, key=lambda point: point[3])
    steepest = max((abs(smooth[i + span] - smooth[i]) / (step * span) for i in range(len(smooth) - span)), default=0.0)
    return {"metres": line[-1][0], "start": heights[0], "end": heights[-1], "climb": climb, "descent": descent,
            "highest": {"height": top[3], "at": top[0], "lat": top[1], "lon": top[2]},
            "lowest": {"height": bottom[3], "at": bottom[0], "lat": bottom[1], "lon": bottom[2]},
            "steepest_percent": steepest * 100, "source": height(a[0], a[1])[1], "points": len(known),
            "line": [(round(point[0]), round(point[3], 1)) for point in known[::max(1, len(known) // 60)]]}


def sight(a: Sequence[float], b: Sequence[float], eye_m: float = 1.7, target_m: float = 1.7, bend: float = 0.13) -> Optional[Dict[str, object]]:
    """Whether b can be seen from a over bare ground (no trees or buildings), allowing for the Earth's curve.

    ``bend`` is how much the air bends light back toward the ground (0.13 for sight; about 0.25 for VHF/UHF radio).
    """
    line = samples(a, b)
    if any(point[3] is None for point in line):
        return None
    length = line[-1][0]
    start, end = line[0][3] + eye_m, line[-1][3] + target_m
    worst, where = float("inf"), None
    edge = min(75.0, length / 4)                           # the ground under each end is where one stands, not something in the way
    for along, lat, lon, ground in line[1:-1]:
        if along < edge or along > length - edge:
            continue
        ray = start + (end - start) * along / length
        bulge = along * (length - along) / (2 * _EARTH) * (1 - bend)
        clear = ray - (ground + bulge)
        if clear < worst:
            worst, where = clear, (along, lat, lon, ground)
    if where is None:
        return {"visible": True, "metres": length, "clearance": None, "source": height(a[0], a[1])[1]}
    return {"visible": worst >= 0, "close_call": abs(worst) < 10.0, "metres": length, "clearance": worst, "source": height(a[0], a[1])[1],
            "tightest": {"at": where[0], "lat": where[1], "lon": where[2], "ground": where[3]}}


def build_world(source: Path, target: Optional[Path] = None) -> Dict[str, object]:
    """Turn NOAA's ETOPO 2022 netCDF into the plain grid this module reads. Needs the ``h5py`` package, once."""
    import h5py                                             # not a dependency of the app: `uv run --with h5py scripts/aegis-geo build relief`
    numpy = _np()
    target = target or world_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    with h5py.File(source, "r") as data:
        z, lat = data["z"], data["lat"][:]
        rows, columns = z.shape
        out = numpy.memmap(str(target) + ".part", dtype="<i2", mode="w+", shape=(rows, columns))
        north_first = lat[0] > lat[-1]
        for begin in range(0, rows, 512):
            block = numpy.rint(z[begin:begin + 512, :]).astype("<i2")
            if north_first:
                out[begin:begin + block.shape[0], :] = block
            else:                                           # ETOPO runs south to north; keep north at the top
                out[rows - begin - block.shape[0]:rows - begin, :] = block[::-1, :]
        out.flush()
    os.replace(str(target) + ".part", target)
    about = {"rows": rows, "columns": columns, "label": f"world relief ({round(40075 / columns, 1)} km grid)", "source": source.name}
    target.with_suffix(".json").write_text(json.dumps(about))
    forget()
    return about
