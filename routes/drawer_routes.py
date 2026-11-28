"""The app drawer (services/drawer): links between Aegis and the household's other apps.

    GET    /api/drawer            the links, for a signed-in person; "can_edit" for administrators
    POST   /api/drawer            {"name", "url", "about"?}     add or replace a hand-made link   (administrators)
    DELETE /api/drawer/{id}       remove a hand-made link                                           (administrators)
    GET    /api/drawer/public     the same links for OTHER apps' pages: names and addresses only, no sign-in, any origin
    GET    /kitchen[?q=…]         a forwarding address: on to the Kitchen app, on a search when one is given

``/api/drawer/public`` is deliberately open: a stand-alone app's page (OmniDex) shows the drawer by loading
``/static/drawer.js`` from here, and its visitors carry no Aegis session. It gives out app names and addresses and nothing
else; this server answers on the home network and the tailnet only.

``/kitchen`` was a page of Aegis's own until the Kitchen became a separate app. Aegis keeps no recipes now, and the
address forwards — so an old bookmark, "/kitchen" typed in a chat and "open the kitchen" all still arrive.
"""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse

from src.auth_helpers import effective_user, require_user


def setup_drawer_routes() -> APIRouter:
    router = APIRouter(tags=["drawer"])

    def _admin(request: Request) -> bool:
        user = effective_user(request)
        if not user:
            return True                                   # no accounts on this server
        manager = getattr(request.app.state, "auth_manager", None)
        try:
            return bool(manager.is_admin(user)) if manager is not None else False
        except Exception:
            return False

    def _need_admin(request: Request) -> None:
        require_user(request)
        if not _admin(request):
            raise HTTPException(403, "Only an administrator changes the drawer.")

    @router.get("/api/drawer")
    async def drawer(request: Request) -> Dict[str, Any]:
        require_user(request)
        from services import drawer as store
        return {"links": store.links(), "can_edit": _admin(request)}

    @router.get("/api/drawer/public")
    async def drawer_public() -> JSONResponse:
        from services import drawer as store
        found = [{"id": one["id"], "name": one["name"], "url": one["url"], "about": one["about"]} for one in store.links()]
        return JSONResponse({"links": found}, headers={"Access-Control-Allow-Origin": "*", "Cache-Control": "max-age=60"})

    @router.post("/api/drawer")
    async def drawer_add(request: Request, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
        _need_admin(request)
        from services import drawer as store
        try:
            store.add(str(body.get("name") or ""), str(body.get("url") or ""), str(body.get("about") or ""))
        except store.DrawerError as problem:
            raise HTTPException(400, str(problem))
        return {"links": store.links(), "can_edit": True}

    @router.delete("/api/drawer/{link_id}")
    async def drawer_remove(request: Request, link_id: str) -> Dict[str, Any]:
        _need_admin(request)
        from services import drawer as store
        if not store.remove(link_id[:60]):
            raise HTTPException(404, "That link was not added by hand (hosted apps are managed with /apps).")
        return {"links": store.links(), "can_edit": True}

    @router.get("/kitchen")
    async def kitchen_moved(request: Request, q: str = "") -> RedirectResponse:
        """On to the Kitchen app (the one of that name in the drawer), on a search for ``q`` when given."""
        import asyncio
        from urllib.parse import quote
        from services import drawer as store
        address = await asyncio.to_thread(store.address_of, "Kitchen")
        if not address:
            raise HTTPException(404, "The Kitchen is an app of its own now, and this server does not host it.")
        q = " ".join(str(q or "").split())[:200]
        return RedirectResponse(url=address + (f"?q={quote(q)}" if q else ""), status_code=302)

    return router
