"""Prices, jobs and the national debt: the official monthly figures, with the change over twelve months.
From the Bureau of Labor Statistics and the Treasury (no key for either).

The Bureau allows a house without a key 25 questions a day, so a whole topic is asked in one question and
remembered for six hours: the figures change once a month.
"""

from __future__ import annotations

import re
import time
from typing import Any, Dict, List, Optional, Tuple

from services.connections.http import Problem

from .. import _gov

BLS = "https://api.bls.gov/publicAPI/v1/timeseries/data/"
TREASURY = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v2/accounting/od"
# topic → (series, what it is, how it is read: an index, dollars, a percentage, or thousands of jobs)
TOPICS: Dict[str, Tuple[Tuple[str, str, str], ...]] = {
    "inflation": (("CUUR0000SA0", "Consumer prices, everything (the CPI)", "index"), ("CUUR0000SA0L1E", "Consumer prices without food and energy ('core')", "index"),
                  ("CUUR0000SAF11", "Groceries (food at home)", "index"), ("CUUR0000SAH1", "Shelter (rent and what owning costs)", "index"),
                  ("CUUR0000SETB01", "Gasoline", "index")),
    "jobs": (("LNS14000000", "Unemployment rate", "percent"), ("CES0000000001", "Jobs on payrolls", "thousands"),
             ("CES0500000003", "Average hourly earnings, private employers", "dollars")),
    "prices": (("APU000074714", "Gasoline, regular, a gallon", "dollars"), ("APU0000708111", "Eggs, large, a dozen", "dollars"),
               ("APU0000709112", "Milk, whole, a gallon", "dollars"), ("APU0000702111", "Bread, white, a pound", "dollars"),
               ("APU0000703112", "Ground beef, a pound", "dollars"), ("APU0000FF1101", "Chicken breast, boneless, a pound", "dollars"),
               ("APU000072610", "Electricity, a kilowatt-hour", "dollars")),
}
_WORDS = (("debt", r"\b(?:national|federal|public|government) debt\b|\bdebt\b|\bdeficit\b"),
          ("prices", r"\b(?:price|cost)s? of\b|\bhow much (?:is|are|does)\b|\b(?:gas|gasoline|eggs?|milk|bread|beef|chicken|electricity)\b"),
          ("jobs", r"\bunemploy\w*|\bjobs?\b|\bjobless\b|\bpayrolls?\b|\bwages?\b|\bearnings\b|\blabor market\b|\bhiring\b"),
          ("inflation", r"\binflation\b|\bcpi\b|\bconsumer prices?\b|\bcost of living\b|\bprices\b"))
_MONTH = {f"M{number:02d}": name for number, name in enumerate(("January", "February", "March", "April", "May", "June", "July", "August", "September",
                                                                 "October", "November", "December"), 1)}


def series(wanted: Tuple[str, ...]) -> Dict[str, List[Tuple[str, float]]]:
    """For each series: its monthly values, the latest first, as ('2026 October', 337.511)."""
    year = time.localtime().tm_year
    found = _gov.ask(BLS, name="The Bureau of Labor Statistics", keyed="none", keep=21600.0, timeout=30.0,
                     body={"seriesid": list(wanted), "startyear": str(year - 2), "endyear": str(year)})
    if not isinstance(found, dict) or found.get("status") != "REQUEST_SUCCEEDED":
        said = "; ".join(str(part) for part in (found.get("message") or [])[:2]) if isinstance(found, dict) else ""
        raise Problem("The Bureau of Labor Statistics did not answer" + (f": {said[:200]}" if said else ".") + " A house without a key of its own may ask 25 times a day.",
                      "busy" if "threshold" in said.lower() or "daily" in said.lower() else "offline")
    out: Dict[str, List[Tuple[str, float]]] = {}
    for one in (found.get("Results") or {}).get("series") or []:
        values = []
        for point in one.get("data") or []:
            try:
                if str(point.get("period")) in _MONTH:
                    values.append((f"{point['year']} {_MONTH[point['period']]}", float(point["value"])))
            except (KeyError, TypeError, ValueError):
                continue
        out[str(one.get("seriesID"))] = values
    return out


_ORDER = list(_MONTH.values())


def _a_year_before(values: List[Tuple[str, float]]) -> Optional[Tuple[str, float, int]]:
    """The figure for the same month a year earlier, as (when, value, months between). Where that month was never
    published (a shutdown), the month before it, with the thirteen months said."""
    if not values:
        return None
    year, _, month = values[0][0].partition(" ")
    at = _ORDER.index(month)
    for back in (12, 13):
        earlier = at - (back - 12)
        wanted = f"{int(year) - 1 - (1 if earlier < 0 else 0)} {_ORDER[earlier % 12]}"
        found = next((point for point in values if point[0] == wanted), None)
        if found:
            return found[0], found[1], back
    return None


def _when(when: str) -> str:
    return " ".join(reversed(when.split()))


def _read(label: str, how: str, values: List[Tuple[str, float]]) -> str:
    if not values:
        return f"{label}: no figure published."
    when, now = values[0]
    month = _when(when)
    before = _a_year_before(values)
    span = "over twelve months" if not before or before[2] == 12 else f"since {_when(before[0])}, thirteen months (the month a year back was never published)"
    since = "a year earlier" if not before or before[2] == 12 else f"in {_when(before[0])}"
    if how == "percent":
        return f"{label}: {now:.1f}% in {month}" + (f" ({before[1]:.1f}% {since})" if before else "")
    if how == "thousands":
        change = f", {(now - values[1][1]) * 1000:+,.0f} on the month before" if len(values) > 1 else ""
        return f"{label}: {now / 1000:,.1f} million in {month}{change}" + (f", {(now - before[1]) * 1000:+,.0f} {span}" if before else "")
    rise = f"{(now / before[1] - 1) * 100:+.1f}% {span}" if before and before[1] else "no figure for a year earlier"
    if how == "dollars":
        return f"{label}: ${now:,.2f} in {month} ({rise}" + (f"; ${before[1]:,.2f} {since})" if before else ")")
    return f"{label}: {rise}, to {month}"


def debt() -> List[str]:
    latest = _gov.ask(f"{TREASURY}/debt_to_penny", {"sort": "-record_date", "page[size]": 1}, name="The Treasury", keyed="none", keep=21600.0)
    now = ((latest.get("data") if isinstance(latest, dict) else None) or [{}])[0]
    if not now.get("tot_pub_debt_out_amt"):
        raise Problem("The Treasury gave no figure for the debt.", "nothing")
    lines = [f"The national debt on {now.get('record_date')}: {_gov.money(now['tot_pub_debt_out_amt'])} "
             f"({_gov.money(now.get('debt_held_public_amt'))} held by the public, {_gov.money(now.get('intragov_hold_amt'))} owed to the government's own funds)."]
    try:
        year, rest = str(now.get("record_date"))[:4], str(now.get("record_date"))[4:]
        earlier = _gov.ask(f"{TREASURY}/debt_to_penny", {"sort": "-record_date", "page[size]": 1, "filter": f"record_date:lte:{int(year) - 1}{rest}"},
                           name="The Treasury", keyed="none", keep=21600.0)
        before = ((earlier.get("data") if isinstance(earlier, dict) else None) or [{}])[0]
        if before.get("tot_pub_debt_out_amt"):
            grew = float(now["tot_pub_debt_out_amt"]) - float(before["tot_pub_debt_out_amt"])
            lines.append(f"    A year earlier ({before.get('record_date')}) it was {_gov.money(before['tot_pub_debt_out_amt'])}: {'up' if grew >= 0 else 'down'} {_gov.money(abs(grew))}.")
        rates = _gov.ask(f"{TREASURY}/avg_interest_rates", {"sort": "-record_date", "page[size]": 20}, name="The Treasury", keyed="none", keep=21600.0)
        held = {str(one.get("security_desc")): one for one in reversed((rates.get("data") if isinstance(rates, dict) else None) or []) if isinstance(one, dict)}
        paid = [f"{name.replace('Treasury ', '').lower()} {float(held[name]['avg_interest_rate_amt']):.2f}%" for name in ("Treasury Bills", "Treasury Notes", "Treasury Bonds") if name in held]
        if paid:
            lines.append(f"    Average interest the Treasury pays ({held[next(iter(held))].get('record_date')}): " + ", ".join(paid) + ".")
    except (Problem, ValueError, TypeError):
        pass
    return lines


def answer(query: str, args: Dict[str, Any]) -> Tuple[str, List[dict]]:
    asked = str(args.get("kind") or "").lower()
    topics = [name for name in ("debt", "prices", "jobs", "inflation") if asked.startswith(name[:4])] or [name for name, pattern in _WORDS if re.search(pattern, query, re.I)]
    topics = [name for name in ("inflation", "prices", "jobs", "debt") if name in topics] or ["inflation", "jobs"]
    lines, sources = ["THE ECONOMY: " + ", ".join(topics), "The official monthly figures, each with its month:", ""], []
    wanted = tuple(code for topic in topics if topic in TOPICS for code, _, _ in TOPICS[topic])
    found = series(wanted) if wanted else {}
    for topic in topics:
        if topic == "debt":
            lines += debt() + [""]
            sources.append({"url": "https://fiscaldata.treasury.gov/datasets/debt-to-the-penny/", "title": "Treasury: debt to the penny"})
            continue
        chosen = TOPICS[topic]
        if topic == "prices":                                       # only what was asked about, when something was
            named = [item for item in chosen if re.search(r"\b" + re.escape(item[1].split(",")[0].split()[0].lower()), query, re.I)
                     or (item[0] == "APU000074714" and re.search(r"\bgas\b", query, re.I))]
            chosen = tuple(named) or chosen
            lines.append("Average prices in US cities (Bureau of Labor Statistics):")
        elif topic == "inflation":
            lines.append("Consumer prices, change over twelve months (Bureau of Labor Statistics, not seasonally adjusted):")
        else:
            lines.append("Jobs (Bureau of Labor Statistics, seasonally adjusted):")
        lines += ["    " + _read(label, how, found.get(code) or []) for code, label, how in chosen] + [""]
        sources.append({"url": "https://www.bls.gov/cpi/" if topic != "jobs" else "https://www.bls.gov/news.release/empsit.nr0.htm", "title": f"Bureau of Labor Statistics: {topic}"})
    lines.append("Give the month with every figure. These are national figures; a town's prices differ. The newest month is the latest published, usually one behind the calendar.")
    return "\n".join(lines), sources
