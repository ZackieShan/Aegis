"""The map data on hand, as plain JSON for screens and other programs.

    GET /api/geo                                   what is installed, set by set
    GET /api/geo/here?place=…                      county, height, declination and what is around (place: a town, a named
                                                   feature, coordinates in any notation, or "home")
    GET /api/geo/find?name=…&kind=…&near=…         named features
    GET /api/geo/near?place=…&kind=…&km=25         what of a kind is around a place
    GET /api/geo/height?place=…                    the height of the ground
    GET /api/geo/between?from=…&to=…&eye=1.7&target=1.7&radio=0     profile of the ground and line of sight
    GET /api/geo/declination?place=…               the compass
    GET /api/geo/tides?place=…&days=2              the tide now and each high and low water at the nearest NOAA station
    GET /api/geo/outdoor-times?activity=saltwater&place=home&days=2    best fishing / hunting times, as figures
    GET /api/geo/postcode?code=…&country=…

Read-only, no model, no network: ``services/geo``. The assistant's ``map_lookup`` tool gives the same answers as text;
``scripts/aegis-geo --json`` gives them to anything running on this machine without signing in.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict

from fastapi import APIRouter, HTTPException, Query, Request

from src.auth_helpers import require_user as _session_user


def require_user(request: Request) -> str:
    """A signed-in person, or another machine in the house holding an API token with the ``reference:read`` scope
    (the OmniDex kiosk). These routes give out nothing personal; a token's "home" is its owner's."""
    if getattr(request.state, "api_token", False):
        if "reference:read" not in set(getattr(request.state, "api_token_scopes", []) or []):
            raise HTTPException(403, "API token missing required scope: reference:read")
        return getattr(request.state, "api_token_owner", None) or ""
    return _session_user(request)


def setup_geo_routes() -> APIRouter:
    router = APIRouter(tags=["geo"])

    def _spot(request: Request, text: str):
        from src.agent_tools.geo_tools import _spot as spot
        owner = require_user(request)
        if not text.strip():
            raise HTTPException(400, "Give a place: a town, a named feature, coordinates, or home.")
        try:
            return spot(text[:200], owner or None)
        except ValueError as problem:
            raise HTTPException(400, str(problem))

    @router.get("/api/geo")
    async def geo_status(request: Request) -> Dict[str, Any]:
        require_user(request)
        from services.geo import store
        return store.status()

    @router.get("/api/geo/here")
    async def geo_here(request: Request, place: str = Query("")) -> Dict[str, Any]:
        from services.geo import here
        lat, lon, label = _spot(request, place)
        return {"label": label, **here.describe(lat, lon)}

    @router.get("/api/geo/find")
    async def geo_find(request: Request, name: str = Query(""), kind: str = Query(""), near: str = Query(""), limit: int = Query(10, ge=1, le=50)) -> Dict[str, Any]:
        from services.geo import names
        origin = _spot(request, near) if near.strip() else None
        require_user(request)
        return {"found": names.find(name[:200], kind=kind[:40], near=(origin[0], origin[1]) if origin else None, limit=limit), "installed": bool(names.count())}

    @router.get("/api/geo/near")
    async def geo_near(request: Request, place: str = Query(""), kind: str = Query(""), km: float = Query(25.0, gt=0, le=500), limit: int = Query(10, ge=1, le=50)) -> Dict[str, Any]:
        from services.geo import names
        lat, lon, label = _spot(request, place)
        if kind.strip() and not names.kind_codes(kind):
            raise HTTPException(400, f"Unknown kind. Kinds: {', '.join(sorted(names.KINDS))}.")
        return {"label": label, "lat": lat, "lon": lon, "found": names.nearby(lat, lon, kind[:40], within_km=km, limit=limit), "installed": bool(names.count())}

    @router.get("/api/geo/height")
    async def geo_height(request: Request, place: str = Query("")) -> Dict[str, Any]:
        from services.geo import elevation
        lat, lon, label = _spot(request, place)
        metres, source = elevation.height(lat, lon)
        return {"label": label, "lat": lat, "lon": lon, "metres": metres, "feet": None if metres is None else metres / 0.3048, "source": source}

    @router.get("/api/geo/between")
    async def geo_between(request: Request, start: str = Query("", alias="from"), end: str = Query("", alias="to"), eye: float = Query(1.7, ge=0, le=10000),
                          target: float = Query(1.7, ge=0, le=10000), radio: bool = Query(False)) -> Dict[str, Any]:
        from services.almanac import coordinates
        from services.geo import elevation
        from src.agent_tools.geo_tools import _spot as spot
        a = _spot(request, start)
        try:
            b = spot(end[:200], require_user(request) or None, close_to=(a[0], a[1]))
        except ValueError as problem:
            raise HTTPException(400, str(problem))
        flat = coordinates.between((a[0], a[1]), (b[0], b[1]))
        if flat["metres"] > 400_000:
            raise HTTPException(400, "Lines longer than 400 km are not profiled.")
        return {"from": {"label": a[2], "lat": a[0], "lon": a[1]}, "to": {"label": b[2], "lat": b[0], "lon": b[1]}, "metres": flat["metres"],
                "bearing": flat["bearing"], "profile": elevation.profile((a[0], a[1]), (b[0], b[1])),
                "sight": elevation.sight((a[0], a[1]), (b[0], b[1]), eye, target, bend=0.25 if radio else 0.13)}

    @router.get("/api/geo/declination")
    async def geo_declination(request: Request, place: str = Query("")) -> Dict[str, Any]:
        from services.geo import magnetic
        lat, lon, label = _spot(request, place)
        return {"label": label, "lat": lat, "lon": lon, **magnetic.field(lat, lon)}

    @router.get("/api/geo/tides")
    async def geo_tides(request: Request, place: str = Query(""), days: float = Query(2.0, gt=0, le=14)) -> Dict[str, Any]:
        from datetime import datetime, timezone
        from services.geo import tides
        named = tides.find(place[:80]) if place.strip() and tides.count() else None
        if named is None:
            lat, lon, _label = _spot(request, place)
            close = tides.nearest(lat, lon, limit=1)
            if not close:
                raise HTTPException(404, "No tide station within 150 km is installed.")
            named = tides.stations()[close[0]["id"]]
        else:
            require_user(request)
        when = datetime.now(timezone.utc)
        return {**tides.now(named, when), "turns": tides.highs_and_lows(named, when, days=days), "datum": "MLLW", "units": "metres", "times": "UTC"}

    @router.get("/api/geo/outdoor-times")
    async def geo_outdoor_times(request: Request, activity: str = Query("saltwater"), place: str = Query("home"), days: int = Query(1, ge=1, le=7)) -> Dict[str, Any]:
        """Best fishing and hunting times as figures: each day's rating and windows (see docs/outdoors.md). Times are ISO, with their zone."""
        import asyncio
        from datetime import date as _date
        from services import outdoors
        from services.almanac import places
        kind = outdoors.activity(activity)
        if not kind:
            raise HTTPException(400, "activity is one of: saltwater, freshwater, hunting")
        owner = require_user(request)
        try:
            where = places.resolve(place[:200] or "home", owner or None)
        except Exception as problem:
            raise HTTPException(400, str(problem))
        zone = places.clock(where)[0]
        found = await asyncio.to_thread(outdoors.plan, kind, where.lat, where.lon, zone, datetime.now(zone).date(), days, where.label)
        found.pop("tz", None)
        for day in found["days"]:
            day.pop("slots", None)
        return found

    @router.get("/api/geo/postcode")
    async def geo_postcode(request: Request, code: str = Query(""), country: str = Query("")) -> Dict[str, Any]:
        require_user(request)
        from services.geo import names
        return {"found": names.postcode(code[:20], country[:40]), "installed": bool(names.postcodes())}

    return router
