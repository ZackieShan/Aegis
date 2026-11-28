"""Looking one kind of thing up in the place that keeps it, instead of asking the model's memory.

    news        recent articles on a subject, each with its date
    places      shops, restaurants and services near home or a named town
    medicines   a medicine's official US label: uses, dose, side effects, warnings, interactions
    papers      published studies on a question
    wolfram     exact maths and curated facts from Wolfram|Alpha
    courts      federal court cases by party or case name, and the written opinions of the courts
    gov         the US government's own records, one source at a time (Congress, rules, campaign money,
                spending, crime, the economy, colleges, national parks, NASA, complaints about a number)
    foods       what is in a food, from the USDA's tables, for the amount asked
    recalls     recalls of vehicles, products, food, medicines and medical devices

Each module has one ``answer(...)`` that returns the text for the assistant and the list of sources for
the screen, and raises ``Problem`` (``services.connections``) with words fit for a person when it cannot.
Which outside service each one asks, and whether it needs a key, is in ``services/connections/catalog.py``.
"""

from services.connections.http import Problem

__all__ = ["Problem"]
