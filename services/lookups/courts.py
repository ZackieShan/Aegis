"""Court records: who is, or was, in court with whom, and what the courts wrote.

``cases``     federal court dockets by a party's name, a case's name or a docket number — also the cases that
              never came to a written opinion, which is most of them (every bankruptcy, most civil suits)
``opinions``  the written decisions of federal and state courts, searched by their words

Both come from CourtListener, the Free Law Project's free collection, with the token an administrator typed
in under Settings → Integrations. A free account may ask five questions a minute; when it says to wait a few
seconds, that is waited once. Without a token (or when CourtListener cannot answer) written opinions of the
federal courts are searched in the Government Publishing Office's collection instead, and the answer says
that dockets could not be asked.

A docket shows that a case was filed. It does not show who was right, and a name on one is not the person
somebody has in mind: the answer says so every time, because a court record is the easiest thing in the
world to pin on a namesake.
"""

from __future__ import annotations

import logging
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from services import connections
from services.connections import http
from services.connections.http import Problem

from . import _gov

logger = logging.getLogger(__name__)

SERVICE = "courts"
NAME = "CourtListener"
SEARCH = "https://www.courtlistener.com/api/rest/v4/search/"
SITE = "https://www.courtlistener.com"
GOVINFO = "https://api.govinfo.gov/search"
_DOCKET = re.compile(r"\b\d{1,2}:\d{2}-[a-z]{2,4}-\d{3,6}\b|\b\d{2}-[a-z]{2}-\d{3,6}\b|\b\d{2}-\d{4,6}\b", re.I)
_VERSUS = re.compile(r"\s+(?:v\.?|vs\.?|versus)\s+", re.I)
_COURTS = {"supreme court": "scotus", "us supreme court": "scotus", "u.s. supreme court": "scotus", "scotus": "scotus",
           "first circuit": "ca1", "second circuit": "ca2", "third circuit": "ca3", "fourth circuit": "ca4", "fifth circuit": "ca5",
           "sixth circuit": "ca6", "seventh circuit": "ca7", "eighth circuit": "ca8", "ninth circuit": "ca9", "tenth circuit": "ca10",
           "eleventh circuit": "ca11", "dc circuit": "cadc", "d.c. circuit": "cadc", "federal circuit": "cafc"}
_NOT_A_NAME = re.compile(r"\b(?:bankruptc(?:y|ies)|lawsuits?|suits?|sued|suing|cases?|courts?|federal|criminal|civil|dockets?|records?|charges?|charged|indicted|"
                         r"indictments?|filings?|filed|convicted|convictions?|litigation|against|involving|versus|plaintiff|defendant|chapter \d+)\b", re.I)
CAUTION = ("A docket shows that a case was filed, not who was right or how it ended, and a bankruptcy is filed under the debtor's own "
           "name. A shared name is not the same person: do not say that somebody was sued, charged or convicted unless the entry "
           "itself shows it is them (the court, the dates, the other parties). Give the link so the person can read the record.")


def _token() -> str:
    return connections.value(SERVICE)


def ready() -> bool:
    return connections.ready(SERVICE)


def federal_courts(state: str) -> List[str]:
    """The names CourtListener gives the federal trial and bankruptcy courts of a state: ctd, ctb, nysd, nysb, …"""
    code = state.lower()
    return [code + kind for kind in ("d", "b")] + [code + part + kind for part in "nsewmc" for kind in ("d", "b")]


def _ask(params: Dict[str, str]) -> Dict[str, Any]:
    """One question to CourtListener. When it says to wait a few seconds (five questions a minute), that is waited once."""
    token = _token()
    if not token or not ready():
        raise Problem("Court dockets need a CourtListener token (Settings → Integrations → Court records).", "key")
    headers = {"Authorization": f"Token {token}"}
    for attempt in (0, 1):
        said: Dict[str, str] = {}
        try:
            found = http.get(SEARCH, params=params, headers=headers, timeout=25.0, name=NAME, keep_headers=said)
            return found if isinstance(found, dict) else {}
        except Problem as problem:
            wait = str(said.get("retry-after") or "")
            if problem.reason != "busy" or attempt or not wait.isdigit() or int(wait) > 20:
                if problem.reason == "busy":
                    raise Problem(f"{NAME} allows a free account five questions a minute, and that is used up for the moment. "
                                  "Try again in a minute.", "busy", problem.status)
                raise
            time.sleep(int(wait) + 1)
    return {}


def _court_filter(court: str) -> Tuple[str, str]:
    """(what to add to a docket question, how to say it) for a court or a state somebody named."""
    said = " ".join(str(court or "").split())
    if not said:
        return "", ""
    known = _COURTS.get(said.lower())
    if known:
        return f" AND court_id:{known}", f" in the {said}"
    state, _ = _gov.state_in(said if len(said) > 2 else said.upper())
    if state:
        return f" AND court_id:({' OR '.join(federal_courts(state))})", f" in the federal courts of {_gov.STATES[state]}"
    if re.fullmatch(r"[a-z0-9]{2,12}", said):
        return f" AND court_id:{said}", f" in the court {said}"
    return "", ""


def _docket_question(query: str) -> str:
    """How a question is put to the dockets: a docket number by its field, a case by its name, a name as a party or
    in the case's name — with room for a middle name, and for the surname written first."""
    number = _DOCKET.search(query)
    if number and len(query.split()) <= 3:
        return f'docketNumber:"{number.group(0)}"'
    phrase = query.replace('"', " ").strip()
    if _VERSUS.search(phrase):
        return f'caseName:("{phrase}"~3)'
    return f'party:("{phrase}"~2) OR caseName:("{phrase}"~2)'


def name_only(query: str) -> Tuple[str, str]:
    """A question to the dockets with only the name left in it, and the state that stood beside the name. The
    assistant tends to add what it was asked about ("Jane Roe Ohio bankruptcy"), and no party is called that."""
    if _DOCKET.search(query) or _VERSUS.search(query):
        return query, ""
    state, rest = _gov.state_in(query) if len(query.split()) > 2 else ("", query)
    cleaned = " ".join(_NOT_A_NAME.sub(" ", rest).split())
    return (cleaned if len(cleaned) >= 3 else query), state


def cases(query: str, court: str = "", since: str = "", newest: bool = False, count: int = 8) -> Tuple[List[dict], int, str]:
    """(dockets, how many there are in all, where they were asked for). Raises ``Problem`` when it cannot be asked."""
    where, said = _court_filter(court)
    params = {"type": "r", "q": f"({_docket_question(query)}){where}"}
    if newest:
        params["order_by"] = "dateFiled desc"
    year = re.search(r"(?:19|20)\d\d", str(since or ""))
    if year:
        params["filed_after"] = f"{year.group(0)}-01-01"
    found = _ask(params)
    out = []
    for entry in (found.get("results") or [])[:max(1, min(int(count or 8), 15))]:
        if not isinstance(entry, dict) or not entry.get("caseName"):
            continue
        path = str(entry.get("docket_absolute_url") or "")
        out.append({"title": _gov.plain(entry["caseName"], 140), "court": str(entry.get("court") or ""), "number": str(entry.get("docketNumber") or ""),
                    "filed": _gov.day(entry.get("dateFiled")), "ended": _gov.day(entry.get("dateTerminated")),
                    "about": _gov.plain(entry.get("cause") or entry.get("suitNature") or "", 90),
                    "parties": [_gov.plain(party, 60) for party in (entry.get("party") or []) if isinstance(party, str)][:6],
                    "judge": _gov.plain(entry.get("assignedTo") or "", 60), "url": SITE + path if path.startswith("/") else ""})
    return out, int(found.get("count") or len(out)), said


def opinions(query: str, court: str = "", since: str = "", newest: bool = False, count: int = 6) -> Tuple[List[dict], int]:
    """(written opinions, how many there are in all) from CourtListener."""
    phrase = query.replace('"', " ").strip()
    asked = f'"{phrase}"' if 1 < len(phrase.split()) <= 6 and not re.search(r"\b(?:AND|OR|NOT)\b", query) else query
    params = {"type": "o", "q": asked}
    if _VERSUS.search(phrase):                                 # a case asked for by its name: the decision itself first, which is the one cited most
        params = {"type": "o", "q": f'caseName:("{phrase}"~2)', "order_by": "citeCount desc"}
    known = _COURTS.get(" ".join(str(court or "").lower().split()))
    if known or re.fullmatch(r"[a-z0-9]{2,12}", str(court or "")):
        params["court"] = known or str(court)
    if newest:
        params["order_by"] = "dateFiled desc"
    year = re.search(r"(?:19|20)\d\d", str(since or ""))
    if year:
        params["filed_after"] = f"{year.group(0)}-01-01"
    found = _ask(params)
    out = []
    for entry in (found.get("results") or [])[:max(1, min(int(count or 6), 12))]:
        if not isinstance(entry, dict) or not entry.get("caseName"):
            continue
        said = ""
        for part in entry.get("opinions") or []:
            if isinstance(part, dict) and part.get("snippet"):
                said = _gov.plain(part["snippet"], 320)
                break
        path = str(entry.get("absolute_url") or "")
        out.append({"title": _gov.plain(entry["caseName"], 140), "court": str(entry.get("court") or ""), "decided": _gov.day(entry.get("dateFiled")),
                    "cite": ", ".join(str(item) for item in (entry.get("citation") or [])[:2]), "number": str(entry.get("docketNumber") or ""),
                    "says": said, "url": SITE + path if path.startswith("/") else ""})
    return out, int(found.get("count") or len(out))


def _court_of(package: str) -> str:
    """'USCOURTS-ctd-3_19-cr-00012' → 'the federal court ctd'."""
    found = re.match(r"USCOURTS-([a-z0-9]+)-", package or "")
    return f"federal court ({found.group(1)})" if found else "a federal court"


def federal_opinions(query: str, count: int = 6) -> Tuple[List[dict], int]:
    """Written opinions of the federal courts that hold these words, from the Government Publishing Office's
    collection (about 150 courts, since 2004). The fallback when CourtListener cannot be asked."""
    phrase = query.replace('"', " ").strip()
    found = _gov.ask(GOVINFO, name="The Government Publishing Office", keep=900.0, timeout=25.0,
                     body={"query": f'collection:(USCOURTS) AND ("{phrase}")', "pageSize": max(1, min(int(count or 6), 12)), "offsetMark": "*",
                           "sorts": [{"field": "score", "sortOrder": "DESC"}]})
    out = []
    for entry in (found.get("results") if isinstance(found, dict) else None) or []:
        if not isinstance(entry, dict) or not entry.get("packageId"):
            continue
        package, part = str(entry["packageId"]), str(entry.get("granuleId") or "")
        out.append({"title": _gov.plain(entry.get("title") or "untitled", 140), "court": _court_of(package), "decided": _gov.day(entry.get("dateIssued")),
                    "cite": "", "number": "", "says": "", "url": f"https://www.govinfo.gov/app/details/{package}" + (f"/{part}" if part else "")})
    return out, int(found.get("count") or len(out)) if isinstance(found, dict) else len(out)


def _kind(args: Dict[str, Any], query: str) -> str:
    asked = str(args.get("kind") or args.get("type") or "").strip().lower()
    if asked.startswith(("opinion", "decision", "ruling", "written")):
        return "opinions"
    if asked.startswith(("case", "docket", "lawsuit", "suit", "bankrupt", "filing")):
        return "cases"
    if re.search(r"\b(?:opinions?|decisions?|rulings?|held|holding|precedent|case law)\b", query, re.I):
        return "opinions"
    return "cases"


def answer(args: Dict[str, Any]) -> Tuple[str, List[dict]]:
    """The text for the assistant and the sources for the screen."""
    query = " ".join(str(args.get("query") or args.get("name") or args.get("case") or args.get("party") or args.get("q") or args.get("_text") or "").split())
    if len(query) < 3:
        raise Problem("Say whose cases, or which case, to look for: a person's or a company's name, a case's name, or a docket number.", "refused")
    kind = _kind(args, query)
    court, since = str(args.get("court") or args.get("state") or ""), str(args.get("since") or args.get("year") or "")
    newest = str(args.get("sort") or "").lower().startswith(("new", "recent", "latest", "date"))
    count = args.get("count") or (8 if kind == "cases" else 6)
    lines: List[str] = []
    sources: List[dict] = []
    fallback = ""
    if kind == "cases":
        typed = query
        query, state = name_only(query)
        court = court or state
        try:
            found, total, where = cases(query, court, since, newest, count)
            if not found and len(query.split()) > 2 and not _VERSUS.search(query) and not _DOCKET.search(query):
                found, total, where = cases(" ".join(query.split()[:2]), court, since, newest, count)      # a town or another word stood beside the name
                if found:
                    query = " ".join(query.split()[:2])
        except Problem as problem:
            if problem.reason in ("refused", "nothing"):
                raise
            fallback, found, total, where = str(problem), [], 0, ""
        if not fallback:
            if not found:
                raise Problem(f"No federal court docket in CourtListener's collection lists “{query}” as a party or in a case's name{where}. "
                              "Its dockets are the ones shared from the federal courts' own system (most bankruptcies, many civil and "
                              "criminal cases, not all), and state trial courts are not in it — so this is not proof there is no case.", "nothing")
            lines += [f"COURT CASES for: {query}", f"From {NAME} (federal court dockets{where}). {total} docket{'s' if total != 1 else ''} "
                      f"hold these words as a party or in the case's name; the {'newest' if newest else 'best-matching'} {len(found)}:"]
            if query != typed:
                lines.append(f"(Asked as “{query}”: the dockets are searched by a party's name, and nothing can be said from them about a town.)")
            lines.append("")
            for number, case in enumerate(found, 1):
                lines.append(f"[{number}] {case['title']}")
                lines.append("    " + " · ".join(part for part in (case["court"], f"docket {case['number']}" if case["number"] else "",
                                                                   f"filed {case['filed']}" if case["filed"] else "",
                                                                   f"ended {case['ended']}" if case["ended"] else "no end date on this copy of the docket",
                                                                   case["about"]) if part))
                if case["parties"]:
                    lines.append("    parties: " + "; ".join(case["parties"]))
                if case["url"]:
                    lines.append(f"    {case['url']}")
                    sources.append({"url": case["url"], "title": case["title"]})
                lines.append("")
            lines.append(CAUTION + " State trial courts (most divorces, evictions, small claims, state crimes) are not in this collection.")
            return "\n".join(lines), sources
    try:
        if fallback:
            raise Problem(fallback, "key")
        found, total = opinions(query, court, since, newest, count)
        who = NAME + " (written opinions of federal and state courts)"
    except Problem as problem:
        if problem.reason in ("refused", "nothing"):
            raise
        fallback = fallback or str(problem)
        found, total = federal_opinions(query, count)
        who = "the Government Publishing Office's collection (written opinions of about 150 federal courts since 2004)"
    if not found:
        raise Problem(f"No written court opinion was found that holds “{query}”." + (f" Dockets could not be asked: {fallback}" if fallback else ""), "nothing")
    lines += [f"COURT OPINIONS for: {query}", f"From {who}. {total} hold these words; the {'newest' if newest else 'best-matching'} {len(found)}:"]
    if fallback:
        lines.append(f"(Court dockets could not be asked: {fallback} So cases that ended without a written opinion are not covered here. Say so.)")
    lines.append("")
    for number, opinion in enumerate(found, 1):
        lines.append(f"[{number}] {opinion['title']}")
        lines.append("    " + " · ".join(part for part in (opinion["court"], f"decided {opinion['decided']}" if opinion["decided"] else "", opinion["cite"],
                                                           f"docket {opinion['number']}" if opinion["number"] else "") if part))
        if opinion["says"]:
            lines.append(f"    …{opinion['says']}")
        if opinion["url"]:
            lines.append(f"    {opinion['url']}")
            sources.append({"url": opinion["url"], "title": opinion["title"]})
        lines.append("")
    lines.append("A name in an opinion is not the person somebody has in mind, and being a party is not being at fault. To say what a court "
                 "decided, read the opinion at its link (web_fetch); these lines are only where the words were found.")
    return "\n".join(lines), sources
