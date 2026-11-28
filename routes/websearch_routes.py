"""A plain web search for the other apps in the house.

    GET /api/web-search?q=…&count=8   →   {"results": [{"title", "url", "snippet"}], "provider": "brave"}

For a signed-in person, or a program holding an API token with the
``web:search`` scope — the Kitchen app, looking for a recipe its own shelves
do not have. It asks the same providers, in the same order, as a search made
in chat, and counts against the same monthly limit; the offline library is
left out, because the caller has its own way to it.

A token may ask ``TOKEN_SEARCHES_PER_HOUR`` times an hour: an app that goes
wrong must not be able to spend the month's searches in an afternoon.
"""

import asyncio
import logging
import time
from collections import defaultdict, deque
from typing import Any, Deque, Dict, List

from fastapi import APIRouter, HTTPException, Request

from src.auth_helpers import require_user as _session_user

logger = logging.getLogger(__name__)

SCOPE = "web:search"
TOKEN_SEARCHES_PER_HOUR = 40
_asked: Dict[str, Deque[float]] = defaultdict(deque)


def _caller(request: Request) -> str:
    """Who is asking: a signed-in person's name, or "token:<id>" for a program
    that holds the scope. Anything else is refused."""
    if getattr(request.state, "api_token", False):
        if SCOPE not in set(getattr(request.state, "api_token_scopes", []) or []):
            raise HTTPException(403, f"API token missing required scope: {SCOPE}")
        return "token:" + str(getattr(request.state, "api_token_id", "") or "")
    return _session_user(request)


def _within_limit(caller: str, now: float) -> bool:
    if not caller.startswith("token:"):
        return True
    recent = _asked[caller]
    while recent and now - recent[0] > 3600:
        recent.popleft()
    if len(recent) >= TOKEN_SEARCHES_PER_HOUR:
        return False
    recent.append(now)
    return True


def search(query: str, count: int) -> Dict[str, Any]:
    """Ask the configured providers in turn until one answers."""
    from services.search import core

    settings = core._get_search_settings()
    primary = settings.get("search_provider", "searxng")
    if primary == "disabled":
        return {"results": [], "provider": "", "note": "Web search is switched off in Aegis."}
    tried: List[str] = []
    for provider in core._effective_provider_chain(primary):
        if provider == "kiwix":
            continue
        tried.append(provider)
        try:
            found = core._call_provider(provider, query, count)
        except Exception as problem:                       # one provider failing is what the chain is for
            logger.info("web-search: %s failed (%s)", provider, type(problem).__name__)
            continue
        results = [{"title": str(item.get("title") or "")[:300], "url": str(item.get("url") or ""), "snippet": str(item.get("snippet") or "")[:600]}
                   for item in found or [] if str(item.get("url") or "").startswith(("http://", "https://"))]
        if results:
            return {"results": results[:count], "provider": provider}
    return {"results": [], "provider": "", "note": "No search provider answered." if tried else "No search provider can be reached (is the internet up?)."}


def setup_websearch_routes() -> APIRouter:
    router = APIRouter(tags=["web-search"])

    @router.get("/api/web-search")
    async def web_search(request: Request, q: str = "", count: int = 8) -> Dict[str, Any]:
        caller = _caller(request)
        query = " ".join(str(q or "").split())[:300]
        if len(query) < 2:
            raise HTTPException(400, "Say what to search for.")
        if not _within_limit(caller, time.time()):
            raise HTTPException(429, f"This app has made {TOKEN_SEARCHES_PER_HOUR} searches in the last hour. Try again later.")
        return await asyncio.to_thread(search, query, max(1, min(int(count or 8), 15)))

    return router
