"""What is in a food: calories, protein, fat, carbohydrate, fibre, sugar, sodium and the main vitamins and
minerals, from the US Department of Agriculture's FoodData Central.

Plain foods come from the USDA's own laboratory and survey tables; a packaged product comes from the label
its maker filed. Figures are per 100 grams and, when an amount is given or the food has a usual serving, for
that amount too — worked out here, not by the assistant.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from services.connections.http import Problem

from . import _gov

API = "https://api.nal.usda.gov/fdc/v1"
NAME = "The USDA's FoodData Central"
PLAIN = ["Foundation", "SR Legacy", "Survey (FNDDS)"]            # asked in a body: in an address the service refuses these names once they are encoded
# nutrient number → (what to call it, unit). The order is the order they are given in.
SHOWN = (("208", "Calories", "kcal"), ("203", "Protein", "g"), ("204", "Fat", "g"), ("606", "of which saturated", "g"), ("205", "Carbohydrate", "g"),
         ("291", "Fibre", "g"), ("269", "Sugars", "g"), ("307", "Sodium", "mg"), ("601", "Cholesterol", "mg"), ("306", "Potassium", "mg"),
         ("301", "Calcium", "mg"), ("303", "Iron", "mg"), ("304", "Magnesium", "mg"), ("401", "Vitamin C", "mg"), ("328", "Vitamin D", "µg"),
         ("418", "Vitamin B12", "µg"), ("262", "Caffeine", "mg"), ("221", "Alcohol", "g"))
_ENERGY_ALSO = ("957", "958")                                # Foundation foods give energy by another method
GRAMS = {"g": 1.0, "gram": 1.0, "grams": 1.0, "kg": 1000.0, "kilogram": 1000.0, "kilograms": 1000.0, "oz": 28.3495, "ounce": 28.3495, "ounces": 28.3495,
         "lb": 453.592, "lbs": 453.592, "pound": 453.592, "pounds": 453.592}
_AMOUNT = re.compile(r"(?<![\w.])(\d+\s+\d+\s*/\s*\d+|\d+\s*/\s*\d+|\d+(?:\.\d+)?|half(?: an?)?|an?|one|two|three|four)\s*([a-zA-Z]+)?")
_WORDS = {"a": 1.0, "an": 1.0, "one": 1.0, "two": 2.0, "three": 3.0, "four": 4.0, "half": 0.5, "half a": 0.5, "half an": 0.5}
_FILLER = re.compile(r"\b(?:how many|how much|what is|what's|what are|the|is|are|in|of|there|does|do|have|has|contain|contains|calories?|kcal|protein|carbs?|"
                     r"carbohydrates?|fat|fibre|fiber|sugars?|sodium|salt|nutrition(?:al)?|nutrients?|facts?|macros?|values?|content|info(?:rmation)?|per|for|"
                     r"grams of|about|please|tell me|give me)\b", re.I)
_BRANDED = re.compile(r"\bbrand(?:ed)?\b|\bpackaged?\b|\blabel\b", re.I)


def _number(text: str) -> float:
    said = " ".join(text.lower().split())
    if said in _WORDS:
        return _WORDS[said]
    whole = re.fullmatch(r"(\d+)\s+(\d+)\s*/\s*(\d+)", said)
    if whole:
        return int(whole.group(1)) + int(whole.group(2)) / max(1, int(whole.group(3)))
    part = re.fullmatch(r"(\d+)\s*/\s*(\d+)", said)
    return int(part.group(1)) / max(1, int(part.group(2))) if part else float(said)


def amount_in(text: str) -> Tuple[float, str]:
    """(how many, of what measure) in '6 oz', '1.5 cups', 'a medium', '200g'. (0, '') when there is none."""
    found = _AMOUNT.search(" ".join(str(text or "").split()))
    if not found:
        return 0.0, ""
    try:
        return _number(found.group(1)), (found.group(2) or "").lower()
    except ValueError:
        return 0.0, ""


def _figures(food: Dict[str, Any]) -> Dict[str, float]:
    """Nutrient number → amount per 100 g, from a search hit or a food's full record."""
    out: Dict[str, float] = {}
    for item in food.get("foodNutrients") or []:
        if not isinstance(item, dict):
            continue
        held = item.get("nutrient") if isinstance(item.get("nutrient"), dict) else {}
        number = str(item.get("nutrientNumber") or held.get("number") or "")
        value = item.get("value") if item.get("value") is not None else item.get("amount")
        if number and isinstance(value, (int, float)) and number not in out:      # a label that gives several preparations lists the food as sold first
            out[number] = float(value)
    if "208" not in out:
        for other in _ENERGY_ALSO:
            if other in out:
                out["208"] = out[other]
                break
    return out


def search(food: str, branded: bool = False, count: int = 25) -> List[Dict[str, Any]]:
    found = _gov.ask(f"{API}/foods/search", name=NAME, keep=86400.0, body={"query": food, "pageSize": count, "dataType": ["Branded"] if branded else PLAIN})
    return [one for one in (found.get("foods") if isinstance(found, dict) else None) or [] if isinstance(one, dict) and one.get("description")]


def best(found: List[Dict[str, Any]], food: str) -> List[Dict[str, Any]]:
    """The hits put in the order a person means them: the food that holds every word asked for, plainly named,
    from the laboratory tables before the survey's mixed dishes."""
    words = [word for word in re.findall(r"[a-z]+", food.lower()) if len(word) > 2]
    kind = {"Foundation": 0, "SR Legacy": 1, "Survey (FNDDS)": 2, "Branded": 3}

    def rank(one: Dict[str, Any]) -> Tuple:
        named = str(one["description"]).lower()
        missing = sum(1 for word in words if word.rstrip("s") not in named)
        return (missing, kind.get(str(one.get("dataType")), 4), len(named), named)
    return sorted(found, key=rank)


def portions(food_id: Any) -> List[Tuple[str, float]]:
    """The usual servings of a food with what each weighs: [('1 cup, chopped', 140.0), …]."""
    try:
        found = _gov.ask(f"{API}/food/{food_id}", name=NAME, keep=86400.0)
    except Problem:
        return []
    out = []
    for one in (found.get("foodPortions") if isinstance(found, dict) else None) or []:
        if not isinstance(one, dict) or not isinstance(one.get("gramWeight"), (int, float)):
            continue
        unit = one.get("measureUnit") if isinstance(one.get("measureUnit"), dict) else {}
        said = str(one.get("portionDescription") or "").strip()
        if not said or said.lower().startswith("quantity not"):
            said = " ".join(part for part in (f"{one.get('amount'):g}" if isinstance(one.get("amount"), (int, float)) else "",
                                              str(unit.get("name") or "") if str(unit.get("name") or "").lower() != "undetermined" else "", str(one.get("modifier") or "")) if part)
        if said:                                                # "RACC" is the FDA's reference amount customarily consumed: said in words
            out.append((re.sub(r"\b1 RACC\b", "the FDA's reference serving", said), float(one["gramWeight"])))
    return out


def grams_for(count: float, measure: str, served: List[Tuple[str, float]]) -> Tuple[float, str]:
    """(grams, how that was worked out) for an amount of a food; (0, '') when the measure cannot be weighed."""
    if not count:
        return 0.0, ""
    if measure in GRAMS:
        return count * GRAMS[measure], ""
    wanted = measure.rstrip("s")
    for said, weight in served:
        first = re.match(r"\s*(\d+(?:\.\d+)?)?\s*(.+)", said)
        if wanted and first and re.search(r"\b" + re.escape(wanted), first.group(2).lower()):
            each = weight / (float(first.group(1)) if first.group(1) else 1.0)
            return count * each, f"the USDA weighs {said} at {weight:g} g"
    if not measure and served:
        said, weight = served[0]
        return count * weight, f"taking one as {said} ({weight:g} g)"
    return 0.0, ""


def _table(per_100: Dict[str, float], grams: float = 0.0) -> List[str]:
    lines = []
    for number, label, unit in SHOWN:
        if number not in per_100 or (number in ("262", "221") and not per_100[number]):
            continue
        value = per_100[number]
        shown = f"{value:,.0f}" if unit == "kcal" or value >= 100 else f"{value:,.1f}"
        line = f"    {label}: {shown} {unit}"
        if grams:
            scaled = value * grams / 100
            line += f"  →  {scaled:,.0f} {unit}" if unit == "kcal" or scaled >= 100 else f"  →  {scaled:,.1f} {unit}"
        lines.append(line)
    return lines


def answer(args: Dict[str, Any]) -> Tuple[str, List[dict]]:
    """The text for the assistant and the sources for the screen."""
    asked = " ".join(str(args.get("food") or args.get("query") or args.get("name") or args.get("item") or args.get("_text") or "").split())
    amount = " ".join(str(args.get("amount") or args.get("serving") or args.get("quantity") or "").split())
    count, measure = amount_in(amount) if amount else (0.0, "")
    if not amount:                                              # "6 oz cooked salmon" given all as the food
        led = re.match(r"\s*((?:\d+(?:\.\d+)?|\d+\s*/\s*\d+)\s*(?:g|grams?|kg|oz|ounces?|lbs?|pounds?|cups?|tbsp|tablespoons?|tsp|teaspoons?|slices?|pieces?)|(?:an?|one|two|three|half an?)\s+(?:cups?|slices?|pieces?|large|medium|small))\b\s*(?:of\s+)?(.+)", asked, re.I)
        if led:
            amount, asked = led.group(1), led.group(2)
            count, measure = amount_in(amount)
    food = " ".join(_FILLER.sub(" ", asked).split()) or asked
    if len(food) < 2:
        raise Problem("Say which food.", "refused")
    branded = bool(_BRANDED.search(str(args.get("kind") or ""))) or bool(args.get("brand"))
    found = best(search(f"{args.get('brand')} {food}" if args.get("brand") else food, branded), food)
    if not found and not branded:
        found = best(search(food, True), food)
    if not found:
        raise Problem(f"The USDA's food tables have nothing called “{food}”. Try the plain name of the food, or the brand for a packaged one.", "nothing")
    one = found[0]
    per_100 = _figures(one)
    packaged = str(one.get("dataType")) == "Branded"
    served: List[Tuple[str, float]] = []
    if packaged and isinstance(one.get("servingSize"), (int, float)) and str(one.get("servingSizeUnit") or "").upper() in ("G", "GRM", "ML", "MLT"):
        served = [(str(one.get("householdServingFullText") or "1 serving").lower(), float(one["servingSize"]))]
    elif not packaged:
        served = portions(one.get("fdcId"))
    grams, how = grams_for(count, measure, served)
    if not grams and not count and served:                      # no amount asked for: the food's own usual serving, beside the 100 g
        grams, how = served[0][1], f"its usual serving, {served[0][0]} ({served[0][1]:g} g)"
    page = f"https://fdc.nal.usda.gov/food-details/{one.get('fdcId')}/nutrients"
    title = str(one["description"]).strip() + (f" ({str(one.get('brandOwner') or one.get('brandName') or '').title()})" if packaged and (one.get("brandOwner") or one.get("brandName")) else "")
    lines = [f"FOOD FACTS: {title}", f"From the USDA's FoodData Central ({'the label its maker filed' if packaged else str(one.get('dataType')) + ' table'}). "
             f"Per 100 g" + (f", and for {amount or 'a serving'} = {grams:,.0f} g ({how})" if grams and how else f", and for {amount} = {grams:,.0f} g" if grams else "") + ":", ""]
    lines += _table(per_100, grams)
    if count and not grams:
        lines += ["", f"The amount “{amount}” could not be turned into grams for this food" + (": its servings are " + "; ".join(f"{said} = {weight:g} g" for said, weight in served[:5]) if served else "")
                  + ". Give the per-100 g figures and say so, or ask for the weight."]
    elif served and not packaged:
        lines += ["", "Its usual servings: " + "; ".join(f"{said} = {weight:g} g" for said, weight in served[:5]) + "."]
    others = [str(other["description"]) + (f" ({str(other.get('brandOwner') or '').title()})" if other.get("brandOwner") else "") for other in found[1:6]]
    if others:
        lines += ["", "Other entries for these words (ask for one by its full name if it fits better): " + "; ".join(others) + "."]
    lines += [f"    {page}", "", "Use these figures as given and name the entry they are for: raw and cooked, with and without skin, differ a great deal. "
              "Do not add figures from memory for anything this table does not list."]
    return "\n".join(lines), [{"url": page, "title": f"USDA: {title[:100]}"}]
