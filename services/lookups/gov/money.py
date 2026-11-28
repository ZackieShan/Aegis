"""Campaign money: what a candidate for federal office raised and spent, where it came from, and what one
person gave. From the Federal Election Commission's own service.

By law this record may not be used to ask people for money or for any commercial purpose; it is public so
that anybody can see who funds campaigns.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple

from services.connections.http import Problem

from .. import _gov

API = "https://api.open.fec.gov/v1"
NAME = "The Federal Election Commission"
_DONOR = re.compile(r"(?:donations?|contributions?|gifts?|giving)\s+(?:by|from|of)\s+(?P<a>.+)|(?:did|has|have|does)\s+(?P<b>.+?)\s+(?:ever\s+)?(?:donat\w*|giv\w*|gave|contribut\w*)", re.I)
_FILLER = re.compile(r"\b(?:how much|money|has|have|did|does|the|a|an|is|are|of|for|to|in|by|campaign|campaigns|raised?|raising|fund-?rais\w*|spent|"
                     r"spending|war chest|cash on hand|who|whom|donat\w*|donors?|top|biggest|largest|funds?|funding|funded|contribut\w*|finances?|"
                     r"senator|sen|representative|rep|congressman|congresswoman|candidate|president|presidential|election|fec|what|this|cycle|year|so far|total)\b\.?", re.I)
_NOT_AN_EMPLOYER = {"NOT EMPLOYED", "RETIRED", "SELF-EMPLOYED", "SELF EMPLOYED", "SELF", "NONE", "N/A", "NA", "HOMEMAKER", "INFORMATION REQUESTED",
                    "INFORMATION REQUESTED PER BEST EFFORTS", "UNEMPLOYED", "NULL", "STUDENT", "ENTREPRENEUR"}


def _ask(path: str, keep: float = 1800.0, **params: Any) -> Dict[str, Any]:
    found = _gov.ask(f"{API}/{path}", params, name=NAME, keep=keep, timeout=30.0)
    return found if isinstance(found, dict) else {}


def _name(written: Any) -> str:
    """'BLUMENTHAL, RICHARD' → 'Richard Blumenthal'."""
    last, _, first = str(written or "").partition(",")
    return " ".join(f"{first} {last}".split()).title() if first else str(written or "").title()


def candidates(name: str) -> List[Dict[str, Any]]:
    found = _ask("candidates/search/", q=name, per_page=8, sort="-first_file_date").get("results") or []
    out = [one for one in found if isinstance(one, dict) and one.get("candidate_id")]
    return sorted(out, key=lambda one: (-int(one.get("active_through") or 0), not one.get("has_raised_funds")))


def totals(candidate_id: str) -> List[Dict[str, Any]]:
    """What a candidate's committees took in and paid out, by two-year cycle, the latest first."""
    found = _ask(f"candidate/{candidate_id}/totals/", election_full="false", sort="-cycle", per_page=3).get("results") or []
    return [one for one in found if isinstance(one, dict) and one.get("cycle")]


def employers(committee_id: str, cycle: int, count: int = 8) -> List[Tuple[str, float]]:
    """Where the givers of itemised gifts said they work, by the sum they gave, the largest first."""
    found = _ask("schedules/schedule_a/by_employer/", committee_id=committee_id, cycle=cycle, sort="-total", per_page=30).get("results") or []
    sums: Dict[str, List[Any]] = {}                             # one employer is written several ways: "Acme", "Acme, Inc.", "ACME INC"
    for one in found:
        name = " ".join(str(one.get("employer") or "").split()) if isinstance(one, dict) else ""
        if not name or name.upper() in _NOT_AN_EMPLOYER:
            continue
        plain = re.sub(r"\b(?:inc|incorporated|llc|llp|lp|ltd|pbc|corp|corporation|co|company|the)\b", " ", re.sub(r"[^a-z0-9 ]", " ", name.lower()))
        held = sums.setdefault(" ".join(plain.split()) or name.lower(), [name.title(), 0.0])
        held[1] += float(one.get("total") or 0)
        held[0] = min(held[0], name.title(), key=len)
    return sorted(((name, total) for name, total in sums.values()), key=lambda pair: -pair[1])[:count]


def gifts(name: str, state: str = "", count: int = 60) -> Tuple[List[Dict[str, Any]], int]:
    """Gifts above $200 made under a name, the latest first."""
    first, _, last = name.rpartition(" ")
    params: Dict[str, Any] = {"contributor_name": f"{last} {first}".strip(), "is_individual": "true", "per_page": max(10, min(count, 100)),
                              "sort": "-contribution_receipt_date"}
    if state:
        params["contributor_state"] = state
    found = _ask("schedules/schedule_a/", **params)
    out = []
    for one in found.get("results") or []:
        if not isinstance(one, dict) or not one.get("contributor_name"):
            continue
        committee = one.get("committee") if isinstance(one.get("committee"), dict) else {}
        out.append({"name": " ".join(str(one["contributor_name"]).split()), "city": str(one.get("contributor_city") or "").title(), "state": str(one.get("contributor_state") or ""),
                    "work": " at ".join(part.title() for part in (str(one.get("contributor_occupation") or ""), str(one.get("contributor_employer") or "")) if part and part.upper() not in ("NONE", "N/A")),
                    "to": str(committee.get("name") or one.get("committee_id") or "").title(), "on": _gov.day(one.get("contribution_receipt_date")),
                    "amount": float(one.get("contribution_receipt_amount") or 0)})
    return out, int((found.get("pagination") or {}).get("count") or len(out))


def _by_giver(found: List[Dict[str, Any]]) -> List[str]:
    givers: Dict[Tuple[str, str, str], List[Dict[str, Any]]] = {}
    for gift in found:
        givers.setdefault((gift["name"], gift["city"], gift["state"]), []).append(gift)
    lines = []
    for number, ((name, city, state), mine) in enumerate(sorted(givers.items(), key=lambda pair: -sum(gift["amount"] for gift in pair[1]))[:10], 1):
        days = sorted(gift["on"] for gift in mine if gift["on"])
        to: Dict[str, float] = {}
        for gift in mine:
            to[gift["to"]] = to.get(gift["to"], 0) + gift["amount"]
        work = next((gift["work"] for gift in mine if gift["work"]), "")
        lines.append(f"[{number}] {_name(name)}, {city} {state}" + (f" — gave their work as {work}" if work else ""))
        lines.append(f"    {len(mine)} gift{'s' if len(mine) != 1 else ''}, {_gov.money(sum(gift['amount'] for gift in mine))} in all" + (f", {days[0]} to {days[-1]}" if days else ""))
        lines.append("    to: " + "; ".join(f"{who} ({_gov.money(amount)})" for who, amount in sorted(to.items(), key=lambda pair: -pair[1])[:4]))
    return lines


def answer(query: str, args: Dict[str, Any]) -> Tuple[str, List[dict]]:
    kind = str(args.get("kind") or "").lower()
    donor = _DONOR.search(query)
    state, _ = _gov.state_in(str(args.get("state") or ""))
    if kind.startswith(("donor", "giver", "person")) or (donor and not kind.startswith("cand")):
        who = " ".join(_FILLER.sub(" ", (donor.group("a") or donor.group("b")) if donor else query).split())
        state_in_name, who = _gov.state_in(who) if not state else (state, who)
        if len(who.split()) < 2:
            raise Problem("Say whose gifts to look for, as a first name and a surname.", "refused")
        found, total = gifts(who, state or state_in_name)
        if not found:
            raise Problem(f"No gift to a federal campaign or committee is on the FEC's record under the name “{who}”"
                          + (f" in {state or state_in_name}" if state or state_in_name else "") + ". Only gifts that pass $200 to one committee in a cycle are listed by name.", "nothing")
        lines = [f"CAMPAIGN GIFTS under the name: {who}", f"From the Federal Election Commission: about {total} gifts hold this name; the latest {len(found)}, gathered by giver "
                 "as the record spells them (givers state their town and work themselves):", ""] + _by_giver(found)
        lines += ["", "A shared name is not the same person: several lines here may be different people, and the town is what tells them apart. Say that, "
                  "and do not state that a particular person gave unless the town and work fit. By law this record may not be used to ask people for money or for any commercial purpose."]
        return "\n".join(lines), [{"url": "https://www.fec.gov/data/receipts/individual-contributions/?contributor_name=" + who.replace(" ", "+"), "title": f"FEC: gifts under the name {who}"}]
    who = " ".join(_FILLER.sub(" ", query).split())
    if len(who) < 3:
        raise Problem("Say which candidate's money to look up, or whose gifts.", "refused")
    found = candidates(who)
    if not found:
        raise Problem(f"The FEC lists no candidate for federal office called “{who}”. It covers the Presidency, the Senate and the House, not state or local races.", "nothing")
    one = found[0]
    page = f"https://www.fec.gov/data/candidate/{one['candidate_id']}/"
    lines = [f"CAMPAIGN MONEY: {_name(one.get('name'))}", f"From the Federal Election Commission. {str(one.get('party_full') or '').title()} candidate for "
             f"{one.get('office_full') or 'federal office'}{', ' + str(one.get('state')) if one.get('state') and one.get('state') != 'US' else ''}"
             f"{' district ' + str(one.get('district')) if one.get('office') == 'H' and one.get('district') not in (None, '', '00') else ''}"
             f" ({str(one.get('incumbent_challenge_full') or '').lower() or 'status not given'}); elections: {', '.join(str(year) for year in (one.get('election_years') or [])[-4:])}.", ""]
    cycles = totals(str(one["candidate_id"]))
    if not cycles:
        lines.append("The FEC has no financial totals filed for this candidate.")
    for cycle in cycles[:2]:
        through = _gov.day(cycle.get("coverage_end_date"))
        lines.append(f"{int(cycle['cycle']) - 1}–{cycle['cycle']} cycle" + (f" (reports through {through})" if through else "") + ":")
        lines.append(f"    took in {_gov.money(cycle.get('receipts'))}, paid out {_gov.money(cycle.get('disbursements'))}, cash on hand {_gov.money(cycle.get('last_cash_on_hand_end_period'))}")
        lines.append(f"    from people: {_gov.money(cycle.get('individual_itemized_contributions'))} in gifts over $200 and {_gov.money(cycle.get('individual_unitemized_contributions'))} in smaller ones; "
                     f"from PACs and other committees: {_gov.money(cycle.get('other_political_committee_contributions'))}; from the candidate: {_gov.money(cycle.get('candidate_contribution'))}")
    committees = [item for item in one.get("principal_committees") or [] if isinstance(item, dict) and item.get("committee_id")]
    if committees and cycles:
        try:
            top = employers(str(committees[0]["committee_id"]), int(cycles[0]["cycle"]))
        except Problem:
            top = []
        if top:
            lines += ["", f"Where the givers of gifts over $200 said they work ({int(cycles[0]['cycle']) - 1}–{cycles[0]['cycle']}, the largest sums): "
                      + "; ".join(f"{name} ({_gov.money(total)})" for name, total in top) + ". These are the givers' employers as they stated them — gifts from the people who work there, not from the firm."]
    if len(found) > 1:
        lines += ["", "Others the FEC lists under a name like this: " + "; ".join(f"{_name(other.get('name'))} ({other.get('office_full')}, {other.get('state')}, {max(other.get('election_years') or [0])})" for other in found[1:5]) + "."]
    lines += [f"    {page}", "", "Give the cycle and the date the reports run through with every figure; these totals grow with each filing."]
    return "\n".join(lines), [{"url": page, "title": f"FEC: {_name(one.get('name'))}"}]
