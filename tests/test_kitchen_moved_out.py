"""The Kitchen is an app of its own; Aegis keeps no recipes.

Aegis had a kitchen: a page (/kitchen), a tool (``manage_kitchen``), a table of recipes, a "what can I
make with…" job, a "Cook from this" in the Reader and a "Start cooking" on a photographed recipe. All of
it went when the household's cooking moved to the Kitchen app, which Aegis only links to.

What must hold:
  * none of it is left: no page, no tool, no routes, no job, no table of its own;
  * ``/kitchen`` is a forwarding address to the Kitchen app in the drawer — on a search when one is
    given — and says plainly when this server hosts no such app;
  * the assistant is told the truth: no tool here looks in the Kitchen or saves to it, and the link to give;
  * "open the kitchen" still takes the person there, and the screens offer it as one of the other apps,
    not as a row of Aegis's own.

Addresses are invented.
"""
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from services import drawer

ROOT = Path(__file__).resolve().parent.parent


def read(*parts):
    return ROOT.joinpath(*parts).read_text(encoding="utf-8")


# ── nothing of the old kitchen is left ──────────────────────────────────────

def test_the_page_the_tool_and_the_job_are_gone():
    for gone in ("static/kitchen.html", "static/lite/kitchen.js", "static/lite/kitchen.css", "services/reader/kitchen.py",
                 "services/dinner.py", "src/agent_tools/reader_tools.py"):
        assert not (ROOT / gone).exists(), gone
    import src.agent_tools as agent_tools
    from core import access
    from src import tool_schemas, tool_security
    from src.tool_index import BUILTIN_TOOL_DESCRIPTIONS
    assert "manage_kitchen" not in agent_tools.TOOL_HANDLERS and "manage_kitchen" not in BUILTIN_TOOL_DESCRIPTIONS
    assert "manage_kitchen" not in tool_security.HOME_TOOLS and "manage_kitchen" not in access.TOOL_GROUPS["home"]["tools"]
    assert "recipe" not in access.TOOL_GROUPS["home"]["label"].lower()
    for source in ("src/tool_schemas.py", "src/agent_loop.py", "src/tool_index.py", "src/tool_policy.py", "src/tool_execution.py",
                   "routes/chat_routes.py", "services/smart_tools.py", "services/review/judge.py"):
        assert "manage_kitchen" not in read(source), source
    assert tool_schemas is not None


def test_the_reader_keeps_no_recipes():
    from core.database import Base
    from routes.reader_routes import setup_reader_routes
    from services.reader import models
    assert not hasattr(models, "KitchenRecipe") and "kitchen_recipes" not in {table.name for table in (models.ReaderItem.__table__, models.ReaderMark.__table__)}
    assert Base is not None
    paths = {route.path for route in setup_reader_routes(None).routes}
    assert paths and not any("kitchen" in path for path in paths)
    page = read("static", "lite", "read.js")
    assert "Cook from this" not in page and "/api/kitchen" not in page and "/kitchen" not in page


def test_a_cooking_question_starts_no_job_of_aegis_own():
    from services import smart_tools
    assert [tool.key for tool in smart_tools.SMART_TOOLS] == ["going_out"]
    for said in ("What can I make with chicken and rice?", "find me a simple recipe for beef stew", "walk me through a recipe for pancakes"):
        assert smart_tools.pick(said) is None, said
    stream = read("routes", "chat_routes.py")
    assert "dinner" not in stream.lower()


# ── the forwarding address ──────────────────────────────────────────────────

@pytest.fixture()
def house(tmp_path, monkeypatch):
    """A drawer with Aegis and, when asked, a hosted Kitchen app."""
    hosted = []
    monkeypatch.setattr(drawer, "_path", lambda: tmp_path / "drawer.json")
    monkeypatch.setattr(drawer, "home_address", lambda: "https://box.example.ts.net/")
    from services.workbench import apps
    monkeypatch.setattr(apps, "list_apps", lambda: list(hosted))
    from src import settings
    monkeypatch.setattr(settings, "load_settings", lambda: {})
    import addons
    monkeypatch.setattr(addons, "drawer_rows", lambda home: [])        # whatever add-ons this machine has
    from routes import drawer_routes
    app = FastAPI()
    app.include_router(drawer_routes.setup_drawer_routes())
    return type("House", (), {"hosted": hosted, "browser": TestClient(app, follow_redirects=False)})


KITCHEN = {"name": "kitchen", "web": True, "exposed": True, "url": "https://box.example.ts.net:8302/", "description": "Name a dish and cook from it"}


def test_the_old_address_forwards_to_the_kitchen_app(house):
    house.hosted.append(KITCHEN)
    assert drawer.address_of("Kitchen") == "https://box.example.ts.net:8302/" and drawer.address_of("kitchen") == drawer.address_of("Kitchen")
    moved = house.browser.get("/kitchen")
    assert moved.status_code == 302 and moved.headers["location"] == "https://box.example.ts.net:8302/"
    # an old link to one recipe lands in the app too: the recipe it named was Aegis's own and is not carried over
    assert house.browser.get("/kitchen?r=abc123").headers["location"] == "https://box.example.ts.net:8302/"


def test_a_search_goes_with_it(house):
    house.hosted.append(KITCHEN)
    assert house.browser.get("/kitchen", params={"q": "  chicken   and rice "}).headers["location"] == "https://box.example.ts.net:8302/?q=chicken%20and%20rice"
    assert house.browser.get("/kitchen", params={"q": "crème brûlée & jam?"}).headers["location"] == "https://box.example.ts.net:8302/?q=cr%C3%A8me%20br%C3%BBl%C3%A9e%20%26%20jam%3F"
    long = house.browser.get("/kitchen", params={"q": "x" * 900}).headers["location"]
    assert len(long) == len("https://box.example.ts.net:8302/?q=") + 200
    # nothing in the search can send the person anywhere else
    assert house.browser.get("/kitchen", params={"q": "https://evil.example/"}).headers["location"].startswith("https://box.example.ts.net:8302/?q=https%3A")


def test_a_kitchen_added_by_hand_is_found_as_well(house):
    drawer.add("Kitchen", "http://pi.example:8302/cook", "On the Pi")
    assert house.browser.get("/kitchen").headers["location"] == "http://pi.example:8302/cook"


def test_a_server_with_no_kitchen_app_says_so(house):
    assert drawer.address_of("Kitchen") == ""
    gone = house.browser.get("/kitchen")
    assert gone.status_code == 404 and "app of its own" in gone.json()["detail"]


# ── what the assistant is told, and what the screens offer ──────────────────

def test_the_assistant_is_told_it_has_no_kitchen():
    """Told gently ("Aegis keeps no recipes… give the link"), the local model answered "Saved to your cookbook
    in the Kitchen app" with nothing saved. Told bluntly, it said it could not, 30 times out of 30. The blunt
    wording is the rule."""
    import src.agent_loop as agent_loop
    home = agent_loop._DOMAIN_RULES["home"]
    for said in ("Recipes are NOT kept in Aegis and you have NO tool for them", "you hold none of the user's recipes",
                 "do not use another tool as a stand-in", "never say it is saved or that you have it",
                 "Say that you cannot do that here because recipes live in the Kitchen app", "[Kitchen](/kitchen)",
                 "A cooking question"):
        assert said in home, said
    assert "manage_kitchen" not in agent_loop._DOMAIN_TOOL_MAP["home"] and "manage_kitchen" not in agent_loop.TOOL_SECTIONS
    assert "recipe" not in agent_loop._DOMAIN_RULES["photo"]
    # the rule reaches the model with the tools it travels with, on either way of writing the prompt
    for compact in (True, False):
        prompt = agent_loop._assemble_prompt({"manage_lists", "web_search"}, compact=compact)
        assert "Recipes are NOT kept in Aegis" in prompt, compact
    assert "Recipes are NOT kept in Aegis" not in agent_loop._assemble_prompt({"web_search"}, compact=True)


def test_talk_of_recipes_brings_that_rule_into_the_turn():
    import src.agent_loop as agent_loop

    def domains(said):
        return agent_loop._classify_agent_request([{"role": "user", "content": said}], said)["domains"]

    for said in ("Save this recipe to my cookbook: Jumbles. 1 cup butter, 2 cups sugar.", "what's in my cookbook?",
                 "do you still have my grandmother's pound cake recipe?", "add grandma's biscuits to my cook book"):
        assert "home" in domains(said) and "cookbook" not in domains(said), said
    # the Model Shopper's old name is not food
    assert "home" not in domains("stop cookbook") and "home" not in domains("what is serving in the model shopper")
    assert domains("thanks!") == set()
    assert agent_loop._DOMAIN_TOOL_MAP["home"] == {"manage_lists", "manage_reminders", "manage_trackers", "manage_boards"}


def test_open_the_kitchen_still_takes_the_person_there():
    import asyncio
    from src.ai_interaction import do_ui_control
    for said in ("open_panel kitchen", "open_panel my cookbook", "open_panel recipes"):
        result = asyncio.run(do_ui_control(said))
        assert result.get("panel") == "kitchen" and "[Kitchen](/kitchen)" in result["results"] and "separate app" in result["results"], said
    commands = read("static", "js", "slashCommands.js")
    entry = commands[commands.index("\n  kitchen: {"):commands.index("\n  translate: {")]
    assert "`/kitchen?q=${encodeURIComponent(dish)}`" in entry and "'/kitchen'" in entry and "usage: '/kitchen [dish]'" in entry


def test_the_screens_offer_it_as_one_of_the_other_apps():
    full = read("static", "index.html")
    assert "tool-kitchen-link" not in full and 'id="tool-apps-btn"' in full
    family = read("static", "lite", "home.js")
    assert "Kitchen: recipes to cook from" not in family and "(S.apps || []).map((link) => row(" in family
    for gone in ("startCooking", "'Start cooking'", "/api/kitchen", "card.type === 'recipe'", "manage_kitchen", "plan_dinner", "Walk me through a recipe"):
        assert gone not in family, gone
    # a photographed recipe is still read, and its ingredients can still go on the shopping list
    assert "'Ingredients to my shopping list'" in family and "card.recipe" in family
    assert "Kitchen" not in read("static", "lite", "admin.js")[:3000]
