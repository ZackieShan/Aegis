"""The app drawer (services/drawer, /api/drawer, static/drawer.js): links between Aegis and the household's other apps.

What must hold:
  * the list is Aegis, then links added by hand, then apps hosted here, each once;
  * a link needs a short name and a real http(s) address; nothing else gets in;
  * only an administrator changes it; other apps' pages read names and addresses with no sign-in and nothing more;
  * both screens open the same list, and the full app keeps one row for all of it.
"""
import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from services import drawer

ROOT = Path(__file__).parent.parent


@pytest.fixture()
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(drawer, "_path", lambda: tmp_path / "drawer.json")
    monkeypatch.setattr(drawer, "home_address", lambda: "https://box.example.ts.net/")
    from services.workbench import apps
    monkeypatch.setattr(apps, "list_apps", lambda: [{"name": "hello-phone", "web": True, "exposed": True, "url": "https://box.example.ts.net:8300/", "description": "A demo"},
                                                    {"name": "worker", "web": False, "exposed": False, "url": ""}])
    from src import settings
    monkeypatch.setattr(settings, "load_settings", lambda: {})
    return tmp_path


def test_the_list_is_aegis_then_added_then_hosted(store):
    assert [one["name"] for one in drawer.links()] == ["Aegis", "hello-phone"]
    drawer.add("OmniDex", "http://skydex.example.ts.net:8000", "Planes and ships")
    found = drawer.links()
    assert [(one["id"], one["source"]) for one in found] == [("aegis", "aegis"), ("omnidex", "added"), ("hello-phone", "hosted")]
    assert found[1]["about"] == "Planes and ships"
    drawer.add("omnidex", "https://new.example/", "")                       # the same name again replaces it
    assert [one["url"] for one in drawer.links() if one["id"] == "omnidex"] == ["https://new.example/"]
    assert drawer.remove("OmniDex") is True and drawer.remove("OmniDex") is False and drawer.remove("hello-phone") is False


def test_only_a_named_real_address_gets_in(store):
    for name, url in (("", "https://a.example/"), ("x" * 41, "https://a.example/"), ("Bad<script>", "https://a.example/"), ("Aegis", "https://a.example/"),
                      ("Thing", "javascript:alert(1)"), ("Thing", "ftp://a.example/"), ("Thing", "example.com"), ("Thing", "https://a b/")):
        with pytest.raises(drawer.DrawerError):
            drawer.add(name, url)
    assert json.loads((store / "drawer.json").read_text())["links"] == [] if (store / "drawer.json").exists() else True


def test_an_address_set_before_the_drawer_still_shows(store, monkeypatch):
    from src import settings
    monkeypatch.setattr(settings, "load_settings", lambda: {"omnidex_url": "http://skydex.example:8000"})
    assert ("OmniDex", "http://skydex.example:8000") in [(one["name"], one["url"]) for one in drawer.links()]


def _client(monkeypatch, admin):
    from routes import drawer_routes

    monkeypatch.setattr(drawer_routes, "require_user", lambda request: "zed")
    monkeypatch.setattr(drawer_routes, "effective_user", lambda request: "zed")
    app = FastAPI()
    app.state.auth_manager = type("Manager", (), {"is_admin": lambda self, user: admin})()
    app.include_router(drawer_routes.setup_drawer_routes())
    return TestClient(app)


def test_only_an_administrator_changes_it(store, monkeypatch):
    member = _client(monkeypatch, admin=False)
    assert member.get("/api/drawer").json()["can_edit"] is False
    assert member.post("/api/drawer", json={"name": "OmniDex", "url": "https://o.example/"}).status_code == 403
    admin = _client(monkeypatch, admin=True)
    added = admin.post("/api/drawer", json={"name": "OmniDex", "url": "https://o.example/", "about": "Planes"})
    assert added.status_code == 200 and [one["name"] for one in added.json()["links"]] == ["Aegis", "OmniDex", "hello-phone"]
    assert admin.post("/api/drawer", json={"name": "Thing", "url": "javascript:alert(1)"}).status_code == 400
    assert member.delete("/api/drawer/omnidex").status_code == 403
    assert admin.delete("/api/drawer/hello-phone").status_code == 404 and admin.delete("/api/drawer/omnidex").status_code == 200


def test_other_apps_read_names_and_addresses_and_nothing_more(store, monkeypatch):
    drawer.add("OmniDex", "https://o.example/", "Planes")
    answer = _client(monkeypatch, admin=False).get("/api/drawer/public")
    assert answer.headers["access-control-allow-origin"] == "*"
    assert answer.json()["links"][1] == {"id": "omnidex", "name": "OmniDex", "url": "https://o.example/", "about": "Planes"}
    assert all(set(one) == {"id", "name", "url", "about"} for one in answer.json()["links"])
    assert '"/api/drawer/public"' in (ROOT / "app.py").read_text()                 # reachable without a session, by design


def test_both_screens_open_the_same_list():
    page = (ROOT / "static" / "index.html").read_text()
    assert 'id="tool-apps-btn"' in page and 'src="/static/drawer.js" data-button="none"' in page and "/static/js/appsDrawer.js" in page
    assert "tool-omnidex-link" not in page and not (ROOT / "static" / "js" / "omnidexLink.js").exists()
    script = (ROOT / "static" / "drawer.js").read_text()
    assert "attachShadow" in script and "/api/drawer/public" in script and "window.AegisDrawer" in script and "innerHTML = found" not in script
    assert "api('/api/drawer')" in (ROOT / "static" / "lite" / "home.js").read_text()
