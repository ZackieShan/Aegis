"""Tide predictions, worked out on this machine from NOAA's harmonic constants.

A tide station's rise and fall is the sum of 37 steady waves ("constituents"), each
with an amplitude and a phase NOAA measured at that station. Given those and the
positions of the moon and sun, the height at any moment follows — no network, any
date. The method is the one NOAA and Schureman's *Manual of Harmonic Analysis and
Prediction of Tides* (1958) use; the stations file is fetched once from NOAA CO-OPS
(``<data>/reference/tides/fetch-tides.py``; by default the US Northeast).

    nearest(41.17, -73.18)                       the stations around a point, nearest first
    height(station, when)                        metres above the chart's low-water line (MLLW)
    highs_and_lows(station, start, days=2)       each high and low water: time (UTC), height, which
    now(station, when)                           height, rising or falling, the next high and low

Heights are above MLLW, the zero of a nautical chart. Weather moves the real water:
a strong onshore wind or a storm adds to this, sometimes a great deal.
Secondary stations borrow a reference station's tide with NOAA's time and height offsets.
"""

from __future__ import annotations

import json
import math
import os
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

# Each wave's argument: multiples of (T, s, h, p, p1) and a constant, in degrees.
#   T hour angle of the mean sun · s the moon's mean longitude · h the sun's · p the moon's perigee · p1 the sun's perigee
_V = {
    "M2": (2, -2, 2, 0, 0, 0), "S2": (2, 0, 0, 0, 0, 0), "N2": (2, -3, 2, 1, 0, 0), "K1": (1, 0, 1, 0, 0, -90), "O1": (1, -2, 1, 0, 0, 90),
    "NU2": (2, -3, 4, -1, 0, 0), "MU2": (2, -4, 4, 0, 0, 0), "2N2": (2, -4, 2, 2, 0, 0), "OO1": (1, 2, 1, 0, 0, -90), "LAM2": (2, -1, 0, 1, 0, 180),
    "S1": (1, 0, 0, 0, 0, 0), "M1": (1, -1, 1, 0, 0, -90), "J1": (1, 1, 1, -1, 0, -90), "MM": (0, 1, 0, -1, 0, 0), "SSA": (0, 0, 2, 0, 0, 0),
    "SA": (0, 0, 1, 0, 0, 0), "MSF": (0, 2, -2, 0, 0, 0), "MF": (0, 2, 0, 0, 0, 0), "RHO": (1, -3, 3, -1, 0, 90), "Q1": (1, -3, 1, 1, 0, 90),
    "T2": (2, 0, -1, 0, 1, 0), "R2": (2, 0, 1, 0, -1, 180), "2Q1": (1, -4, 1, 2, 0, 90), "P1": (1, 0, -1, 0, 0, 90), "2SM2": (2, 2, -2, 0, 0, 0),
    "M3": (3, -3, 3, 0, 0, 0), "L2": (2, -1, 2, -1, 0, 180), "K2": (2, 0, 2, 0, 0, 0), "S4": (4, 0, 0, 0, 0, 0), "S6": (6, 0, 0, 0, 0, 0),
}
# Waves made of others: name → ((part, how many times), …)
_COMPOUND = {"M4": (("M2", 2),), "M6": (("M2", 3),), "M8": (("M2", 4),), "MK3": (("M2", 1), ("K1", 1)), "MN4": (("M2", 1), ("N2", 1)),
             "MS4": (("M2", 1), ("S2", 1)), "2MK3": (("M2", 2), ("K1", -1))}
# Which 18.6-year correction a wave takes.
_NODE = {"M2": "M2", "N2": "M2", "NU2": "M2", "MU2": "M2", "2N2": "M2", "LAM2": "M2", "O1": "O1", "Q1": "O1", "2Q1": "O1", "RHO": "O1", "K1": "K1",
         "K2": "K2", "J1": "J1", "OO1": "OO1", "MF": "MF", "MM": "MM", "M1": "M1", "L2": "L2", "M3": "M3", "MSF": "MSF", "2SM2": "MSF"}


def _astro(when: datetime) -> Dict[str, float]:
    """Mean longitudes at a moment (degrees), and the hour angle of the mean sun."""
    when = when.astimezone(timezone.utc)
    days = (when - datetime(2000, 1, 1, 12, tzinfo=timezone.utc)).total_seconds() / 86400.0
    c = days / 36525.0
    hours = when.hour + when.minute / 60.0 + when.second / 3600.0
    return {"T": 15.0 * hours + 180.0,
            "s": 218.3164477 + 481267.88123421 * c - 0.0015786 * c * c,
            "h": 280.46646 + 36000.76983 * c + 0.0003032 * c * c,
            "p": 83.3532465 + 4069.0137287 * c - 0.0103200 * c * c,
            "N": 125.0445479 - 1934.1362891 * c + 0.0020754 * c * c,
            "p1": 282.93735 + 1.71946 * c + 0.00046 * c * c}


def _node(a: Dict[str, float]) -> Dict[str, Tuple[float, float]]:
    """The slow 18.6-year corrections: for each family, (factor on the amplitude, degrees added to the phase)."""
    rad, deg = math.radians, math.degrees
    n, w, i = rad(a["N"]), rad(23.452), rad(5.145)
    cap_i = math.acos(math.cos(w) * math.cos(i) - math.sin(w) * math.sin(i) * math.cos(n))
    nu = math.asin(math.sin(i) * math.sin(n) / math.sin(cap_i))
    xi = n - 2 * math.atan(0.64412 * math.tan(n / 2)) - nu
    xi = math.atan2(math.sin(xi), math.cos(xi))
    nup = math.atan2(math.sin(2 * cap_i) * math.sin(nu), math.sin(2 * cap_i) * math.cos(nu) + 0.3347)
    nupp = 0.5 * math.atan2(math.sin(cap_i) ** 2 * math.sin(2 * nu), math.sin(cap_i) ** 2 * math.cos(2 * nu) + 0.0727)
    big_p = rad(a["p"]) - xi
    half = cap_i / 2
    f_m2, u_m2 = math.cos(half) ** 4 / 0.9154, 2 * xi - 2 * nu
    f_o1, u_o1 = math.sin(cap_i) * math.cos(half) ** 2 / 0.3800, 2 * xi - nu
    ra = 1 / math.sqrt(1 - 12 * math.tan(half) ** 2 * math.cos(2 * big_p) + 36 * math.tan(half) ** 4)
    r = math.atan2(math.sin(2 * big_p), 1 / (6 * math.tan(half) ** 2) - math.cos(2 * big_p))
    qa = 1 / math.sqrt(0.25 + 1.5 * math.cos(cap_i) * math.cos(2 * big_p) / math.cos(half) ** 2 + 2.25 * math.cos(cap_i) ** 2 / math.cos(half) ** 4)
    q = math.atan2(0.483 * math.sin(big_p), math.cos(big_p))
    found = {
        "M2": (f_m2, u_m2), "O1": (f_o1, u_o1),
        "K1": (math.sqrt(0.8965 * math.sin(2 * cap_i) ** 2 + 0.6001 * math.sin(2 * cap_i) * math.cos(nu) + 0.1006), -nup),
        "K2": (math.sqrt(19.0444 * math.sin(cap_i) ** 4 + 2.7702 * math.sin(cap_i) ** 2 * math.cos(2 * nu) + 0.0981), -2 * nupp),
        "J1": (math.sin(2 * cap_i) / 0.7214, -nu), "OO1": (math.sin(cap_i) * math.sin(half) ** 2 / 0.01640, -2 * xi - nu),
        "MF": (math.sin(cap_i) ** 2 / 0.1578, -2 * xi), "MM": ((2 / 3 - math.sin(cap_i) ** 2) / 0.5021, 0.0),
        "M1": (f_o1 / qa, xi - nu + q), "L2": (f_m2 / ra, u_m2 - r), "M3": (f_m2 ** 1.5, 1.5 * u_m2), "MSF": (f_m2, -u_m2),
    }
    return {name: (factor, deg(angle)) for name, (factor, angle) in found.items()}


def _wave(name: str, a: Dict[str, float], node: Dict[str, Tuple[float, float]]) -> Optional[Tuple[float, float]]:
    """(amplitude factor, argument in degrees) for one wave at the moment ``a`` describes."""
    if name in _COMPOUND:
        factor, angle = 1.0, 0.0
        for part, times in _COMPOUND[name]:
            f, v = _wave(part, a, node)
            factor *= f ** abs(times)
            angle += times * v
        return factor, angle
    row = _V.get(name)
    if row is None:
        return None
    angle = row[0] * a["T"] + row[1] * a["s"] + row[2] * a["h"] + row[3] * a["p"] + row[4] * a["p1"] + row[5]
    f, u = node.get(_NODE.get(name, ""), (1.0, 0.0))
    return f, angle + u


# ── stations ───────────────────────────────────────────────────────────────

def path() -> Path:
    chosen = os.environ.get("AEGIS_TIDES_FILE", "")
    if chosen:
        return Path(chosen)
    from services.geo import store
    return store.root().parent / "reference" / "tides" / "stations.json"


@lru_cache(maxsize=2)
def _load(source: str, stamp: float) -> Dict[str, dict]:
    return {one["id"]: one for one in json.loads(Path(source).read_text())["stations"]}


def stations() -> Dict[str, dict]:
    target = path()
    return _load(str(target), target.stat().st_mtime) if target.is_file() else {}


def count() -> int:
    return len(stations())


def nearest(lat: float, lon: float, limit: int = 3, within_km: float = 150.0) -> List[dict]:
    from services.almanac.gazetteer import kilometres

    found = []
    for one in stations().values():
        far = kilometres(lat, lon, one["lat"], one["lon"])
        if far <= within_km:
            found.append({**{key: one[key] for key in ("id", "name", "state", "lat", "lon", "kind")}, "km": far})
    return sorted(found, key=lambda one: one["km"])[:limit]


def find(text: str) -> Optional[dict]:
    """A station by its NOAA number or its name ("Bridgeport", "new london")."""
    wanted = str(text or "").strip().lower()
    table = stations()
    if wanted in table:
        return table[wanted]
    hits = [one for one in table.values() if one["name"].lower() == wanted] or [one for one in table.values() if wanted and wanted in one["name"].lower()]
    return sorted(hits, key=lambda one: one["kind"] != "harmonic")[0] if hits else None


# ── the water ──────────────────────────────────────────────────────────────

def _harmonic(station: dict):
    """A function of time → height above MLLW for a harmonic station (the slow corrections fixed at the middle of the span asked for)."""
    datums = station.get("datums") or {}
    zero = (datums.get("MSL", 0.0) - datums.get("MLLW", 0.0)) if "MSL" in datums and "MLLW" in datums else 0.0
    waves = station["constituents"]

    def make(middle: datetime):
        base = middle.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        a = _astro(base)
        node = _node(_astro(middle))
        terms = []
        for name, amplitude, phase, speed in waves:
            wave = _wave(name, a, node)
            if wave is not None:
                terms.append((amplitude * wave[0], math.radians(wave[1] - phase), math.radians(speed)))

        def height(when: datetime) -> float:
            hours = (when.astimezone(timezone.utc) - base).total_seconds() / 3600.0
            return zero + sum(amplitude * math.cos(start + rate * hours) for amplitude, start, rate in terms)

        return height

    return make


def _extremes(height, start: datetime, end: datetime) -> List[Tuple[datetime, float, str]]:
    """Every turn of the tide between two moments: (time, height, 'high' | 'low')."""
    step = timedelta(minutes=6)
    found, when = [], start
    before, here = height(when - step), height(when)
    while when <= end:
        after = height(when + step)
        if (here > before and here >= after) or (here < before and here <= after):
            low, high = when - step, when + step                 # close in on the turn
            for _ in range(24):
                third = (high - low) / 3
                one, two = low + third, high - third
                if (height(one) < height(two)) == (here > before):
                    low = one
                else:
                    high = two
            moment = low + (high - low) / 2
            found.append((moment, height(moment), "high" if here > before else "low"))
        before, here, when = here, after, when + step
    return found


def highs_and_lows(station: dict, start: datetime, days: float = 2.0) -> List[Dict[str, object]]:
    """Each high and low water from ``start`` for ``days`` days: UTC time, metres above MLLW, which."""
    start = start.astimezone(timezone.utc)
    end = start + timedelta(days=days)
    if station["kind"] == "harmonic":
        height = _harmonic(station)(start + (end - start) / 2)
        turns = _extremes(height, start, end)
    else:
        reference = stations().get(station.get("reference", ""))
        if reference is None or reference["kind"] != "harmonic":
            return []
        offsets = station.get("offsets") or {}
        pad = timedelta(hours=6)
        height = _harmonic(reference)(start + (end - start) / 2)
        turns = []
        for moment, level, which in _extremes(height, start - pad, end + pad):
            shift = offsets.get("timeOffsetHighTide" if which == "high" else "timeOffsetLowTide") or 0
            change = offsets.get("heightOffsetHighTide" if which == "high" else "heightOffsetLowTide")
            level = level * change if offsets.get("heightAdjustedType") == "R" and change is not None else level + (change or 0.0)
            moment = moment + timedelta(minutes=shift)
            if start <= moment <= end:
                turns.append((moment, level, which))
    return [{"time": moment, "height": level, "type": which} for moment, level, which in turns]


def height(station: dict, when: datetime) -> Optional[float]:
    """Metres above MLLW at a moment; None for a secondary station (NOAA gives those only their highs and lows)."""
    if station["kind"] != "harmonic":
        return None
    return _harmonic(station)(when)(when)


def now(station: dict, when: Optional[datetime] = None) -> Dict[str, object]:
    """The state of the tide: height (harmonic stations), rising or falling, the last and next turns."""
    when = (when or datetime.now(timezone.utc)).astimezone(timezone.utc)
    turns = highs_and_lows(station, when - timedelta(hours=14), days=1.75)
    past = [turn for turn in turns if turn["time"] <= when]
    ahead = [turn for turn in turns if turn["time"] > when]
    level = height(station, when)
    return {"station": {key: station[key] for key in ("id", "name", "state", "lat", "lon", "kind")}, "time": when, "height": level,
            "state": ("rising" if ahead[0]["type"] == "high" else "falling") if ahead else "", "last": past[-1] if past else None, "next": ahead[:4],
            "range": (station.get("datums") or {}).get("MHHW", 0) - (station.get("datums") or {}).get("MLLW", 0) if station.get("datums") else None}
