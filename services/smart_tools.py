"""Smart tools: one request that needs several blades, done as one job.

A smart tool is a named intent with a fixed set of steps and the cards it fills. The person never sees
its name and never asks for it: "Plan a day hike for Saturday" simply comes back with sunset and the
forecast, a packing list that is already saved, the hazards with the library pages they came from, and
a reminder — where it used to come back as a paragraph from general knowledge with nothing saved.

Each one is three things:

    trigger   what a person says that sets it off (their words decide, never the model's mood)
    tools     the blades it presses on the assistant for that turn
    rules     the steps, in order, as a rule block the assistant follows

The same mechanism (a rule block that goes with a set of tools) is what stopped the model doing date
arithmetic in its head. ``pick()`` is the interface; ``routes/chat_routes.py`` applies it, and the cards
come from the tools themselves.

"What is this?" is the camera: a photo is sorted and identified by ``services/identify`` without any
rule block at all. (There was a third, Dinner — a recipe found in the cookbooks and set out to cook from.
It went when cooking moved to the Kitchen, an app of its own that Aegis only links to.)
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional, Pattern, Tuple


@dataclass(frozen=True)
class SmartTool:
    key: str
    title: str                  # what the screen says while it works: "Planning your outing…"
    trigger: Pattern
    tools: Tuple[str, ...]
    rules: str
    required: Tuple[str, ...] = ()     # the steps that must have run before the job is done (a subset of ``tools``)


_OUTING = (r"(?:day )?(?:hike|hiking|walk|trek|backpacking|camping|camp(?:ing)? trip|camp ?out|fishing|hunt(?:ing)?|picnic|bike ride|cycling|"
           r"canoe(?:ing)?|kayak(?:ing)?|paddle|day out|day trip|outing|road trip|beach day|trip to the (?:lake|beach|river|mountains|woods|park)|"
           r"ski(?:ing)?(?: trip)?|snowshoe(?:ing)?|climb(?:ing)?|forag(?:e|ing)|bird ?watching|stargazing)")

GOING_OUT = SmartTool(
    key="going_out",
    title="Planning your outing",
    trigger=re.compile(
        rf"\b(?:plan|planning|organi[sz]e|help me (?:plan|get ready for|prepare for)|get(?:ting)? ready for|prepar(?:e|ing) for)\b.{{0,40}}\b{_OUTING}\b"
        rf"|\b(?:we(?:'re| are)|i(?:'m| am)) (?:going|heading|off) (?:on |for |out )?(?:an? |the |to go )?{_OUTING}\b"
        rf"|\bwhat (?:should|do) (?:i|we) (?:need to )?(?:pack|bring|take|wear)\b.{{0,30}}\b(?:for|on)\b.{{0,20}}\b{_OUTING}\b"
        rf"|\b(?:thinking of|want to go|let'?s go|going) {_OUTING}\b.{{0,40}}\b(?:today|tomorrow|tonight|this (?:weekend|morning|afternoon|evening)|"
        r"on (?:mon|tues|wednes|thurs|fri|satur|sun)day|next week(?:end)?)\b", re.I),
    tools=("sun_moon", "weather", "library_search", "manage_lists", "manage_reminders"),
    required=("sun_moon", "weather", "library_search", "manage_lists", "manage_reminders"),
    rules="""## Going out (a hike, a walk, camping, fishing, a picnic, a day on the water)
The user is planning time outdoors. Do these steps with the tools, in this order — do not answer from memory, and do not skip a step because you think you know the answer:
1. `sun_moon` for that day and place (leave `place` out for home unless they named one). You need the times of sunset and last light.
2. `weather` for that day and place. If it says there is no forecast, carry on and say "no forecast: offline" in your reply.
3. `library_search` for that kind of outing in this season — what to carry and what to watch for (the field manuals and outdoor guides are in the library; add `"shelf": "Survival"` if the first search is poor). Take the packing items and the hazards from what the pages say.
4. `manage_lists` with `"action": "add"`, a list named for the outing (for example "Saturday hike"), and 8 to 14 short packing items in `items`, adjusted to the forecast (rain gear only if rain is possible, extra layers if it is cold, a torch if they could be out near dark).
5. `manage_reminders` create, for the evening before the outing (two hours before, if it is today): "Pack for the hike and check the forecast".
Only when all five calls have been made, reply — in at most six short lines, in this order:
- "Turn back by <time>" and "Leave by <time>": turn back so as to be out before last light (sunset minus the time the way back takes, minus half an hour; if they gave no length, assume the way back takes two hours and say so).
- The weather in one line.
- Two or three things to watch for, each with the library page it came from.
- One line: the packing list and the reminder are saved.
Do not print the packing list, and do not repeat the times of sunrise and sunset: their cards are under your reply. Give every link a tool result gave you, exactly as given.""",
)

SMART_TOOLS: Tuple[SmartTool, ...] = (GOING_OUT,)
_BY_KEY = {tool.key: tool for tool in SMART_TOOLS}

# "Remind me to plan the camping trip" is a reminder, not a plan; "add hiking boots to my list" is a list.
_NOT_A_JOB = re.compile(r"^\s*(?:please\s+)?(?:remind me|add |put |note |remember )", re.I)


def get(key: Optional[str]) -> Optional[SmartTool]:
    return _BY_KEY.get(str(key or ""))


def steps_left(key: Optional[str], used, unavailable=()) -> Tuple[str, ...]:
    """The required steps of a smart tool that have not run yet, leaving out any the person may not use."""
    tool = get(key)
    if tool is None:
        return ()
    used, unavailable = set(used or ()), set(unavailable or ())
    return tuple(step for step in tool.required if step not in used and step not in unavailable)


def pick(message: str) -> Optional[SmartTool]:
    """The smart tool this message sets off, or None. At most one: the first whose trigger matches."""
    text = " ".join(str(message or "").split())
    if len(text) < 12 or len(text) > 600 or _NOT_A_JOB.match(text):
        return None
    for tool in SMART_TOOLS:
        if tool.trigger.search(text):
            return tool
    return None
