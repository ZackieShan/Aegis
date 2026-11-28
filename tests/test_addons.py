"""Add-ons (addons/): a folder with an addon.py is loaded, says what it brings, and can be taken away again.
Nothing here uses an add-on that happens to be installed: each test makes its own in a temp folder."""
import importlib
import os
import sys
import textwrap

import pytest
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.testclient import TestClient

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

LIGHT = '''
import addons
addons.settings({"sample_model": "", "default_model": "never replaces Aegis's own"}, names={"Sample Model": "sample_model"})
addons.drawer(lambda home: {"name": "Sample", "url": home + "sample", "about": "A made-up add-on"})
addons.drawer(lambda home: None)                        # no row just now
addons.drawer(lambda home: 1 / 0)                       # a row that fails is left out
'''
WEB = '''
import os
from fastapi import APIRouter

def register(host):
    router = APIRouter()

    @router.get("/api/sample/hello")
    async def hello():
        return {"said": "hello"}

    host.app.include_router(router)
    host.static("/static/sample", os.path.join(os.path.dirname(__file__), "files"))
    host.long_requests("/api/sample/slow")
'''


@pytest.fixture
def house(tmp_path, monkeypatch):
    """The add-on loader looking at a folder of the test's own, with nothing remembered from before."""
    import addons
    monkeypatch.setenv("AEGIS_ADDONS", "on")
    monkeypatch.setattr(addons, "HERE", str(tmp_path))
    monkeypatch.setattr(addons, "__path__", [str(tmp_path)])
    for name in ("_setting_defaults", "_setting_names", "_failed"):
        monkeypatch.setattr(addons, name, {})
    for name in ("_drawer", "_long"):
        monkeypatch.setattr(addons, name, [])
    monkeypatch.setattr(addons, "_found", None)
    before = set(sys.modules)

    def make(name, light=LIGHT, web=WEB, files=None):
        folder = tmp_path / name
        (folder / "files").mkdir(parents=True)
        (folder / "__init__.py").write_text(textwrap.dedent(light))
        if web is not None:
            (folder / "addon.py").write_text(textwrap.dedent(web))
        for file_name, body in (files or {"note.txt": "from the add-on"}).items():
            (folder / "files" / file_name).write_text(body)
        return folder

    yield type("House", (), {"addons": addons, "make": staticmethod(make), "folder": tmp_path})
    for name in set(sys.modules) - before:
        if name.startswith("addons."):
            sys.modules.pop(name, None)


def test_a_folder_with_an_addon_py_is_an_add_on_and_nothing_else_is(house):
    addons = house.addons
    house.make("sample")
    house.make("notes_only", web=None)                   # no addon.py: somebody's notes, not an add-on
    house.make("_hidden")
    house.make("not-a-name")
    (house.folder / "README.md").write_text("words")
    assert addons.names() == ["sample"] and addons.find() == ["sample"] and addons.failed() == {}
    os.environ["AEGIS_ADDONS"] = "off"
    assert addons.names() == []                          # switched off: none, whatever is installed


def test_an_add_on_brings_settings_a_drawer_row_routes_and_files(house, tmp_path_factory):
    addons = house.addons
    house.make("sample")
    from src import settings
    known = dict(settings.DEFAULT_SETTINGS)
    try:
        assert addons.setting_defaults() == {"sample_model": "", "default_model": "never replaces Aegis's own"}
        assert settings.DEFAULT_SETTINGS["sample_model"] == ""                      # told to settings that were already read
        assert settings.DEFAULT_SETTINGS["default_model"] == known["default_model"]   # a setting of Aegis's own is left alone
        assert addons.setting_names() == {"sample model": "sample_model"}
        assert addons.drawer_rows("https://box.example.ts.net/") == [{"name": "Sample", "url": "https://box.example.ts.net/sample", "about": "A made-up add-on"}]
        assert addons.drawer_rows("/")[0]["url"] == "/sample"
        own = tmp_path_factory.mktemp("static")
        (own / "own.txt").write_text("aegis's own")
        (own / "sample").mkdir()
        (own / "sample" / "shadowed.txt").write_text("never reached")
        app = FastAPI()
        app.mount("/static", StaticFiles(directory=str(own)), name="static")     # Aegis mounts its own files first
        assert addons.load(app) == ["sample"] and addons.long_paths() == ["/api/sample/slow"]
        browser = TestClient(app)
        assert browser.get("/api/sample/hello").json() == {"said": "hello"}
        assert browser.get("/static/sample/note.txt").text == "from the add-on"   # answered ahead of the mount it sits inside
        assert browser.get("/static/sample/shadowed.txt").status_code == 404
        assert browser.get("/static/own.txt").text == "aegis's own"
    finally:
        settings.DEFAULT_SETTINGS.clear()
        settings.DEFAULT_SETTINGS.update(known)


def test_a_broken_add_on_is_left_out_and_aegis_starts_all_the_same(house):
    addons = house.addons
    house.make("alright")
    house.make("broken_light", light="raise RuntimeError('bad day')")
    house.make("broken_web", light="", web="def register(host):\n    raise ValueError('no')\n")
    app = FastAPI()
    assert addons.find() == ["alright", "broken_web"]
    assert addons.load(app) == ["alright"]
    assert set(addons.failed()) == {"broken_light", "broken_web"} and "bad day" in addons.failed()["broken_light"]
    assert TestClient(app).get("/api/sample/hello").json() == {"said": "hello"}


def test_aegis_asks_the_add_ons_and_names_none():
    def read(rel):
        with open(os.path.join(ROOT, rel), encoding="utf-8") as handle:
            return handle.read()
    app = read("app.py")
    assert "_addons.load(app, static_files=_RevalidatingStatic)" in app
    assert "_TIMEOUT_EXEMPT_PREFIXES = _TIMEOUT_EXEMPT_PREFIXES + tuple(_addons.long_paths())" in app
    assert app.index('app.mount("/static"') < app.index("_addons.load(app")        # so an add-on's files can sit ahead of it
    assert "_addons.setting_defaults()" in read("src/settings.py") and "addons.setting_names()" in read("src/agent_tools/admin_tools.py")
    assert "addons.drawer_rows(" in read("services/drawer.py")
    ignore = read(".gitignore")
    assert "/addons/*\n!/addons/__init__.py\n!/addons/README.md\n" in ignore       # an add-on is never committed with Aegis
    assert 'os.environ.setdefault("AEGIS_ADDONS", "off")' in read("tests/conftest.py")


def test_the_drawer_lists_what_the_add_ons_offer(tmp_path, monkeypatch):
    import addons
    from services import drawer
    monkeypatch.setattr(drawer, "_path", lambda: tmp_path / "drawer.json")
    monkeypatch.setattr(drawer, "home_address", lambda: "https://box.example.ts.net/")
    from services.workbench import apps
    monkeypatch.setattr(apps, "list_apps", lambda: [])
    from src import settings
    monkeypatch.setattr(settings, "load_settings", lambda: {})
    monkeypatch.setattr(addons, "drawer_rows", lambda home: [{"name": "Sample", "url": home + "sample", "about": "A made-up add-on"}])
    listed = drawer.links()
    assert [one["id"] for one in listed][:2] == ["aegis", "sample"] and listed[1]["url"] == "https://box.example.ts.net/sample" and listed[1]["source"] == "aegis"
    monkeypatch.setattr(addons, "drawer_rows", lambda home: 1 / 0)       # an add-on's trouble never empties the drawer
    assert [one["id"] for one in drawer.links()] == ["aegis"]
