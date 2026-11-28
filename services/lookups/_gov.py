"""Asking the US government's own data services, in one place.

One key from api.data.gov opens most of them (Congress, Regulations.gov, the election commission, the
Government Publishing Office, the FBI's crime figures, College Scorecard, the Park Service, NASA, the
USDA's food data, the FDA). An administrator types it in under Settings → Integrations; without one the
government's shared ``DEMO_KEY`` is used, which allows only a few questions an hour for everybody behind
the same network address. A few services here need no key at all (the Federal Register, USAspending, the
Treasury, the Bureau of Labor Statistics, the FCC, the product and vehicle recall registers).

``ask`` remembers an identical question for a while: these figures change by the day or the month, not by
the minute, and a chat often asks the same thing twice.
"""

from __future__ import annotations

import json
import re
import threading
import time
from typing import Any, Dict, Optional, Tuple

from services import connections
from services.connections import http
from services.connections.http import Problem

SERVICE = "datagov"
SHARED_KEY = "DEMO_KEY"
_REMEMBER_MOST = 300
_remembered: Dict[str, Tuple[float, Any]] = {}
_lock = threading.Lock()
_TAG = re.compile(r"<[^>]{1,200}>")

STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California", "CO": "Colorado", "CT": "Connecticut",
    "DE": "Delaware", "DC": "District of Columbia", "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois",
    "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland",
    "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi", "MO": "Missouri", "MT": "Montana",
    "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania",
    "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah",
    "VT": "Vermont", "VA": "Virginia", "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
    "PR": "Puerto Rico", "GU": "Guam", "VI": "Virgin Islands", "AS": "American Samoa", "MP": "Northern Mariana Islands",
}
_BY_NAME = {name.lower(): code for code, name in STATES.items()}
_BY_NAME["washington dc"] = _BY_NAME["washington d.c."] = _BY_NAME["d.c."] = "DC"


def key() -> str:
    """The house's key for api.data.gov, or the government's shared one."""
    return connections.value(SERVICE) or SHARED_KEY


def own_key() -> bool:
    return bool(connections.value(SERVICE))


def ready() -> bool:
    return connections.ready(SERVICE)


def forget() -> None:
    with _lock:
        _remembered.clear()


def ask(url: str, params: Optional[Dict[str, Any]] = None, name: str = "The government's data service", keyed: str = "header",
        keep: float = 900.0, timeout: float = 20.0, body: Any = None, want: str = "json") -> Any:
    """Ask one of the services and return what it answered.

    ``keyed`` says how this service takes the key: ``"header"`` (most), ``"param"`` (in the address, for the
    few that read it nowhere else) or ``"none"`` (it needs no key). ``body`` makes it a POST. ``keep`` is how
    many seconds an identical question is answered from memory (0: always ask).
    """
    if keyed != "none" and not ready():
        raise Problem("US government data is switched off on this server (Settings → Integrations).", "off")
    asked = dict(params or {})
    headers: Dict[str, str] = {}
    if keyed == "header":
        headers["X-Api-Key"] = key()
    elif keyed == "param":
        asked["api_key"] = key()
    mark = json.dumps([url, sorted((str(k), str(v)) for k, v in (params or {}).items()), body], sort_keys=True, default=str)
    now = time.time()
    if keep > 0:
        with _lock:
            held = _remembered.get(mark)
            if held and now - held[0] < keep:
                return held[1]
    try:
        if body is not None:
            found = http.post(url, body, params=asked, headers=headers, timeout=timeout, name=name, want=want)
        else:
            found = http.get(url, params=asked, headers=headers, timeout=timeout, name=name, want=want)
    except Problem as problem:
        if keyed != "none" and problem.reason in ("busy", "key") and not own_key():
            raise Problem(f"{name} is taking no more questions on the shared public key just now. A free key of the house's own "
                          "(Settings → Integrations → US government data) lifts that.", "busy", problem.status)
        raise
    if keep > 0:
        with _lock:
            if len(_remembered) >= _REMEMBER_MOST:
                for old in sorted(_remembered, key=lambda item: _remembered[item][0])[: _REMEMBER_MOST // 3]:
                    _remembered.pop(old, None)
            _remembered[mark] = (now, found)
    return found


def plain(text: Any, most: int = 0) -> str:
    """A service's text without its markup and doubled spaces, cut to ``most`` characters at a word."""
    import html
    said = " ".join(html.unescape(_TAG.sub(" ", str(text or ""))).split())
    if most and len(said) > most:
        said = said[:most].rsplit(" ", 1)[0].rstrip(",;:") + "…"
    return said


def day(stamp: Any) -> str:
    """The day out of a time stamp: '2026-11-25T08:00:00Z' → '2026-11-25'. '' when there is none."""
    found = re.match(r"\d{4}-\d{2}-\d{2}", str(stamp or ""))
    return found.group(0) if found else ""


def money(amount: Any) -> str:
    """Dollars in words a person reads at a glance: 35737749929 → '$35.7 billion', 5871316.76 → '$5.87 million'."""
    try:
        value = float(amount)
    except (TypeError, ValueError):
        return ""
    sign, value = ("-" if value < 0 else ""), abs(value)
    for size, word in ((1e12, "trillion"), (1e9, "billion"), (1e6, "million")):
        if value >= size:
            return f"{sign}${value / size:.3g} {word}"
    return f"{sign}${value:,.0f}"


def state_in(text: str) -> Tuple[str, str]:
    """The US state named in some words, as its two letters, and the words left over: 'Bridgeport, CT' →
    ('CT', 'Bridgeport'); 'crime in New Haven Connecticut' → ('CT', 'crime in New Haven'). ('', text) when
    none is named. Two capital letters count only as a word of their own."""
    said = " ".join(str(text or "").replace(",", " ").split())
    for word in reversed(said.split()):
        if len(word) == 2 and word.isupper() and word in STATES and len(said.split()) > 1:
            return word, " ".join(part for part in said.split() if part != word)
    for name in sorted(_BY_NAME, key=len, reverse=True):
        found = re.search(r"(?<![A-Za-z])" + re.escape(name) + r"(?![A-Za-z])", said, re.I)
        if found:
            return _BY_NAME[name], " ".join((said[:found.start()] + " " + said[found.end():]).split())
    if said.upper() in STATES:
        return said.upper(), ""
    return "", said


def home_state() -> str:
    """The state the household lives in, when a home was saved with its state in the name; else ''."""
    try:
        from services import household
        home = household.get().get("home") or {}
        return state_in(str(home.get("label") or ""))[0]
    except Exception:
        return ""
