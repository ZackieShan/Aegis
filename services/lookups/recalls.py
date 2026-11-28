"""Recalls: whether a product, a car, a food or a medicine has been recalled, from the registers that record
them — the Consumer Product Safety Commission (things in the house), the highway safety agency NHTSA
(vehicles, by year, make and model) and the Food and Drug Administration (food, medicines, medical devices).

A recall is a matter of record with a date and a remedy. It is never answered from memory.
"""

from __future__ import annotations

import re
import time
from typing import Any, Dict, List, Optional, Tuple

from services import connections
from services.connections.http import Problem

from . import _gov

CPSC = "https://www.saferproducts.gov/RestWebServices/Recall"
NHTSA = "https://api.nhtsa.gov/recalls/recallsByVehicle"
FDA = "https://api.fda.gov/{kind}/enforcement.json"
MAKES = ("acura", "alfa romeo", "audi", "bmw", "buick", "cadillac", "chevrolet", "chevy", "chrysler", "dodge", "fiat", "ford", "genesis", "gmc", "honda", "hyundai",
         "infiniti", "jaguar", "jeep", "kia", "land rover", "lexus", "lincoln", "mazda", "mercedes-benz", "mercedes", "mini", "mitsubishi", "nissan", "polestar",
         "porsche", "ram", "rivian", "subaru", "tesla", "toyota", "volkswagen", "vw", "volvo", "harley-davidson", "yamaha", "kawasaki", "suzuki")
_SAID_AS = {"chevy": "chevrolet", "vw": "volkswagen", "mercedes": "mercedes-benz"}
_FOOD = re.compile(r"\b(?:food|lettuce|romaine|spinach|salad|peanut|butter|cheese|milk|eggs?|chicken|beef|pork|turkey|sausage|deli|meat|fish|salmon|tuna|shrimp|"
                   r"flour|cereal|formula|baby food|snack|cookies?|ice cream|yogurt|onions?|cucumbers?|carrots?|berries|fruit|juice|sauce|spice|cinnamon|"
                   r"chocolate|candy|nuts?|almonds?|pet food|dog food|cat food|frozen)\b", re.I)
_DRUG = re.compile(r"\b(?:medicine|medication|drug|pills?|tablets?|capsules?|eye ?drops?|blood pressure|insulin|inhaler|supplement|vitamins?|mg)\b", re.I)
_DEVICE = re.compile(r"\b(?:cpap|bipap|pacemaker|insulin pump|glucose (?:monitor|meter)|test strips?|implant|ventilator|defibrillator|hearing aid|medical device)\b", re.I)
_FILLER = re.compile(r"\b(?:is|are|was|were|has|have|had|been|there|any|a|an|the|my|our|on|for|of|about|recall(?:s|ed)?|recalling|safety|safe|still|this|that|"
                     r"under|check|does|do|did|what|which|recent|latest|new|currently|right now|product|products?)\b", re.I)
CLASSES = {"Class I": "the most serious class: it could cause serious harm or death", "Class II": "it could cause temporary or reversible harm",
           "Class III": "unlikely to cause harm"}


def _fda_key() -> Dict[str, str]:
    key = connections.value("medicines") or connections.value(_gov.SERVICE)
    return {"api_key": key} if key else {}


def vehicle_in(words: str) -> Optional[Tuple[str, str, str]]:
    """(year, make, model) out of '2019 Honda Civic' or 'honda civic 2019'; None when it is not a vehicle."""
    said = " ".join(str(words or "").lower().replace(",", " ").split())
    year = re.search(r"\b(19[89]\d|20[0-4]\d)\b", said)
    make = next((make for make in sorted(MAKES, key=len, reverse=True) if re.search(r"(?<![a-z])" + re.escape(make) + r"(?![a-z])", said)), "")
    if not year or not make:
        return None
    rest = re.sub(r"(?<![a-z])" + re.escape(make) + r"(?![a-z])", " ", said.replace(year.group(1), " "))
    model = " ".join(_FILLER.sub(" ", rest).split())
    return (year.group(1), _SAID_AS.get(make, make), model) if model else None


def vehicles(year: str, make: str, model: str) -> List[Dict[str, Any]]:
    try:
        found = _gov.ask(NHTSA, {"make": make, "model": model, "modelYear": year}, name="NHTSA's recall register", keyed="none", keep=3600.0)
    except Problem as problem:
        if problem.status in (400, 404):
            return []
        raise
    out = []
    for one in (found.get("results") if isinstance(found, dict) else None) or []:
        if not isinstance(one, dict) or not one.get("NHTSACampaignNumber"):
            continue
        told = re.fullmatch(r"(\d{2})/(\d{2})/(\d{4})", str(one.get("ReportReceivedDate") or ""))
        out.append({"number": str(one["NHTSACampaignNumber"]), "on": f"{told.group(3)}-{told.group(2)}-{told.group(1)}" if told else str(one.get("ReportReceivedDate") or ""),
                    "part": str(one.get("Component") or "").title(), "what": _gov.plain(one.get("Summary"), 420), "risk": _gov.plain(one.get("Consequence"), 260),
                    "fix": _gov.plain(one.get("Remedy"), 320), "park": bool(one.get("parkIt")), "outside": bool(one.get("parkOutSide")),
                    "url": f"https://www.nhtsa.gov/recalls?nhtsaId={one['NHTSACampaignNumber']}"})
    return sorted(out, key=lambda one: one["on"], reverse=True)


def products(words: str, years: int = 6, count: int = 6) -> List[Dict[str, Any]]:
    since = f"{time.localtime().tm_year - years}-01-01"
    seen, out = set(), []
    for field in ("RecallTitle", "ProductName"):
        found = _gov.ask(CPSC, {"format": "json", field: words, "RecallDateStart": since}, name="The Consumer Product Safety Commission", keyed="none", keep=3600.0, timeout=25.0)
        for one in found if isinstance(found, list) else []:
            if not isinstance(one, dict) or one.get("RecallID") in seen:
                continue
            seen.add(one.get("RecallID"))
            named = lambda key: "; ".join(_gov.plain(item.get("Name"), 200) for item in one.get(key) or [] if isinstance(item, dict) and item.get("Name"))
            units = next((str(item.get("NumberOfUnits")) for item in one.get("Products") or [] if isinstance(item, dict) and item.get("NumberOfUnits")), "")
            out.append({"on": _gov.day(one.get("RecallDate")), "title": _gov.plain(one.get("Title"), 220), "what": _gov.plain(one.get("Description"), 360),
                        "risk": named("Hazards")[:300], "fix": named("Remedies")[:300], "units": units, "url": str(one.get("URL") or "")})
    return sorted(out, key=lambda one: one["on"], reverse=True)[:count]


def fda(kind: str, words: str, count: int = 6) -> Tuple[List[Dict[str, Any]], int]:
    """Recalls of food, medicines ('drug') or medical devices that name these words, the latest first."""
    said = words.replace('"', " ").strip()
    try:
        found = _gov.ask(FDA.format(kind=kind), {"search": f'(product_description:"{said}" OR recalling_firm:"{said}")', "sort": "report_date:desc", "limit": max(1, min(count, 12)),
                                                 **_fda_key()}, name="The FDA's recall register", keyed="none", keep=3600.0)
    except Problem as problem:
        if problem.status == 404:                              # its way of saying nothing matches
            return [], 0
        raise
    out = []
    day = lambda stamp: f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}" if re.fullmatch(r"\d{8}", str(stamp or "")) else str(stamp or "")
    for one in (found.get("results") if isinstance(found, dict) else None) or []:
        if not isinstance(one, dict):
            continue
        out.append({"on": day(one.get("recall_initiation_date") or one.get("report_date")), "what": _gov.plain(one.get("product_description"), 300), "by": str(one.get("recalling_firm") or ""),
                    "risk": _gov.plain(one.get("reason_for_recall"), 300), "class": str(one.get("classification") or ""), "status": str(one.get("status") or ""),
                    "where": _gov.plain(one.get("distribution_pattern"), 200), "number": str(one.get("recall_number") or "")})
    total = (((found.get("meta") or {}).get("results") or {}).get("total")) if isinstance(found, dict) else 0
    return out, int(total or len(out))


def _kinds(args: Dict[str, Any], words: str) -> List[str]:
    asked = str(args.get("kind") or "").lower()
    for name, starts in (("vehicle", ("veh", "car", "truck", "auto")), ("food", ("food", "groc")), ("drug", ("drug", "med")), ("device", ("dev",)), ("product", ("prod", "thing", "consumer", "toy"))):
        if asked.startswith(starts):
            return [name]
    if _DEVICE.search(words):
        return ["device", "product"]
    if _DRUG.search(words):
        return ["drug"]
    if _FOOD.search(words):
        return ["food", "product"]
    return ["product", "food", "drug"]


def answer(args: Dict[str, Any]) -> Tuple[str, List[dict]]:
    """The text for the assistant and the sources for the screen."""
    asked = " ".join(str(args.get("what") or args.get("query") or args.get("product") or args.get("name") or args.get("item") or args.get("_text") or "").split())
    if len(asked) < 3:
        raise Problem("Say what to check: a product or its brand, a food, a medicine, or a vehicle as year, make and model (2019 Honda Civic).", "refused")
    kinds = _kinds(args, asked)
    car = vehicle_in(" ".join(str(args.get(key) or "") for key in ("year", "make", "model")) + " " + asked) if kinds[0] in ("vehicle", "product") or len(kinds) == 3 else None
    if kinds == ["vehicle"] and car is None:
        raise Problem("A vehicle is looked up by its year, make and model: ask for all three (2019 Honda Civic).", "refused")
    lines: List[str] = []
    sources: List[dict] = []
    if car:
        year, make, model = car
        found = vehicles(year, make, model)
        shown = f"{year} {make.title()} {model.title()}"
        if not found:
            raise Problem(f"NHTSA lists no safety recall for a {shown}. If the model is written another way (a trim or a body style), try that. "
                          "A recall on one particular car is checked by its VIN at nhtsa.gov/recalls.", "nothing")
        lines = [f"RECALLS: {shown}", f"From NHTSA, the highway safety agency: {len(found)} safety recall{'s' if len(found) != 1 else ''} cover this model and year, the latest first:", ""]
        for number, one in enumerate(found[:8], 1):
            lines.append(f"[{number}] {one['part']} — recall {one['number']}, {one['on']}"
                         + (" — DO NOT DRIVE until it is fixed" if one["park"] else "") + (" — PARK IT OUTSIDE, away from buildings" if one["outside"] else ""))
            lines += [f"    What is wrong: {one['what']}", f"    The danger: {one['risk']}", f"    The fix (free at a dealer): {one['fix']}", f"    {one['url']}", ""]
            sources.append({"url": one["url"], "title": f"NHTSA recall {one['number']}: {one['part'][:60]}"})
        lines.append("A recall covers a model and year, not every car of it: whether one particular car is affected, and whether it was already fixed, is checked by its VIN "
                     "at nhtsa.gov/recalls. Say that. Give any 'do not drive' or 'park outside' warning first.")
        return "\n".join(lines), sources
    words = " ".join(_FILLER.sub(" ", asked).split()) or asked
    hits = 0
    lines = [f"RECALLS: {words}", ""]
    for kind in kinds:
        if kind == "product":
            found = products(words)
            if found:
                hits += len(found)
                lines += [f"Things for the house (Consumer Product Safety Commission), {len(found)} in the last six years, the latest first:"]
                for one in found:
                    lines.append(f"  - {one['on']}: {one['title']}")
                    lines.append("      " + " ".join(part for part in (f"Danger: {one['risk']}" if one["risk"] else "", f"What to do: {one['fix']}" if one["fix"] else "",
                                                                       f"({one['units']} sold)" if one["units"] else "") if part))
                    if one["url"]:
                        lines.append(f"      {one['url']}")
                        sources.append({"url": one["url"], "title": one["title"][:110]})
                lines.append("")
        else:
            found, total = fda(kind, words)
            if found:
                hits += len(found)
                label = {"food": "Food", "drug": "Medicines", "device": "Medical devices"}[kind]
                lines += [f"{label} (Food and Drug Administration), {total} on record that name these words, the latest {len(found)}:"]
                for one in found:
                    lines.append(f"  - {one['on']}: {one['what']}")
                    lines.append("      " + " · ".join(part for part in (f"by {one['by']}" if one["by"] else "", f"why: {one['risk']}" if one["risk"] else "",
                                                                         f"{one['class']} ({CLASSES[one['class']]})" if one["class"] in CLASSES else one["class"],
                                                                         f"the recall is {one['status'].lower()}" if one["status"] else "", f"sold: {one['where']}" if one["where"] else "") if part))
                lines.append("")
                sources.append({"url": "https://www.fda.gov/safety/recalls-market-withdrawals-safety-alerts", "title": f"FDA recalls: {label.lower()}"})
    if not hits:
        asked_of = ", ".join({"product": "the Consumer Product Safety Commission", "food": "the FDA's food recalls", "drug": "the FDA's medicine recalls", "device": "the FDA's device recalls"}[kind] for kind in kinds)
        raise Problem(f"No recall naming “{words}” was found ({asked_of}). The registers are searched by the words in a recall's title and description, so try the brand, "
                      "or the plain name of the thing. Meat and poultry are recalled by the Department of Agriculture (fsis.usda.gov/recalls), which is not searched here.", "nothing")
    lines.append("Give each recall its date, what the danger is and what to do. A recall names particular lots, sizes or dates: tell the person to compare theirs with the "
                 "notice at the link, and do not say their own item is or is not affected. Do not add recalls from memory.")
    return "\n".join(lines), sources
