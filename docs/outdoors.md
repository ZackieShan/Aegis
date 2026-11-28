# When to fish and hunt

`outdoor_times` (every account) rates each half hour of a day from 0 to 100 for one of three activities and gives the
best stretches with their reasons. It is worked out by `services/outdoors.py` — code, not the model.

| Goes in | From | Salt water | Fresh water | Hunting |
|---|---|---|---|---|
| Tide: moving water around each high and low; bigger tides count more | `services/geo/tides` (NOAA station within 60 km) | 38% | — | — |
| Light: first light to two hours after sunrise, two hours before sunset to last light | `services/almanac/sky` | 17% | 30% | 40% |
| Moon: major periods (overhead, underfoot, 2 h), minor (rise, set, 1 h), scaled by phase | `sky` | 13% | 20% | 13% |
| Pressure: level and three-hour change | Open-Meteo forecast | 14% | 25% | 17% |
| Wind | forecast | 14% | 10% | 15% |
| Cloud and rain | forecast | 4% | 15% | — |
| Colder than yesterday | forecast | — | — | 15% |

Rules on top: a gale or thunderstorm caps the half hour at 25; hunting scores zero outside sunrise −30 min to sunset +30 min.
Fishing likes a falling glass (the feed ahead of a front) and dislikes a fast-rising one; hunting likes a rising glass a
little over 30 inHg, a light steady wind and a cold snap.

With no internet or the forecast switched off, the weather rows drop out, the rest is re-weighted, and the answer says so.
The tide needs the stations file (the US Northeast is installed).

**How far to trust it.** Dawn and dusk, moving tide and weather fronts are well attested. The solunar periods are tradition
with thin evidence, which is why they weigh least. The weights are convention, not measurement — change them in `WEIGHTS`.

    {"activity": "saltwater", "place": "Bridgeport, CT", "date": "Saturday", "days": 2}

Tests: `tests/test_outdoors.py` (no network; Bridgeport's real tide constants, a made-up weather table).
