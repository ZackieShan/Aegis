"""Where the household's OmniDex is, for a link on the screens.

    GET /api/omnidex/link     {"url": "https://…"} — empty when no address is set

OmniDex is its own project (the family's aircraft, ship and train tracker); Aegis only links to it and, through the
``omnidex`` tool, asks it what it sees. The address is the setting ``omnidex_url`` (``services/omnidex.address``);
``omnidex_link`` may name a different address for people's browsers (a tailnet https address) when the one the
server uses is not reachable from a phone.
"""

from __future__ import annotations

from typing import Dict

from fastapi import APIRouter, Request

from src.auth_helpers import require_user


def setup_omnidex_routes() -> APIRouter:
    router = APIRouter(tags=["omnidex"])

    @router.get("/api/omnidex/link")
    async def omnidex_link(request: Request) -> Dict[str, str]:
        require_user(request)
        from services import omnidex
        shown = ""
        try:
            from src.settings import load_settings
            shown = str(load_settings().get("omnidex_link") or "").strip()
        except Exception:
            shown = ""
        url = shown or omnidex.address()
        return {"url": url if url.startswith(("http://", "https://")) else ""}

    return router
