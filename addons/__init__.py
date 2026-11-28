"""Add-ons: optional parts of Aegis that live in folders of their own, usually repositories of their own.

A folder ``addons/<name>/`` that holds an ``addon.py`` is an add-on. Nothing in Aegis names one: take the
folder away and Aegis runs without it, put it back and it is loaded at the next start.

What an add-on may bring, and where it says so::

    # addons/<name>/__init__.py : the light half, imported by every Aegis process (app, tests, scripts)
    import addons
    addons.settings({"<name>_model": ""}, names={"<name> model": "<name>_model"})    # settings of its own
    addons.drawer(lambda home: {"name": "...", "url": home + "<name>", "about": "..."})   # a row in the app drawer

    # addons/<name>/addon.py : the web half, imported by the app only
    def register(host):
        host.app.include_router(...)               # routes and pages, on the FastAPI app
        host.static("/static/<name>", folder)      # a folder of its own, served under an address
        host.long_requests("/api/<name>/slow")     # requests under this address may run past the usual limit

An add-on that fails to load is logged and left out; Aegis starts all the same. ``AEGIS_ADDONS=off`` loads none.
The test suite runs that way, so that what happens to be installed on a machine never changes a test of Aegis;
an add-on's own tests import it by name. See ``addons/README.md``.
"""

from __future__ import annotations

import importlib
import logging
import os
import sys
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)

HERE = os.path.dirname(os.path.abspath(__file__))

_setting_defaults: Dict[str, Any] = {}
_setting_names: Dict[str, str] = {}
_drawer: List[Callable[[str], Optional[Dict[str, str]]]] = []
_long: List[str] = []
_found: Optional[List[str]] = None          # the add-on packages imported so far; None: not looked for yet
_failed: Dict[str, str] = {}


def off() -> bool:
    return os.environ.get("AEGIS_ADDONS", "").strip().lower() in ("off", "0", "no", "false")


def names() -> List[str]:
    """The add-ons present: the folders here that hold an ``addon.py``, in name order."""
    if off():
        return []
    try:
        entries = sorted(os.listdir(HERE))
    except OSError:
        return []
    return [entry for entry in entries
            if entry[:1] not in "._" and entry.isidentifier() and os.path.isfile(os.path.join(HERE, entry, "addon.py"))]


def find() -> List[str]:
    """Import the light half of every add-on, once. Safe from anywhere: a failure leaves that add-on out."""
    global _found
    if _found is None:
        _found = []
        for name in names():
            try:
                importlib.import_module(f"addons.{name}")
                _found.append(name)
            except Exception as problem:            # an add-on is somebody else's code: never let it stop Aegis
                _failed[name] = f"{type(problem).__name__}: {problem}"
                logger.warning("Add-on %s was left out: %s", name, _failed[name])
    return list(_found)


def failed() -> Dict[str, str]:
    """The add-ons that could not be loaded, each with the reason."""
    return dict(_failed)


# ── what an add-on says about itself ──────────────────────────────────────────────────────────────────────

def settings(defaults: Dict[str, Any], names: Optional[Dict[str, str]] = None) -> None:
    """Settings an add-on keeps: their defaults, and the words the settings tool knows them by. A setting Aegis
    already has is left as it is."""
    for key, value in defaults.items():
        _setting_defaults.setdefault(key, value)
    for said, key in (names or {}).items():
        _setting_names.setdefault(str(said).lower(), key)
    known = getattr(sys.modules.get("src.settings"), "DEFAULT_SETTINGS", None)
    if isinstance(known, dict):                    # the settings were read before this add-on was imported
        for key, value in defaults.items():
            known.setdefault(key, value)


def drawer(row: Callable[[str], Optional[Dict[str, str]]]) -> None:
    """A row in the app drawer. ``row(home)`` is asked each time the drawer is drawn (``home`` is Aegis's own
    address, ending in a slash, or "/") and answers ``{"name", "url", "about"}``, or None for no row just now."""
    if row not in _drawer:
        _drawer.append(row)


# ── what Aegis asks ───────────────────────────────────────────────────────────────────────────────────────

def setting_defaults() -> Dict[str, Any]:
    find()
    return dict(_setting_defaults)


def setting_names() -> Dict[str, str]:
    find()
    return dict(_setting_names)


def drawer_rows(home: str) -> List[Dict[str, str]]:
    find()
    rows: List[Dict[str, str]] = []
    for make in list(_drawer):
        try:
            row = make(home)
        except Exception as problem:
            logger.debug("An add-on's drawer row failed: %s", problem)
            continue
        if isinstance(row, dict) and row.get("name") and row.get("url"):
            rows.append({"name": str(row["name"]), "url": str(row["url"]), "about": str(row.get("about") or "")})
    return rows


def long_paths() -> List[str]:
    """Addresses whose requests may run past the usual limit, as the loaded add-ons named them."""
    return list(_long)


class Host:
    """What an add-on's ``register`` is handed."""

    def __init__(self, app: Any, static_files: Any = None) -> None:
        self.app = app
        self._static_files = static_files

    def static(self, prefix: str, folder: str) -> None:
        """Serve ``folder`` under ``prefix``. It is placed ahead of any mount it sits inside, so an add-on may
        answer under ``/static/<name>`` although Aegis's own files are mounted at ``/static``."""
        from starlette.routing import Mount
        files = self._static_files
        if files is None:
            from starlette.staticfiles import StaticFiles as files
        prefix = "/" + prefix.strip("/")
        routes = self.app.router.routes
        at = next((index for index, route in enumerate(routes)
                   if isinstance(route, Mount) and prefix.startswith(route.path.rstrip("/") + "/")), len(routes))
        routes.insert(at, Mount(prefix, app=files(directory=folder), name="addon" + prefix.replace("/", "-")))

    def long_requests(self, prefix: str) -> None:
        if prefix and prefix not in _long:
            _long.append(prefix)


def load(app: Any, static_files: Any = None) -> List[str]:
    """Hand the web app to every add-on present. Answers the names that registered."""
    host = Host(app, static_files)
    loaded: List[str] = []
    for name in find():
        try:
            importlib.import_module(f"addons.{name}.addon").register(host)
            loaded.append(name)
        except Exception as problem:
            _failed[name] = f"{type(problem).__name__}: {problem}"
            logger.warning("Add-on %s was left out: %s", name, _failed[name])
    if loaded:
        logger.info("Add-ons loaded: %s", ", ".join(loaded))
    return loaded
