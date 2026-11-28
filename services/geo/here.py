"""Everything known about one point, from whatever map data is installed."""

from __future__ import annotations

from typing import Dict, List, Optional

from services.geo import elevation, magnetic, names, regions

# What is worth telling someone standing there, and how far to look for it (km).
AROUND = (("town", 60.0), ("peak", 25.0), ("water", 15.0), ("hospital", 80.0))


def describe(lat: float, lon: float, when=None, around: bool = True) -> Dict[str, object]:
    ground, source = elevation.height(lat, lon)
    found: Dict[str, object] = {"lat": lat, "lon": lon, "height": ground, "height_source": source, "region": regions.locate(lat, lon),
                                "magnetic": magnetic.field(lat, lon, ground or 0.0, when), "nearby": {}}
    if around and names.count():
        for kind, reach in AROUND:
            close: List[dict] = names.nearby(lat, lon, kind, within_km=reach, limit=3)
            if kind == "town":                              # somewhere people live: not a neighbourhood, a ghost town or a mill site
                wide = names.nearby(lat, lon, kind, within_km=reach, limit=40)
                close = [one for one in wide if one["population"] > 0 and one["code"] not in ("PPLX", "PPLQ", "PPLH", "PPLW")][:3] or close
            if close:
                found["nearby"][kind] = close
    return found
