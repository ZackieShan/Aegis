"""Congress: a bill and where it stands, the bills about a subject, new laws, who represents a state, and what
a member has put forward. From Congress.gov (the Library of Congress), with the texts of bills searched in the
Government Publishing Office's collection, because Congress.gov's own service has no search by words.
"""

from __future__ import annotations

import re
import time
from typing import Any, Dict, List, Optional, Tuple

from services.connections.http import Problem

from .. import _gov

API = "https://api.congress.gov/v3"
GOVINFO = "https://api.govinfo.gov/search"
NAME = "Congress.gov"
TYPES = {"hr": ("H.R.", "house-bill"), "s": ("S.", "senate-bill"), "hjres": ("H.J.Res.", "house-joint-resolution"),
         "sjres": ("S.J.Res.", "senate-joint-resolution"), "hconres": ("H.Con.Res.", "house-concurrent-resolution"),
         "sconres": ("S.Con.Res.", "senate-concurrent-resolution"), "hres": ("H.Res.", "house-resolution"), "sres": ("S.Res.", "senate-resolution")}
_BILL = re.compile(r"(?<![A-Za-z])(h\.?\s?j\.?\s?res|s\.?\s?j\.?\s?res|h\.?\s?con\.?\s?res|s\.?\s?con\.?\s?res|h\.?\s?res|s\.?\s?res|h\.?\s?r|s)\.?\s?(\d{1,5})\b", re.I)
_MEMBER_WORDS = re.compile(r"\b(?:senators?|representatives?|congress(?:wo)?m[ae]n|congresspersons?|delegation|represents?|members? of congress|in congress|my rep)\b", re.I)
_LAW_WORDS = re.compile(r"\b(?:new laws?|laws? (?:passed|signed|enacted)|signed into law|became law|become law|enacted|public laws?|recently passed|"
                        r"passed (?:this|last|in the last|in the past) (?:few )?(?:days?|weeks?|months?|year)|(?:did|has|have) congress pass(?:ed)?|"
                        r"(?:what|anything|bills?) (?:has |did |have )?(?:congress )?pass(?:ed)?(?! (?:the|a) (?:house|senate)))\b", re.I)
_NUMBERED = re.compile(r"\b(\d{2,3})(?:st|nd|rd|th)\b(?:\s+congress)?|\bcongress\s+(\d{2,3})\b", re.I)
_FILLER = re.compile(r"\b(?:what|which|who|whom|is|are|was|were|the|a|an|of|for|about|on|in|by|has|have|had|did|does|do|bills?|legislation|"
                     r"sponsor(?:ed|s|ing)?|introduced?|put forward|latest|recent(?:ly)?|status|congress|senator|senators|sen|rep|representative|"
                     r"representatives|congressman|congresswoman|current|my|our|their|his|her|lately|this|that|year|new|laws?|pass|passed|any|anything|"
                     r"week|weeks|month|months|days?|today|yesterday|last|past|few|just|so far|session|\d{2,3}(?:st|nd|rd|th))\b\.?", re.I)


def current() -> int:
    """The number of the Congress sitting now: the 119th covers 2025 and 2026."""
    return (time.localtime().tm_year - 1789) // 2 + 1


def ordinal(number: int) -> str:
    return f"{number}{'th' if 10 <= number % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(number % 10, 'th')}"


def _ask(path: str, keep: float = 900.0, **params: Any) -> Dict[str, Any]:
    found = _gov.ask(f"{API}/{path}", {"format": "json", **params}, name=NAME, keep=keep)
    return found if isinstance(found, dict) else {}


def page_of(congress: int, kind: str, number: Any) -> str:
    return f"https://www.congress.gov/bill/{ordinal(int(congress))}-congress/{TYPES.get(kind, ('', kind))[1]}/{number}"


def called(kind: str, number: Any) -> str:
    return f"{TYPES.get(str(kind).lower(), (str(kind).upper(), ''))[0]} {number}"


def bill(congress: int, kind: str, number: str) -> Optional[Dict[str, Any]]:
    """One bill: what it is called, who put it forward, its last step and the Library's summary. None when there is no such bill."""
    try:
        found = _ask(f"bill/{congress}/{kind}/{number}").get("bill")
    except Problem as problem:
        if problem.status == 404 or problem.reason == "refused":
            return None
        raise
    if not isinstance(found, dict):
        return None
    summary = ""
    try:
        written = _ask(f"bill/{congress}/{kind}/{number}/summaries").get("summaries") or []
        if written:
            summary = _gov.plain(written[-1].get("text"), 900)
    except Problem:
        pass
    sponsor = (found.get("sponsors") or [{}])[0] if isinstance(found.get("sponsors"), list) else {}
    last = found.get("latestAction") if isinstance(found.get("latestAction"), dict) else {}
    return {"congress": congress, "kind": kind, "number": str(number), "title": _gov.plain(found.get("title"), 300),
            "sponsor": _gov.plain(sponsor.get("fullName") or "", 80), "introduced": _gov.day(found.get("introducedDate")),
            "last": _gov.plain(last.get("text"), 240), "last_on": _gov.day(last.get("actionDate")),
            "law": ", ".join(f"{item.get('type')} {item.get('number')}" for item in found.get("laws") or [] if isinstance(item, dict)),
            "area": str((found.get("policyArea") or {}).get("name") or ""), "cosponsors": int((found.get("cosponsors") or {}).get("count") or 0),
            "summary": summary, "url": str(found.get("legislationUrl") or page_of(congress, kind, number))}


def _bill_lines(found: Dict[str, Any], number: int = 0) -> List[str]:
    head = f"{called(found['kind'], found['number'])} ({ordinal(found['congress'])} Congress): {found['title']}"
    lines = [f"[{number}] {head}" if number else head]
    lines.append("    " + " · ".join(part for part in (f"put forward by {found['sponsor']}" if found["sponsor"] else "",
                                                       f"introduced {found['introduced']}" if found["introduced"] else "",
                                                       f"{found['cosponsors']} cosponsor{'s' if found['cosponsors'] != 1 else ''}" if found["cosponsors"] else "", found["area"]) if part))
    if found["last"]:
        lines.append(f"    Latest step ({found['last_on']}): {found['last']}")
    lines.append(f"    {'It is law: ' + found['law'] + '.' if found['law'] else 'It is not law: a bill has to pass both chambers and be signed.'}")
    if found["summary"]:
        lines.append(f"    The Library of Congress's summary: {found['summary']}")
    lines.append(f"    {found['url']}")
    return lines


def about(words: str, congress: int, count: int = 6) -> Tuple[List[Dict[str, Any]], int]:
    """Bills of one Congress whose text holds these words, the best matches first, each bill once."""
    said = " ".join(words.replace('"', " ").split())
    parts = [word for word in said.split() if len(word) > 2]
    asked = f'"{said}"' if len(parts) < 2 else f'("{said}" OR ({" AND ".join(parts[:6])}))'
    found = _gov.ask(GOVINFO, name="The Government Publishing Office", timeout=25.0,
                     body={"query": f"collection:(BILLS) AND congress:{congress} AND {asked}", "pageSize": 40, "offsetMark": "*",
                           "sorts": [{"field": "score", "sortOrder": "DESC"}]})
    seen, out = set(), []
    for entry in (found.get("results") if isinstance(found, dict) else None) or []:
        held = re.match(r"BILLS-(\d+)([a-z]+?)(\d+)[a-z]+\d*$", str(entry.get("packageId") or ""))
        if not held or held.group(2) not in TYPES or (held.group(2), held.group(3)) in seen:
            continue
        seen.add((held.group(2), held.group(3)))
        out.append({"congress": int(held.group(1)), "kind": held.group(2), "number": held.group(3), "title": _gov.plain(entry.get("title"), 220),
                    "printed": _gov.day(entry.get("dateIssued")), "url": page_of(int(held.group(1)), held.group(2), held.group(3))})
    return out[:count], len(seen)


def _sitting(listed: Any) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for member in listed if isinstance(listed, list) else []:
        if not isinstance(member, dict) or not member.get("bioguideId"):
            continue
        terms = (member.get("terms") or {}).get("item") or []
        chamber = str((terms[-1] if terms else {}).get("chamber") or "")
        last, _, first = str(member.get("name") or "").partition(",")
        out.append({"id": str(member["bioguideId"]), "last": last.strip(), "first": first.strip(), "party": str(member.get("partyName") or ""),
                    "state": str(member.get("state") or ""), "district": member.get("district"), "senator": "Senate" in chamber,
                    "since": min((int(term.get("startYear")) for term in terms if str(term.get("startYear") or "").isdigit()), default=0)})
    return out


def members() -> List[Dict[str, Any]]:
    """Everybody sitting in Congress now, kept for a day."""
    out: List[Dict[str, Any]] = []
    for offset in (0, 250, 500):
        found = _ask("member", keep=86400.0, currentMember="true", limit=250, offset=offset).get("members") or []
        out += _sitting(found)
        if len(found) < 250:
            break
    return out


def _title(member: Dict[str, Any]) -> str:
    seat = "Senator" if member["senator"] else f"Representative, district {member['district']}" if member.get("district") else "Representative (at large)"
    return f"{member['first']} {member['last']} — {seat}, {member['state']} ({member['party']})" + (f", in Congress since {member['since']}" if member["since"] else "")


def for_state(state: str) -> List[Dict[str, Any]]:
    found = _sitting(_ask(f"member/{state}", keep=86400.0, currentMember="true", limit=80).get("members"))
    return sorted(found, key=lambda member: (not member["senator"], int(member["district"] or 0), member["last"]))


def named(words: str, state: str = "") -> List[Dict[str, Any]]:
    """The sitting members a name fits: the surname, narrowed by the first name or the state when either is given."""
    tokens = [token.lower() for token in re.findall(r"[A-Za-z][A-Za-z'\-]+", words)]
    if not tokens:
        return []
    said = " ".join(tokens)
    found = [member for member in members() if re.search(r"(?<![a-z])" + re.escape(member["last"].lower()) + r"(?![a-z])", said)]
    if len(found) > 1:
        closer = [member for member in found if member["first"].split()[0].lower() in tokens] or \
                 [member for member in found if state and member["state"] == _gov.STATES.get(state, state)]
        found = closer or found
    return found


def member(found: Dict[str, Any], count: int = 6) -> Tuple[List[str], List[dict]]:
    """A member in a few lines, and what they put forward lately."""
    lines, sources = [_title(found)], []
    try:
        detail = _ask(f"member/{found['id']}", keep=86400.0).get("member") or {}
        office = detail.get("addressInformation") if isinstance(detail.get("addressInformation"), dict) else {}
        where = " · ".join(part for part in (_gov.plain(office.get("officeAddress"), 90), str(office.get("phoneNumber") or ""), str(detail.get("officialWebsiteUrl") or "")) if part)
        if where:
            lines.append(f"    Office: {where}")
        put = int((detail.get("sponsoredLegislation") or {}).get("count") or 0)
        if put:
            lines.append(f"    Has put forward {put} bills and resolutions in all.")
    except Problem:
        pass
    page = f"https://www.congress.gov/member/{found['first'].split()[0].lower()}-{found['last'].lower().replace(' ', '-')}/{found['id']}"
    sources.append({"url": page, "title": f"{found['first']} {found['last']}"})
    lines += [f"    {page}", "", "Put forward most recently:"]
    put_forward = _ask(f"member/{found['id']}/sponsored-legislation", limit=max(1, min(count, 12))).get("sponsoredLegislation") or []
    for number, item in enumerate((item for item in put_forward if isinstance(item, dict) and item.get("number")), 1):
        kind, last = str(item.get("type") or "").lower(), item.get("latestAction") if isinstance(item.get("latestAction"), dict) else {}
        link = page_of(int(item.get("congress") or current()), kind, item["number"])
        lines.append(f"[{number}] {called(kind, item['number'])}: {_gov.plain(item.get('title'), 200)}")
        lines.append(f"    introduced {_gov.day(item.get('introducedDate'))} · latest step ({_gov.day(last.get('actionDate'))}): {_gov.plain(last.get('text'), 160)}")
        lines.append(f"    {link}")
        sources.append({"url": link, "title": f"{called(kind, item['number'])} {_gov.plain(item.get('title'), 80)}"})
    return lines, sources


def laws(congress: int, count: int = 10) -> List[Dict[str, Any]]:
    out = []
    for item in _ask(f"law/{congress}", limit=max(1, min(count, 25))).get("bills") or []:
        if not isinstance(item, dict) or not item.get("number"):
            continue
        kind, last = str(item.get("type") or "").lower(), item.get("latestAction") if isinstance(item.get("latestAction"), dict) else {}
        out.append({"called": called(kind, item["number"]), "title": _gov.plain(item.get("title"), 220), "on": _gov.day(last.get("actionDate")),
                    "law": ", ".join(f"{law.get('type')} {law.get('number')}" for law in item.get("laws") or [] if isinstance(law, dict)),
                    "url": page_of(int(item.get("congress") or congress), kind, item["number"])})
    return out


def answer(query: str, args: Dict[str, Any]) -> Tuple[str, List[dict]]:
    said = _NUMBERED.search(" ".join(str(args.get(key) or "") for key in ("congress", "where", "since")) + " " + query)      # "the 118th Congress", wherever the model put it
    asked_for = str(args.get("congress") or "") if str(args.get("congress") or "").isdigit() else (said.group(1) or said.group(2)) if said else ""
    congress = int(asked_for) if asked_for and 80 < int(asked_for) < 200 else current()
    args = {**args, "congress": asked_for if asked_for and 80 < int(asked_for) < 200 else ""}
    query = " ".join(_NUMBERED.sub(" ", query).split()) or query
    count = int(args.get("count") or 6) if str(args.get("count") or "6").isdigit() else 6
    numbered = _BILL.search(query)
    if numbered:
        kind, number = re.sub(r"[^a-z]", "", numbered.group(1).lower()), numbered.group(2)
        found = bill(congress, kind, number)
        other = None if found or args.get("congress") else bill(congress - 1, kind, number)
        if not found and not other:
            raise Problem(f"Congress.gov has no {called(kind, number)} in the {ordinal(congress)} Congress or the one before it. Bill numbers start "
                          "again with each Congress: say which one, or give the bill's name.", "nothing")
        found = found or other
        lines = [f"CONGRESS: {called(kind, number)}", f"From Congress.gov. Bill numbers start again with each Congress; this is the {ordinal(found['congress'])} "
                 f"({1789 + 2 * (found['congress'] - 1)}–{1790 + 2 * (found['congress'] - 1)}).", ""] + _bill_lines(found)
        return "\n".join(lines + ["", "Say plainly whether it is law or still a bill, and give the date of its latest step."]), [{"url": found["url"], "title": found["title"][:120]}]
    state, rest = _gov.state_in(query)
    if _LAW_WORDS.search(query):
        found = laws(congress, max(count, 10))
        if not found:
            raise Problem(f"Congress.gov lists no laws of the {ordinal(congress)} Congress yet.", "nothing")
        lines = [f"NEW LAWS of the {ordinal(congress)} Congress", f"From Congress.gov, the most recent first ({len(found)} shown):", ""]
        for number, law in enumerate(found, 1):
            lines += [f"[{number}] {law['title']}", f"    {law['law']} (was {law['called']}) · became law {law['on']}", f"    {law['url']}", ""]
        return "\n".join(lines + ["Give each law its date. For what a law does, look the bill up by its number."]), [{"url": law["url"], "title": law["title"][:120]} for law in found]
    topic = " ".join(_FILLER.sub(" ", _MEMBER_WORDS.sub(" ", rest)).split())
    wants_members = bool(_MEMBER_WORDS.search(query))
    # A member is looked for only when the words read as a person: somebody is asked about by office or by what they put
    # forward, or the words are a capitalised name. "lead service lines" is a subject, and costs no look through the roll.
    reads_as_a_person = bool(topic) and not re.search(r"\b(?:legislation|act)\b", topic, re.I) and (
        bool(re.search(r"\b(?:senator|sen\.|rep\.|representative|congress(?:wo)?man|sponsor\w*|put forward|bills? (?:by|from|of))\b", query, re.I))
        or (len(topic.split()) <= 3 and all(word[:1].isupper() for word in topic.split())))
    people = named(topic, state) if reads_as_a_person else []
    if people and (len(people) == 1 or not wants_members or not state):
        if len(people) > 3:
            raise Problem(f"{len(people)} sitting members have that name: " + "; ".join(_title(one) for one in people[:8]) + ". Ask which one is meant.", "nothing")
        lines, sources = [f"CONGRESS: {topic}", "From Congress.gov.", ""], []
        for one in people:
            more, linked = member(one, count)
            lines += more + [""]
            sources += linked
        return "\n".join(lines + ["A bill put forward is not a law. Give each one's latest step and its date."]), sources
    if wants_members or (state and not topic):
        state = state or _gov.home_state()
        if not state:
            raise Problem("Which state? Nothing says where the household lives, so ask the person for their state (and their town, for the House district).", "refused")
        found = for_state(state)
        if not found:
            raise Problem(f"Congress.gov lists nobody sitting for {_gov.STATES.get(state, state)}.", "nothing")
        lines = [f"WHO REPRESENTS {_gov.STATES.get(state, state).upper()} IN CONGRESS", f"From Congress.gov: {sum(1 for one in found if one['senator'])} senators and "
                 f"{sum(1 for one in found if not one['senator'])} representatives.", ""] + [f"- {_title(one)}" for one in found]
        lines += ["", "Everybody in the state has both senators; which representative is theirs depends on the House district they live in. "
                  "If asked for 'my representative' without a district, list them and say that house.gov finds it by ZIP code."]
        return "\n".join(lines), [{"url": "https://www.congress.gov/members?q=%7B%22congress%22%3A" + str(congress) + "%7D", "title": f"Members of the {ordinal(congress)} Congress"}]
    if len(topic) < 3:
        raise Problem("Say what to look for in Congress: a bill's number (H.R. 2670), a subject, a member's name, a state, or 'new laws'.", "refused")
    found, total = about(topic, congress, count)
    if not found:
        raise Problem(f"No bill of the {ordinal(congress)} Congress holds “{topic}” in its text.", "nothing")
    lines = [f"BILLS IN CONGRESS about: {topic}", f"From the Government Publishing Office's texts of bills, {ordinal(congress)} Congress: {total} bills hold these words; "
             f"the best {len(found)} matches. The latest step is from Congress.gov.", ""]
    sources = []
    for number, item in enumerate(found, 1):
        detail = None
        if number <= 4:
            try:
                detail = bill(item["congress"], item["kind"], item["number"])
            except Problem:
                detail = None
        if detail:
            detail["summary"] = detail["summary"][:320]
            lines += _bill_lines(detail, number) + [""]
        else:
            lines += [f"[{number}] {called(item['kind'], item['number'])}: {item['title']}", f"    printed {item['printed']}", f"    {item['url']}", ""]
        sources.append({"url": item["url"], "title": f"{called(item['kind'], item['number'])} {item['title'][:90]}"})
    lines.append("Most bills never become law: say for each whether it is law or only a bill, with the date of its latest step.")
    return "\n".join(lines), sources
