"""The installed map data as one agent tool, ``map_lookup``.

``map_position`` is the arithmetic of positions (notations, distance, bearing).
``map_lookup`` is what the maps say: the county and height of a point and what
lies around it, a named peak or lake or spring, the ground between two places
and whether one can be seen from the other, a postal code, the compass error.
All of it is ``services/geo`` reading files on this server — no model, no network.
"""

import json
from typing import Optional, Tuple

from src.agent_tools.almanac_tools import _args, _bearing_text, _distance_text, _fail, _ok, _owner, _text

TOOL = "map_lookup"
HELP = ('takes JSON: {"place": "39.118, -106.445"} for what is there and around it; {"find": "Mount Elbert"} (with "kind" and "near" if wanted) '
        'for a named feature; {"near": "Leadville, CO", "kind": "water"} for what is around; {"from": …, "to": …} for the ground between and '
        'line of sight; {"postcode": "80461"}; {"declination": "Leadville, CO"} for the compass; '
        '{"tides": "Bridgeport, CT"} for high and low water.')


MISSING = ("the list of named places and features is not installed on this server yet. Use find_places or web_search for this, "
           "and say the offline map data is not installed if they ask.")


def _height_text(metres: Optional[float]) -> str:
    return "not known" if metres is None else f"{metres:,.0f} m ({metres / 0.3048:,.0f} ft)"


def _spot(text: str, owner: Optional[str], close_to: Optional[Tuple[float, float]] = None) -> Tuple[float, float, str]:
    """A position for a town, coordinates, 'home', or — failing those — a named feature (the one nearest ``close_to``, if given)."""
    from services.almanac import coordinates, places
    from services.geo import names

    try:
        where = places.resolve(text, owner)
        if where.kind == "name" and "," not in text and names.count():      # "Mount Elbert" is not the town of Elbert
            exact = names.find(text, limit=1)
            if exact and exact[0]["cls"] != "P" and exact[0]["name"].lower() == text.strip().lower():
                return exact[0]["lat"], exact[0]["lon"], f"{exact[0]['label']} ({exact[0]['what']})"
        return where.lat, where.lon, where.label
    except (places.PlaceError, coordinates.PlaceError) as problem:
        found = names.find(text, limit=1, near=close_to)
        if not found:
            raise ValueError(str(problem)) from None
        return found[0]["lat"], found[0]["lon"], f"{found[0]['label']} ({found[0]['what']})"


def _feature_line(one: dict, far: bool = True) -> str:
    parts = [f"{one['name']} — {one['what']}"]
    where = ", ".join(part for part in (one.get("county"), one.get("region"), one.get("country") if one.get("country_code") != "US" else "") if part)
    if where:
        parts.append(where)
    if far and one.get("km") is not None and one["km"] < 0.05:
        parts.append("right here")
    elif far and one.get("km") is not None:
        parts.append(f"{_distance_text(one['km'] * 1000).split(' (')[0]} away, bearing {one['bearing']:.0f}° true")
    if one.get("elevation") is not None:
        parts.append(f"height {_height_text(one['elevation'])}")
    if one.get("population"):
        parts.append(f"population {one['population']:,}")
    parts.append(f"at {one['lat']:.5f}, {one['lon']:.5f}")
    return "; ".join(parts)


def compass_line(lat: float, lon: float, height: float = 0.0) -> str:
    from services.geo import magnetic

    found = magnetic.field(lat, lon, height or 0.0)
    if found["unreliable"]:
        return "Compass: unreliable here — this close to a magnetic pole the needle does not settle."
    drift = f"; changing {abs(found['change']):.2f}° a year to the {'east' if found['change'] > 0 else 'west'}" if abs(found["change"]) >= 0.01 else ""
    stale = "" if found["valid"] else f" (the {found['model']} model is past its five years — treat as approximate)"
    return (f"Magnetic declination: {magnetic.words(found)}{drift}{stale}. "
            f"Magnetic bearing = true bearing {'−' if found['declination'] >= 0 else '+'} {abs(found['declination']):.1f}°.")


def magnetic_bearing_text(lat: float, lon: float, true_bearing: float) -> str:
    """'37.5° magnetic (declination 7.5° east)' — for a bearing someone will follow with a compass from here."""
    from services.geo import magnetic

    found = magnetic.field(lat, lon)
    if found["unreliable"]:
        return "a compass is unreliable this close to a magnetic pole"
    angle = found["declination"]
    return f"{magnetic.to_magnetic(true_bearing, angle):.1f}° magnetic (declination here {abs(angle):.1f}° {'east' if angle >= 0 else 'west'})"


def here_text(lat: float, lon: float, label: str) -> str:
    from services.almanac import coordinates
    from services.geo import here, names

    found = here.describe(lat, lon)
    forms = coordinates.describe(lat, lon)
    lines = [f"At {label}:" if label else "At that position:", f"Latitude, longitude: {forms['decimal']}", f"MGRS: {forms['mgrs']}"]
    region = found.get("region")
    if region:
        lines.append("County and state: " + ", ".join(part for part in (region["county"], region["state"]) if part))
    if found["height"] is not None:
        lines.append(f"Height of the ground above sea level: {_height_text(found['height'])} (from the {found['height_source']})")
    else:
        lines.append("Height of the ground: not known — no elevation data is installed for this spot.")
    lines.append(compass_line(lat, lon, found["height"] or 0.0))
    titles = {"town": "Nearest towns", "peak": "Nearest peaks and hills", "water": "Nearest water (lakes, streams, springs)", "hospital": "Nearest hospitals"}
    for kind, close in (found.get("nearby") or {}).items():
        lines.append(f"{titles.get(kind, kind)}:")
        lines += [f"  - {_feature_line(one)}" for one in close]
    if not names.count():
        lines.append("Nothing nearby is listed: the list of named places and features is not installed on this server. "
                     "For the nearest town, water or hospital use find_places or web_search.")
    return "\n".join(lines)


def between_text(start: Tuple[float, float, str], end: Tuple[float, float, str], eye: float, target: float, radio: bool) -> str:
    from services.almanac import coordinates
    from services.geo import elevation

    a, b = (start[0], start[1]), (end[0], end[1])
    flat = coordinates.between(a, b)
    lines = [f"From {start[2]} to {end[2]}: {_distance_text(flat['metres'])} in a straight line.",
             f"Bearing to set out on: {_bearing_text(flat['bearing'])} true, which is {magnetic_bearing_text(a[0], a[1], flat['bearing'])}."]
    if flat["metres"] > 400_000:
        return "\n".join(lines + ["The ground between is not profiled for lines longer than 400 km."])
    found = elevation.profile(a, b)
    if found is None:
        return "\n".join(lines + ["The ground between is not known: no elevation data is installed for that area."])
    high, low = found["highest"], found["lowest"]
    lines += [f"Height at the start: {_height_text(found['start'])}. Height at the end: {_height_text(found['end'])}.",
              f"Along that straight line the ground climbs a total of {_height_text(found['climb'])} and drops a total of {_height_text(found['descent'])}.",
              f"Highest ground on the line: {_height_text(high['height'])}, {_distance_text(high['at'])} from the start.",
              f"Lowest ground on the line: {_height_text(low['height'])}, {_distance_text(low['at'])} from the start.",
              f"Steepest stretch: about {found['steepest_percent']:.0f}% grade."]
    seen = elevation.sight(a, b, eye, target, bend=0.25 if radio else 0.13)
    if seen is not None:
        what = "Radio line of sight (VHF/UHF)" if radio else "Line of sight"
        ends = f"with the {'antenna' if radio else 'eye'} {eye:g} m above the ground at the start and {target:g} m at the end"
        if seen.get("clearance") is None:
            lines.append(f"{what}: clear, {ends}.")
        elif seen["visible"]:
            lines.append(f"{what}: clear, {ends} — the line passes {seen['clearance']:.0f} m above the ground at its closest"
                         + (" (a close call: trees or buildings could block it)." if seen["close_call"] else "."))
        else:
            tight = seen["tightest"]
            lines.append(f"{what}: blocked, {ends} — ground {_distance_text(tight['at'])} from the start stands {abs(seen['clearance']):.0f} m above the line"
                         + (" (a close call: a little more height at either end would clear it)." if seen["close_call"] else "."))
        lines.append("This is bare ground from a 30 m survey: trees and buildings are not in it.")
    lines.append("A trail or road between the two is longer and climbs more than the straight line.")
    return "\n".join(lines)


def tides_text(lat: float, lon: float, label: str, days: float = 2.0, when=None) -> str:
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo

    from services.almanac import places
    from services.geo import tides

    if not tides.count():
        return "Tide stations are not installed on this server. Use web_search for a tide table."
    close = tides.nearest(lat, lon, limit=3)
    if not close:
        return f"No tide station is within 150 km of {label} among those installed (the US Northeast)."
    station = tides.stations()[close[0]["id"]]
    try:
        zone = ZoneInfo(places._near(station["lat"], station["lon"])[1] or "America/New_York")
    except Exception:
        zone = ZoneInfo("America/New_York")
    when = when or datetime.now(timezone.utc)
    state = tides.now(station, when)

    def clock(moment) -> str:
        local = moment.astimezone(zone)
        return f"{local.strftime('%a')} {local.hour % 12 or 12}:{local.minute:02d} {'AM' if local.hour < 12 else 'PM'}"

    def level(metres: float) -> str:
        return f"{metres:.2f} m ({metres / 0.3048:.1f} ft)"

    lines = [f"Tide at {station['name']}, {station['state']} (NOAA station {station['id']}, {close[0]['km']:.0f} km from {label}); times are {zone.key} time:"]
    if state["height"] is not None:
        lines.append(f"Now ({clock(when)}): {level(state['height'])} above the chart's low-water line (MLLW), {state['state']}.")
    elif state["state"]:
        lines.append(f"Now ({clock(when)}): the tide is {state['state']}.")
    for turn in tides.highs_and_lows(station, when, days=min(max(days, 0.5), 14)):
        lines.append(f"- {'High' if turn['type'] == 'high' else 'Low'} water: {clock(turn['time'])}, {level(turn['height'])}")
    if len(close) > 1:
        lines.append("Other stations nearby: " + "; ".join(f"{one['name']} ({one['km']:.0f} km)" for one in close[1:]) + ".")
    lines.append("Worked out from NOAA's harmonic constants; wind and storms move the real water, sometimes by a lot. Not for navigation.")
    return "\n".join(lines)


class MapLookupTool:
    async def execute(self, content: str, ctx: dict) -> dict:
        from services.almanac import units
        from services.geo import names

        args = _args(content)
        owner = _owner(ctx)
        place, find, near = _text(args, "place", "position", "at", "_text"), _text(args, "find", "name", "feature"), _text(args, "near", "around")
        kind, start, end = _text(args, "kind", "type"), _text(args, "from", "start"), _text(args, "to", "end")
        code, compass = _text(args, "postcode", "zip", "postal_code"), _text(args, "declination", "compass")
        tide = _text(args, "tides", "tide")

        def metres(name: str, default: float) -> float:
            given = _text(args, name)
            if not given:
                return default
            try:
                return float(units.convert(given if not given.replace(".", "", 1).isdigit() else f"{given} m", "m")["value"])
            except Exception:
                return default

        try:
            if code:
                found = names.postcode(code, _text(args, "country"))
                if not found:
                    return _fail(TOOL, f"no postal code “{code[:20]}” is on file" + ("." if names.postcodes() else " — the postcode list is not installed."))
                return _ok("\n".join(f"Postal code {one['code']}: {one['label']}" + (f" ({one['district']} County)" if one["district"] and one["country_code"] == "US" else "")
                                     + f"; at {one['lat']:.4f}, {one['lon']:.4f}" for one in found[:5]))
            if tide:
                from services.geo import tides
                named = tides.find(tide) if tides.count() else None
                lat, lon, label = (named["lat"], named["lon"], named["name"]) if named else _spot(tide, owner)
                try:
                    days = float(args.get("days") or 2)
                except (TypeError, ValueError):
                    days = 2.0
                return _ok(tides_text(lat, lon, label, days))
            if compass:
                lat, lon, label = _spot(compass, owner)
                return _ok(f"At {label}:\n{compass_line(lat, lon)}")
            if start and end:
                origin = _spot(start, owner)
                return _ok(between_text(origin, _spot(end, owner, close_to=(origin[0], origin[1])), metres("eye", 1.7), metres("target", 1.7),
                                        str(args.get("radio") or "").lower() in ("1", "true", "yes")))
            if find:
                if not names.count():
                    return _fail(TOOL, MISSING)
                origin = _spot(near, owner) if near else None
                found = names.find(find, kind=kind, near=(origin[0], origin[1]) if origin else None, limit=6, within_km=metres("within", 0.0) / 1000)
                if not found:
                    return _fail(TOOL, f"nothing called “{find[:60]}”" + (f" of the kind “{kind}”" if kind else "") + " is in the list. Try a shorter name, or without the kind.")
                head = f"Named “{find}”" + (f", nearest to {origin[2]} first" if origin else ", best known first") + ":"
                return _ok(head + "\n" + "\n".join(f"  - {_feature_line(one, far=bool(origin))}" for one in found))
            if near or (place and kind):
                if not names.count():
                    return _fail(TOOL, MISSING)
                if kind and not names.kind_codes(kind):
                    return _fail(TOOL, f"“{kind}” is not a kind I know. Kinds: {', '.join(sorted(names.KINDS))}.")
                lat, lon, label = _spot(near or place, owner)
                reach = metres("within", 25_000.0) / 1000
                found = names.nearby(lat, lon, kind, within_km=min(reach, 500.0), limit=10)
                if not found:
                    return _ok(f"Nothing {('of the kind “' + kind + '” ') if kind else ''}is listed within {reach:.3g} km of {label}.")
                return _ok(f"{'The nearest ' + kind if kind else 'Named features'} within {reach:.3g} km of {label}, nearest first:\n"
                           + "\n".join(f"  - {_feature_line(one)}" for one in found))
            if place:
                lat, lon, label = _spot(place, owner)
                return _ok(here_text(lat, lon, label))
        except ValueError as problem:
            return _fail(TOOL, problem)
        return _fail(TOOL, HELP)
