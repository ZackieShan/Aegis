"""US government data, one source at a time: the records the federal government publishes itself.

    congress        a bill and where it stands, bills about a subject, new laws, who represents a state, a member
    rules           proposed and final federal rules, notices, executive orders, what is open for comment
    campaign_money  what a candidate raised and spent, where it came from, what one person gave
    spending        federal contracts and grants to a company, a town, a university
    crime           offences a police department reported to the FBI, beside its state and the country
    economy         inflation, prices of everyday things, jobs and wages, the national debt
    colleges        what a college costs, who gets in, who finishes, what they earn and owe
    parks           a national park: fees, hours, alerts in effect, campgrounds
    space           NASA: the picture of the day, asteroids passing, storms from the Sun
    phone           complaints made to the FCC about calls from a telephone number

``answer`` takes the tool's arguments. The assistant should name the ``source``; when it does not, or names
one that does not exist, the words of the question decide (``pick``), so a slip of the model's does not
cost the person their answer.
"""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional, Tuple

from services.connections.http import Problem

from . import calls, colleges, congress, crime, economy, money, parks, rules, space, spending

SOURCES: Dict[str, Callable[[str, Dict[str, Any]], Tuple[str, List[dict]]]] = {
    "congress": congress.answer, "rules": rules.answer, "campaign_money": money.answer, "spending": spending.answer, "crime": crime.answer,
    "economy": economy.answer, "colleges": colleges.answer, "parks": parks.answer, "space": space.answer, "phone": calls.answer,
}
# other words the assistant uses for a source
ALSO = {"bills": "congress", "bill": "congress", "laws": "congress", "law": "congress", "members": "congress", "senate": "congress", "house": "congress",
        "legislation": "congress", "regulations": "rules", "regulation": "rules", "federal_register": "rules", "executive_orders": "rules",
        "executive_order": "rules", "comments": "rules", "money": "campaign_money", "campaign": "campaign_money", "fec": "campaign_money",
        "donations": "campaign_money", "elections": "campaign_money", "campaign_finance": "campaign_money", "contracts": "spending", "grants": "spending",
        "usaspending": "spending", "fbi": "crime", "crimes": "crime", "crime_stats": "crime", "inflation": "economy", "prices": "economy", "jobs": "economy",
        "unemployment": "economy", "debt": "economy", "bls": "economy", "cpi": "economy", "college": "colleges", "universities": "colleges",
        "university": "colleges", "schools": "colleges", "education": "colleges", "park": "parks", "national_parks": "parks", "nps": "parks", "nasa": "space",
        "asteroids": "space", "astronomy": "space", "apod": "space", "aurora": "space", "calls": "phone", "phone_complaints": "phone", "caller": "phone",
        "number": "phone", "fcc": "phone", "robocalls": "phone"}
# what in the words of a question points at each source, the more particular first
_SIGNS = (
    ("phone", r"(?<!\d)(?:\+?1[\s.\-]?)?\(?[2-9]\d{2}\)?[\s.\-]?[2-9]\d{2}[\s.\-]?\d{4}(?!\d)"),
    ("campaign_money", r"\bcampaign (?:money|finance|funds?|cash|contributions?|donations?)\b|\bfund-?rais\w*|\bwar chest\b|\bdonat\w+ to\b|\bdonors?\b|\bpacs?\b|"
                       r"\bpolitical (?:donations?|contributions?|giving)\b|\b(?:has|have|did) .{2,40} (?:donat\w*|contribut\w*) to\b|\braised\b.{0,30}\b(?:campaign|election|cycle)\b|\bfec\b"),
    ("space", r"\basteroids?\b|\bnasa\b|\bastronomy picture\b|\bapod\b|\bnear[- ]earth\b|\bsolar (?:storms?|flares?)\b|\bnorthern lights\b|\baurora\w*|\bspace weather\b|\bgeomagnetic\b"),
    ("colleges", r"\bcolleges?\b|\buniversit(?:y|ies)\b|\btuition\b|\badmission rate\b|\bacceptance rate\b|\bgraduation rate\b|\bcommunity college\b"),
    ("parks", r"\bnational (?:parks?|monuments?|seashores?|forests?|historic\w*|recreation areas?)\b|\bpark service\b|\bnps\b|\bcampgrounds?\b"),
    ("crime", r"\bcrimes?\b|\bmurders?\b|\bhomicides?\b|\bburglar\w*|\brobber\w*|\bassaults?\b|\b(?:car|auto|vehicle) thefts?\b|\bhow safe\b|\barson\b"),
    ("economy", r"\binflation\b|\bcpi\b|\bconsumer prices?\b|\bcost of living\b|\bunemploy\w*|\bjobs report\b|\bjobless\b|\bpayrolls?\b|\bnational debt\b|\bfederal debt\b|"
                r"\bdeficit\b|\baverage (?:wages?|hourly earnings)\b|\b(?:price|cost) of (?:gas|gasoline|eggs?|milk|bread|beef|chicken|electricity)\b"),
    ("rules", r"\bexecutive orders?\b|\bfederal register\b|\bproposed rules?\b|\bfinal rules?\b|\brule-?making\b|\bregulations?\b|\bcomment periods?\b|\bopen for comment\b|"
              r"\bnew rules?\b|\bfederal rules?\b"),
    ("spending", r"\bfederal (?:contracts?|grants?|spending|awards?|funding)\b|\bgovernment (?:contracts?|grants?)\b|\bcontracts? (?:with|from) the (?:government|pentagon|army|navy)\b|"
                 r"\bdefen[cs]e contracts?\b|\busaspending\b"),
    ("congress", r"\bcongress\w*|\bsenators?\b|\brepresentatives?\b|\bbills?\b|\blegislation\b|\bh\.?\s?r\.?\s?\d|\bs\.\s?\d|\b(?:became|signed into) law\b|\bnew laws?\b|\bthe (?:house|senate)\b"),
)


def pick(words: str) -> str:
    """The source a question is about, by its words; '' when nothing says."""
    said = " ".join(str(words or "").split())
    return next((name for name, pattern in _SIGNS if re.search(pattern, said, re.I)), "")


def source_of(args: Dict[str, Any], query: str) -> str:
    asked = re.sub(r"[^a-z_]", "", str(args.get("source") or args.get("topic") or args.get("about") or "").strip().lower().replace(" ", "_").replace("-", "_"))
    return asked if asked in SOURCES else ALSO.get(asked) or pick(query) or pick(str(args.get("source") or ""))


def answer(args: Dict[str, Any]) -> Tuple[str, List[dict]]:
    """The text for the assistant and the sources for the screen."""
    query = " ".join(str(args.get("query") or args.get("question") or args.get("q") or args.get("name") or args.get("_text") or "").split())
    source = source_of(args, query)
    if not source:
        raise Problem("Say which record to ask, as \"source\": " + ", ".join(SOURCES) + ".", "refused")
    if not query and source not in ("space", "economy"):
        raise Problem(f"Say what to look for in “{source}” as \"query\".", "refused")
    return SOURCES[source](query, args)
