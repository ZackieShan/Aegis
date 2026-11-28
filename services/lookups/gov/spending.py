"""Federal spending: the contracts and grants the government awarded to a company, a town, a university or
anybody else, from USAspending.gov (the Treasury's public record; no key).
"""

from __future__ import annotations

import re
import time
from typing import Any, Dict, List, Tuple

from services.connections.http import Problem

from .. import _gov

SEARCH = "https://api.usaspending.gov/api/v2/search/spending_by_award/"
NAME = "USAspending.gov"
KINDS = {"contracts": ["A", "B", "C", "D"], "grants": ["02", "03", "04", "05"], "loans": ["07", "08"], "payments": ["06", "10"]}
_FILLER = re.compile(r"\b(?:what|which|how much|federal|government|contracts?|grants?|loans?|awards?|awarded|spending|spent|money|funding|funds?|does|did|"
                     r"do|has|have|get|got|gets|receive[ds]?|from|the|a|an|of|for|to|in|by|is|are|with|us|u\.s\.|usaspending|taxpayer|dollars)\b", re.I)


def awards(who: str, kind: str = "contracts", years: int = 3, count: int = 6, by: str = "recipient") -> Tuple[List[dict], bool]:
    """(awards, whether there are more) to a recipient, or about some words, in the last few fiscal years, the largest first."""
    now = time.localtime()
    fiscal = now.tm_year + (1 if now.tm_mon >= 10 else 0)
    filters: Dict[str, Any] = {"award_type_codes": KINDS[kind], "time_period": [{"start_date": f"{fiscal - years}-10-01", "end_date": f"{fiscal}-09-30"}]}
    filters["recipient_search_text" if by == "recipient" else "keywords"] = [who]
    amount = "Loan Value" if kind == "loans" else "Award Amount"
    found = _gov.ask(SEARCH, name=NAME, keyed="none", keep=3600.0, timeout=30.0,
                     body={"filters": filters, "fields": ["Award ID", "Recipient Name", amount, "Awarding Agency", "Start Date", "End Date", "Description"],
                           "limit": max(1, min(count, 12)), "page": 1, "sort": amount, "order": "desc"})
    out = []
    for one in (found.get("results") if isinstance(found, dict) else None) or []:
        if not isinstance(one, dict):
            continue
        out.append({"id": str(one.get("Award ID") or ""), "to": str(one.get("Recipient Name") or "").title(), "amount": one.get(amount), "agency": str(one.get("Awarding Agency") or ""),
                    "from": _gov.day(one.get("Start Date")), "until": _gov.day(one.get("End Date")), "for": _gov.plain(one.get("Description"), 200),
                    "url": f"https://www.usaspending.gov/award/{one.get('generated_internal_id')}" if one.get("generated_internal_id") else ""})
    return out, bool(((found.get("page_metadata") or {}).get("hasNext")) if isinstance(found, dict) else False)


def answer(query: str, args: Dict[str, Any]) -> Tuple[str, List[dict]]:
    who = " ".join(_FILLER.sub(" ", query).split())
    if len(who) < 3:
        raise Problem("Say who received the money (a company, a university, a town) or what it was for.", "refused")
    asked = str(args.get("kind") or "").lower()
    kinds = [name for name in KINDS if asked.startswith(name[:4])] or [name for name in ("grants", "loans") if re.search(rf"\b{name[:-1]}", query, re.I)] or ["contracts", "grants"]
    count = int(args.get("count") or 6) if str(args.get("count") or "6").isdigit() else 6
    found, more, kind, by = [], False, kinds[0], "recipient"
    for by in ("recipient", "keywords"):
        for kind in kinds:
            found, more = awards(who, kind, count=count, by=by)
            if found:
                break
        if found:
            break
    if not found:
        raise Problem(f"USAspending.gov shows no federal {' or '.join(kinds)} to, or about, “{who}” in the last three fiscal years.", "nothing")
    lines = [f"FEDERAL {kind.upper()}: {who}", f"From USAspending.gov, awards that began or ran in the last three fiscal years, "
             f"{'to recipients with these words in their name' if by == 'recipient' else 'that mention these words'}, the largest first"
             f"{' (there are more)' if more else ''}:", ""]
    for number, one in enumerate(found, 1):
        lines.append(f"[{number}] {one['to']} — {_gov.money(one['amount'])}")
        lines.append("    " + " · ".join(part for part in (one["agency"], f"{one['from']} to {one['until']}" if one["from"] else "", f"award {one['id']}") if part))
        if one["for"]:
            lines.append(f"    for: {one['for']}")
        if one["url"]:
            lines.append(f"    {one['url']}")
        lines.append("")
    lines.append("An award's amount is its whole value over all its years, not what was paid in one. A similar name is not the same company: give the recipient's name as written.")
    return "\n".join(lines), [{"url": one["url"], "title": f"{one['to']}: {one['for'][:70]}"} for one in found if one["url"]]
