"""Ask the household's OmniDex kiosk what it sees.

OmniDex (SkyDex) is the family's own receive-only tracker — a Raspberry Pi that logs the aircraft overhead (ADS-B),
the vessels on the water (AIS), trains, satellites and its weather station, as a collecting game. This reads its
API, read-only, so a question in chat ("what plane is that over the house?", "what did we catch today?") is answered
from what the kiosk is receiving right now rather than guessed.

Where it is: the setting ``omnidex_url`` (e.g. ``http://skydex.tailnet-name.ts.net:8000``), else ``$AEGIS_OMNIDEX_URL``.
The kiosk has no sign-in, so it must be on the home network or the tailnet — never the open internet. Only the fixed
paths below are ever asked for.
"""

from __future__ import annotations

import os
import time
from datetime import datetime
from typing import Any, Dict, List, Optional

WHAT = {"sky": "aircraft overhead now", "sea": "vessels on the water now", "today": "what was caught today", "records": "the records board",
        "weather": "the kiosk's weather and tide", "passes": "coming space-station passes", "trains": "trains moving now", "status": "is the kiosk up"}
_ALSO = {"planes": "sky", "plane": "sky", "aircraft": "sky", "air": "sky", "overhead": "sky", "flights": "sky", "ships": "sea", "ship": "sea", "boats": "sea",
         "boat": "sea", "vessels": "sea", "marine": "sea", "summary": "today", "day": "today", "catches": "today", "caught": "today", "record": "records",
         "tide": "weather", "iss": "passes", "satellites": "passes", "satellite": "passes", "train": "trains", "rail": "trains", "health": "status"}


class Unreachable(Exception):
    pass


def address() -> str:
    chosen = ""
    try:
        from src.settings import load_settings
        chosen = str(load_settings().get("omnidex_url") or "").strip()
    except Exception:
        chosen = ""
    return (chosen or os.environ.get("AEGIS_OMNIDEX_URL", "")).rstrip("/")


def topic(text: str) -> str:
    words = str(text or "").strip().lower()
    if words in WHAT:
        return words
    for key in sorted(_ALSO, key=len, reverse=True):
        if key in words:
            return _ALSO[key]
    return ""


def _get(path: str) -> Any:
    import httpx

    base = address()
    if not base:
        raise Unreachable("The OmniDex kiosk's address is not set on this server (Settings: omnidex_url).")
    try:
        with httpx.Client(timeout=httpx.Timeout(8.0, connect=3.0)) as client:
            answer = client.get(f"{base}{path}", headers={"Accept": "application/json"})
            answer.raise_for_status()
            return answer.json()
    except Exception as problem:
        raise Unreachable(f"The OmniDex kiosk did not answer ({type(problem).__name__}). It may be off or away from the network.") from None


def _compass(bearing: Optional[float]) -> str:
    if bearing is None:
        return ""
    return ("N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW")[int((bearing % 360) / 22.5 + 0.5) % 16]


def _clock(stamp: Optional[float]) -> str:
    if not stamp:
        return ""
    moment = datetime.fromtimestamp(float(stamp))
    return f"{moment.strftime('%a')} {moment.hour % 12 or 12}:{moment.minute:02d} {'AM' if moment.hour < 12 else 'PM'}"


def _plane(one: Dict[str, Any]) -> str:
    name = " ".join(part for part in (one.get("airline_name"), one.get("callsign")) if part) or one.get("registration") or one.get("hex") or "an aircraft"
    parts = [name]
    model = one.get("model") or one.get("type_code")
    if model:
        parts.append(str(model))
    if one.get("origin_city") or one.get("dest_city"):
        parts.append(f"{one.get('origin_city') or one.get('origin_icao') or '?'} to {one.get('dest_city') or one.get('dest_icao') or '?'}")
    if one.get("distance_miles") is not None:
        parts.append(f"{one['distance_miles']:.1f} mi to the {_compass(one.get('bearing')) or '?'}")
    if one.get("altitude") is not None:
        parts.append(f"{one['altitude']:,.0f} ft" + (f", {one['phase'].lower()}" if one.get("phase") else ""))
    if one.get("ground_speed"):
        parts.append(f"{one['ground_speed'] * 1.15078:.0f} mph")
    if one.get("rarity") and one["rarity"] != "Common":
        parts.append(f"rarity: {one['rarity']}")
    return "; ".join(parts)


def _vessel(one: Dict[str, Any]) -> str:
    parts = [str(one.get("name") or one.get("mmsi") or "a vessel")]
    for key in ("ship_type", "category", "type_name"):
        if one.get(key):
            parts.append(str(one[key]))
            break
    if one.get("flag") or one.get("country"):
        parts.append(f"flag: {one.get('flag') or one.get('country')}")
    if one.get("destination"):
        parts.append(f"bound for {one['destination']}")
    if one.get("distance_miles") is not None:
        parts.append(f"{one['distance_miles']:.1f} mi to the {_compass(one.get('bearing')) or '?'}")
    speed = one.get("speed") if one.get("speed") is not None else one.get("sog")
    if speed is not None:
        parts.append(f"{float(speed):.0f} knots")
    return "; ".join(parts)


def report(what: str) -> str:
    """Plain, labelled lines for one topic. Raises :class:`Unreachable` when the kiosk cannot be asked."""
    if what == "status":
        health = _get("/api/health")
        receiver, place = health.get("receiver") or {}, health.get("location") or {}
        return (f"OmniDex kiosk at {place.get('name') or 'home'}: up for {int(health.get('uptime_seconds') or 0) // 60} min. "
                f"Aircraft being tracked: {receiver.get('contact_count', 0)} (source: {(receiver.get('source_stats') or {}).get('last_source', '?')}). "
                f"Vessels being tracked: {(health.get('marine') or {}).get('vessel_count', 0)}.")
    if what == "sky":
        planes: List[Dict[str, Any]] = sorted(_get("/api/contacts") or [], key=lambda one: one.get("distance_miles") if one.get("distance_miles") is not None else 9e9)
        if not planes:
            return "The kiosk is tracking no aircraft right now."
        return (f"Aircraft the kiosk is tracking now ({len(planes)}), nearest first:\n" + "\n".join(f"- {_plane(one)}" for one in planes[:10])
                + ("\nThe first one is the nearest to the house." if len(planes) > 1 else ""))
    if what == "sea":
        vessels = sorted(_get("/api/vessels") or [], key=lambda one: one.get("distance_miles") if one.get("distance_miles") is not None else 9e9)
        if not vessels:
            return "The kiosk is tracking no vessels right now."
        return f"Vessels the kiosk is tracking now ({len(vessels)}), nearest first:\n" + "\n".join(f"- {_vessel(one)}" for one in vessels[:12])
    if what == "today":
        day = _get("/api/day-summary") or {}
        air, sea = day.get("air") or {}, day.get("sea") or {}
        lines = [f"Caught today — aircraft: {air.get('visits', 0)} visits by {air.get('unique', 0)} different aircraft, {air.get('new', 0)} of them new to the Dex."]
        for label, key, unit, scale in (("Fastest", "fastest", "mph", 1.15078), ("Highest", "highest", "ft", 1.0)):
            best = air.get(key) or {}
            if best.get("val"):
                lines.append(f"{label} aircraft today: {best.get('callsign') or best.get('registration') or best.get('hex')} at {best['val'] * scale:,.0f} {unit}.")
        if air.get("top_routes"):
            lines.append("Routes seen: " + "; ".join(route.get("label", "") for route in air["top_routes"][:4]) + ".")
        if sea:
            lines.append(f"Vessels today: {sea.get('visits', sea.get('sightings', 0))} sightings, {sea.get('new', 0)} new.")
        return "\n".join(lines)
    if what == "records":
        board = _get("/api/records") or {}
        air = board.get("air") or {}
        lines = ["OmniDex records:"]
        for label, key, unit, scale in (("Fastest aircraft", "fastest", "mph", 1.15078), ("Highest aircraft", "highest", "ft", 1.0), ("Closest aircraft", "closest", "mi", 1.0)):
            best = air.get(key) or {}
            if best.get("value") is not None:
                lines.append(f"- {label}: {best.get('callsign') or best.get('registration') or best.get('hex')}, {best['value'] * scale:,.1f} {unit}, {_clock(best.get('timestamp'))}")
        lines.append(f"- Emergencies seen: {air.get('emergencies', 0)}; military aircraft: {air.get('military_count', 0)}")
        return "\n".join(lines)
    if what == "weather":
        air, tide = _get("/api/weather") or {}, None
        try:
            tide = _get("/api/tide")
        except Unreachable:
            tide = None
        lines = [f"At the kiosk: {air.get('temp_f')} °F, {str(air.get('condition') or '').lower()}, wind {air.get('wind_direction') or ''} {air.get('wind_speed') or ''}."]
        if tide:
            nxt = "; ".join(f"{'high' if turn.get('type') == 'H' else 'low'} {turn.get('time')} ({turn.get('height_ft', 0):.1f} ft)" for turn in (tide.get("predictions") or [])[:3])
            lines.append(f"Tide at {tide.get('station_name')}: {tide.get('tide_state')}" + (f", {tide['current_height_ft']} ft" if tide.get("current_height_ft") is not None else "")
                         + (f". Next: {nxt}." if nxt else "."))
        return "\n".join(lines)
    if what == "passes":
        found = _get("/api/atmo/passes") or {}
        ahead = [one for one in found.get("passes") or [] if one.get("end", 0) > time.time()]
        if not ahead:
            return "No space-station pass is coming up in the kiosk's list."
        return "Coming space-station passes over the house:\n" + "\n".join(f"- {_clock(one.get('start'))}, up to {one.get('max_elevation')}° above the horizon" for one in ahead[:5])
    if what == "trains":
        trains = (_get("/api/land/live") or {}).get("trains") or []
        lines_seen: Dict[str, int] = {}
        for one in trains:
            lines_seen[str(one.get("line") or one.get("kind") or "train")] = lines_seen.get(str(one.get("line") or one.get("kind") or "train"), 0) + 1
        return f"Trains moving now ({len(trains)}): " + ("; ".join(f"{name} line: {count}" for name, count in sorted(lines_seen.items())) or "none") + "."
    raise ValueError(f"Ask for one of: {', '.join(WHAT)}.")
