"""Colleges: what one costs, how hard it is to get into, how many finish, and what its students earn and owe
afterwards. From the Department of Education's College Scorecard.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple

from services.connections.http import Problem

from .. import _gov

API = "https://api.data.gov/ed/collegescorecard/v1/schools"
NAME = "College Scorecard"
FIELDS = ("id,school.name,school.city,school.state,school.school_url,school.ownership,latest.student.size,latest.admissions.admission_rate.overall,"
          "latest.admissions.sat_scores.average.overall,latest.cost.tuition.in_state,latest.cost.tuition.out_of_state,latest.cost.avg_net_price.overall,"
          "latest.cost.attendance.academic_year,latest.completion.rate_suppressed.overall,latest.student.retention_rate.four_year.full_time,"
          "latest.earnings.10_yrs_after_entry.median,latest.aid.median_debt.completers.overall")
OWNED = {1: "public", 2: "private, non-profit", 3: "private, for profit"}
_FILLER = re.compile(r"\b(?:what|how|much|does|do|is|are|a|an|for|to|it|cost|costs|tuition|price|fees|admission|admissions|acceptance|rate|"
                     r"graduation|graduate|graduates|earn|earnings|salary|salaries|debt|loans?|hard|get into|into|get|compare|versus|vs|and|about|tell me|"
                     r"students?|size|big|expensive|worth|college scorecard|scorecard|per|year|yearly|annual|annually|each|semester|go|attend|going|there|rates?|total|average|net)\b", re.I)


def find(name: str, state: str = "", count: int = 3) -> Tuple[List[Dict[str, Any]], int]:
    params: Dict[str, Any] = {"school.name": name, "fields": FIELDS, "per_page": 20, "sort": "latest.student.size:desc"}
    if state:
        params["school.state"] = state
    found = _gov.ask(API, params, name=NAME, keyed="param", keep=86400.0)
    schools = [one for one in (found.get("results") if isinstance(found, dict) else None) or [] if isinstance(one, dict) and one.get("school.name")]
    wanted = " ".join(name.lower().split())
    # the one called exactly that first, then the ones whose name begins with it, then the largest
    schools.sort(key=lambda one: (str(one["school.name"]).lower() != wanted, not str(one["school.name"]).lower().startswith(wanted), -(one.get("latest.student.size") or 0)))
    return schools[:count], int(((found.get("metadata") or {}).get("total")) or len(schools)) if isinstance(found, dict) else len(schools)


def _share(value: Any) -> str:
    return f"{float(value) * 100:.0f}%" if isinstance(value, (int, float)) else "not given"


def _dollars(value: Any) -> str:
    return f"${float(value):,.0f}" if isinstance(value, (int, float)) else "not given"


def lines_for(one: Dict[str, Any], number: int = 0) -> List[str]:
    head = f"{one['school.name']} — {one.get('school.city')}, {one.get('school.state')} ({OWNED.get(one.get('school.ownership'), 'ownership not given')}"
    head += f", {one['latest.student.size']:,} undergraduates)" if isinstance(one.get("latest.student.size"), int) else ")"
    same = one.get("latest.cost.tuition.in_state") == one.get("latest.cost.tuition.out_of_state")
    out = [f"[{number}] {head}" if number else head,
           "    Tuition and fees a year: " + (_dollars(one.get("latest.cost.tuition.in_state")) if same else
                                              f"{_dollars(one.get('latest.cost.tuition.in_state'))} in state, {_dollars(one.get('latest.cost.tuition.out_of_state'))} out of state")
           + f" · whole cost of a year with room and board: {_dollars(one.get('latest.cost.attendance.academic_year'))}"
           + f" · what families pay on average after grants: {_dollars(one.get('latest.cost.avg_net_price.overall'))}",
           f"    Admits {_share(one.get('latest.admissions.admission_rate.overall'))} of those who apply"
           + (f" · average SAT {one['latest.admissions.sat_scores.average.overall']:.0f}" if isinstance(one.get("latest.admissions.sat_scores.average.overall"), (int, float)) else "")
           + f" · {_share(one.get('latest.student.retention_rate.four_year.full_time'))} come back after the first year · {_share(one.get('latest.completion.rate_suppressed.overall'))} finish",
           f"    Ten years after starting, former students earn {_dollars(one.get('latest.earnings.10_yrs_after_entry.median'))} (the middle one) · "
           f"those who finish owe {_dollars(one.get('latest.aid.median_debt.completers.overall'))} in federal loans (the middle one)"]
    site = str(one.get("school.school_url") or "")
    out.append(f"    https://collegescorecard.ed.gov/school/?{one.get('id')}" + (f" · its own site: {site if site.startswith('http') else 'https://' + site}" if site else ""))
    return out


def answer(query: str, args: Dict[str, Any]) -> Tuple[str, List[dict]]:
    state, rest = _gov.state_in(str(args.get("where") or args.get("state") or ""))
    names = [" ".join(_FILLER.sub(" ", part).split()) for part in re.split(r"\b(?:versus|vs\.?|compared? (?:to|with))\b|\band\b(?=.*\b(?:college|university|institute|school)\b)", query, flags=re.I)]
    names = [name for name in names if len(name) > 2][:3]
    if not names:
        raise Problem("Say which college or university.", "refused")
    lines, sources, shown = [f"COLLEGES: {', '.join(names)}", "From the US Department of Education's College Scorecard (its latest year for each figure):", ""], [], 0
    for name in names:
        found, total = find(name, state, 1 if len(names) > 1 else 3)
        if not found:
            lines += [f"No college called “{name}” is in the Scorecard{' in ' + state if state else ''}.", ""]
            continue
        for one in found:
            shown += 1
            lines += lines_for(one, shown) + [""]
            sources.append({"url": f"https://collegescorecard.ed.gov/school/?{one.get('id')}", "title": str(one["school.name"])})
        if total > len(found) and len(names) == 1:
            lines += [f"({total} schools have these words in their name; the closest are shown. Add the state to pick one.)", ""]
    if not shown:
        raise Problem(f"The College Scorecard has no school called “{', '.join(names)}”.", "nothing")
    lines.append("The net price is what families paid on average after grants, not the sticker price. Earnings and debt are for students who had federal aid. Say which school each figure is for.")
    return "\n".join(lines), sources
