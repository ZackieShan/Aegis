"""Crime figures: the offences a police department reported to the FBI, by year, beside the figures for its
state and for the country. From the FBI's Crime Data Explorer.

These are reports by police agencies, not every crime that happened: not every agency reports every month,
and a rate says how places compare, not how safe a street is.
"""

from __future__ import annotations

import re
import time
from typing import Any, Dict, List, Optional, Tuple

from services.connections.http import Problem

from .. import _gov

API = "https://api.usa.gov/crime/fbi/cde"
NAME = "The FBI's Crime Data Explorer"
OFFENCES = (("homicide", "homicide", r"\b(?:homicides?|murders?|killings?)\b"), ("robbery", "robbery", r"\brobber(?:y|ies)\b|\bmuggings?\b"),
            ("aggravated-assault", "aggravated assault", r"\bassaults?\b"), ("burglary", "burglary", r"\bburglar(?:y|ies)\b|\bbreak-?ins?\b"),
            ("motor-vehicle-theft", "motor vehicle theft", r"\b(?:car|auto|vehicle) thefts?\b|\bstolen (?:cars?|vehicles?)\b|\bcarjack\w*"),
            ("larceny", "larceny (theft)", r"\blarcen(?:y|ies)\b|(?<!car )(?<!auto )(?<!vehicle )\bthefts?\b|\bshoplift\w*"), ("arson", "arson", r"\barson\b"),
            ("violent-crime", "violent crime", r"\bviolent\b"), ("property-crime", "property crime", r"\bproperty crimes?\b"))
_FILLER = re.compile(r"\b(?:what|how|is|are|was|the|a|an|of|for|in|at|on|to|crime|crimes|criminal|rate|rates|statistics?|stats|figures|numbers?|safe|safety|dangerous|"
                     r"much|many|there|it|police|department|reported|city|town|compare[ds]?|versus|vs|last|this|year|years|recent(?:ly)?|bad|high|low|level|"
                     r"homicides?|murders?|killings?|robber(?:y|ies)|muggings?|assaults?|burglar(?:y|ies)|break-?ins?|car|auto|vehicle|thefts?|stolen|cars?|"
                     r"vehicles?|larcen(?:y|ies)|shoplifting|arson|violent|property|and|or)\b", re.I)


def _ask(path: str, keep: float = 43200.0, **params: Any) -> Any:
    return _gov.ask(f"{API}/{path}", params, name=NAME, keyed="param", keep=keep, timeout=30.0)


def agencies(state: str) -> List[Dict[str, Any]]:
    """The police agencies of a state that report to the FBI, kept for half a day."""
    found = _ask(f"agency/byStateAbbr/{state}", keep=86400.0)
    out = []
    for listed in (found.values() if isinstance(found, dict) else []):
        for one in listed if isinstance(listed, list) else []:
            if isinstance(one, dict) and one.get("ori") and one.get("agency_name"):
                out.append({"ori": str(one["ori"]), "name": str(one["agency_name"]), "kind": str(one.get("agency_type_name") or ""), "county": str(one.get("counties") or "").title()})
    return out


def agency_for(town: str, state: str) -> Optional[Dict[str, Any]]:
    """The agency that polices a town: its own department before a county's or a college's."""
    wanted = " ".join(town.lower().split())
    if not wanted:
        return None
    fits = [one for one in agencies(state) if re.search(r"(?<![a-z])" + re.escape(wanted) + r"(?![a-z])", one["name"].lower())]
    if not fits:
        return None
    rank = lambda one: (one["kind"].lower() != "city", not one["name"].lower().startswith(wanted), "police department" not in one["name"].lower(), len(one["name"]))
    return sorted(fits, key=rank)[0]


def by_year(series: Any) -> Dict[int, Tuple[float, int]]:
    """Monthly figures ('03-2024': 12) summed by year: {2024: (sum, months counted)}."""
    out: Dict[int, List[float]] = {}
    for month, value in (series.items() if isinstance(series, dict) else []):
        held = re.fullmatch(r"(\d{2})-(\d{4})", str(month))
        if held and isinstance(value, (int, float)):
            out.setdefault(int(held.group(2)), []).append(float(value))
    return {year: (sum(values), len(values)) for year, values in out.items()}


def figures(offence: str, state: str, ori: str = "") -> Dict[str, Dict[int, Tuple[float, int]]]:
    """For one offence: the counts an agency (or a state) reported by year, and the yearly rates per 100,000
    people there, in the state and in the country."""
    year = time.localtime().tm_year
    path = f"summarized/agency/{ori}/{offence}" if ori else f"summarized/state/{state}/{offence}"
    found = _ask(path, **{"from": f"01-{year - 3}", "to": f"12-{year}"})
    offences = found.get("offenses") if isinstance(found, dict) and isinstance(found.get("offenses"), dict) else {}
    counts, rates = offences.get("actuals") or {}, offences.get("rates") or {}
    pick = lambda held, skip=(): next((by_year(series) for label, series in held.items() if label.endswith(" Offenses") and not label.startswith(skip)), {})
    state_name = _gov.STATES.get(state, state)
    return {"count": pick(counts), "rate": pick(rates, ("United States", state_name) if ori else ("United States",)),
            "state": next((by_year(series) for label, series in rates.items() if label == f"{state_name} Offenses"), {}),
            "country": by_year(rates.get("United States Offenses"))}


def _line(label: str, found: Dict[str, Dict[int, Tuple[float, int]]], local: bool) -> List[str]:
    years = sorted(year for year, (_, months) in found["count"].items() if months)[-3:]
    if not years:
        return [f"{label}: nothing reported for these years."]
    lines = [f"{label}:"]
    for year in years:
        total, months = found["count"][year]
        rate = found["rate"].get(year, (0.0, 0))[0]
        beside = " · ".join(part for part in (f"{rate:,.0f} per 100,000 people" if rate else "",
                                              f"state {found['state'][year][0]:,.0f}" if local and year in found["state"] else "",
                                              f"country {found['country'][year][0]:,.0f}" if year in found["country"] else "") if part)
        lines.append(f"    {year}: {total:,.0f} reported" + (f" (only {months} of 12 months reported so far)" if months < 12 else "") + (f" — {beside}" if beside else ""))
    return lines


def answer(query: str, args: Dict[str, Any]) -> Tuple[str, List[dict]]:
    place = str(args.get("where") or args.get("place") or args.get("near") or "")
    state, town = _gov.state_in(place or query)
    town = " ".join(_FILLER.sub(" ", town).split())
    if not state:
        state = _gov.home_state()
        if not state:
            raise Problem("Say the town and its state (Bridgeport, CT), or the state alone. Nothing says where the household lives, so ask the person.", "refused")
    wanted = [(slug, label) for slug, label, pattern in OFFENCES if re.search(pattern, query, re.I)][:3] or [("violent-crime", "violent crime"), ("property-crime", "property crime")]
    agency = agency_for(town, state) if town else None
    if town and agency is None:
        near = sorted({one["name"] for one in agencies(state) if one["kind"].lower() == "city" and one["name"][:1].lower() == town[:1].lower()})[:8]
        raise Problem(f"No police agency in {_gov.STATES[state]} that reports to the FBI has “{town}” in its name. A small town may be policed by the state police or a "
                      f"neighbouring department." + (f" Agencies there beginning with the same letter: {', '.join(near)}." if near else ""), "nothing")
    who = agency["name"] if agency else _gov.STATES[state]
    lines = [f"CRIME REPORTED TO THE FBI: {who}{', ' + _gov.STATES[state] if agency else ''}",
             "From the FBI's Crime Data Explorer: offences the police reported, by year, with the rate per 100,000 people beside the state's and the country's.", ""]
    for slug, label in wanted:
        lines += _line(label.capitalize(), figures(slug, state, agency["ori"] if agency else ""), bool(agency))
    page = f"https://cde.ucr.cjis.gov/LATEST/webapp/#/pages/explorer/crime/crime-trend"
    lines += ["", "These are reports by the police, not every crime that happened, and the latest year is often not complete. A rate compares places; it does not "
              "say how safe one street is. Give the year with each figure and say which agency reported it."]
    return "\n".join(lines), [{"url": page, "title": f"FBI Crime Data Explorer: {who}"}]
