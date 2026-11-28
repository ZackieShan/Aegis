"""Asking the OmniDex kiosk (services/omnidex, the ``omnidex`` tool) and letting the kiosk ask back (the reference:read token scope).

What must hold, with no kiosk and no network:
  * what the kiosk returns is said plainly, nearest first, in feet, miles and mph;
  * an unset address or a kiosk that does not answer is said as such — nothing is made up;
  * loose words pick the topic;
  * a token with the reference:read scope may read /api/geo/*, any other token may not.
"""
import asyncio
import json

import pytest

from services import omnidex

PLANES = [{"hex": "A89D22", "callsign": "RPA4724", "airline_name": "Republic Airways", "model": "EMB-170", "origin_city": "Washington", "dest_city": "Boston",
           "distance_miles": 9.2, "bearing": 10.0, "altitude": 24000.0, "ground_speed": 400.0, "phase": "Climbing", "rarity": "Uncommon"},
          {"hex": "A47A03", "callsign": "GPD388", "airline_name": "Tradewind Aviation", "origin_city": "Albany", "dest_city": "White Plains", "distance_miles": 4.9,
           "bearing": 142.7, "altitude": 3444.0, "ground_speed": 230.0, "phase": "Level", "rarity": "Common"}]


@pytest.fixture()
def kiosk(monkeypatch):
    answers = {"/api/contacts": PLANES, "/api/vessels": [{"name": "PARK CITY", "ship_type": "Passenger", "destination": "PORT JEFFERSON", "distance_miles": 3.1, "bearing": 200, "speed": 14.2}],
               "/api/day-summary": {"air": {"visits": 12, "unique": 9, "new": 2, "fastest": {"val": 480.0, "callsign": "DAL236"}, "highest": {"val": 38000.0, "callsign": "DAL236"},
                                            "top_routes": [{"label": "KALB → KHPN"}]}, "sea": {"visits": 3, "new": 1}},
               "/api/health": {"uptime_seconds": 7200, "location": {"name": "Stratford, CT"}, "receiver": {"contact_count": 2, "source_stats": {"last_source": "dump1090"}},
                               "marine": {"vessel_count": 1}}}
    monkeypatch.setattr(omnidex, "_get", lambda path: answers[path])


def tool(args):
    from src.agent_tools import TOOL_HANDLERS
    return asyncio.run(TOOL_HANDLERS["omnidex"](json.dumps(args), {"owner": "zed"}))


def test_what_is_overhead_is_said_nearest_first(kiosk):
    lines = tool({"what": "sky"})["output"].split("\n")
    assert lines[0] == "Aircraft the kiosk is tracking now (2), nearest first:"
    assert lines[1] == "- Tradewind Aviation GPD388; Albany to White Plains; 4.9 mi to the SE; 3,444 ft, level; 265 mph"
    assert lines[2] == "- Republic Airways RPA4724; EMB-170; Washington to Boston; 9.2 mi to the N; 24,000 ft, climbing; 460 mph; rarity: Uncommon"
    assert tool({"what": "what ship is that"})["output"].split("\n")[1] == "- PARK CITY; Passenger; bound for PORT JEFFERSON; 3.1 mi to the SSW; 14 knots"
    today = tool({"what": "today"})["output"]
    assert "12 visits by 9 different aircraft, 2 of them new" in today and "Highest aircraft today: DAL236 at 38,000 ft." in today and "Fastest aircraft today: DAL236 at 552 mph." in today
    assert tool({"what": "status"})["output"].startswith("OmniDex kiosk at Stratford, CT: up for 120 min. Aircraft being tracked: 2 (source: dump1090).")


def test_loose_words_pick_the_topic():
    assert [omnidex.topic(text) for text in ("sky", "planes overhead", "the boats", "caught today", "ISS", "trains", "tide", "gibberish")] \
        == ["sky", "sky", "sea", "today", "passes", "trains", "weather", ""]
    assert tool({"what": "gibberish"})["exit_code"] == 1


def test_no_kiosk_is_said_and_nothing_is_guessed(monkeypatch):
    monkeypatch.delenv("AEGIS_OMNIDEX_URL", raising=False)
    monkeypatch.setattr(omnidex, "address", lambda: "")
    unset = tool({"what": "sky"})
    assert unset["exit_code"] == 0 and "address is not set" in unset["output"] and "do not guess" in unset["output"]
    monkeypatch.setattr(omnidex, "address", lambda: "http://127.0.0.1:9")            # nothing listens there
    assert "did not answer" in tool({"what": "sky"})["output"]


def test_the_kiosk_may_read_the_reference_routes_with_its_own_scope():
    from types import SimpleNamespace

    from fastapi import HTTPException
    from routes import api_token_routes, geo_routes

    assert "reference:read" in api_token_routes.ALLOWED_SCOPES and api_token_routes.TOKEN_PROFILES["reference"] == ["reference:read"]
    ok = SimpleNamespace(state=SimpleNamespace(api_token=True, api_token_scopes=["reference:read"], api_token_owner="zed"))
    assert geo_routes.require_user(ok) == "zed"
    with pytest.raises(HTTPException) as refused:
        geo_routes.require_user(SimpleNamespace(state=SimpleNamespace(api_token=True, api_token_scopes=["chat"], api_token_owner="zed")))
    assert refused.value.status_code == 403


def test_the_link_shows_only_when_an_address_is_set(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from pathlib import Path

    from routes import omnidex_routes

    monkeypatch.setattr(omnidex_routes, "require_user", lambda request: "zed")
    app = FastAPI()
    app.include_router(omnidex_routes.setup_omnidex_routes())
    client = TestClient(app)
    monkeypatch.setattr(omnidex, "address", lambda: "")
    assert client.get("/api/omnidex/link").json() == {"url": ""}
    monkeypatch.setattr(omnidex, "address", lambda: "http://skydex.example.ts.net:8000")
    assert client.get("/api/omnidex/link").json() == {"url": "http://skydex.example.ts.net:8000"}
    monkeypatch.setattr(omnidex, "address", lambda: "javascript:alert(1)")
    assert client.get("/api/omnidex/link").json() == {"url": ""}
