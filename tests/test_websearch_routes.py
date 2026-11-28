"""The web search other apps in the house may ask for (routes/websearch_routes.py)."""
import asyncio
import types

import pytest
from fastapi import HTTPException

import routes.websearch_routes as ws


def _request(scopes=None, token_id="t1"):
    state = types.SimpleNamespace(api_token=scopes is not None, api_token_scopes=scopes or [], api_token_id=token_id, current_user="sam")
    return types.SimpleNamespace(state=state, cookies={}, headers={})


def _route():
    router = ws.setup_websearch_routes()
    return next(r.endpoint for r in router.routes if getattr(r, "path", "") == "/api/web-search")


def test_a_token_needs_the_scope():
    with pytest.raises(HTTPException) as refused:
        ws._caller(_request(scopes=["reference:read"]))
    assert refused.value.status_code == 403
    assert ws._caller(_request(scopes=["web:search"], token_id="abc")) == "token:abc"


def test_the_scope_is_one_an_administrator_can_grant():
    from routes.api_token_routes import ALLOWED_SCOPES, TOKEN_PROFILES, _normalize_scopes
    assert "web:search" in ALLOWED_SCOPES and TOKEN_PROFILES["web_search"] == ["web:search"]
    assert _normalize_scopes(None, "web_search") == ["web:search"]          # and nothing else comes with it


def test_providers_are_asked_in_turn_and_the_library_is_left_out(monkeypatch):
    from services.search import core
    asked = []

    def provider(name, query, count, time_filter=None):
        asked.append(name)
        if name == "brave":
            raise RuntimeError("limit reached")
        return [{"title": "Pineapple cake", "url": "https://example.org/cake", "snippet": "A cake."},
                {"title": "not a link", "url": "javascript:alert(1)", "snippet": ""}]

    monkeypatch.setattr(core, "_get_search_settings", lambda: {"search_provider": "brave"})
    monkeypatch.setattr(core, "_effective_provider_chain", lambda primary: ["brave", "duckduckgo", "kiwix"])
    monkeypatch.setattr(core, "_call_provider", provider)
    found = ws.search("pineapple upside down cake recipe", 5)
    assert asked == ["brave", "duckduckgo"]
    assert found["provider"] == "duckduckgo" and [each["url"] for each in found["results"]] == ["https://example.org/cake"]
    monkeypatch.setattr(core, "_get_search_settings", lambda: {"search_provider": "disabled"})
    assert ws.search("anything", 5)["results"] == []


def test_a_token_is_held_to_so_many_searches_an_hour(monkeypatch):
    ws._asked.clear()
    monkeypatch.setattr(ws, "search", lambda query, count: {"results": [], "provider": "x"})
    call = _route()
    request = _request(scopes=["web:search"], token_id="kitchen")
    for _ in range(ws.TOKEN_SEARCHES_PER_HOUR):
        asyncio.run(call(request, q="cheesecake recipe", count=5))
    with pytest.raises(HTTPException) as refused:
        asyncio.run(call(request, q="cheesecake recipe", count=5))
    assert refused.value.status_code == 429
    assert ws._within_limit("sam", 0.0) and ws._within_limit("sam", 0.0)   # a signed-in person is not counted
    with pytest.raises(HTTPException):
        asyncio.run(call(_request(scopes=["web:search"], token_id="other"), q="x", count=5))      # too short to be a search
