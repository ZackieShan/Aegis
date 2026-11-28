"""When to fish and when to hunt: the tide, the moon, the light and the weather, weighed hour by hour.

One answer made of several sources, so it is code and not something the model assembles:

* **light** — dawn and dusk (``services/almanac/sky``): the strongest, best-attested signal for fish and game alike;
* **tide** — for salt water: moving water around each high and low at the nearest NOAA station (``services/geo/tides``),
  and how big today's tide is (bigger near new and full moon);
* **moon** — the solunar tables' periods: "major" two hours around the moon passing overhead and underfoot, "minor" an
  hour around moonrise and moonset; and the phase (new and full count most);
* **weather** — the pressure and how fast it is moving, wind, cloud, rain and the change in temperature, from the forecast
  when the internet is there (Open-Meteo). Without it the rest still stands and the answer says the weather was left out.

    plan("saltwater", lat, lon, zone, on, days=3, label="Bridgeport, CT")

Each half hour gets a score from 0 to 100; the best stretches of each day come back with the reasons. The weights are
angling and hunting convention, not measurement: light, tide and weather carry most of it, the solunar periods the least,
because the evidence for them is the thinnest. ``docs/outdoors.md`` says what each number is.
"""

from __future__ import annotations

import math
import os
import threading
import time
from datetime import date, datetime, timedelta, timezone, tzinfo
from typing import Any, Dict, List, Optional, Sequence, Tuple

ACTIVITIES = {"saltwater": "inshore saltwater fishing", "freshwater": "freshwater fishing", "hunting": "hunting"}
_ALSO = {"salt": "saltwater", "saltwater fishing": "saltwater", "inshore": "saltwater", "surf": "saltwater", "striper": "saltwater", "stripers": "saltwater",
         "bluefish": "saltwater", "fluke": "saltwater", "sound": "saltwater", "ocean": "saltwater", "sea": "saltwater", "fresh": "freshwater",
         "freshwater fishing": "freshwater", "lake": "freshwater", "pond": "freshwater", "river": "freshwater", "bass": "freshwater", "trout": "freshwater",
         "fishing": "", "fish": "", "hunt": "hunting", "deer": "hunting", "turkey": "hunting", "duck": "hunting", "waterfowl": "hunting"}
WEIGHTS = {
    "saltwater": {"tide": 0.38, "light": 0.17, "moon": 0.13, "pressure": 0.14, "wind": 0.14, "sky": 0.04},
    "freshwater": {"light": 0.30, "moon": 0.20, "pressure": 0.25, "wind": 0.10, "sky": 0.15},
    "hunting": {"light": 0.40, "moon": 0.13, "pressure": 0.17, "wind": 0.15, "cold": 0.15},
}
STEP = timedelta(minutes=30)
_cache: Dict[str, Tuple[float, Optional[dict]]] = {}
_lock = threading.Lock()


def activity(text: str) -> str:
    """'striper fishing' → saltwater; '' when it could be either kind of fishing."""
    words = str(text or "").strip().lower()
    if words in ACTIVITIES:
        return words
    for key in sorted((key for key in _ALSO if _ALSO[key]), key=len, reverse=True):      # "trout fishing" is fresh water, not just "fishing"
        if key in words:
            return _ALSO[key]
    return ""


# ── the moon's day ─────────────────────────────────────────────────────────

def moon_periods(start: datetime, end: datetime, lat: float, lon: float) -> List[Dict[str, object]]:
    """The solunar periods between two moments: majors (moon overhead / underfoot), minors (moonrise / moonset)."""
    from services.almanac import sky

    found: List[Dict[str, object]] = []
    grain = timedelta(minutes=4)
    when = start - timedelta(hours=2)
    heights = []
    while when <= end + timedelta(hours=2):
        heights.append((when, sky.moon_position(when, lat, lon)["true_height"]))
        when += grain
    for index in range(1, len(heights) - 1):
        before, here, after = heights[index - 1][1], heights[index][1], heights[index + 1][1]
        if here >= before and here > after:
            found.append({"kind": "major", "what": "moon overhead", "at": heights[index][0], "half": timedelta(hours=1)})
        elif here <= before and here < after:
            found.append({"kind": "major", "what": "moon underfoot", "at": heights[index][0], "half": timedelta(hours=1)})
        if (before < -0.6) != (here < -0.6):
            found.append({"kind": "minor", "what": "moonrise" if here > before else "moonset", "at": heights[index][0], "half": timedelta(minutes=30)})
    return sorted(found, key=lambda one: one["at"])


def phase_strength(when: datetime) -> Tuple[float, str]:
    """How much the phase adds, 0.6–1.0 (new and full most), and its name."""
    from services.almanac import sky

    lit = sky.moon_lit(when)
    return 0.6 + 0.4 * abs(2 * lit - 1) ** 1.5, sky.phase_name(sky.moon_elongation(when), lit)


# ── the weather, hour by hour ──────────────────────────────────────────────

def weather_hours(lat: float, lon: float) -> Optional[Dict[datetime, Dict[str, float]]]:
    """Hourly pressure (hPa), wind and gust (km/h), wind bearing, temperature (°C), cloud (%), chance of rain (%), from yesterday
    for nine days — or None when there is no forecast to be had (offline, switched off)."""
    if os.environ.get("AEGIS_WEATHER_DISABLED"):
        return None
    try:
        from services import household
        if not household.live("weather"):
            return None
    except Exception:
        pass
    key = f"{lat:.2f},{lon:.2f}"
    with _lock:
        kept = _cache.get(key)
    if kept and time.time() - kept[0] < 1800:
        return kept[1]
    found: Optional[Dict[datetime, Dict[str, float]]] = None
    try:
        from services.almanac.weather import _get
        raw = _get("https://api.open-meteo.com/v1/forecast", {
            "latitude": round(lat, 2), "longitude": round(lon, 2), "timezone": "GMT", "past_days": 1, "forecast_days": 8,
            "hourly": "pressure_msl,wind_speed_10m,wind_gusts_10m,wind_direction_10m,temperature_2m,cloud_cover,precipitation_probability,weather_code"},
            timeout=8.0, tries=2)
        hourly = raw.get("hourly") or {}
        names = {"pressure_msl": "pressure", "wind_speed_10m": "wind", "wind_gusts_10m": "gust", "wind_direction_10m": "wind_from", "temperature_2m": "temp",
                 "cloud_cover": "cloud", "precipitation_probability": "rain", "weather_code": "code"}
        found = {}
        for index, stamp in enumerate(hourly.get("time") or []):
            moment = datetime.fromisoformat(stamp).replace(tzinfo=timezone.utc)
            row = {short: hourly[long][index] for long, short in names.items() if index < len(hourly.get(long) or []) and hourly[long][index] is not None}
            if "pressure" in row:
                found[moment] = row
        found = found or None
    except Exception:
        found = None
    with _lock:
        _cache[key] = (time.time() if found else time.time() - 1500, found)      # a failure is asked again in five minutes
    return found


def _at(hours: Dict[datetime, Dict[str, float]], when: datetime) -> Optional[Dict[str, float]]:
    return hours.get(when.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0))


def pressure_trend(hours: Dict[datetime, Dict[str, float]], when: datetime) -> Optional[Tuple[float, float]]:
    """(pressure now in hPa, change over the last three hours) — None outside the forecast."""
    here, before = _at(hours, when), _at(hours, when - timedelta(hours=3))
    if not here or not before:
        return None
    return here["pressure"], here["pressure"] - before["pressure"]


# ── the parts of the score, each 0…1 ───────────────────────────────────────

def _bump(minutes_off: float, half_width: float) -> float:
    """1 at the centre, easing to 0 at ``half_width`` minutes away."""
    return 0.0 if abs(minutes_off) >= half_width else 0.5 * (1 + math.cos(math.pi * minutes_off / half_width))


def _light(when: datetime, sun: Sequence[Optional[datetime]], kind: str) -> Tuple[float, str]:
    dawn, sunrise, sunset, dusk = sun
    best, why = 0.0, ""
    for centre, name in ((sunrise, "dawn"), (sunset, "dusk")):
        if centre is None:
            continue
        off = (when - centre).total_seconds() / 60
        # Dawn counts from first light to ~2 h after sunrise; dusk from ~2 h before sunset to last light.
        value = _bump(off - 30, 120) if name == "dawn" else _bump(off + 30, 120)
        if value > best:
            best, why = value, name
    up = bool(sunrise and sunset and sunrise <= when <= sunset)
    if kind == "hunting":                       # no shooting in the dark
        legal = bool(sunrise and sunset and sunrise - timedelta(minutes=30) <= when <= sunset + timedelta(minutes=30))
        return (max(best, 0.15) if legal else 0.0), (why if best > 0.3 else ("" if legal else "dark"))
    floor = 0.25 if up else 0.35                # night fishing is real; midday is the slow stretch
    return max(best, floor), why if best > 0.3 else ""


def _moon(when: datetime, periods: Sequence[Dict[str, object]]) -> Tuple[float, str]:
    best, why = 0.0, ""
    for one in periods:
        off = (when - one["at"]).total_seconds() / 60
        value = _bump(off, one["half"].total_seconds() / 60 * 1.3) * (1.0 if one["kind"] == "major" else 0.65)
        if value > best:
            best, why = value, f"{one['kind']} period ({one['what']})"
    return best, why if best > 0.35 else ""


def _tide(when: datetime, turns: Sequence[Dict[str, object]], size: float) -> Tuple[float, str]:
    """Moving water scores; slack does not. The two hours either side of high water count most, the start of the flood next."""
    if not turns:
        return 0.0, ""
    best, why = 0.0, ""
    for turn in turns:
        off = (when - turn["time"]).total_seconds() / 60
        slack = 1.0 - 0.6 * _bump(off, 35)                              # the water stops at the turn itself
        if turn["type"] == "high":
            value = _bump(off, 170) * slack
            name = "last of the flood" if off < -20 else ("first of the ebb" if off > 20 else "slack high water")
        else:
            value = 0.7 * _bump(off - 45, 135) * slack                   # the first push of the flood off the bottom of the tide
            name = "first of the flood" if off > 20 else ("bottom of the ebb" if off < -20 else "slack low water")
        if value > best:
            best, why = value, name
    return min(1.0, best * (0.8 + 0.4 * size)), why if best > 0.35 else ""


def _pressure(trend: Optional[Tuple[float, float]], kind: str) -> Tuple[float, str]:
    if trend is None:
        return 0.5, ""
    level, change = trend
    inches = level / 33.8639
    if kind == "hunting":                       # game moves on a rising glass after a front, best a little above 30 inHg
        value = 0.45 + 0.25 * max(-1.0, min(1.0, change / 2.0)) + 0.3 * _bump((inches - 30.2) * 100, 45)
        why = "rising pressure" if change >= 1.0 else ("high, steady pressure" if inches >= 30.0 and abs(change) < 1.0 else ("falling pressure" if change <= -1.5 else ""))
        return max(0.0, min(1.0, value)), why
    if change <= -3.5:                          # a front arriving fast: the bite shuts off as it hits
        return 0.45, "pressure dropping fast"
    if change <= -0.8:                          # the feed ahead of a front
        return min(1.0, 0.75 + 0.1 * min(2.5, -change)), "falling pressure (fish feed ahead of a front)"
    if change >= 2.0:                           # the bright, hard day after a front
        return 0.25, "pressure rising fast (slow after a front)"
    if change >= 0.8:
        return 0.45, "rising pressure"
    return (0.6, "steady pressure") if 1009 <= level <= 1023 else (0.5, "")


def _wind(row: Optional[Dict[str, float]], kind: str) -> Tuple[float, str]:
    if not row or "wind" not in row:
        return 0.5, ""
    mph = row["wind"] / 1.609
    gust = row.get("gust", row["wind"]) / 1.609
    if kind == "saltwater":
        if mph >= 22 or gust >= 30:
            return 0.0, f"too windy ({mph:.0f} mph)"
        return (1.0, "") if mph <= 12 else (max(0.1, 1 - (mph - 12) / 10), f"breezy ({mph:.0f} mph)")
    if kind == "freshwater":
        if mph >= 20:
            return 0.1, f"windy ({mph:.0f} mph)"
        return (0.6, "flat calm") if mph < 3 else ((1.0, "a light chop") if mph <= 12 else (0.5, f"breezy ({mph:.0f} mph)"))
    if mph >= 18:
        return 0.1, f"windy ({mph:.0f} mph): game holds tight"
    return (0.7, "still air: scent hangs") if mph < 3 else ((1.0, "a steady light wind") if mph <= 11 else (0.5, f"breezy ({mph:.0f} mph)"))


def _sky(row: Optional[Dict[str, float]], daylight: bool) -> Tuple[float, str]:
    if not row:
        return 0.5, ""
    if row.get("code", 0) >= 95:
        return 0.0, "thunderstorms"
    if row.get("rain", 0) >= 70 and row.get("code", 0) >= 63:
        return 0.15, "heavy rain"
    if row.get("rain", 0) >= 75:
        return 0.4, "rain likely"
    cloud = row.get("cloud", 50)
    if daylight and cloud >= 65:
        return 0.9, "overcast"
    if daylight and cloud <= 20:
        return 0.4, "bright sun"
    return 0.65, ""


def _cold(hours: Optional[Dict[datetime, Dict[str, float]]], when: datetime) -> Tuple[float, str]:
    """A day colder than the one before gets game on its feet."""
    if not hours:
        return 0.5, ""
    here, before = _at(hours, when), _at(hours, when - timedelta(hours=24))
    if not here or not before or "temp" not in here or "temp" not in before:
        return 0.5, ""
    drop = before["temp"] - here["temp"]
    if drop >= 4:
        return 1.0, f"{drop * 1.8:.0f}°F colder than yesterday"
    if drop <= -5:
        return 0.2, f"{-drop * 1.8:.0f}°F warmer than yesterday"
    return 0.5 + drop * 0.08, ""


# ── the plan ───────────────────────────────────────────────────────────────

def _word(score: float) -> str:
    return "excellent" if score >= 78 else ("good" if score >= 62 else ("fair" if score >= 45 else "poor"))


def plan(kind: str, lat: float, lon: float, zone: tzinfo, on: date, days: int = 1, label: str = "", use_weather: bool = True) -> Dict[str, Any]:
    """Each day's best stretches for an activity, with what went into them."""
    from services.almanac import sky
    from services.geo import tides

    if kind not in ACTIVITIES:
        raise ValueError(f"The activity is one of: {', '.join(ACTIVITIES)}.")
    days = max(1, min(int(days or 1), 7))
    hours = weather_hours(lat, lon) if use_weather else None
    station, turns_all = None, []
    if kind == "saltwater" and tides.count():
        close = tides.nearest(lat, lon, limit=1, within_km=60.0)
        if close:
            station = tides.stations()[close[0]["id"]]
            first = datetime(on.year, on.month, on.day, tzinfo=zone)
            turns_all = tides.highs_and_lows(station, first - timedelta(hours=8), days=days + 0.7)
    weights = dict(WEIGHTS[kind])
    left_out = []
    if hours is None:
        for name in ("pressure", "wind", "sky", "cold"):
            if weights.pop(name, None) is not None and "the weather" not in left_out:
                left_out.append("the weather")
    if kind == "saltwater" and not turns_all:
        weights.pop("tide", None)
        left_out.append("the tide (no station within 60 km)")
    total = sum(weights.values())
    out: Dict[str, Any] = {"activity": kind, "label": label, "lat": lat, "lon": lon, "zone": getattr(zone, "key", str(zone)), "tz": zone, "left_out": left_out,
                           "station": {key: station[key] for key in ("id", "name", "state")} | {"km": close[0]["km"]} if station else None, "days": []}
    for offset in range(days):
        day = on + timedelta(days=offset)
        start = datetime(day.year, day.month, day.day, tzinfo=zone)
        end = start + timedelta(days=1)
        almanac = sky.day(day, lat, lon, zone)
        sun = (almanac.get("civil_dawn"), almanac.get("sunrise"), almanac.get("sunset"), almanac.get("civil_dusk"))
        periods = moon_periods(start, end, lat, lon)
        strength, phase = phase_strength(start + timedelta(hours=12))
        turns = [turn for turn in turns_all if start - timedelta(hours=4) <= turn["time"] <= end + timedelta(hours=4)]
        todays = [turn["height"] for turn in turns if start <= turn["time"] <= end]
        swing = (max(todays) - min(todays)) if len(todays) >= 2 else 0.0
        mean_range = ((station.get("datums") or {}).get("MHW", 0) - (station.get("datums") or {}).get("MLW", 0)) if station else 0.0
        size = max(0.0, min(1.0, (swing / mean_range - 0.8) / 0.5)) if mean_range else 0.5
        slots = []
        when = start
        while when < end:
            daylight = bool(sun[1] and sun[2] and sun[1] <= when <= sun[2])
            row = _at(hours, when) if hours else None
            parts = {"light": _light(when, sun, kind), "moon": _moon(when, periods)}
            parts["moon"] = (parts["moon"][0] * strength, parts["moon"][1])
            if "tide" in weights:
                parts["tide"] = _tide(when, turns, size)
            if hours is not None:
                parts["pressure"] = _pressure(pressure_trend(hours, when), kind)
                parts["wind"] = _wind(row, kind)
                parts["sky"] = _sky(row, daylight)
                parts["cold"] = _cold(hours, when)
            score = 100 * sum(weights[name] * parts[name][0] for name in weights) / total
            stopper = next((parts[name][1] for name in ("wind", "sky") if name in parts and parts[name][0] <= 0.1 and parts[name][1]), "")
            if stopper:
                score = min(score, 25.0)
            if kind == "hunting" and parts["light"][0] == 0.0:
                score = 0.0
            slots.append({"time": when, "score": score, "why": [parts[name][1] for name in weights if name in parts and parts[name][1]
                                                                 and (parts[name][0] >= 0.55 or parts[name][0] <= 0.3)], "stopper": stopper})
            when += STEP
        out["days"].append({"date": day, "rating": 0.0, "word": "", "windows": _windows(slots), "sunrise": sun[1], "sunset": sun[2], "first_light": sun[0],
                            "last_light": sun[3], "moon": {"phase": phase, "lit": sky.moon_lit(start + timedelta(hours=12)), "periods": periods},
                            "tides": [turn for turn in turns if start <= turn["time"] < end], "tide_size": size if station else None,
                            "weather": _weather_line(hours, start, sun) if hours else None, "slots": slots})
        best = sorted((slot["score"] for slot in slots), reverse=True)[:5]
        out["days"][-1]["rating"] = round(sum(best) / len(best))
        out["days"][-1]["word"] = _word(out["days"][-1]["rating"])
    return out


def _windows(slots: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The day's best stretches: runs of half hours within reach of the day's best, at most three, best first."""
    top = max(slot["score"] for slot in slots)
    if top < 30:
        return []
    bar = max(45.0, top - 14.0)
    found, run = [], []
    for slot in slots + [None]:
        if slot is not None and slot["score"] >= bar:
            run.append(slot)
            continue
        if run:
            peak = max(run, key=lambda one: one["score"])
            reasons: List[str] = []
            kinds = set()
            for one in sorted(run, key=lambda slot: -slot["score"]):      # the peak's reasons first; "12°F colder" and "10°F colder" are one reason
                for why in one["why"]:
                    kind_of = "".join(char for char in why if not char.isdigit())
                    if kind_of not in kinds:
                        kinds.add(kind_of)
                        reasons.append(why)
            found.append({"start": run[0]["time"], "end": run[-1]["time"] + STEP, "score": round(peak["score"]), "word": _word(round(peak["score"])), "peak": peak["time"],
                          "why": reasons[:5]})
            run = []
    return sorted(found, key=lambda one: -one["score"])[:3]


def _weather_line(hours: Dict[datetime, Dict[str, float]], start: datetime, sun: Sequence[Optional[datetime]]) -> Optional[Dict[str, Any]]:
    """The day's weather as it bears on this: pressure at dawn and dusk and which way it is going, the wind, the temperature range."""
    rows = [(when, row) for when, row in sorted(hours.items()) if start <= when < start + timedelta(days=1)]
    if not rows:
        return None
    first, last = rows[0][1], rows[-1][1]
    change = last["pressure"] - first["pressure"]
    winds = [row["wind"] for _when, row in rows if "wind" in row]
    temps = [row["temp"] for _when, row in rows if "temp" in row]
    return {"pressure_start": first["pressure"], "pressure_end": last["pressure"], "pressure_change": change,
            "trend": "falling" if change <= -2 else ("rising" if change >= 2 else "steady"),
            "wind_low": min(winds) if winds else None, "wind_high": max(winds) if winds else None,
            "temp_low": min(temps) if temps else None, "temp_high": max(temps) if temps else None,
            "rain": max((row.get("rain", 0) for _when, row in rows), default=0)}
