"""NASA: the astronomy picture of the day, the asteroids passing the Earth this week, and storms on the Sun
that reach us (which is when the northern lights come south).
"""

from __future__ import annotations

import re
import time
from typing import Any, Dict, List, Tuple

from services.connections.http import Problem

from .. import _gov

API = "https://api.nasa.gov"
NAME = "NASA"
_ROCKS = re.compile(r"\basteroids?\b|\bnear[- ]earth\b|\bcomets?\b|\bmeteor\w*|\bhit (?:the )?earth\b|\bclose approach\w*", re.I)
_SUN = re.compile(r"\baurora\w*|\bnorthern lights\b|\bsolar (?:storms?|flares?|activity|winds?)\b|\bgeomagnetic\b|\bspace weather\b|\bsun ?spots?\b|\bkp\b|\bcme\b", re.I)


def _ask(path: str, keep: float = 3600.0, **params: Any) -> Any:
    return _gov.ask(f"{API}/{path}", params, name=NAME, keyed="param", keep=keep, timeout=25.0)


def picture(date: str = "") -> Tuple[List[str], List[dict]]:
    asked = {"date": date} if re.fullmatch(r"\d{4}-\d{2}-\d{2}", date) else {}
    try:
        found = _ask("planetary/apod", **asked)
    except Problem as problem:
        if problem.status < 500:
            raise
        time.sleep(1.5)                                       # this one service of NASA's stumbles often and answers the second time
        found = _ask("planetary/apod", **asked)
    if not isinstance(found, dict) or not found.get("title"):
        raise Problem("NASA gave no picture of the day.", "nothing")
    shown = str(found.get("hdurl") or found.get("url") or "")
    page = f"https://apod.nasa.gov/apod/ap{str(found.get('date') or '')[2:].replace('-', '')}.html" if found.get("date") else "https://apod.nasa.gov/"
    lines = [f"NASA'S ASTRONOMY PICTURE OF THE DAY, {found.get('date')}: {found.get('title')}", "",
             _gov.plain(found.get("explanation"), 1400), "", f"The {'video' if found.get('media_type') == 'video' else 'picture'}: {shown}"]
    if found.get("copyright"):
        lines.append(f"Credit: {_gov.plain(found['copyright'], 120)}")
    lines += [f"Its page: {page}", "", "Give the link to the picture so the person can open it."]
    return lines, [{"url": page, "title": f"APOD: {found.get('title')}"}]


def rocks(days: int = 7, count: int = 8) -> Tuple[List[str], List[dict]]:
    start = time.strftime("%Y-%m-%d")
    end = time.strftime("%Y-%m-%d", time.localtime(time.time() + 86400 * (max(1, min(days, 7)) - 1)))
    found = _ask("neo/rest/v1/feed", start_date=start, end_date=end)
    passing = []
    for day, listed in ((found.get("near_earth_objects") or {}).items() if isinstance(found, dict) else []):
        for rock in listed if isinstance(listed, list) else []:
            near = (rock.get("close_approach_data") or [{}])[0] if isinstance(rock, dict) else {}
            try:
                size = rock["estimated_diameter"]["meters"]
                passing.append({"name": re.sub(r"^\((.*)\)$", r"\1", str(rock.get("name") or "").strip()), "when": str(near.get("close_approach_date_full") or day),
                                "moons": float(near["miss_distance"]["lunar"]), "km": float(near["miss_distance"]["kilometers"]),
                                "speed": float(near["relative_velocity"]["kilometers_per_second"]), "small": float(size["estimated_diameter_min"]),
                                "big": float(size["estimated_diameter_max"]), "watched": bool(rock.get("is_potentially_hazardous_asteroid")), "url": str(rock.get("nasa_jpl_url") or "")})
            except (KeyError, TypeError, ValueError):
                continue
    if not passing:
        raise Problem("NASA lists no asteroid passing the Earth in the coming days.", "nothing")
    passing.sort(key=lambda rock: rock["moons"])
    lines = [f"ASTEROIDS PASSING THE EARTH, {start} to {end}", f"From NASA's list of near-Earth objects: {len(passing)} pass in these days; the {min(count, len(passing))} that come closest:", ""]
    for number, rock in enumerate(passing[:count], 1):
        lines.append(f"[{number}] {rock['name']} — passes {rock['when']} at {rock['moons']:.1f} times the Moon's distance ({rock['km'] / 1e6:.2f} million km)")
        lines.append(f"    {rock['small']:.0f}–{rock['big']:.0f} m across · {rock['speed']:.1f} km a second"
                     + (" · on NASA's watch list for its size and orbit (that is a class, not a warning: it will miss)" if rock["watched"] else ""))
    lines += ["", "None of these will hit: every one passes at the distance given. 'Potentially hazardous' is NASA's name for a class of large objects whose orbits come "
              "near ours over centuries; do not turn it into a warning."]
    return lines, [{"url": "https://cneos.jpl.nasa.gov/ca/", "title": "NASA: close approaches to the Earth"}]


def sun(days: int = 30) -> Tuple[List[str], List[dict]]:
    start = time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400 * days))
    end = time.strftime("%Y-%m-%d")
    try:
        storms = _ask("DONKI/GST", keep=1800.0, startDate=start, endDate=end)
    except Problem as problem:
        if problem.status != 404:
            raise
        storms = []
    try:
        flares = _ask("DONKI/FLR", keep=1800.0, startDate=time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400 * 7)), endDate=end)
    except Problem:
        flares = []
    lines = [f"STORMS FROM THE SUN, {start} to {end}", "From NASA's space-weather record (DONKI):", ""]
    held = []
    for storm in storms if isinstance(storms, list) else []:
        strongest = max((float(reading.get("kpIndex") or 0) for reading in storm.get("allKpIndex") or [] if isinstance(reading, dict)), default=0.0)
        held.append((str(storm.get("startTime") or "")[:16].replace("T", " "), strongest, str(storm.get("link") or "")))
    if held:
        lines.append(f"Geomagnetic storms in the last {days} days ({len(held)}):")
        for began, strongest, _ in held[-6:]:
            lines.append(f"    - began {began} UTC, strongest Kp {strongest:.0f}" + (" (strong: the northern lights reach the northern US)" if strongest >= 7 else
                                                                                   " (moderate: lights for the northern states and Canada)" if strongest >= 6 else " (minor)"))
    else:
        lines.append(f"No geomagnetic storm reached the Earth in the last {days} days.")
    big = [flare for flare in flares if isinstance(flare, dict) and str(flare.get("classType") or "")[:1] in ("M", "X")] if isinstance(flares, list) else []
    lines.append(f"Solar flares in the last 7 days: {len(flares) if isinstance(flares, list) else 0}"
                 + (", the strong ones: " + ", ".join(f"{flare.get('classType')} on {str(flare.get('beginTime') or '')[:10]}" for flare in big[-5:]) if big else ", none of them strong (M or X class)") + ".")
    lines += ["", "This is the record of what happened, not a forecast. For tonight's chance of the northern lights, NOAA's Space Weather Prediction Center "
              "(swpc.noaa.gov) gives a forecast; say that rather than promising lights."]
    return lines, [{"url": "https://kauai.ccmc.gsfc.nasa.gov/DONKI/", "title": "NASA DONKI: space weather"}]


def answer(query: str, args: Dict[str, Any]) -> Tuple[str, List[dict]]:
    kind = str(args.get("kind") or "").lower()
    if kind.startswith(("aster", "rock", "neo")) or (_ROCKS.search(query) and not kind):
        lines, sources = rocks()
    elif kind.startswith(("sun", "aurora", "storm", "solar")) or (_SUN.search(query) and not kind):
        lines, sources = sun()
    else:
        dated = re.search(r"\b(?:19|20)\d\d-\d{2}-\d{2}\b", query + " " + str(args.get("date") or ""))
        lines, sources = picture(dated.group(0) if dated else "")
    return "\n".join(lines), sources
