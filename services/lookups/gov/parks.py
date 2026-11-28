"""National parks: what a park is, what it costs, when it is open, what is closed or dangerous there right now,
and where to camp. From the National Park Service.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple

from services.connections.http import Problem

from .. import _gov

API = "https://developer.nps.gov/api/v1"
NAME = "The National Park Service"
_FILLER = re.compile(r"\b(?:what|which|is|are|the|a|an|of|for|at|to|in|near|around|there|any|national parks?|parks?|park service|nps|open|closed|closures?|alerts?|"
                     r"entrance|fees?|cost|costs|how much|hours|camp(?:ing|grounds?|sites?)?|visit(?:ing)?|things to do|trails?|conditions|right now|today|currently|"
                     r"does|do|it|get into|can i|can we|where)\b", re.I)


def _ask(path: str, keep: float = 3600.0, **params: Any) -> List[Dict[str, Any]]:
    found = _gov.ask(f"{API}/{path}", params, name=NAME, keep=keep)
    return [one for one in (found.get("data") if isinstance(found, dict) else None) or [] if isinstance(one, dict)]


def find(words: str, state: str = "", count: int = 12) -> List[Dict[str, Any]]:
    params: Dict[str, Any] = {"limit": 50 if state and not words else max(5, min(count, 20))}
    if words:
        params["q"] = words
    if state:
        params["stateCode"] = state
    found = _ask("parks", keep=86400.0, **params)
    wanted = " ".join(words.lower().split())
    if wanted:                                                  # the park called that first: the service's own order is by loose relevance
        found.sort(key=lambda one: (wanted not in str(one.get("fullName") or "").lower(), not str(one.get("fullName") or "").lower().startswith(wanted)))
    return found[:count]


def one_park(park: Dict[str, Any]) -> Tuple[List[str], List[dict]]:
    code = str(park.get("parkCode") or "")
    lines = [f"{park.get('fullName')} ({park.get('states')})", f"    {_gov.plain(park.get('description'), 500)}"]
    fees = [f"{_gov.plain(fee.get('title'), 60)} ${fee.get('cost')}" for fee in (park.get("entranceFees") or [])[:4] if isinstance(fee, dict) and fee.get("title")]
    lines.append("    Entrance: " + ("; ".join(fees) if fees else "no entrance fee is listed") + ".")
    hours = (park.get("operatingHours") or [{}])[0] if isinstance(park.get("operatingHours"), list) and park.get("operatingHours") else {}
    if hours.get("description"):
        lines.append(f"    Open: {_gov.plain(hours['description'], 320)}")
    if park.get("weatherInfo"):
        lines.append(f"    Weather: {_gov.plain(park['weatherInfo'], 260)}")
    lines.append(f"    {park.get('url')}")
    sources = [{"url": str(park.get("url") or ""), "title": str(park.get("fullName") or "")}]
    try:
        alerts = _ask("alerts", keep=900.0, parkCode=code, limit=8) if code else []
    except Problem:
        alerts = []
    lines += ["", f"Alerts in effect now ({len(alerts)}):" if alerts else "No alerts are in effect now."]
    for alert in alerts[:6]:
        lines.append(f"    - {str(alert.get('category') or 'Alert')}: {_gov.plain(alert.get('title'), 140)}. {_gov.plain(alert.get('description'), 300)}")
    try:
        camps = _ask("campgrounds", keep=86400.0, parkCode=code, limit=10) if code else []
    except Problem:
        camps = []
    if camps:
        lines += ["", f"Campgrounds ({len(camps)}):"]
        for camp in camps[:8]:
            sites = camp.get("campsites") if isinstance(camp.get("campsites"), dict) else {}
            lines.append(f"    - {camp.get('name')}" + (f": {sites.get('totalSites')} sites" if str(sites.get("totalSites") or "0") != "0" else "")
                         + (f" · reserve at {camp.get('reservationUrl')}" if camp.get("reservationUrl") else " · " + _gov.plain(camp.get("reservationInfo"), 120) if camp.get("reservationInfo") else ""))
    return lines, sources


def answer(query: str, args: Dict[str, Any]) -> Tuple[str, List[dict]]:
    state, rest = _gov.state_in(str(args.get("where") or args.get("state") or "") or query)
    words = " ".join(_FILLER.sub(" ", rest if not (args.get("where") or args.get("state")) else query).split())
    if not words and not state:
        raise Problem("Say which park, or which state's parks.", "refused")
    found = find(words, state)
    if not found and words and state:
        found = find(words)
    if not found:
        raise Problem(f"The National Park Service lists no park for “{words or _gov.STATES.get(state, state)}”. State parks are run by the states and are not in its list.", "nothing")
    named = words and words.lower() in str(found[0].get("fullName") or "").lower()
    if named or len(found) == 1:
        lines, sources = one_park(found[0])
        others = [str(park.get("fullName")) for park in found[1:5]]
        lines = [f"NATIONAL PARK: {found[0].get('fullName')}", "From the National Park Service, as of now:", ""] + lines
        if others:
            lines += ["", "Other places the Park Service lists for these words: " + "; ".join(others) + "."]
        return "\n".join(lines + ["", "Give the alerts first when somebody plans to go: a closure matters more than the description."]), sources
    lines = [f"NATIONAL PARK SERVICE PLACES{' IN ' + _gov.STATES[state].upper() if state else ''}{': ' + words if words else ''}", f"From the National Park Service ({len(found)} shown):", ""]
    for number, park in enumerate(found, 1):
        lines += [f"[{number}] {park.get('fullName')} ({park.get('states')})", f"    {_gov.plain(park.get('description'), 200)}", f"    {park.get('url')}"]
    lines += ["", "Ask for one of them by name for its fees, hours, alerts and campgrounds. State parks are not in this list."]
    return "\n".join(lines), [{"url": str(park.get("url") or ""), "title": str(park.get("fullName") or "")} for park in found]
