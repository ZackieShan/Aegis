"""When to fish and hunt (services/outdoors, the ``outdoor_times`` tool).

What must hold, with no network (the weather is a made-up table, the tide is Bridgeport's real constants):
  * the moon's periods are found: two majors about 12 h 25 min apart, minors at moonrise and moonset;
  * salt water is rated on moving tide — a stretch beside high water beats slack and beats the middle of the ebb;
  * dawn and dusk lead for fresh water and for hunting, and no hunting time falls in the dark;
  * a falling glass helps fishing, a fast-rising one hurts it; a rising glass and a cold snap help hunting; a gale stops salt water;
  * without a forecast the answer still comes, and says the weather was left out;
  * the tool reads loose activity words, asks which kind of fishing, and labels every line.
"""
import asyncio
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from services import outdoors

ZONE = ZoneInfo("America/New_York")
LAT, LON = 41.17, -73.18
DAY = date(2026, 12, 1)


@pytest.fixture(autouse=True)
def sound(monkeypatch):
    monkeypatch.setenv("AEGIS_TIDES_FILE", str(Path(__file__).parent / "fixtures" / "tides_bridgeport.json"))
    monkeypatch.setenv("AEGIS_WEATHER_DISABLED", "1")
    outdoors._cache.clear()


def table(pressure=lambda hour: 1015.0, wind=10.0, temp=lambda hour: 5.0, cloud=50, rain=0, code=2):
    """Hourly weather for three days around DAY, as weather_hours gives it."""
    start = datetime(2026, 11, 30, tzinfo=timezone.utc)
    return {start + timedelta(hours=hour): {"pressure": pressure(hour), "wind": wind, "gust": wind * 1.3, "wind_from": 270, "temp": temp(hour), "cloud": cloud,
                                           "rain": rain, "code": code} for hour in range(96)}


def test_the_moons_periods():
    start = datetime(2026, 12, 1, tzinfo=ZONE)
    periods = outdoors.moon_periods(start, start + timedelta(days=1), LAT, LON)
    majors = [one for one in periods if one["kind"] == "major" and start <= one["at"] < start + timedelta(days=1)]
    assert {one["what"] for one in majors} == {"moon overhead", "moon underfoot"}
    assert 11.9 < abs((majors[1]["at"] - majors[0]["at"]).total_seconds()) / 3600 < 12.9
    assert {one["what"] for one in periods if one["kind"] == "minor"} >= {"moonrise", "moonset"}
    strength, name = outdoors.phase_strength(datetime(2026, 12, 9, 12, tzinfo=timezone.utc))             # new moon 2026-12-09
    assert strength > 0.95 and "new" in name.lower() or strength > 0.95
    assert outdoors.phase_strength(datetime(2026, 12, 1, 12, tzinfo=timezone.utc))[0] < strength


def test_salt_water_follows_the_tide():
    found = outdoors.plan("saltwater", LAT, LON, ZONE, DAY, 1, "Bridgeport, CT")
    day = found["days"][0]
    assert found["station"]["name"] == "Bridgeport" and found["left_out"] == ["the weather"]
    highs = [turn["time"] for turn in day["tides"] if turn["type"] == "high"]
    assert [turn["type"] for turn in day["tides"]] == ["high", "low", "high", "low"] or len(day["tides"]) >= 3
    score = {slot["time"]: slot["score"] for slot in day["slots"]}

    def at(moment):
        return score[min(score, key=lambda when: abs((when - moment).total_seconds()))]

    for high in highs:
        assert at(high - timedelta(minutes=75)) > at(high) + 3                 # the flood beats the slack at the top
        assert at(high - timedelta(minutes=75)) > at(high + timedelta(hours=3, minutes=15))      # … and the middle of the ebb
    assert day["windows"] and any("flood" in why or "ebb" in why for why in day["windows"][0]["why"])
    assert outdoors.plan("saltwater", 44.0, -100.0, ZONE, DAY, 1, "the prairie")["left_out"] == ["the weather", "the tide (no station within 60 km)"]


def test_dawn_and_dusk_lead_and_nobody_hunts_in_the_dark():
    for kind in ("freshwater", "hunting"):
        day = outdoors.plan(kind, LAT, LON, ZONE, DAY, 1, "home")["days"][0]
        for window in day["windows"][:2]:
            near_dawn = abs((window["peak"] - day["sunrise"]).total_seconds()) < 2.6 * 3600
            near_dusk = abs((window["peak"] - day["sunset"]).total_seconds()) < 2.6 * 3600
            assert near_dawn or near_dusk or any("period" in why for why in window["why"]), (kind, window)
    hunt = outdoors.plan("hunting", LAT, LON, ZONE, DAY, 1, "home")["days"][0]
    for slot in hunt["slots"]:
        legal = hunt["sunrise"] - timedelta(minutes=30) <= slot["time"] <= hunt["sunset"] + timedelta(minutes=30)
        assert legal or slot["score"] == 0.0
    assert all(hunt["sunrise"] - timedelta(minutes=31) <= window["start"] and window["end"] <= hunt["sunset"] + timedelta(minutes=61) for window in hunt["windows"])


def rated(monkeypatch, kind, **weather):
    monkeypatch.delenv("AEGIS_WEATHER_DISABLED", raising=False)
    monkeypatch.setattr(outdoors, "weather_hours", lambda lat, lon: table(**weather))
    return outdoors.plan(kind, LAT, LON, ZONE, DAY, 1, "home")["days"][0]


def test_the_weather_moves_the_rating(monkeypatch):
    steady = rated(monkeypatch, "freshwater")["rating"]
    falling = rated(monkeypatch, "freshwater", pressure=lambda hour: 1022.0 - 0.5 * hour)
    rising_fast = rated(monkeypatch, "freshwater", pressure=lambda hour: 990.0 + 1.0 * hour)
    assert falling["rating"] > steady > rising_fast["rating"]
    assert any("falling pressure" in why for window in falling["windows"] for why in window["why"]) and falling["weather"]["trend"] == "falling"

    calm = rated(monkeypatch, "hunting")["rating"]
    front = rated(monkeypatch, "hunting", pressure=lambda hour: 1008.0 + 0.45 * hour, temp=lambda hour: 12.0 if hour < 24 else 2.0)
    assert front["rating"] > calm + 5 and any("colder than yesterday" in why for window in front["windows"] for why in window["why"])
    assert len([why for why in front["windows"][0]["why"] if "colder" in why]) <= 1

    gale = rated(monkeypatch, "saltwater", wind=45.0)
    assert gale["rating"] <= 25 and not gale["windows"]
    assert rated(monkeypatch, "saltwater", wind=10.0)["rating"] > 55
    storm = rated(monkeypatch, "freshwater", code=95, rain=90)
    assert storm["rating"] <= 25


def tool(args):
    from src.agent_tools import TOOL_HANDLERS
    return asyncio.run(TOOL_HANDLERS["outdoor_times"](json.dumps(args), {"owner": None}))


def test_the_tool_reads_loose_words_and_labels_every_line():
    assert [outdoors.activity(text) for text in ("saltwater", "striper fishing", "surf", "bass", "trout fishing", "deer hunting", "the stand for turkey", "fishing", "golf")] \
        == ["saltwater", "saltwater", "saltwater", "freshwater", "freshwater", "hunting", "hunting", "", ""]
    asked = tool({"activity": "fishing"})
    assert asked["exit_code"] == 1 and "salt or fresh water" in asked["error"]
    assert "not a date I can read" in tool({"activity": "freshwater", "place": "41.17, -73.18", "date": "blursday"})["error"]
    text = tool({"activity": "striper fishing", "place": "41.17, -73.18", "date": "2026-12-01", "days": 2})["output"]
    lines = text.split("\n")
    assert lines[0].startswith("Inshore saltwater fishing near 41.1700, -73.1800 — Tuesday Dec 1: ") and "/100)" in lines[0]
    assert lines[1] == "Best times:" and lines[2].startswith("- ") and " to " in lines[2]
    assert any(line.startswith("Tide at Bridgeport (1 km away): ") and "high 4:3" in line and "ft)" in line for line in lines)        # NOAA: high 09:32 UTC
    assert any(line.startswith("Light: first light 6:") and "sunset 4:2" in line for line in lines)
    assert any(line.startswith("Moon: ") and "Major periods (2 h): moon " in line and "Minor periods (1 h): " in line for line in lines)
    assert sum(1 for line in lines if "— Wednesday Dec 2: " in line) == 1
    assert "Left out of the rating: the weather" in text and "no forecast to be had" in text and "a guide, not a promise" in lines[-1]
    hunt = tool({"activity": "hunting", "place": "41.6, -73.1", "date": "2026-12-01"})["output"]
    assert hunt.startswith("Hunting near ") and "legal shooting hours" in hunt and "Tide at" not in hunt


def test_the_tool_is_registered_everywhere():
    from src import tool_schemas
    from src.agent_loop import _DOMAIN_RULES
    from src.tool_index import BUILTIN_TOOL_DESCRIPTIONS

    assert any(one["function"]["name"] == "outdoor_times" for one in tool_schemas.FUNCTION_TOOL_SCHEMAS if "function" in one)
    assert "outdoor_times" in BUILTIN_TOOL_DESCRIPTIONS and "outdoor_times" in _DOMAIN_RULES["almanac"]
    root = Path(__file__).parent.parent
    assert "outdoor_times" in (root / "static" / "js" / "workings.js").read_text() and "outdoor_times" in (root / "static" / "lite" / "home.js").read_text()
