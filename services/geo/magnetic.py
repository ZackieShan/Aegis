"""Magnetic declination: the angle between true north and where a compass points.

Worked out from the World Magnetic Model (NOAA/NCEI and the British Geological
Survey, public domain). The model's coefficients are the small file ``WMM.COF``
beside this module; a model is issued every five years and is valid for five
(WMM2025: 2025.0 to 2030.0). Outside that span the answer is still given, with
``valid`` false — it drifts by a fraction of a degree a year.

    field(39.74, -104.99)   {"declination": 7.4, "inclination": 65.9, "total": 51310, "change": -0.09, ...}
    to_magnetic(45.0, 7.4)  37.6     a true bearing as the compass shows it
"""

from __future__ import annotations

import math
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional, Tuple

_A, _F, _RE = 6378.137, 1 / 298.257223563, 6371.2          # WGS 84 ellipsoid (km); the model's reference radius (km)
_E2 = _F * (2 - _F)


@lru_cache(maxsize=1)
def _model() -> Tuple[float, str, int, List[Tuple[int, int, float, float, float, float]]]:
    rows, epoch, name = [], 0.0, ""
    for line in (Path(__file__).with_name("WMM.COF")).read_text().splitlines():
        parts = line.split()
        if not rows and not epoch and len(parts) >= 2:
            epoch, name = float(parts[0]), parts[1]
            continue
        if len(parts) == 6 and not parts[0].startswith("9999"):
            rows.append((int(parts[0]), int(parts[1]), float(parts[2]), float(parts[3]), float(parts[4]), float(parts[5])))
    return epoch, name, max(row[0] for row in rows), rows


def decimal_year(when=None) -> float:
    if isinstance(when, (int, float)):
        return float(when)
    day = when.date() if isinstance(when, datetime) else (when or date.today())
    start, end = date(day.year, 1, 1), date(day.year + 1, 1, 1)
    return day.year + (day - start).days / (end - start).days


def _elements(lat: float, lon: float, height_km: float, year: float) -> Tuple[float, float, float]:
    """North, east and down components of the field, in nanotesla."""
    epoch, _name, top, rows = _model()
    phi, lam = math.radians(lat), math.radians(lon)
    curve = _A / math.sqrt(1 - _E2 * math.sin(phi) ** 2)
    across, up = (curve + height_km) * math.cos(phi), (curve * (1 - _E2) + height_km) * math.sin(phi)
    radius = math.hypot(across, up)
    centric = math.asin(up / radius)                        # geocentric latitude
    cos_t, sin_t = math.sin(centric), max(math.cos(centric), 1e-10)   # of the colatitude
    size = top + 1
    p = [[0.0] * (size + 1) for _ in range(size + 1)]
    dp = [[0.0] * (size + 1) for _ in range(size + 1)]      # with respect to colatitude
    p[0][0] = 1.0
    for n in range(1, size):
        for m in range(n + 1):
            if n == m:
                scale = 1.0 if n == 1 else math.sqrt((2 * n - 1) / (2 * n))
                p[n][n] = scale * sin_t * p[n - 1][n - 1]
                dp[n][n] = scale * (sin_t * dp[n - 1][n - 1] + cos_t * p[n - 1][n - 1])
            else:
                root = math.sqrt(n * n - m * m)
                back = math.sqrt((n - 1) ** 2 - m * m) if n > 1 else 0.0
                p[n][m] = ((2 * n - 1) * cos_t * p[n - 1][m] - back * (p[n - 2][m] if n > 1 else 0.0)) / root
                dp[n][m] = ((2 * n - 1) * (cos_t * dp[n - 1][m] - sin_t * p[n - 1][m]) - back * (dp[n - 2][m] if n > 1 else 0.0)) / root
    years = year - epoch
    north = east = down = 0.0
    for n, m, g, h, dg, dh in rows:
        g, h = g + years * dg, h + years * dh
        reach = (_RE / radius) ** (n + 2)
        wave = g * math.cos(m * lam) + h * math.sin(m * lam)
        north += reach * wave * dp[n][m]
        east += reach * m * (g * math.sin(m * lam) - h * math.cos(m * lam)) * p[n][m] / sin_t
        down -= (n + 1) * reach * wave * p[n][m]
    turn = centric - phi                                    # back from the sphere to the ellipsoid
    return north * math.cos(turn) - down * math.sin(turn), east, north * math.sin(turn) + down * math.cos(turn)


def field(lat: float, lon: float, height_m: float = 0.0, when=None) -> Dict[str, object]:
    """The compass at a place: declination (east positive), dip, strength, and how fast the declination is moving."""
    if not (-90 <= lat <= 90 and -180 <= lon <= 360):
        raise ValueError("latitude must be between -90 and 90, longitude between -180 and 180")
    epoch, name, _top, _rows = _model()
    year = decimal_year(when)
    north, east, down = _elements(lat, lon, height_m / 1000.0, year)
    later = _elements(lat, lon, height_m / 1000.0, year + 1.0)
    level = math.hypot(north, east)
    declination = math.degrees(math.atan2(east, north))
    drift = (math.degrees(math.atan2(later[1], later[0])) - declination + 180) % 360 - 180
    return {"declination": declination, "inclination": math.degrees(math.atan2(down, level)), "horizontal": level,
            "total": math.sqrt(level * level + down * down), "north": north, "east": east, "down": down, "change": drift,
            "year": year, "model": name, "valid": epoch <= year <= epoch + 5.0,
            "unreliable": level < 2000.0, "weak": level < 6000.0}     # near the magnetic poles a compass is no use


def to_magnetic(true_bearing: float, declination: float) -> float:
    return (true_bearing - declination) % 360


def to_true(magnetic_bearing: float, declination: float) -> float:
    return (magnetic_bearing + declination) % 360


def words(found: Dict[str, object]) -> str:
    """'7.4° east — a compass points 7.4° right of true north'."""
    angle = float(found["declination"])
    side = "east" if angle >= 0 else "west"
    if abs(angle) < 0.05:
        return "0° — a compass points to true north here"
    return f"{abs(angle):.1f}° {side} — a compass needle points {abs(angle):.1f}° to the {'right' if angle > 0 else 'left'} of true north"
