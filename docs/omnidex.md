# OmniDex link

OmniDex (SkyDex, https://github.com/ZackieShan/OmniDex) is the family's receive-only tracker kiosk: aircraft, vessels,
trains, satellites, a weather station, as a collecting game. The two talk both ways; either works without the other.

**Aegis asks the kiosk** — tool `omnidex` (every account), `services/omnidex.py`. `{"what": "sky" | "sea" | "today" |
"records" | "weather" | "passes" | "trains" | "status"}` reads the kiosk's own API and says it plainly ("what plane is
that over the house?"). Set where the kiosk is: `omnidex_url` in `data/settings.json` (e.g.
`http://skydex.<tailnet>.ts.net:8000`) or `$AEGIS_OMNIDEX_URL`. The kiosk has no sign-in: home network or tailnet only.
Unset or unreachable is said as such; nothing is guessed.

**The kiosk asks Aegis** — an API token with the scope `reference:read` (Settings → API tokens, profile "reference") may
read `/api/geo/*`: tides, fishing and hunting times (`/api/geo/outdoor-times`), heights, names, declination. Nothing
personal is behind that scope. On the OmniDex side (branch `aegis-link`): `aegis.py`, `SKYDEX_AEGIS_URL` and
`SKYDEX_AEGIS_TOKEN` in `.env`; `/api/tide` falls back to Aegis when NOAA is unreachable; `/api/fishing` is new.

Tests: `tests/test_omnidex.py` here; `tests/test_aegis_link.py` there.

**The link** — once `omnidex_url` is set, "OmniDex" appears in the tools list of the full app and in the family screen's
menu and opens it in a new tab (`GET /api/omnidex/link`, `static/js/omnidexLink.js`). If browsers need a different
address from the one the server uses (a tailnet https address), put it in `omnidex_link`.
