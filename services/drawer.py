"""The app drawer: one list of links to the household's other apps.

Aegis does a lot, and not everything belongs inside it. A stand-alone app (OmniDex, whatever is built next) stays its
own thing; the drawer is how one gets from any of them to the others. The rule: **link by default; integrate only when
the assistant has to answer from the other app's data** (then a small read-only tool, like ``omnidex``).

The list is: Aegis itself, every app hosted on this server that is published on the tailnet (``services/workbench/apps``),
and links added by hand (``<data>/drawer.json``) for things that live elsewhere — a Raspberry Pi, another machine.
``static/drawer.js`` draws it; any app shows the same drawer by including that one script.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Dict, List

_lock = threading.Lock()
_NAME = re.compile(r"^[\w][\w .,'&()+-]{0,39}$")


class DrawerError(ValueError):
    pass


def _path() -> Path:
    from src.constants import DATA_DIR
    return Path(DATA_DIR) / "drawer.json"


def _kept() -> List[Dict[str, str]]:
    try:
        found = json.loads(_path().read_text())
        return [one for one in found.get("links", []) if isinstance(one, dict) and one.get("name") and one.get("url")]
    except (OSError, ValueError):
        return []


def _save(links: List[Dict[str, str]]) -> None:
    target = _path()
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(".tmp")
    part.write_text(json.dumps({"links": links}, indent=1))
    os.replace(part, target)


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def _clean_url(url: str) -> str:
    url = str(url or "").strip()
    if not re.match(r"^https?://[^\s/]+(/\S*)?$", url):
        raise DrawerError("Give the full address, starting with http:// or https://.")
    return url


def home_address() -> str:
    """Aegis's own address as other devices reach it: the tailnet name when there is one."""
    try:
        from services.workbench import apps
        host = apps.tailnet_host()
    except Exception:
        host = ""
    return f"https://{host}/" if host else ""


def links() -> List[Dict[str, str]]:
    """Every link, in the order shown: Aegis, the apps hosted here, the ones added by hand."""
    found: List[Dict[str, str]] = []
    seen = set()

    def put(name: str, url: str, about: str, source: str) -> None:
        key = _key(name)
        if not url or key in seen:
            return
        seen.add(key)
        found.append({"id": key, "name": name, "url": url, "about": about or "", "source": source})

    put("Aegis", home_address(), "The household assistant", "aegis")
    try:                                                  # an add-on that lives at an address of Aegis's own, when it says it is ready
        import addons
        for row in addons.drawer_rows(home_address() or "/"):
            put(row["name"], row["url"], row["about"], "aegis")
    except Exception:
        pass
    for one in _kept():                                   # a hand-made entry names the app the way the household does
        put(one["name"], one["url"], one.get("about", ""), "added")
    try:
        from services.workbench import apps
        for app in apps.list_apps():
            if app.get("web") and app.get("exposed") and app.get("url"):
                put(str(app["name"]), str(app["url"]), str(app.get("description") or ""), "hosted")
    except Exception:
        pass
    try:                                                  # the OmniDex address set before the drawer existed
        from src.settings import load_settings
        settings = load_settings()
        old = str(settings.get("omnidex_link") or settings.get("omnidex_url") or "").strip()
        if old.startswith(("http://", "https://")):
            put("OmniDex", old, "Planes, ships, trains and satellites around the house", "added")
    except Exception:
        pass
    return found


def address_of(name: str) -> str:
    """Where the app of this name is, or '' when the drawer has no such app. What a forwarding address
    uses (``/kitchen``: the Kitchen was part of Aegis once and is an app of its own now)."""
    key = _key(name)
    for one in links():
        if one["id"] == key:
            return one["url"]
    return ""


def add(name: str, url: str, about: str = "") -> Dict[str, str]:
    name = re.sub(r"\s+", " ", str(name or "")).strip()
    if not _NAME.match(name):
        raise DrawerError("Give the app a short name (letters, digits and spaces, up to 40).")
    if _key(name) == "aegis":
        raise DrawerError("Aegis is always in the drawer.")
    entry = {"name": name, "url": _clean_url(url), "about": re.sub(r"\s+", " ", str(about or "")).strip()[:140], "added": time.strftime("%Y-%m-%d")}
    with _lock:
        kept = [one for one in _kept() if _key(one["name"]) != _key(name)]
        if len(kept) >= 40:
            raise DrawerError("The drawer is full (40 links). Remove one first.")
        _save(kept + [entry])
    return entry


def remove(name_or_id: str) -> bool:
    key = _key(str(name_or_id or ""))
    with _lock:
        kept = _kept()
        left = [one for one in kept if _key(one["name"]) != key]
        if len(left) == len(kept):
            return False
        _save(left)
    return True
