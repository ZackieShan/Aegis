"""From what a person asked for to what the music model needs.

A person types "punk rock song about my dog". The music model (ACE-Step 1.5) does not take requests; it takes

  * a style description (genre, mood, instruments, the kind of voice, how it is produced),
  * lyrics laid out in sections, or the one tag that means no singing,
  * a tempo, a key, a time signature and a language, each in its own field.

Handed the request as it stands, it treats "punk rock song about my dog" as the style, has nothing to sing,
and plays it at whatever tempo and key the caller happened to default to. This module does the songwriter's
half: the chat model reads the request and writes those parts, this code checks every one of them against what
the music model accepts, and anything missing or unusable is filled from plain tables, so a song is always made
even with no chat model at all.

What the person gave is kept: their own lyrics are sung as written (section tags are added only when they
wrote none), and a tempo or key they named is not second-guessed.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

SECTION_TAGS = ("Intro", "Verse", "Pre-Chorus", "Chorus", "Bridge", "Outro", "Instrumental", "Guitar Solo",
                "Piano Interlude", "Build", "Drop", "Breakdown", "Fade Out")
ROOTS = ("C", "C#", "Db", "D", "D#", "Eb", "E", "F", "F#", "Gb", "G", "G#", "Ab", "A", "A#", "Bb", "B")
TIMES = ("2", "3", "4", "6")
MAX_LYRICS = 4000
# A direction in parentheses is sung aloud by the music model ("(whispered) moonlight..." came out as the word
# "whisper"): these are taken out of what a chat model writes. A person's own lyrics are left as they wrote them.
DIRECTIONS = re.compile(r"\(\s*(?:whisper(?:ed|ing)?|soft(?:ly)?|spoken|speaking|shout(?:ed|ing)?|scream(?:ed|ing)?|quiet(?:ly)?|"
                        r"loud(?:ly)?|gent(?:le|ly)|slow(?:ly|er)?|fast(?:er)?|repeat(?:s|ed)?(?:\s*(?:x\s*)?\d+)?|x\s*\d+|\d+\s*x|"
                        r"fade(?:s|d)?(?:\s+out)?|pause|beat|instrumental|music|hum(?:s|med|ming)?|harmon(?:y|ies)|echo(?:es|ing)?|"
                        r"ad[- ]?libs?|backing vocals?|all|together|solo)\s*\)\s*", re.I)
INSTRUMENTAL = "[Instrumental]"

# (words that name the style, tempo, key): the fallback when no chat model answers, and the sanity range for
# one that does. First match wins, so the narrower styles come first.
STYLES = (
    (("lullaby", "cradle"), 66, "C major"),
    (("waltz",), 96, "G major"),
    (("ballad", "slow dance"), 70, "G major"),
    (("drum and bass", "drum & bass", "dnb", "jungle"), 172, "A minor"),
    (("hardcore punk", "thrash"), 190, "E minor"),
    (("punk", "ska"), 172, "E major"),
    (("metal",), 150, "E minor"),
    (("trap", "drill"), 140, "F minor"),
    (("hip hop", "hip-hop", "rap", "boom bap"), 90, "A minor"),
    (("lo-fi", "lofi", "chillhop"), 80, "D minor"),
    (("house", "disco", "edm", "dance", "techno", "electro"), 124, "A minor"),
    (("synthwave", "retrowave", "80s"), 108, "A minor"),
    (("reggae", "dub"), 78, "G major"),
    (("blues",), 84, "E major"),
    (("jazz", "swing", "bossa"), 110, "F major"),
    (("country", "bluegrass", "folk", "americana"), 104, "G major"),
    (("gospel", "soul", "r&b", "rnb", "funk"), 98, "Eb major"),
    (("ambient", "meditation", "sleep"), 68, "C major"),
    (("classical", "orchestral", "cinematic", "film score"), 88, "D minor"),
    (("rock", "grunge", "indie"), 128, "E minor"),
    (("pop", "k-pop", "kpop"), 116, "C major"),
)
NO_SINGING = re.compile(r"\b(instrumental|no (?:vocals?|singing|lyrics|words)|without (?:vocals?|singing|lyrics|words)|"
                        r"background music|backing track|beat only|just the (?:music|beat)|karaoke)\b", re.I)

SYSTEM = (
    "You are a songwriter preparing one song for a music-generation model. From the person's request write the "
    "parts below and reply with exactly one JSON object, nothing else.\n"
    "\n"
    '"title": a short title.\n'
    '"style": one or two sentences, or a comma-separated list, describing how the song SOUNDS: genre and '
    "sub-genre, mood, the main instruments, the kind of voice (for example 'raspy male vocal', 'warm female "
    "vocal', 'gang vocals'), the production (raw, polished, lo-fi, live) and era if it matters. Be specific; "
    "'fast raw punk rock, distorted power chords, driving bass, pounding drums, shouted male vocal, garage "
    "recording' beats 'a punk song'. No tempo numbers, no key names, no artist or band names, nothing that "
    "contradicts itself.\n"
    '"instrumental": true only when the person asked for music with no singing.\n'
    '"lyrics": the words to sing, in sections, each headed by a tag on its own line. Use only these tags: '
    "[Intro], [Verse 1], [Verse 2], [Pre-Chorus], [Chorus], [Bridge], [Outro], and [Guitar Solo] or "
    "[Instrumental] for a passage without words. One blank line between sections. Lines of 6 to 10 "
    "syllables, each singable in one breath; lines in the same place of each verse the same length; a clear "
    "rhyme; one idea carried through the song, in plain words a person would actually sing, about what THEY "
    "asked for. If they named no subject, choose an everyday one that suits the style; never write about the "
    "song itself, its length, or being asked to write it. The chorus is the hook and returns word for word. "
    "Words in UPPER CASE are shouted, words in "
    "(parentheses) are SUNG as backing vocals, so put only words to be sung in them, never a direction such "
    "as (whispered) or (softly): use both sparingly. No stage directions, no chords, no explanations. "
    'For an instrumental, "lyrics" is exactly "[Instrumental]".\n'
    '"bpm": the tempo as a whole number that suits the style (ballad 60-80, reggae 70-90, hip hop 80-100, '
    "country and pop 95-125, rock 110-140, house 120-128, trap 130-150, punk 160-200, drum and bass 170-175).\n"
    '"key": the key, written like "E minor" or "G major" (roots C, C#, Db, D, Eb, E, F, F#, G, Ab, A, Bb, B).\n'
    '"time": "4" for ordinary 4/4, "3" for a waltz, "6" for a 6/8 sway.\n'
    '"language": the two-letter code of the language of the lyrics, "en" unless the person asked otherwise.'
)


def _lines_for(seconds: float, bpm: int = 110) -> int:
    """About how many sung lines fit: one every four seconds or so at a middling tempo, more when it is fast."""
    pace = 4.4 if bpm < 100 else (3.8 if bpm < 150 else 3.2)
    return max(4, min(64, int(round((float(seconds) - 6) / pace))))


def _plan(seconds: float) -> str:
    """How much to write, said as a number of lines and a shape. Never as a length of time: told "the song
    lasts 60 seconds", a model with no subject to write about wrote a song about one minute."""
    lines = _lines_for(seconds)
    if seconds <= 40:
        shape = "one verse and the chorus"
    elif seconds <= 75:
        shape = "verse, chorus, a second verse, and the chorus again if there is room"
    elif seconds <= 150:
        shape = "verse, chorus, verse, chorus, bridge, chorus"
    else:
        shape = "intro, verse, pre-chorus, chorus, verse, pre-chorus, chorus, bridge, chorus, outro"
    return ("Size: about %d sung lines in all (%s). Too many words is the usual mistake: the singer then gabbles "
            "or the song is cut off." % (lines, shape))


def style_of(text: str):
    """(tempo, key) for the first style word found in ``text``, or None."""
    low = (text or "").lower()
    for words, bpm, key in STYLES:
        if any(re.search(r"(?<![a-z])%s(?![a-z])" % re.escape(w), low) for w in words):
            return bpm, key
    return None


def key_of(value: Any) -> str:
    """A key as the music model spells it ("E minor"), or "" when ``value`` is not one."""
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    found = re.fullmatch(r"([A-Ga-g])\s?([#b♯♭]?)\s*(major|minor|maj|min|m)?", text, re.I)
    if not found:
        return ""
    root = found.group(1).upper() + found.group(2).replace("♯", "#").replace("♭", "b")
    kind = (found.group(3) or "major")
    quality = "minor" if kind in ("m",) or kind.lower() in ("minor", "min") else "major"
    if kind == "M":                      # "CM" is C major; only a lower-case m means minor
        quality = "major"
    return "%s %s" % (root, quality) if root in ROOTS else ""


def time_of(value: Any) -> str:
    text = str(value or "").strip()
    text = text[:-2] if text.endswith("/4") else ("6" if text == "6/8" else text)
    return text if text in TIMES else ""


def tidy_lyrics(text: Any) -> str:
    """Lyrics as the music model reads them: section tags on their own lines with a blank line before each, no
    code fences, no stray markup, not longer than it accepts."""
    text = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"^```[a-z]*\n?|\n?```$", "", text.strip())
    out = []
    for raw in text.split("\n"):
        line = re.sub(r"^\s*[#>*\-]+\s*", "", raw).strip() if re.match(r"^\s*(#+|\*\*|>)", raw) else raw.strip()
        line = line.replace("**", "")
        tag = re.fullmatch(r"[\[(]?\s*((?:%s)(?:\s*\d+)?(?:\s*-\s*[a-z ]{1,24})?)\s*[\])]?:?" % "|".join(re.escape(t) for t in SECTION_TAGS), line, re.I)
        if tag and (line.startswith(("[", "(")) or line.endswith(":")):
            name = re.sub(r"\s+", " ", tag.group(1)).strip()
            name = re.sub(r"^(%s)" % "|".join(re.escape(t) for t in SECTION_TAGS), lambda m: next(t for t in SECTION_TAGS if t.lower() == m.group(1).lower()), name, flags=re.I)
            if out and out[-1] != "":
                out.append("")
            out.append("[%s]" % name)
            continue
        if not line:
            if out and out[-1] != "":
                out.append("")
            continue
        out.append(line)
    while out and out[-1] == "":
        out.pop()
    return "\n".join(out)[:MAX_LYRICS].rstrip()


def has_sections(lyrics: str) -> bool:
    return bool(re.search(r"^\[[^\]\n]{2,40}\]\s*$", lyrics or "", re.M))


def _sectioned(lyrics: str) -> str:
    """A person's own untagged lyrics, given the simplest structure: their stanzas as verses, in their order."""
    stanzas = [s.strip() for s in re.split(r"\n\s*\n", lyrics.strip()) if s.strip()]
    if len(stanzas) <= 1:
        return "[Verse 1]\n" + lyrics.strip()
    return "\n\n".join("[Verse %d]\n%s" % (n, s) for n, s in enumerate(stanzas, 1))


def fallback(idea: str, lyrics: str = "", instrumental: Optional[bool] = None) -> Dict[str, Any]:
    """The parts worked out with no chat model: the request as the style, tempo and key from the tables above."""
    found = style_of(idea)
    bpm, key = found if found else (110, "C major")
    own = tidy_lyrics(lyrics)
    silent = bool(instrumental) or (instrumental is None and not own)
    return {
        "title": "", "tags": re.sub(r"\s+", " ", idea).strip()[:600],
        "lyrics": INSTRUMENTAL if silent else (own if has_sections(own) else _sectioned(own)),
        "bpm": bpm, "keyscale": key, "timesignature": "3" if "waltz" in idea.lower() else "4",
        "language": "en", "instrumental": silent, "written": False,
    }


def _json(text: str) -> Optional[Dict[str, Any]]:
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", str(text or "").strip())
    for chunk in (text, text[text.find("{"):text.rfind("}") + 1] if "{" in text and "}" in text else ""):
        if not chunk:
            continue
        for candidate in (chunk, re.sub(r",\s*([}\]])", r"\1", chunk)):
            try:
                value = json.loads(candidate)
                if isinstance(value, dict):
                    return value
            except Exception:
                continue
    return None


def settle(reply: Optional[Dict[str, Any]], idea: str, lyrics: str = "", instrumental: Optional[bool] = None,
           bpm: Optional[int] = None, keyscale: str = "", timesignature: str = "", language: str = "") -> Dict[str, Any]:
    """The song's parts from a chat model's ``reply``, each checked, with what the person gave taking precedence
    and the tables filling whatever is missing or unusable."""
    base = fallback(idea, lyrics, instrumental)
    reply = reply if isinstance(reply, dict) else {}
    own = tidy_lyrics(lyrics)
    asked_silent = bool(instrumental) if instrumental is not None else bool(NO_SINGING.search(idea))
    silent = (asked_silent or bool(reply.get("instrumental") is True and not own)) and not own

    tags = re.sub(r"\s+", " ", str(reply.get("style") or reply.get("tags") or reply.get("caption") or "")).strip()
    tags = re.sub(r"\b\d{2,3}\s*bpm\b,?\s*", "", tags, flags=re.I).strip(" ,")       # tempo has its own field
    if len(tags) < 8:
        tags = base["tags"]

    if own:
        words = own if has_sections(own) else _sectioned(own)
    elif silent:
        words = INSTRUMENTAL
    else:
        words = tidy_lyrics(DIRECTIONS.sub("", str(reply.get("lyrics") or "")))
        if not has_sections(words) and words:
            words = _sectioned(words)
        if len(re.sub(r"\[[^\]]*\]|\s", "", words)) < 20:      # nothing worth singing came back
            words, silent = INSTRUMENTAL, True

    def tempo(value) -> Optional[int]:
        try:
            n = int(round(float(value)))
        except (TypeError, ValueError):
            return None
        return n if 40 <= n <= 220 else None

    return {
        "title": re.sub(r"\s+", " ", str(reply.get("title") or "")).strip(' "')[:80],
        "tags": tags[:600],
        "lyrics": words,
        "bpm": tempo(bpm) or tempo(reply.get("bpm")) or base["bpm"],
        "keyscale": key_of(keyscale) or key_of(reply.get("key") or reply.get("keyscale")) or base["keyscale"],
        "timesignature": time_of(timesignature) or time_of(reply.get("time") or reply.get("timesignature")) or base["timesignature"],
        "language": (re.sub(r"[^a-z]", "", str(language or reply.get("language") or "en").lower())[:2] or "en"),
        "instrumental": bool(silent),
        "written": bool(reply),
    }


async def write(owner: Optional[str], idea: str, lyrics: str = "", seconds: float = 60.0, instrumental: Optional[bool] = None,
                bpm: Optional[int] = None, keyscale: str = "", timesignature: str = "", language: str = "",
                timeout: float = 90.0) -> Dict[str, Any]:
    """The song's parts for ``idea``. Never raises: with no chat model, or a reply that cannot be used, the parts
    come from ``fallback``. Returns {"title", "tags", "lyrics", "bpm", "keyscale", "timesignature", "language",
    "instrumental", "written"} (``written`` = a chat model wrote them)."""
    import asyncio
    idea = re.sub(r"\s+", " ", str(idea or "")).strip()
    own = tidy_lyrics(lyrics)
    asked_silent = bool(instrumental) if instrumental is not None else bool(NO_SINGING.search(idea))
    request = ["The person asked for: %s" % idea[:1500], _plan(seconds)]
    if own:
        request.append("They wrote the lyrics themselves. Do not rewrite them: return \"lyrics\": \"\" and describe a style "
                       "that suits these words:\n%s" % own[:2500])
    elif asked_silent:
        request.append("They want no singing: \"instrumental\": true and \"lyrics\": \"[Instrumental]\".")
    reply = None
    try:
        from src.endpoint_resolver import resolve_endpoint
        from src.llm_core import llm_call_async
        url, model, headers = resolve_endpoint("utility", owner=owner or None)
        if not url or not model:
            url, model, headers = resolve_endpoint("default", owner=owner or None)
        if url and model:
            text = await asyncio.wait_for(
                llm_call_async(url, model, [{"role": "system", "content": SYSTEM}, {"role": "user", "content": "\n\n".join(request)}],
                               headers=headers, temperature=0.8, max_tokens=2200, timeout=int(timeout), prompt_type="songwriter"),
                timeout=timeout + 5)
            reply = _json(text)
            if reply is None:
                logger.info("songwriter: the reply was not usable JSON; using the plain parts")
    except Exception as e:
        logger.info("songwriter: no chat model answered (%s: %s); using the plain parts", type(e).__name__, str(e)[:120])
    return settle(reply, idea, lyrics, instrumental if instrumental is not None else (True if asked_silent else None),
                  bpm, keyscale, timesignature, language)
