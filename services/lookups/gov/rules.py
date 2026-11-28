"""Federal rules: what an agency has proposed or made final, notices, executive orders, and what is open for
the public to comment on. From the Federal Register (no key) and, for comment periods, Regulations.gov.
"""

from __future__ import annotations

import re
import time
from typing import Any, Dict, List, Tuple

from services.connections.http import Problem

from .. import _gov

REGISTER = "https://www.federalregister.gov/api/v1/documents.json"
REGULATIONS = "https://api.regulations.gov/v4/documents"
_FIELDS = ["title", "type", "abstract", "document_number", "html_url", "publication_date", "agencies", "comments_close_on", "effective_on",
           "action", "executive_order_number", "signing_date"]
_KINDS = (("PRORULE", r"\bpropos\w+"), ("RULE", r"\bfinal rules?\b|\bnew rules?\b|\brules? (?:on|about|for)\b"), ("NOTICE", r"\bnotices?\b"))
_ORDERS = re.compile(r"\bexecutive orders?\b|\bpresidential (?:orders?|actions?|proclamations?)\b", re.I)
_COMMENT = re.compile(r"\bopen for comments?\b|\bcomment periods?\b|\b(?:public )?comments? (?:on|about|due|open|close)\b|\bcomment on\b", re.I)
_FILLER = re.compile(r"\b(?:what|which|is|are|was|were|the|a|an|of|for|about|on|any|new|latest|recent(?:ly)?|federal|rules?|regulations?|regulatory|"
                     r"propos(?:ed|als?)|final|notices?|executive|orders?|presidential|register|open|comments?|period|public|issued?|signed|this|"
                     r"week|month|year|did|does|has|have|by|there|to|in|from|government|agency|agencies|rulemaking)\b", re.I)


def _topic(query: str) -> str:
    return " ".join(_FILLER.sub(" ", query).split())


def register(topic: str, kind: str = "", orders: bool = False, since: str = "", newest: bool = False, count: int = 6) -> Tuple[List[dict], int]:
    params: Dict[str, Any] = {"per_page": max(1, min(count, 12)), "fields[]": _FIELDS, "order": "newest" if newest or not topic else "relevance"}
    if topic:
        params["conditions[term]"] = f'"{topic}"' if 1 < len(topic.split()) <= 5 else topic
    if orders:
        params["conditions[presidential_document_type][]"] = "executive_order"
    elif kind:
        params["conditions[type][]"] = kind
    year = re.search(r"(?:19|20)\d\d", str(since or ""))
    if year:
        params["conditions[publication_date][gte]"] = f"{year.group(0)}-01-01"
    found = _gov.ask(REGISTER, params, name="The Federal Register", keyed="none", keep=1800.0)
    if topic and not (found.get("results") if isinstance(found, dict) else None) and '"' in str(params.get("conditions[term]")):
        params["conditions[term]"] = topic                    # the exact words stand in no document: any that hold them all
        found = _gov.ask(REGISTER, params, name="The Federal Register", keyed="none", keep=1800.0)
    out = []
    for entry in (found.get("results") if isinstance(found, dict) else None) or []:
        if not isinstance(entry, dict) or not entry.get("title"):
            continue
        out.append({"title": _gov.plain(entry["title"], 220), "kind": str(entry.get("type") or ""), "action": _gov.plain(entry.get("action"), 80),
                    "agency": ", ".join(str(agency.get("name") or agency.get("raw_name") or "") for agency in entry.get("agencies") or [] if isinstance(agency, dict))[:120],
                    "published": _gov.day(entry.get("publication_date")), "effective": _gov.day(entry.get("effective_on")),
                    "comments": _gov.day(entry.get("comments_close_on")), "order": str(entry.get("executive_order_number") or ""),
                    "signed": _gov.day(entry.get("signing_date")), "says": _gov.plain(entry.get("abstract"), 420), "url": str(entry.get("html_url") or "")})
    return out, int(found.get("count") or len(out)) if isinstance(found, dict) else len(out)


def open_for_comment(topic: str, count: int = 6) -> Tuple[List[dict], int]:
    """What is open for the public to comment on now, the soonest to close first."""
    params: Dict[str, Any] = {"filter[commentEndDate][ge]": time.strftime("%Y-%m-%d"), "sort": "commentEndDate", "page[size]": max(5, min(count, 20))}
    if topic:
        params["filter[searchTerm]"] = topic
    found = _gov.ask(REGULATIONS, params, name="Regulations.gov", keep=1800.0)
    out = []
    for entry in (found.get("data") if isinstance(found, dict) else None) or []:
        held = entry.get("attributes") if isinstance(entry, dict) and isinstance(entry.get("attributes"), dict) else None
        if not held or not held.get("title") or held.get("withdrawn"):
            continue
        out.append({"title": _gov.plain(held["title"], 220), "kind": str(held.get("documentType") or ""), "agency": str(held.get("agencyId") or ""),
                    "closes": _gov.day(held.get("commentEndDate")), "docket": str(held.get("docketId") or ""), "url": f"https://www.regulations.gov/document/{entry.get('id')}"})
    total = ((found.get("meta") or {}).get("totalElements") if isinstance(found, dict) else None) or len(out)
    return out[:count], int(total)


def answer(query: str, args: Dict[str, Any]) -> Tuple[str, List[dict]]:
    count = int(args.get("count") or 6) if str(args.get("count") or "6").isdigit() else 6
    topic, since = _topic(query), str(args.get("since") or args.get("year") or "")
    newest = str(args.get("sort") or "").lower().startswith(("new", "recent", "latest")) or bool(re.search(r"\b(?:latest|newest|most recent|this week|this month|today)\b", query, re.I))
    if _COMMENT.search(query) and not _ORDERS.search(query):
        found, total = open_for_comment(topic, count)
        if not found:
            raise Problem(f"Regulations.gov lists nothing open for comment{' about “' + topic + '”' if topic else ''} just now.", "nothing")
        lines = [f"OPEN FOR PUBLIC COMMENT{': ' + topic if topic else ''}", f"From Regulations.gov: {total} documents are open for comment; the {len(found)} that close soonest:", ""]
        for number, item in enumerate(found, 1):
            lines += [f"[{number}] {item['title']}", f"    {item['agency']} · {item['kind']} · comments close {item['closes']} · docket {item['docket']}", f"    {item['url']}", ""]
        return "\n".join(lines + ["Anybody may comment at the link. Give each closing date."]), [{"url": item["url"], "title": item["title"][:120]} for item in found]
    orders = bool(_ORDERS.search(query))
    kind = next((code for code, pattern in _KINDS if re.search(pattern, query, re.I)), "") if not orders else ""
    found, total = register(topic, kind, orders, since, newest or orders, count)
    if not found:
        raise Problem(f"The Federal Register has no {'executive order' if orders else 'document'}{' about “' + topic + '”' if topic else ''}"
                      + (f" since {since}" if since else "") + ".", "nothing")
    what = "EXECUTIVE ORDERS" if orders else {"PRORULE": "PROPOSED RULES", "RULE": "FINAL RULES", "NOTICE": "NOTICES"}.get(kind, "FEDERAL RULES AND NOTICES")
    lines = [f"{what}{': ' + topic if topic else ''}", f"From the Federal Register, the government's daily record: {total} documents"
             f"{' hold these words' if topic else ''}; the {'newest' if newest or orders or not topic else 'best-matching'} {len(found)}:", ""]
    for number, item in enumerate(found, 1):
        lines.append(f"[{number}] {item['title']}")
        lines.append("    " + " · ".join(part for part in (
            f"Executive Order {item['order']}" if item["order"] else item["kind"] + (f" ({item['action']})" if item["action"] else ""), item["agency"],
            f"signed {item['signed']}" if item["signed"] else "", f"published {item['published']}", f"in force from {item['effective']}" if item["effective"] else "",
            f"comments close {item['comments']}" if item["comments"] else "") if part))
        if item["says"]:
            lines.append(f"    {item['says']}")
        lines += [f"    {item['url']}", ""]
    lines.append("A proposed rule is not yet in force; a final rule is, from its date. Say which each one is, with its date.")
    return "\n".join(lines), [{"url": item["url"], "title": item["title"][:120]} for item in found if item["url"]]
