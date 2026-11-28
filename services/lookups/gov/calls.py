"""Complaints about a telephone number: what people told the Federal Communications Commission about calls
and texts from it. From the FCC's public record of consumer complaints (no key).

No public record says whose a private number is. This says only what was reported about it.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple

from services.connections.http import Problem

from .. import _gov

FCC = "https://opendata.fcc.gov/resource/3xyp-aqkj.json"
NAME = "The FCC's record of complaints"
_NUMBER = re.compile(r"(?<!\d)(?:\+?1[\s.\-]?)?\(?([2-9]\d{2})\)?[\s.\-]?([2-9]\d{2})[\s.\-]?(\d{4})(?!\d)")


def number_in(text: str) -> str:
    """A North American number in some words, written 203-555-0142; '' when there is none."""
    found = _NUMBER.search(str(text or ""))
    return "-".join(found.groups()) if found else ""


def complaints(number: str) -> Tuple[int, List[Tuple[str, int]], List[Dict[str, Any]]]:
    """(how many complaints name the number, what they were about, the latest few)."""
    where = f"caller_id_number='{number}' OR advertiser_business_phone_number='{number}'"
    kinds = _gov.ask(FCC, {"$select": "issue,count(*) as n", "$where": where, "$group": "issue", "$order": "n DESC", "$limit": 12}, name=NAME, keyed="none", keep=3600.0)
    about = [(str(one.get("issue") or "not said"), int(one.get("n") or 0)) for one in kinds if isinstance(one, dict)] if isinstance(kinds, list) else []
    total = sum(count for _, count in about)
    latest: List[Dict[str, Any]] = []
    if total:
        found = _gov.ask(FCC, {"$where": where, "$order": "issue_date DESC", "$limit": 6}, name=NAME, keyed="none", keep=3600.0)
        latest = [one for one in found if isinstance(one, dict)] if isinstance(found, list) else []
    return total, about, latest


def answer(query: str, args: Dict[str, Any]) -> Tuple[str, List[dict]]:
    number = number_in(str(args.get("number") or "") or query)
    if not number:
        raise Problem("Give the ten-digit telephone number the calls came from.", "refused")
    total, about, latest = complaints(number)
    page = "https://opendata.fcc.gov/Consumer/CGB-Consumer-Complaints-Data/3xyp-aqkj"
    if not total:
        text = (f"CALLS FROM {number}\nNobody has complained to the FCC about calls or texts from {number} (its public record of complaints since 2014). "
                "That does not make the number safe: most unwanted calls are never reported, and a scam call can show any number it likes. No public record says "
                "whose a private number is. Say exactly that; do not guess who the caller is.")
        return text, [{"url": page, "title": "FCC consumer complaints"}]
    lines = [f"CALLS FROM {number}", f"From the FCC's public record of consumer complaints: {total} complaint{'s name' if total != 1 else ' names'} this number.", "",
             "What they were about: " + "; ".join(f"{issue} ({count})" for issue, count in about[:6]) + ".", "", "The latest:"]
    for one in latest[:6]:
        lines.append("    - " + " · ".join(part for part in (_gov.day(one.get("issue_date")), str(one.get("issue") or ""), str(one.get("type_of_call_or_messge") or ""),
                                                             str(one.get("method") or ""), f"reported from {one.get('city', '').title()} {one.get('state', '')}".strip() if one.get("state") else "") if part))
    lines += ["", "A complaint is what somebody reported, not a finding, and callers fake the number they show: the real holder of this number may have had it borrowed. "
              "Say how many complaints there are and what they were about; do not say who the caller is. If it claims to be a bank or an agency, the advice is to hang up "
              "and ring the number on the card or the official site."]
    return "\n".join(lines), [{"url": page, "title": f"FCC consumer complaints naming {number}"}]
