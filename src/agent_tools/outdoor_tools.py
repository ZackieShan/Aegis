"""``outdoor_times``: when to fish (salt or fresh water) and when to hunt — tide, moon, light and weather weighed by ``services/outdoors``."""

import asyncio
import json
from datetime import date, datetime
from typing import Optional

from src.agent_tools.almanac_tools import _args, _fail, _ok, _owner, _text

TOOL = "outdoor_times"


def _clock(moment: Optional[datetime], zone) -> str:
    if moment is None:
        return "—"
    local = moment.astimezone(zone)
    return f"{local.hour % 12 or 12}:{local.minute:02d} {'AM' if local.hour < 12 else 'PM'}"


def plan_text(found: dict, units: str = "us") -> str:
    from services import outdoors

    zone = found["tz"]
    us = units != "metric"
    lines = []
    for day in found["days"]:
        when = day["date"]
        lines.append(f"{outdoors.ACTIVITIES[found['activity']].capitalize()} near {found['label']} — {when.strftime('%A')} {when.strftime('%b')} {when.day}: "
                     f"{day['word'].upper()} ({day['rating']}/100)")
        if day["windows"]:
            lines.append("Best times:")
            for window in day["windows"]:
                lines.append(f"- {_clock(window['start'], zone)} to {_clock(window['end'], zone)} — {window['word']} ({window['score']}/100): {', '.join(window['why']) or 'nothing against it'}")
        else:
            lines.append("Best times: none worth planning around.")
        if day["tides"]:
            station = found["station"]
            turns = "; ".join(f"{turn['type']} {_clock(turn['time'], zone)} ({round(turn['height'] / 0.3048, 1) + 0.0:.1f} ft)" if us
                              else f"{turn['type']} {_clock(turn['time'], zone)} ({round(turn['height'], 2) + 0.0:.2f} m)" for turn in day["tides"])
            size = day.get("tide_size")
            lines.append(f"Tide at {station['name']} ({station['km']:.0f} km away): {turns}." + (" Bigger tides than usual: more current." if size is not None and size >= 0.75
                                                                                                else (" Smaller tides than usual: less current." if size is not None and size <= 0.2 else "")))
        lines.append(f"Light: first light {_clock(day['first_light'], zone)}, sunrise {_clock(day['sunrise'], zone)}, sunset {_clock(day['sunset'], zone)}, last light {_clock(day['last_light'], zone)}.")
        majors = [f"{one['what'].replace('moon ', '')} {_clock(one['at'], zone)}" for one in day["moon"]["periods"] if one["kind"] == "major" and one["at"].astimezone(zone).date() == when]
        minors = [f"{one['what']} {_clock(one['at'], zone)}" for one in day["moon"]["periods"] if one["kind"] == "minor" and one["at"].astimezone(zone).date() == when]
        lines.append(f"Moon: {day['moon']['phase'].lower()}, {day['moon']['lit'] * 100:.0f}% lit. Major periods (2 h): moon {' and '.join(majors) or '—'}. Minor periods (1 h): {' and '.join(minors) or '—'}.")
        air = day.get("weather")
        if air:
            if us:
                pressure = f"{air['pressure_start'] / 33.8639:.2f} to {air['pressure_end'] / 33.8639:.2f} inHg"
                wind = f"{air['wind_low'] / 1.609:.0f}–{air['wind_high'] / 1.609:.0f} mph" if air["wind_high"] is not None else ""
                temp = f"{air['temp_low'] * 1.8 + 32:.0f}–{air['temp_high'] * 1.8 + 32:.0f} °F" if air["temp_high"] is not None else ""
            else:
                pressure = f"{air['pressure_start']:.0f} to {air['pressure_end']:.0f} hPa"
                wind = f"{air['wind_low']:.0f}–{air['wind_high']:.0f} km/h" if air["wind_high"] is not None else ""
                temp = f"{air['temp_low']:.0f}–{air['temp_high']:.0f} °C" if air["temp_high"] is not None else ""
            lines.append(f"Weather: pressure {pressure} over the day ({air['trend']}); wind {wind}; {temp}; chance of rain up to {air['rain']:.0f}%.")
        lines.append("")
    if found["left_out"]:
        lines.append("Left out of the rating: " + "; ".join(found["left_out"]) + (". There was no forecast to be had, so pressure, wind and temperature are not in it." if "the weather" in found["left_out"] else "."))
    lines.append("How it is weighed: " + {"saltwater": "moving tide most, then dawn and dusk, wind, pressure trend and the moon's periods",
                                        "freshwater": "dawn and dusk and the pressure trend most, then the moon's periods, cloud and wind",
                                        "hunting": "dawn and dusk most, then pressure, wind, a drop in temperature and the moon's periods"}[found["activity"]]
                 + ". The moon's periods are tradition more than proof; treat the score as a guide, not a promise."
                 + (" Seasons and legal shooting hours are your state's: check them." if found["activity"] == "hunting" else ""))
    return "\n".join(lines)


class OutdoorTimesTool:
    async def execute(self, content: str, ctx: dict) -> dict:
        from services import outdoors
        from services.almanac import dates, places

        args = _args(content)
        owner = _owner(ctx)
        asked = _text(args, "activity", "for", "kind", "_text")
        kind = outdoors.activity(asked)
        if not kind:
            return _fail(TOOL, 'say which: {"activity": "saltwater"} (inshore salt water), "freshwater" or "hunting" — with "place", "date" and "days" if wanted. '
                               "If the person only said fishing, ask whether they mean salt or fresh water.")
        try:
            where = places.resolve(_text(args, "place", "where", "near") or "home", owner)
        except Exception as problem:
            return _fail(TOOL, f"{problem} Ask where they will be — a town is enough.")
        try:
            from src.user_time import now_user_local
            today = now_user_local().date()
        except Exception:
            today = date.today()
        on = today
        given = _text(args, "date", "when", "on")
        if given:
            try:
                on = dates.parse(given, today)
            except Exception:
                return _fail(TOOL, f"“{given[:40]}” is not a date I can read. Give it as 2026-11-28, “tomorrow” or “Saturday”.")
        try:
            days = int(float(args.get("days") or 1))
        except (TypeError, ValueError):
            days = 1
        try:
            from services import household
            units = household.units()
        except Exception:
            units = "us"
        zone, _name, _note = places.clock(where)
        found = await asyncio.to_thread(outdoors.plan, kind, where.lat, where.lon, zone, on, days, where.label)
        return _ok(plan_text(found, units))
