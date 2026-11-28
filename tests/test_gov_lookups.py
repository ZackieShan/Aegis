"""Court records, the US government's own data, food facts and recalls as look-up tools.

What must hold:
  * one key from api.data.gov serves every account, travels in a header (or, for the few services that read
    it nowhere else, in the address) and is never part of what a tool hands back; without a key the
    government's shared key is used, and when that runs dry the answer says a free key lifts it;
  * court dockets need a CourtListener token; without one, or when it cannot answer, written opinions are
    searched elsewhere and the answer says that dockets could not be asked; every court answer says that a
    docket is not a verdict and a shared name is not the same person;
  * ``gov_data`` goes to the source the assistant names, and when it names none (or one that does not
    exist) the words of the question decide;
  * a figure is given with its date, its place and what it is a figure of, and the arithmetic for an amount
    of a food is done here, not by the model;
  * a first message that asks for one of these gets its tool, and an ordinary message does not;
  * nothing here reaches the network or a real key: every outside answer below is made up.

People, companies, towns, bills and docket numbers are invented.
"""
import asyncio
import json
import re
import time

import pytest

from services import connections
from services.connections import catalog, checks, http, store
from services.connections.http import Problem
from services.lookups import _gov, courts, foods, gov, recalls
from services.lookups.gov import calls, colleges, congress, crime, economy, money, parks, rules, space, spending

KEY = "made-up-data-gov-key-0123456789"
TOKEN = "made-up-courtlistener-token-01234"
NEW = ("court_records", "gov_data", "food_facts", "recall_check")


@pytest.fixture(autouse=True)
def own_store(tmp_path, monkeypatch):
    """A key store and a settings file in a scratch folder; a network that is never reached."""
    import requests
    import src.constants as constants
    import src.secret_storage as secrets
    import src.settings as settings

    monkeypatch.delenv("AEGIS_CONNECTIONS_DISABLED", raising=False)
    for name in ("DATA_GOV_API_KEY", "API_DATA_GOV_KEY", "COURTLISTENER_API_TOKEN", "COURTLISTENER_TOKEN", "OPENFDA_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AEGIS_CONNECTIONS_FILE", str(tmp_path / "connections.json"))
    monkeypatch.setenv("AEGIS_CONNECTIONS_USAGE_FILE", str(tmp_path / "connections_usage.json"))
    monkeypatch.setattr(secrets, "_KEY_PATH", tmp_path / ".app_key")
    monkeypatch.setattr(secrets, "_fernet", None)
    monkeypatch.setattr(constants, "SETTINGS_FILE", str(tmp_path / "settings.json"))
    monkeypatch.setattr(settings, "SETTINGS_FILE", str(tmp_path / "settings.json"))
    settings._invalidate_caches()

    def no_network(*args, **kwargs):
        raise AssertionError("a test tried to reach the network")

    monkeypatch.setattr(requests, "get", no_network)
    monkeypatch.setattr(requests, "post", no_network)
    store.forget_cache()
    _gov.forget()
    yield tmp_path
    store.forget_cache()
    _gov.forget()
    settings._invalidate_caches()


class Net:
    """Stands in for ``http.get`` and ``http.post``: made-up answers by a part of the address, and a note of what was asked."""

    def __init__(self, monkeypatch, by_address):
        self.by_address = by_address
        self.asked = []
        monkeypatch.setattr(http, "get", self.get)
        monkeypatch.setattr(http, "post", self.post)

    def _answer(self, url, params, headers, body, keep_headers):
        self.asked.append({"url": url, "params": dict(params or {}), "headers": dict(headers or {}), "body": body})
        for part, answer in self.by_address.items():
            if part in url:
                found = answer(self.asked[-1]) if callable(answer) else answer
                if isinstance(found, Problem):
                    if keep_headers is not None:
                        keep_headers.update(getattr(found, "said", {}))
                    raise found
                return found
        raise AssertionError(f"nothing made up for {url}")

    def get(self, url, params=None, headers=None, timeout=12.0, name="The service", want="json", keep_headers=None):
        return self._answer(url, params, headers, None, keep_headers)

    def post(self, url, body, params=None, headers=None, timeout=12.0, name="The service", want="json", keep_headers=None):
        return self._answer(url, params, headers, body, keep_headers)

    def to(self, part):
        return [one for one in self.asked if part in one["url"]]


def tool(name, args):
    from src.agent_tools import lookup_tools
    return asyncio.run(lookup_tools.HANDLERS[name](json.dumps(args), {"owner": "sam"}))


# ── the services and their keys ────────────────────────────────────────────

def test_the_two_services_are_in_the_catalogue_and_one_works_without_a_key(own_store):
    gov_service, court_service = catalog.get("datagov"), catalog.get("courts")
    assert gov_service.needs_key is False and gov_service.fields[0].optional and set(gov_service.tools) == set(NEW)
    assert court_service.needs_key and court_service.tools == ("court_records",) and not court_service.metered and not gov_service.metered
    assert ("records", "Public records") in catalog.GROUPS and "datagov" in checks.CHECKS and "courts" in checks.CHECKS
    assert connections.ready("datagov") and not connections.ready("courts")            # the shared public key; no token yet
    assert _gov.key() == "DEMO_KEY" and not _gov.own_key()
    store.save("datagov", {"api_key": KEY})
    store.save("courts", {"api_key": TOKEN})
    kept = (own_store / "connections.json").read_text()
    assert KEY not in kept and TOKEN not in kept and _gov.key() == KEY and _gov.own_key() and connections.ready("courts")
    shown = json.dumps(store.overview())
    assert KEY not in shown and TOKEN not in shown


def test_which_of_the_new_tools_are_on_offer(own_store):
    from src.agent_tools import lookup_tools
    assert not set(NEW) & lookup_tools.unavailable()                                 # all four work as they come: opinions need no token
    store.save("datagov", on=False)
    assert set(NEW) <= lookup_tools.unavailable()                                    # switched off, and no token for the courts either
    store.save("courts", {"api_key": TOKEN})
    assert lookup_tools.unavailable() & set(NEW) == {"gov_data", "food_facts", "recall_check"}
    store.save("datagov", on=True)
    assert not set(NEW) & lookup_tools.unavailable()


def test_the_key_travels_in_a_header_or_the_address_and_an_answer_is_remembered(own_store, monkeypatch):
    net = Net(monkeypatch, {"example.gov": {"fine": True}})
    assert _gov.ask("https://api.example.gov/a", {"q": "x"}) == {"fine": True}
    assert net.asked[-1]["headers"] == {"X-Api-Key": "DEMO_KEY"} and net.asked[-1]["params"] == {"q": "x"}
    store.save("datagov", {"api_key": KEY})
    _gov.ask("https://api.example.gov/b", {"q": "x"}, keyed="param")
    assert net.asked[-1]["params"] == {"q": "x", "api_key": KEY} and net.asked[-1]["headers"] == {}
    _gov.ask("https://open.example.gov/c", {"q": "x"}, keyed="none")
    assert net.asked[-1]["params"] == {"q": "x"} and net.asked[-1]["headers"] == {}          # a service that needs no key is sent none
    _gov.ask("https://api.example.gov/d", body={"query": "x"})
    assert net.asked[-1]["body"] == {"query": "x"}
    before = len(net.asked)
    _gov.ask("https://api.example.gov/b", {"q": "x"}, keyed="param")
    assert len(net.asked) == before                                                    # the same question, inside its time: from memory
    _gov.ask("https://api.example.gov/b", {"q": "x"}, keyed="param", keep=0)
    assert len(net.asked) == before + 1
    store.save("datagov", on=False)
    with pytest.raises(Problem, match="switched off"):
        _gov.ask("https://api.example.gov/e")
    assert _gov.ask("https://open.example.gov/f", keyed="none") == {"fine": True}       # what needs no key is not behind that switch


def test_the_shared_key_running_dry_says_what_lifts_it(own_store, monkeypatch):
    Net(monkeypatch, {"example.gov": Problem("The service asked us to slow down.", "busy", 429)})
    with pytest.raises(Problem, match="A free key of the house's own") as told:
        _gov.ask("https://api.example.gov/a")
    assert told.value.reason == "busy"
    store.save("datagov", {"api_key": KEY})
    with pytest.raises(Problem, match="asked us to slow down"):
        _gov.ask("https://api.example.gov/a")


def test_a_service_asked_with_a_body(monkeypatch):
    import requests

    class Answer:
        status_code, headers, text = 200, {"X-RateLimit-Remaining": "9"}, ""

        def json(self):
            return {"read": True}

    sent = {}
    monkeypatch.setattr(requests, "post", lambda url, **how: sent.update(how, url=url) or Answer())
    said = {}
    assert http.post("https://api.example.gov/search", {"query": "x"}, headers={"X-Api-Key": KEY}, name="Example", keep_headers=said) == {"read": True}
    assert sent["json"] == {"query": "x"} and sent["headers"]["X-Api-Key"] == KEY and sent["url"].endswith("/search") and said == {"x-ratelimit-remaining": "9"}
    Answer.status_code = 429
    with pytest.raises(Problem) as told:
        http.post("https://api.example.gov/search", {"query": "x"}, name="Example")
    assert told.value.reason == "busy"
    monkeypatch.setenv("AEGIS_CONNECTIONS_DISABLED", "1")
    with pytest.raises(Problem) as told:
        http.post("https://api.example.gov/search", {})
    assert told.value.reason == "off"


def test_small_readings():
    assert _gov.state_in("Bridgeport, CT") == ("CT", "Bridgeport") and _gov.state_in("crime in New Haven Connecticut") == ("CT", "crime in New Haven")
    assert _gov.state_in("New York NY") == ("NY", "New York") and _gov.state_in("Washington DC") == ("DC", "Washington") and _gov.state_in("ct") == ("CT", "")
    assert _gov.state_in("in the garden") == ("", "in the garden") and _gov.state_in("Portland, Oregon") == ("OR", "Portland")
    assert _gov.money(35737749929) == "$35.7 billion" and _gov.money(5871316.76) == "$5.87 million" and _gov.money(771465) == "$771,465"
    assert _gov.money(40770711005867.6) == "$40.8 trillion" and _gov.money("x") == "" and _gov.money(-2500000) == "-$2.5 million"
    assert _gov.plain(" <p><strong>An Act</strong>&nbsp;to do&amp;so </p>") == "An Act to do&so" and _gov.plain("one two three four", 9) == "one two…"
    assert _gov.day("2026-11-25T08:00:00Z") == "2026-11-25" and _gov.day(None) == "" and _gov.day("20261125") == ""


# ── court records ──────────────────────────────────────────────────────────

DOCKETS = {"count": 13, "results": [
    {"caseName": "Roe v. Northbrook Dental, LLC", "court": "District Court, D. Connecticut", "docketNumber": "3:21-cv-00412", "dateFiled": "2021-03-30", "dateTerminated": "2022-01-14",
     "cause": "28:1332 Diversity-Breach of Contract", "party": ["Jane Q. Roe", "Northbrook Dental, LLC"], "docket_absolute_url": "/docket/501/roe-v-northbrook-dental-llc/"},
    {"caseName": "Northbrook Dental, LLC", "court": "United States Bankruptcy Court, D. Connecticut", "docketNumber": "23-30011", "dateFiled": "2023-01-09", "dateTerminated": None,
     "party": ["Northbrook Dental, LLC"], "docket_absolute_url": "/docket/502/northbrook-dental-llc/"}]}
OPINIONS = {"count": 2, "results": [
    {"caseName": "Roe v. Northbrook Dental, LLC", "court": "Court of Appeals for the Second Circuit", "dateFiled": "2023-05-05", "citation": ["99 F.4th 1"], "docketNumber": "22-101",
     "absolute_url": "/opinion/900/roe-v-northbrook-dental-llc/", "opinions": [{"snippet": "the <mark>Northbrook Dental</mark> contract was void"}]}]}
PAPERS = {"count": 3, "results": [{"title": "Roe v. Northbrook Dental, LLC", "packageId": "USCOURTS-ctd-3_21-cv-00412", "granuleId": "USCOURTS-ctd-3_21-cv-00412-0", "dateIssued": "2021-11-02"}]}


def test_how_a_question_is_put_to_the_dockets():
    assert courts._docket_question("Northbrook Dental") == 'party:("Northbrook Dental"~2) OR caseName:("Northbrook Dental"~2)'
    assert courts._docket_question("Roe v. Northbrook Dental") == 'caseName:("Roe v. Northbrook Dental"~3)'
    assert courts._docket_question("3:21-cv-00412") == 'docketNumber:"3:21-cv-00412"' and courts._docket_question("case 23-30011") == 'docketNumber:"23-30011"'
    assert courts._court_filter("Connecticut")[0].startswith(" AND court_id:(ctd OR ctb OR ctnd") and courts._court_filter("Connecticut")[1] == " in the federal courts of Connecticut"
    assert courts._court_filter("supreme court") == (" AND court_id:scotus", " in the supreme court") and courts._court_filter("") == ("", "")
    assert courts.federal_courts("NY")[:4] == ["nyd", "nyb", "nynd", "nynb"] and "nysd" in courts.federal_courts("NY")
    assert courts._kind({"kind": "opinions"}, "x") == "opinions" and courts._kind({}, "what was the ruling in Roe v. Doe") == "opinions" and courts._kind({}, "Northbrook Dental") == "cases"


def test_cases_by_party_with_the_caution_every_time(own_store, monkeypatch):
    store.save("courts", {"api_key": TOKEN})
    net = Net(monkeypatch, {"courtlistener.com": DOCKETS})
    found = tool("court_records", {"query": "Northbrook Dental", "court": "CT", "since": "2020"})
    assert found["exit_code"] == 0
    text = found["output"]
    assert text.startswith("COURT CASES for: Northbrook Dental\nFrom CourtListener (federal court dockets in the federal courts of Connecticut). 13 dockets")
    assert "[1] Roe v. Northbrook Dental, LLC\n    District Court, D. Connecticut · docket 3:21-cv-00412 · filed 2021-03-30 · ended 2022-01-14 · 28:1332 Diversity-Breach of Contract" in text
    assert "parties: Jane Q. Roe; Northbrook Dental, LLC" in text and "no end date on this copy of the docket" in text
    assert "A docket shows that a case was filed, not who was right" in text and "A shared name is not the same person" in text and "State trial courts" in text
    assert '<!-- SOURCES:[{"url": "https://www.courtlistener.com/docket/501/roe-v-northbrook-dental-llc/"' in text
    asked = net.asked[0]
    assert asked["headers"] == {"Authorization": f"Token {TOKEN}"} and asked["params"]["type"] == "r" and asked["params"]["filed_after"] == "2020-01-01"
    assert asked["params"]["q"].startswith('(party:("Northbrook Dental"~2) OR caseName:("Northbrook Dental"~2)) AND court_id:(ctd OR ctb')
    assert TOKEN not in text and KEY not in text


def test_a_case_asked_for_by_name_puts_the_decision_first(own_store, monkeypatch):
    store.save("courts", {"api_key": TOKEN})
    net = Net(monkeypatch, {"courtlistener.com": OPINIONS})
    text, sources = courts.answer({"query": "Roe v. Northbrook Dental", "kind": "opinions", "court": "second circuit"})
    assert net.asked[0]["params"] == {"type": "o", "q": 'caseName:("Roe v. Northbrook Dental"~2)', "order_by": "citeCount desc", "court": "ca2"}
    assert "Court of Appeals for the Second Circuit · decided 2023-05-05 · 99 F.4th 1 · docket 22-101" in text and "…the Northbrook Dental contract was void" in text
    assert sources == [{"url": "https://www.courtlistener.com/opinion/900/roe-v-northbrook-dental-llc/", "title": "Roe v. Northbrook Dental, LLC"}]
    assert "being a party is not being at fault" in text


def test_without_a_token_opinions_are_searched_elsewhere_and_it_is_said(own_store, monkeypatch):
    net = Net(monkeypatch, {"api.govinfo.gov": PAPERS})
    text, sources = courts.answer({"query": "Northbrook Dental"})
    assert text.startswith("COURT OPINIONS for: Northbrook Dental\nFrom the Government Publishing Office's collection")
    assert "(Court dockets could not be asked: Court dockets need a CourtListener token (Settings → Integrations → Court records)." in text
    assert "cases that ended without a written opinion are not covered here" in text and "federal court (ctd)" in text
    assert net.asked[0]["body"]["query"] == 'collection:(USCOURTS) AND ("Northbrook Dental")' and net.asked[0]["headers"] == {"X-Api-Key": "DEMO_KEY"}
    assert sources[0]["url"] == "https://www.govinfo.gov/app/details/USCOURTS-ctd-3_21-cv-00412/USCOURTS-ctd-3_21-cv-00412-0"


def test_five_questions_a_minute_is_waited_for_once(own_store, monkeypatch):
    store.save("courts", {"api_key": TOKEN})
    slow = Problem("CourtListener asked us to slow down.", "busy", 429)
    slow.said = {"retry-after": "4"}
    answers = [slow, DOCKETS]
    net = Net(monkeypatch, {"courtlistener.com": lambda asked: answers.pop(0)})
    slept = []
    monkeypatch.setattr(courts.time, "sleep", slept.append)
    found, total, _ = courts.cases("Northbrook Dental")
    assert slept == [5] and len(found) == 2 and total == 13 and len(net.asked) == 2
    answers[:] = [slow, slow]
    net.by_address["api.govinfo.gov"] = PAPERS
    text, _ = courts.answer({"query": "Northbrook Dental"})                              # still busy: opinions from the other collection, and it says why
    assert "five questions a minute" in text and text.startswith("COURT OPINIONS")


def test_nothing_on_record_is_said_as_that_and_no_more(own_store, monkeypatch):
    store.save("courts", {"api_key": TOKEN})
    Net(monkeypatch, {"courtlistener.com": {"count": 0, "results": []}})
    found = tool("court_records", {"query": "Quentin Marrowby"})
    assert found["exit_code"] == 0 and "this is not proof there is no case" in found["output"] and "do not make up a result" in found["output"]
    assert tool("court_records", {"query": "x"})["error"].startswith("court_records: Say whose cases")


# ── which government record a question belongs to ──────────────────────────

@pytest.mark.parametrize("said, source", [
    ("who represents Connecticut in congress", "congress"), ("what is the status of HR 2670", "congress"), ("new laws this year", "congress"),
    ("any new executive orders", "rules"), ("proposed rules on lead pipes", "rules"), ("what is open for comment at the EPA", "rules"),
    ("how much has Dana Whitlock raised for her campaign", "campaign_money"), ("who are the donors behind that super PAC", "campaign_money"),
    ("federal contracts to Harbor Shipworks", "spending"), ("crime in Elmford, CT", "crime"), ("murders in Ohio last year", "crime"),
    ("what is inflation", "economy"), ("the unemployment rate", "economy"), ("price of eggs", "economy"), ("the national debt", "economy"),
    ("tuition at Elmford University", "colleges"), ("is Stony Ridge national park open", "parks"), ("asteroids this week", "space"),
    ("northern lights tonight", "space"), ("who is calling from 203-555-0142", "phone"),
])
def test_the_words_of_a_question_say_which_record(said, source):
    assert gov.pick(said) == source


def test_the_source_the_assistant_names_wins_and_a_slip_is_put_right(monkeypatch):
    seen = []
    monkeypatch.setitem(gov.SOURCES, "economy", lambda query, args: (seen.append(("economy", query)) or "E", []))
    monkeypatch.setitem(gov.SOURCES, "congress", lambda query, args: (seen.append(("congress", query)) or "C", []))
    assert gov.answer({"source": "economy", "query": "inflation"}) == ("E", []) and gov.answer({"source": "Inflation", "query": "how are prices"}) == ("E", [])
    assert gov.answer({"source": "bills", "query": "lead pipes"}) == ("C", [])                    # another word for it
    assert gov.answer({"source": "statistics", "query": "what is the unemployment rate"}) == ("E", [])      # no such source: the question decides
    assert gov.answer({"query": "who are my senators"}) == ("C", []) and gov.answer({"source": "economy"}) == ("E", [])
    with pytest.raises(Problem, match="congress, rules, campaign_money, spending, crime, economy, colleges, parks, space, phone"):
        gov.answer({"query": "tell me something"})
    with pytest.raises(Problem, match="Say what to look for in “congress”"):
        gov.answer({"source": "congress"})
    assert set(gov.ALSO.values()) <= set(gov.SOURCES) and len(gov.SOURCES) == 10


# ── Congress ───────────────────────────────────────────────────────────────

BILL = {"bill": {"title": "Safe Taps Act", "sponsors": [{"fullName": "Rep. Whitlock, Dana [D-CT-5]"}], "introducedDate": "2025-11-17", "cosponsors": {"count": 1},
                 "latestAction": {"actionDate": "2025-11-17", "text": "Referred to the House Committee on Energy and Commerce."}, "laws": [], "policyArea": {"name": "Environmental Protection"},
                 "legislationUrl": "https://www.congress.gov/bill/119th-congress/house-bill/6060"}}
MEMBERS = {"members": [
    {"bioguideId": "W000901", "name": "Whitlock, Dana", "partyName": "Democratic", "state": "Connecticut", "district": 5, "terms": {"item": [{"chamber": "House of Representatives", "startYear": 2019}]}},
    {"bioguideId": "A000902", "name": "Ashdown, Peter", "partyName": "Republican", "state": "Connecticut", "terms": {"item": [{"chamber": "House of Representatives", "startYear": 2007}, {"chamber": "Senate", "startYear": 2013}]}}]}


def test_reading_a_bills_number_and_the_congress_it_belongs_to(monkeypatch):
    monkeypatch.setattr(congress.time, "localtime", lambda *a: time.struct_time((2026, 11, 28, 0, 0, 0, 0, 0, 0)))
    assert congress.current() == 119 and [congress.ordinal(n) for n in (1, 2, 3, 11, 112, 119, 121)] == ["1st", "2nd", "3rd", "11th", "112th", "119th", "121st"]
    read = lambda said: (re.sub(r"[^a-z]", "", congress._BILL.search(said).group(1).lower()), congress._BILL.search(said).group(2)) if congress._BILL.search(said) else None
    assert read("status of HR 2670") == ("hr", "2670") and read("H.R. 82") == ("hr", "82") and read("what is S. 2007") == ("s", "2007") and read("S 14") == ("s", "14")
    assert read("H.J.Res. 7") == ("hjres", "7") and read("sres 100") == ("sres", "100") and read("the bills 2 of them") is None and read("has 5 cats") is None
    assert congress.page_of(119, "s", "2007") == "https://www.congress.gov/bill/119th-congress/senate-bill/2007" and congress.called("hjres", 7) == "H.J.Res. 7"


def test_a_bill_by_its_number(own_store, monkeypatch):
    monkeypatch.setattr(congress, "current", lambda: 119)
    net = Net(monkeypatch, {"/summaries": {"summaries": [{"text": "<p>Old.</p>"}, {"text": "<p><strong>Safe Taps Act</strong> This bill pays for replacing lead pipes.</p>"}]},
                            "/bill/119/hr/6060": BILL})
    text, sources = gov.answer({"source": "congress", "query": "what is the status of H.R. 6060"})
    assert "H.R. 6060 (119th Congress): Safe Taps Act" in text and "put forward by Rep. Whitlock, Dana [D-CT-5] · introduced 2025-11-17 · 1 cosponsor · Environmental Protection" in text
    assert "Latest step (2025-11-17): Referred to the House Committee on Energy and Commerce." in text and "It is not law: a bill has to pass both chambers and be signed." in text
    assert "The Library of Congress's summary: Safe Taps Act This bill pays for replacing lead pipes." in text and "this is the 119th (2025–2026)" in text
    assert sources == [{"url": "https://www.congress.gov/bill/119th-congress/house-bill/6060", "title": "Safe Taps Act"}]
    assert net.asked[0]["params"] == {"format": "json"} and net.asked[0]["headers"] == {"X-Api-Key": "DEMO_KEY"}
    net.by_address["/bill/119/hr/6060"] = Problem("Congress.gov would not answer that (it answered 404).", "refused", 404)
    net.by_address["/bill/118/hr/6060"] = Problem("Congress.gov would not answer that (it answered 404).", "refused", 404)
    _gov.forget()
    with pytest.raises(Problem, match="Bill numbers start again with each Congress") as told:
        gov.answer({"source": "congress", "query": "HR 6060"})
    assert told.value.reason == "nothing"


def test_who_represents_a_state_and_what_a_member_put_forward(own_store, monkeypatch):
    monkeypatch.setattr(congress, "current", lambda: 119)
    net = Net(monkeypatch, {"/member/CT": MEMBERS, "/sponsored-legislation": {"sponsoredLegislation": [
        {"congress": 119, "type": "HR", "number": "6060", "title": "Safe Taps Act", "introducedDate": "2025-11-17", "latestAction": {"actionDate": "2025-11-17", "text": "Referred to committee."}}]},
        "/member/W000901": {"member": {"addressInformation": {"officeAddress": "100 Example House Office Building", "phoneNumber": "(202) 555-0100"}, "officialWebsiteUrl": "https://whitlock.example.gov",
                                       "sponsoredLegislation": {"count": 135}}},
        "/member": MEMBERS})
    text, _ = gov.answer({"source": "congress", "query": "who represents Connecticut"})
    assert "WHO REPRESENTS CONNECTICUT IN CONGRESS" in text and "1 senators and 1 representatives" in text
    assert text.index("Peter Ashdown — Senator, Connecticut (Republican), in Congress since 2007") < text.index("Dana Whitlock — Representative, district 5, Connecticut (Democratic), in Congress since 2019")
    assert net.asked[0]["url"].endswith("/member/CT") and "house.gov finds it by ZIP code" in text
    text, sources = gov.answer({"source": "congress", "query": "what has Dana Whitlock sponsored"})
    assert "Office: 100 Example House Office Building · (202) 555-0100 · https://whitlock.example.gov" in text and "Has put forward 135 bills and resolutions in all." in text
    assert "[1] H.R. 6060: Safe Taps Act\n    introduced 2025-11-17 · latest step (2025-11-17): Referred to committee." in text and "A bill put forward is not a law." in text
    assert sources[0]["url"] == "https://www.congress.gov/member/dana-whitlock/W000901"
    with pytest.raises(Problem, match="Which state\\?") as told:                                  # nothing says where the household lives
        gov.answer({"source": "congress", "query": "who are my senators"})
    assert told.value.reason == "refused"


def test_bills_about_a_subject_come_once_each_with_their_latest_step(own_store, monkeypatch):
    monkeypatch.setattr(congress, "current", lambda: 119)
    printed = {"count": 3, "results": [{"title": "Safe Taps Act", "packageId": "BILLS-119hr6060ih", "dateIssued": "2025-11-17"}, {"title": "Safe Taps Act", "packageId": "BILLS-119hr6060rh", "dateIssued": "2026-02-01"},
                                       {"title": "Lead Out Act", "packageId": "BILLS-119s2007is", "dateIssued": "2025-06-10"}]}
    net = Net(monkeypatch, {"api.govinfo.gov": printed, "/summaries": {"summaries": []}, "/bill/119/hr/6060": BILL, "/bill/119/s/2007": Problem("gone", "offline", 503)})
    text, sources = gov.answer({"source": "congress", "query": "bills about lead service lines"})
    assert "BILLS IN CONGRESS about: lead service lines" in text and "2 bills hold these words" in text                # two printings of one bill are one bill
    assert net.asked[0]["body"]["query"] == 'collection:(BILLS) AND congress:119 AND ("lead service lines" OR (lead AND service AND lines))'
    assert "[1] H.R. 6060 (119th Congress): Safe Taps Act" in text and "[2] S. 2007: Lead Out Act\n    printed 2025-06-10" in text       # its step could not be fetched: said without it
    assert [one["url"] for one in sources] == ["https://www.congress.gov/bill/119th-congress/house-bill/6060", "https://www.congress.gov/bill/119th-congress/senate-bill/2007"]
    assert "Most bills never become law" in text


def test_new_laws(own_store, monkeypatch):
    monkeypatch.setattr(congress, "current", lambda: 119)
    Net(monkeypatch, {"/law/119": {"bills": [{"congress": 119, "type": "HR", "number": "8552", "title": "Example Cost-of-Living Act", "latestAction": {"actionDate": "2026-11-23", "text": "Became Public Law No: 119-149."},
                                              "laws": [{"number": "119-149", "type": "Public Law"}]}]}})
    text, sources = gov.answer({"source": "congress", "query": "new laws passed"})
    assert "[1] Example Cost-of-Living Act\n    Public Law 119-149 (was H.R. 8552) · became law 2026-11-23" in text and sources[0]["url"].endswith("/house-bill/8552")


# ── rules, money, spending ─────────────────────────────────────────────────

def test_rules_orders_and_what_is_open_for_comment(own_store, monkeypatch):
    register = {"count": 13, "results": [{"title": "Lead and Copper: Improvements", "type": "Proposed Rule", "action": "Proposed rule.", "agencies": [{"name": "Environmental Protection Agency"}],
                                          "publication_date": "2023-12-06", "comments_close_on": "2024-02-05", "abstract": "The agency proposes to replace lead pipes.",
                                          "html_url": "https://www.federalregister.gov/documents/2023/12/06/x/lead"}]}
    net = Net(monkeypatch, {"federalregister.gov": register, "api.regulations.gov": {"meta": {"totalElements": 17}, "data": [
        {"id": "EPA-HQ-OW-2026-0496-0001", "attributes": {"title": "Class VI Primacy", "documentType": "Proposed Rule", "agencyId": "EPA", "commentEndDate": "2026-12-08T04:59:59Z", "docketId": "EPA-HQ-OW-2026-0496"}},
        {"id": "X-1", "attributes": {"title": "Withdrawn thing", "withdrawn": True}}]}})
    text, sources = gov.answer({"source": "rules", "query": "proposed rules on lead service lines"})
    assert text.startswith("PROPOSED RULES: lead service lines\nFrom the Federal Register") and "13 documents hold these words; the best-matching 1" in text
    assert "Proposed Rule (Proposed rule.) · Environmental Protection Agency · published 2023-12-06 · comments close 2024-02-05" in text and "A proposed rule is not yet in force" in text
    asked = net.asked[0]
    assert asked["params"]["conditions[term]"] == '"lead service lines"' and asked["params"]["conditions[type][]"] == "PRORULE" and asked["params"]["order"] == "relevance" and asked["headers"] == {}
    gov.answer({"source": "rules", "query": "latest executive orders"})
    assert net.asked[-1]["params"]["conditions[presidential_document_type][]"] == "executive_order" and net.asked[-1]["params"]["order"] == "newest" and "conditions[term]" not in net.asked[-1]["params"]
    text, sources = gov.answer({"source": "rules", "query": "what is open for comment about drinking water"})
    assert text.startswith("OPEN FOR PUBLIC COMMENT: drinking water\nFrom Regulations.gov: 17 documents are open for comment") and "Withdrawn thing" not in text
    assert "EPA · Proposed Rule · comments close 2026-12-08 · docket EPA-HQ-OW-2026-0496" in text and sources[0]["url"] == "https://www.regulations.gov/document/EPA-HQ-OW-2026-0496-0001"
    asked = net.asked[-1]
    assert asked["params"]["filter[searchTerm]"] == "drinking water" and asked["params"]["filter[commentEndDate][ge]"] == time.strftime("%Y-%m-%d") and asked["headers"] == {"X-Api-Key": "DEMO_KEY"}


def test_what_a_candidate_raised_and_where_it_came_from(own_store, monkeypatch):
    net = Net(monkeypatch, {
        "/candidates/search/": {"results": [{"candidate_id": "H0CT05001", "name": "WHITLOCK, DANA", "party_full": "DEMOCRATIC PARTY", "office_full": "House", "office": "H", "state": "CT", "district": "05",
                                             "incumbent_challenge_full": "Incumbent", "election_years": [2018, 2020, 2022, 2024, 2026], "active_through": 2026, "has_raised_funds": True,
                                             "principal_committees": [{"committee_id": "C00990001"}]},
                                            {"candidate_id": "S8CT00002", "name": "WHITLOCK, DANIEL", "office_full": "Senate", "state": "CT", "election_years": [2012], "active_through": 2012}]},
        "/totals/": {"results": [{"cycle": 2026, "coverage_end_date": "2026-09-30T00:00:00", "receipts": 771465.0, "disbursements": 476239.0, "last_cash_on_hand_end_period": 1530000.0,
                                  "individual_itemized_contributions": 221984.0, "individual_unitemized_contributions": 115693.0, "other_political_committee_contributions": 112000.0, "candidate_contribution": 0.0}]},
        "/by_employer/": {"results": [{"employer": "HARBOR SHIPWORKS", "total": 9000.0}, {"employer": "Harbor Shipworks, Inc.", "total": 5000.0}, {"employer": "RETIRED", "total": 90000.0},
                                      {"employer": "ELMFORD UNIVERSITY", "total": 7000.0}]}})
    text, sources = gov.answer({"source": "campaign_money", "query": "how much has Dana Whitlock raised"})
    assert text.startswith("CAMPAIGN MONEY: Dana Whitlock\nFrom the Federal Election Commission. Democratic Party candidate for House, CT district 05 (incumbent); elections: 2020, 2022, 2024, 2026.")
    assert "2025–2026 cycle (reports through 2026-09-30):\n    took in $771,465, paid out $476,239, cash on hand $1.53 million" in text
    assert "from people: $221,984 in gifts over $200 and $115,693 in smaller ones; from PACs and other committees: $112,000; from the candidate: $0" in text
    assert "Harbor Shipworks ($14,000); Elmford University ($7,000)" in text and "Retired" not in text                 # one employer written two ways is one; "retired" is not an employer
    assert "gifts from the people who work there, not from the firm" in text and "Others the FEC lists under a name like this: Daniel Whitlock (Senate, CT, 2012)." in text
    assert net.to("/candidates/search/")[0]["params"]["q"] == "Dana Whitlock" and sources == [{"url": "https://www.fec.gov/data/candidate/H0CT05001/", "title": "FEC: Dana Whitlock"}]


def test_what_one_person_gave_is_gathered_by_giver_with_the_caution(own_store, monkeypatch):
    gift = {"contributor_name": "ROE, JANE Q", "contributor_city": "ELMFORD", "contributor_state": "CT", "contributor_occupation": "ENGINEER", "contributor_employer": "HARBOR SHIPWORKS",
            "contribution_receipt_date": "2024-05-06T00:00:00", "contribution_receipt_amount": 250.0, "committee": {"name": "FRIENDS OF WHITLOCK"}}
    net = Net(monkeypatch, {"/schedules/schedule_a/": {"pagination": {"count": 3}, "results": [gift, {**gift, "contribution_receipt_date": "2026-09-09T00:00:00", "contribution_receipt_amount": 500.0},
                                                                                                {**gift, "contributor_name": "ROE, JANE", "contributor_city": "DAYTON", "contributor_state": "OH"}]}})
    text, _ = gov.answer({"source": "campaign_money", "query": "donations by Jane Roe", "state": "CT"})
    assert "CAMPAIGN GIFTS under the name: Jane Roe" in text and "[1] Jane Q Roe, Elmford CT — gave their work as Engineer at Harbor Shipworks\n    2 gifts, $750 in all, 2024-05-06 to 2026-09-09" in text
    assert "to: Friends Of Whitlock ($750)" in text and "[2] Jane Roe, Dayton OH" in text
    assert "A shared name is not the same person" in text and "may not be used to ask people for money or for any commercial purpose" in text
    assert net.asked[0]["params"]["contributor_name"] == "Roe Jane" and net.asked[0]["params"]["contributor_state"] == "CT" and net.asked[0]["params"]["is_individual"] == "true"
    assert money._DONOR.search("did Jane Roe donate to anybody").group("b") == "Jane Roe" and money._name("WHITLOCK, DANA") == "Dana Whitlock"
    with pytest.raises(Problem, match="as a first name and a surname"):
        gov.answer({"source": "campaign_money", "query": "donations by Cher"})


def test_federal_awards_to_a_recipient_then_by_what_they_were_for(own_store, monkeypatch):
    award = {"Award ID": "N0002417C2100", "Recipient Name": "HARBOR SHIPWORKS CORPORATION", "Award Amount": 35737749929.0, "Awarding Agency": "Department of Defense", "Start Date": "2017-02-14",
             "End Date": "2036-06-02", "Description": "SSN 802 LONG LEAD TIME MATERIAL", "generated_internal_id": "CONT_AWD_N0002417C2100_9700_-NONE-_-NONE-"}
    answers = [{"results": [], "page_metadata": {}}, {"results": [], "page_metadata": {}}, {"results": [award], "page_metadata": {"hasNext": True}}]
    net = Net(monkeypatch, {"usaspending.gov": lambda asked: answers.pop(0)})
    text, sources = gov.answer({"source": "spending", "query": "federal contracts to Harbor Shipworks"})
    assert [list(one["body"]["filters"])[2] for one in net.asked] == ["recipient_search_text", "recipient_search_text", "keywords"]        # contracts, grants, then by what it was for
    assert [one["body"]["filters"]["award_type_codes"][0] for one in net.asked] == ["A", "02", "A"] and net.asked[0]["headers"] == {} and net.asked[0]["body"]["filters"]["recipient_search_text"] == ["Harbor Shipworks"]
    assert "[1] Harbor Shipworks Corporation — $35.7 billion\n    Department of Defense · 2017-02-14 to 2036-06-02 · award N0002417C2100\n    for: SSN 802 LONG LEAD TIME MATERIAL" in text
    assert "that mention these words, the largest first (there are more)" in text and "its whole value over all its years" in text
    assert sources[0]["url"] == "https://www.usaspending.gov/award/CONT_AWD_N0002417C2100_9700_-NONE-_-NONE-"


# ── crime, the economy ─────────────────────────────────────────────────────

def _months(year, each, count=12):
    return {f"{month:02d}-{year}": each for month in range(1, count + 1)}


def test_crime_figures_for_a_town_beside_its_state_and_the_country(own_store, monkeypatch):
    monkeypatch.setattr(crime.time, "localtime", lambda *a: time.struct_time((2026, 11, 28, 0, 0, 0, 0, 0, 0)))
    agencies = {"ELM COUNTY": [{"ori": "CT0001500", "agency_name": "Elmford Police Department", "agency_type_name": "City", "counties": "ELM"},
                               {"ori": "CT0001599", "agency_name": "Elmford University Police", "agency_type_name": "University or College", "counties": "ELM"}]}
    figures = {"offenses": {"actuals": {"Elmford Police Department Offenses": {**_months(2025, 50), **_months(2026, 30, 10)}, "Elmford Police Department Clearances": _months(2025, 5)},
                            "rates": {"Elmford Police Department Offenses": {**_months(2025, 33.5), **_months(2026, 20.0, 10)}, "Connecticut Offenses": {**_months(2025, 10.0), **_months(2026, 8.0, 10)},
                                      "United States Offenses": {**_months(2025, 30.0), **_months(2026, 25.0, 10)}}}}
    net = Net(monkeypatch, {"/agency/byStateAbbr/CT": agencies, "/summarized/agency/CT0001500/": figures})
    text, _ = gov.answer({"source": "crime", "query": "how much crime is there in Elmford, CT"})
    assert text.startswith("CRIME REPORTED TO THE FBI: Elmford Police Department, Connecticut")                      # the town's own department, not the university's
    assert "Violent crime:\n    2025: 600 reported — 402 per 100,000 people · state 120 · country 360\n    2026: 300 reported (only 10 of 12 months reported so far) — 200 per 100,000 people · state 80 · country 250" in text
    assert "Property crime:" in text and "not every crime that happened" in text and "Give the year with each figure" in text
    asked = net.to("/summarized/agency/")[0]
    assert asked["url"].endswith("/summarized/agency/CT0001500/violent-crime") and asked["params"] == {"from": "01-2023", "to": "12-2026", "api_key": "DEMO_KEY"}
    gov.answer({"source": "crime", "query": "car thefts", "where": "Elmford, CT"})
    assert net.asked[-1]["url"].endswith("/summarized/agency/CT0001500/motor-vehicle-theft")
    with pytest.raises(Problem, match="No police agency in Connecticut that reports to the FBI has “Marrowby” in its name"):
        gov.answer({"source": "crime", "query": "crime in Marrowby, CT"})
    with pytest.raises(Problem, match="Say the town and its state") as told:
        gov.answer({"source": "crime", "query": "is my town safe"})
    assert told.value.reason == "refused" and crime.by_year({"03-2024": 2, "04-2024": 3, "bad": 9, "01-2025": None}) == {2024: (5.0, 2)}


def _series(code, points):
    return {"seriesID": code, "data": [{"year": year, "period": period, "value": value} for year, period, value in points]}


def test_prices_and_jobs_with_the_change_over_twelve_months(own_store, monkeypatch):
    monkeypatch.setattr(economy.time, "localtime", lambda *a: time.struct_time((2026, 11, 28, 0, 0, 0, 0, 0, 0)))
    answer = {"status": "REQUEST_SUCCEEDED", "Results": {"series": [
        _series("CUUR0000SA0", [("2026", "M10", "330.0"), ("2026", "M09", "329.0"), ("2025", "M09", "320.0"), ("2025", "M13", "318.0")]),      # October 2025 was never published
        _series("CUUR0000SETB01", [("2026", "M10", "110.0"), ("2025", "M10", "100.0")]),
        _series("LNS14000000", [("2026", "M10", "4.1"), ("2025", "M10", "4.4")]),
        _series("CES0000000001", [("2026", "M10", "159300"), ("2026", "M09", "159135"), ("2025", "M10", "158415")]),
        _series("CES0500000003", [("2026", "M10", "38.00"), ("2025", "M10", "36.85")])]}}
    net = Net(monkeypatch, {"api.bls.gov": answer})
    text, _ = gov.answer({"source": "economy", "query": "inflation and unemployment"})
    assert "Consumer prices, everything (the CPI): +3.1% since September 2025, thirteen months (the month a year back was never published), to October 2026" in text
    assert "Gasoline: +10.0% over twelve months, to October 2026" in text and "Unemployment rate: 4.1% in October 2026 (4.4% a year earlier)" in text
    assert "Jobs on payrolls: 159.3 million in October 2026, +165,000 on the month before, +885,000 over twelve months" in text
    assert "Average hourly earnings, private employers: $38.00 in October 2026 (+3.1% over twelve months; $36.85 a year earlier)" in text and "Give the month with every figure." in text
    assert len(net.asked) == 1 and net.asked[0]["body"]["startyear"] == "2024" and net.asked[0]["headers"] == {} and len(net.asked[0]["body"]["seriesid"]) == 8       # a whole topic in one question
    net.by_address["api.bls.gov"] = {"status": "REQUEST_NOT_PROCESSED", "message": ["daily threshold reached"]}
    _gov.forget()
    with pytest.raises(Problem, match="25 times a day") as told:
        gov.answer({"source": "economy", "query": "inflation"})
    assert told.value.reason == "busy"


def test_the_national_debt_with_a_year_earlier(own_store, monkeypatch):
    def treasury(asked):
        if "avg_interest_rates" in asked["url"]:
            return {"data": [{"security_desc": "Treasury Bills", "avg_interest_rate_amt": "4.014", "record_date": "2026-10-31"}, {"security_desc": "Treasury Notes", "avg_interest_rate_amt": "3.399", "record_date": "2026-10-31"}]}
        earlier = "filter" in asked["params"]
        return {"data": [{"record_date": "2025-11-25" if earlier else "2026-11-25", "tot_pub_debt_out_amt": "38400000000000" if earlier else "40800000000000",
                          "debt_held_public_amt": "33000000000000", "intragov_hold_amt": "7800000000000"}]}
    net = Net(monkeypatch, {"fiscaldata.treasury.gov": treasury})
    text, sources = gov.answer({"source": "economy", "query": "what is the national debt"})
    assert "The national debt on 2026-11-25: $40.8 trillion ($33 trillion held by the public, $7.8 trillion owed to the government's own funds)." in text
    assert "A year earlier (2025-11-25) it was $38.4 trillion: up $2.4 trillion." in text and "bills 4.01%, notes 3.40%" in text
    assert net.asked[1]["params"]["filter"] == "record_date:lte:2025-11-25" and sources[0]["title"] == "Treasury: debt to the penny" and not net.to("api.bls.gov")


# ── colleges, parks, NASA, calls ───────────────────────────────────────────

def test_a_colleges_cost_and_results(own_store, monkeypatch):
    school = {"id": 129020, "school.name": "Elmford University", "school.city": "Elmford", "school.state": "CT", "school.ownership": 1, "school.school_url": "elmford.example.edu", "latest.student.size": 19835,
              "latest.admissions.admission_rate.overall": 0.52, "latest.admissions.sat_scores.average.overall": 1348.0, "latest.cost.tuition.in_state": 21334, "latest.cost.tuition.out_of_state": 44002,
              "latest.cost.avg_net_price.overall": 24342, "latest.cost.attendance.academic_year": 40744, "latest.completion.rate_suppressed.overall": 0.83,
              "latest.student.retention_rate.four_year.full_time": 0.92, "latest.earnings.10_yrs_after_entry.median": 82098, "latest.aid.median_debt.completers.overall": 20313}
    other = {**school, "id": 5, "school.name": "Elmford University School of Law", "latest.student.size": 90000}
    net = Net(monkeypatch, {"collegescorecard": {"metadata": {"total": 2}, "results": [other, school]}})
    text, sources = gov.answer({"source": "colleges", "query": "how much does Elmford University cost"})
    assert "[1] Elmford University — Elmford, CT (public, 19,835 undergraduates)" in text                              # the one called exactly that, before the larger one that only contains it
    assert "Tuition and fees a year: $21,334 in state, $44,002 out of state · whole cost of a year with room and board: $40,744 · what families pay on average after grants: $24,342" in text
    assert "Admits 52% of those who apply · average SAT 1348 · 92% come back after the first year · 83% finish" in text and "earn $82,098 (the middle one)" in text
    assert "its own site: https://elmford.example.edu" in text and sources[0] == {"url": "https://collegescorecard.ed.gov/school/?129020", "title": "Elmford University"}
    assert net.asked[0]["params"]["school.name"] == "Elmford University" and net.asked[0]["params"]["api_key"] == "DEMO_KEY" and net.asked[0]["headers"] == {}
    assert colleges._share(None) == "not given" and colleges._dollars(None) == "not given"


def test_a_national_park_with_its_alerts_first_in_mind(own_store, monkeypatch):
    park = {"fullName": "Stony Ridge National Park", "parkCode": "strg", "states": "ME", "description": "Rocky headlands.", "url": "https://www.nps.gov/strg/index.htm",
            "entranceFees": [{"title": "Entrance - Private Vehicle", "cost": "35.00"}], "operatingHours": [{"description": "Open year-round."}], "weatherInfo": "Four seasons."}
    net = Net(monkeypatch, {"/alerts": {"data": [{"category": "Park Closure", "title": "Loop Trail Closed", "description": "Closed for repairs."}]},
                            "/campgrounds": {"data": [{"name": "Blackwoods Campground", "campsites": {"totalSites": "281"}, "reservationUrl": "https://www.recreation.gov/x"}]},
                            "/parks": {"data": [park, {"fullName": "Stony Ridge Trail", "states": "ME,NH", "url": "https://www.nps.gov/srtr/index.htm", "description": "A path."}]}})
    text, sources = gov.answer({"source": "parks", "query": "is Stony Ridge national park open"})
    assert text.startswith("NATIONAL PARK: Stony Ridge National Park") and "Entrance: Entrance - Private Vehicle $35.00." in text and "Open: Open year-round." in text
    assert "Alerts in effect now (1):\n    - Park Closure: Loop Trail Closed. Closed for repairs." in text and "- Blackwoods Campground: 281 sites · reserve at https://www.recreation.gov/x" in text
    assert "Give the alerts first when somebody plans to go" in text and net.to("/parks")[0]["params"]["q"] == "Stony Ridge" and net.to("/alerts")[0]["params"]["parkCode"] == "strg"
    text, _ = gov.answer({"source": "parks", "query": "national parks in Maine"})
    assert text.startswith("NATIONAL PARK SERVICE PLACES IN MAINE") and net.asked[-1]["params"]["stateCode"] == "ME" and "State parks are not in this list." in text


def test_asteroids_come_nearest_first_and_are_not_made_a_warning(own_store, monkeypatch):
    rock = lambda name, moons, watched=False: {"name": name, "is_potentially_hazardous_asteroid": watched, "estimated_diameter": {"meters": {"estimated_diameter_min": 10.4, "estimated_diameter_max": 23.2}},
                                               "close_approach_data": [{"close_approach_date_full": "2026-Dec-04 00:35", "miss_distance": {"lunar": str(moons), "kilometers": str(moons * 384400)},
                                                                        "relative_velocity": {"kilometers_per_second": "10.2"}}]}
    Net(monkeypatch, {"/neo/rest/v1/feed": {"near_earth_objects": {"2026-12-04": [rock("(2013 BW15)", 21.7), rock("217628 Lugh (1990 HA)", 27.5, True), rock("(2019 XF2)", 3.1), {"name": "broken"}]}}})
    text, _ = gov.answer({"source": "space", "query": "asteroids passing earth"})
    assert "3 pass in these days" in text and text.index("[1] 2019 XF2 — passes 2026-Dec-04 00:35 at 3.1 times the Moon's distance (1.19 million km)") < text.index("[2] 2013 BW15")
    assert "217628 Lugh (1990 HA) — passes" in text and "that is a class, not a warning: it will miss" in text and "None of these will hit" in text


def test_storms_from_the_sun_and_the_picture_of_the_day(own_store, monkeypatch):
    stumble = Problem("NASA is having trouble (it answered 500).", "offline", 500)
    pictures = [stumble, {"title": "A Made-up Nebula", "date": "2026-11-28", "explanation": "Gas and dust.", "url": "https://apod.example.gov/n.jpg", "media_type": "image"}]
    net = Net(monkeypatch, {"/DONKI/GST": [{"startTime": "2026-10-31T18:00Z", "allKpIndex": [{"kpIndex": 5.0}, {"kpIndex": 7.0}]}], "/DONKI/FLR": Problem("nothing", "refused", 404),
                            "/planetary/apod": lambda asked: pictures.pop(0)})
    text, _ = gov.answer({"source": "space", "query": "any chance of the northern lights"})
    assert "began 2026-10-31 18:00 UTC, strongest Kp 7 (strong: the northern lights reach the northern US)" in text and "Solar flares in the last 7 days: 0" in text
    assert "not a forecast" in text and net.asked[0]["params"]["api_key"] == "DEMO_KEY"
    slept = []
    monkeypatch.setattr(space.time, "sleep", slept.append)
    text, sources = gov.answer({"source": "space", "query": "astronomy picture of the day"})                      # it stumbles often and answers the second time
    assert slept == [1.5] and "NASA'S ASTRONOMY PICTURE OF THE DAY, 2026-11-28: A Made-up Nebula" in text and "The picture: https://apod.example.gov/n.jpg" in text
    assert sources[0]["url"] == "https://apod.nasa.gov/apod/ap261128.html"


def test_complaints_about_a_number_say_what_was_reported_and_never_who(own_store, monkeypatch):
    assert calls.number_in("who is calling from (203) 555-0142?") == "203-555-0142" and calls.number_in("+1 203.555.0142") == "203-555-0142" and calls.number_in("room 1234") == ""
    answers = {"count": [{"issue": "Robocalls", "n": "7"}, {"issue": "Unwanted Calls", "n": "2"}], "latest": [{"issue_date": "2026-10-05T00:00:00.000", "issue": "Robocalls", "method": "Wireless", "city": "ELMFORD", "state": "CT"}]}
    net = Net(monkeypatch, {"opendata.fcc.gov": lambda asked: answers["count"] if "$group" in asked["params"] else answers["latest"]})
    text, _ = gov.answer({"source": "phone", "query": "who keeps calling from 203-555-0142"})
    assert "CALLS FROM 203-555-0142" in text and "9 complaints name this number." in text and "What they were about: Robocalls (7); Unwanted Calls (2)." in text
    assert "- 2026-10-05 · Robocalls · Wireless · reported from Elmford CT" in text and "do not say who the caller is" in text and "callers fake the number they show" in text
    assert net.asked[0]["params"]["$where"] == "caller_id_number='203-555-0142' OR advertiser_business_phone_number='203-555-0142'" and net.asked[0]["headers"] == {}
    answers["count"] = []
    _gov.forget()
    text, _ = gov.answer({"source": "phone", "query": "203-555-0142"})
    assert "Nobody has complained to the FCC" in text and "That does not make the number safe" in text and "do not guess who the caller is" in text
    with pytest.raises(Problem, match="ten-digit telephone number"):
        calls.answer("who called me", {})


# ── food facts ─────────────────────────────────────────────────────────────

def _food(description, kind, energy, protein, **more):
    return {"fdcId": more.pop("fdcId", 1), "description": description, "dataType": kind, **more,
            "foodNutrients": [{"nutrientNumber": "208", "value": energy}, {"nutrientNumber": "203", "value": protein}, {"nutrientNumber": "307", "value": 47.0}]}


def test_amounts_are_read_and_weighed_here():
    assert foods.amount_in("6 oz") == (6.0, "oz") and foods.amount_in("1.5 cups") == (1.5, "cups") and foods.amount_in("200g") == (200.0, "g")
    assert foods.amount_in("a medium") == (1.0, "medium") and foods.amount_in("1/2 cup") == (0.5, "cup") and foods.amount_in("1 1/2 cups") == (1.5, "cups") and foods.amount_in("some") == (0.0, "")
    served = [("1 cup, chopped", 140.0), ("1 large", 50.0), ("2 slices", 56.0)]
    assert foods.grams_for(6, "oz", served)[0] == pytest.approx(170.097) and foods.grams_for(2, "kg", [])[0] == 2000.0
    assert foods.grams_for(1.5, "cups", served) == (210.0, "the USDA weighs 1 cup, chopped at 140 g") and foods.grams_for(3, "slices", served)[0] == 84.0
    assert foods.grams_for(2, "", served) == (280.0, "taking one as 1 cup, chopped (140 g)") and foods.grams_for(1, "bucket", served) == (0.0, "") and foods.grams_for(0, "g", served) == (0.0, "")


def test_the_food_a_person_means_comes_first():
    found = [_food("Chicken breast tenders, breaded, cooked, microwaved", "SR Legacy", 250, 16), _food("Chicken, broilers or fryers, breast, skinless, boneless, meat only, cooked, braised", "Foundation", 166, 32.1),
             _food("Chicken breast, NS as to cooking method, skin eaten", "Survey (FNDDS)", 200, 28), _food("Turkey breast, cooked", "Foundation", 150, 30)]
    assert [one["description"][:24] for one in foods.best(found, "chicken breast cooked")][:2] == ["Chicken, broilers or fry", "Chicken breast tenders, "]
    twice = {"foodNutrients": [{"nutrientNumber": "208", "value": 359}, {"nutrientNumber": "208", "value": 117}, {"nutrient": {"number": "203"}, "amount": 12.8}]}
    assert foods._figures(twice) == {"208": 359.0, "203": 12.8}                              # a label with several preparations lists the food as sold first
    assert foods._figures({"foodNutrients": [{"nutrientNumber": "957", "value": 160}]})["208"] == 160.0


def test_food_facts_for_an_amount_do_the_arithmetic(own_store, monkeypatch):
    net = Net(monkeypatch, {"/foods/search": {"foods": [_food("Chicken, broilers or fryers, breast, skinless, boneless, meat only, cooked, braised", "Foundation", 166, 32.1, fdcId=331960),
                                                        _food("Chicken breast tenders, breaded, uncooked", "SR Legacy", 263, 14.7)]},
                            "/food/331960": {"foodPortions": [{"amount": 1.0, "modifier": "piece", "gramWeight": 174.0, "measureUnit": {"name": "undetermined"}},
                                                              {"portionDescription": "1 RACC", "gramWeight": 114.0}]}})
    found = tool("food_facts", {"food": "how many calories in chicken breast, cooked", "amount": "6 oz"})
    text = found["output"]
    assert text.startswith("FOOD FACTS: Chicken, broilers or fryers, breast, skinless, boneless, meat only, cooked, braised\nFrom the USDA's FoodData Central (Foundation table). Per 100 g, and for 6 oz = 170 g:")
    assert "    Calories: 166 kcal  →  282 kcal" in text and "    Protein: 32.1 g  →  54.6 g" in text and "    Sodium: 47.0 mg  →  79.9 mg" in text
    assert "Its usual servings: 1 piece = 174 g; the FDA's reference serving = 114 g." in text and "Other entries for these words" in text and "Chicken breast tenders, breaded, uncooked" in text
    assert "name the entry they are for" in text and '"url": "https://fdc.nal.usda.gov/food-details/331960/nutrients"' in text
    assert net.asked[0]["body"] == {"query": "chicken breast, cooked", "pageSize": 25, "dataType": ["Foundation", "SR Legacy", "Survey (FNDDS)"]} and net.asked[0]["headers"] == {"X-Api-Key": "DEMO_KEY"}
    text, _ = foods.answer({"food": "6 oz chicken breast"})                                   # the amount given as part of the food
    assert "for 6 oz = 170 g" in text
    text, _ = foods.answer({"food": "chicken breast", "amount": "3 buckets"})
    assert "The amount “3 buckets” could not be turned into grams for this food: its servings are 1 piece = 174 g" in text and "→" not in text


def test_a_packaged_food_is_read_from_its_label(own_store, monkeypatch):
    net = Net(monkeypatch, {"/foods/search": lambda asked: {"foods": [_food("Oat Rings Cereal", "Branded", 359, 12.8, fdcId=77, brandOwner="EXAMPLE MILLS", servingSize=28.0, servingSizeUnit="GRM",
                                                                             householdServingFullText="1 cup (28g)")] if asked["body"]["dataType"] == ["Branded"] else []}})
    text, sources = foods.answer({"food": "Oat Rings"})                                       # nothing plain is called that: the labels are asked next
    assert [one["body"]["dataType"][0] for one in net.asked] == ["Foundation", "Branded"]
    assert "FOOD FACTS: Oat Rings Cereal (Example Mills)" in text and "(the label its maker filed). Per 100 g, and for a serving = 28 g (its usual serving, 1 cup (28g) (28 g)):" in text
    assert "    Calories: 359 kcal  →  101 kcal" in text and sources[0]["title"] == "USDA: Oat Rings Cereal (Example Mills)"
    net.by_address["/foods/search"] = {"foods": []}
    _gov.forget()
    found = tool("food_facts", {"food": "glorp"})
    assert found["exit_code"] == 0 and "have nothing called “glorp”" in found["output"] and "do not make up a result" in found["output"]


# ── recalls ────────────────────────────────────────────────────────────────

def test_reading_a_vehicle_out_of_what_was_said():
    assert recalls.vehicle_in("2019 Honda Civic") == ("2019", "honda", "civic") and recalls.vehicle_in("is there a recall on my chevy silverado 2021") == ("2021", "chevrolet", "silverado")
    assert recalls.vehicle_in("2020 Land Rover Range Rover Sport") == ("2020", "land rover", "range rover sport") and recalls.vehicle_in("Honda Civic") is None
    assert recalls.vehicle_in("2019 stroller") is None and recalls.vehicle_in("2019 Honda") is None
    assert recalls._kinds({"kind": "food"}, "x") == ["food"] and recalls._kinds({}, "romaine lettuce") == ["food", "product"] and recalls._kinds({}, "metformin 500 mg tablets") == ["drug"]
    assert recalls._kinds({}, "CPAP machine") == ["device", "product"] and recalls._kinds({}, "Graco stroller") == ["product", "food", "drug"]


def test_a_vehicles_recalls_with_the_warning_first(own_store, monkeypatch):
    net = Net(monkeypatch, {"api.nhtsa.gov": {"Count": 2, "results": [
        {"NHTSACampaignNumber": "20V314000", "ReportReceivedDate": "28/05/2020", "Component": "FUEL SYSTEM, GASOLINE:DELIVERY:FUEL PUMP", "Summary": "The fuel pump may fail.",
         "Consequence": "The engine can stall.", "Remedy": "Dealers will replace the pump, free of charge.", "parkIt": False, "parkOutSide": False},
        {"NHTSACampaignNumber": "26V332000", "ReportReceivedDate": "22/05/2026", "Component": "ELECTRICAL SYSTEM:BATTERY", "Summary": "The battery may overheat.",
         "Consequence": "A fire.", "Remedy": "Dealers will replace it.", "parkIt": False, "parkOutSide": True}]}})
    found = tool("recall_check", {"what": "is there a recall on my 2019 Honda Civic"})
    text = found["output"]
    assert text.startswith("RECALLS: 2019 Honda Civic\nFrom NHTSA, the highway safety agency: 2 safety recalls cover this model and year, the latest first:")
    assert text.index("recall 26V332000, 2026-05-22 — PARK IT OUTSIDE, away from buildings") < text.index("recall 20V314000, 2020-05-28")
    assert "The fix (free at a dealer): Dealers will replace the pump, free of charge." in text and "is checked by its VIN at nhtsa.gov/recalls" in text
    assert net.asked[0]["params"] == {"make": "honda", "model": "civic", "modelYear": "2019"} and net.asked[0]["headers"] == {}
    assert '"url": "https://www.nhtsa.gov/recalls?nhtsaId=26V332000"' in text
    net.by_address["api.nhtsa.gov"] = {"Count": 0, "results": []}
    _gov.forget()
    found = tool("recall_check", {"what": "2019 Honda Civic"})
    assert found["exit_code"] == 0 and "NHTSA lists no safety recall for a 2019 Honda Civic." in found["output"]
    assert tool("recall_check", {"what": "my car", "kind": "vehicle"})["error"].startswith("recall_check: A vehicle is looked up by its year, make and model")


def test_products_food_and_medicines_each_from_their_own_register(own_store, monkeypatch):
    store.save("datagov", {"api_key": KEY})
    product = {"RecallID": 10880, "RecallDate": "2026-07-23T00:00:00", "Title": "Example Co. Recalls Strollers Due to Fall Hazard", "Description": "Strollers.", "URL": "https://www.cpsc.gov/Recalls/2026/example",
               "Products": [{"Name": "Stroller", "NumberOfUnits": "About 1,200"}], "Hazards": [{"Name": "The frame can collapse."}], "Remedies": [{"Name": "Stop using it and ask for a refund."}]}
    food = {"meta": {"results": {"total": 606}}, "results": [{"recall_initiation_date": "20260817", "product_description": "PEANUT BUTTER COOKIE 3.5 oz", "recalling_firm": "Example Bakery, LLC",
                                                               "reason_for_recall": "Undeclared peanuts.", "classification": "Class I", "status": "Ongoing", "distribution_pattern": "CT, NY"}]}
    net = Net(monkeypatch, {"saferproducts.gov": [product], "/food/enforcement": food, "/drug/enforcement": Problem("No matches found!", "refused", 404)})
    text, sources = recalls.answer({"what": "any recalls on peanut butter strollers"})                  # nothing says which kind: the registers that could fit are all asked
    assert "Things for the house (Consumer Product Safety Commission), 1 in the last six years" in text and "  - 2026-07-23: Example Co. Recalls Strollers Due to Fall Hazard" in text
    assert "Danger: The frame can collapse. What to do: Stop using it and ask for a refund. (About 1,200 sold)" in text
    assert "Food (Food and Drug Administration), 606 on record that name these words, the latest 1:" in text and "  - 2026-08-17: PEANUT BUTTER COOKIE 3.5 oz" in text
    assert "by Example Bakery, LLC · why: Undeclared peanuts. · Class I (the most serious class: it could cause serious harm or death) · the recall is ongoing · sold: CT, NY" in text
    assert "Medicines" not in text and "do not say their own item is or is not affected" in text and KEY not in text
    asked = net.to("/food/enforcement")[0]
    assert asked["params"]["search"] == '(product_description:"peanut butter strollers" OR recalling_firm:"peanut butter strollers")' and asked["params"]["api_key"] == KEY and asked["headers"] == {}
    assert len(net.to("saferproducts.gov")) == 2 and {one["params"].get("RecallTitle") or one["params"].get("ProductName") for one in net.to("saferproducts.gov")} == {"peanut butter strollers"}
    assert {"url": "https://www.cpsc.gov/Recalls/2026/example", "title": "Example Co. Recalls Strollers Due to Fall Hazard"} in sources and sources[0]["title"] == "FDA recalls: food"
    assert text.index("Food (Food and Drug Administration)") < text.index("Things for the house")              # the words name a food: its register is asked first
    net.by_address.update({"saferproducts.gov": [], "/food/enforcement": Problem("No matches found!", "refused", 404)})
    _gov.forget()
    with pytest.raises(Problem, match="No recall naming “glorp” was found") as told:
        recalls.answer({"what": "glorp"})
    assert told.value.reason == "nothing" and "fsis.usda.gov/recalls" in str(told.value)


# ── the tools as the assistant meets them ──────────────────────────────────

def test_a_service_that_cannot_answer_tells_the_assistant_what_to_do_instead(own_store, monkeypatch):
    Net(monkeypatch, {"": Problem("The service could not be reached.", "offline")})
    assert "do not state from memory that anybody was sued, charged or convicted" in tool("court_records", {"query": "Northbrook Dental", "kind": "opinions"})["error"]
    assert "must be marked as from memory and possibly out of date" in tool("gov_data", {"source": "economy", "query": "inflation"})["error"]
    assert "marked as approximate and from memory" in tool("food_facts", {"food": "avocado"})["error"]
    found = tool("recall_check", {"what": "2019 Honda Civic"})
    assert found["exit_code"] == 1 and "nhtsa.gov/recalls (vehicles), cpsc.gov/recalls (products) and fda.gov/recalls" in found["error"] and "Do not answer about a recall from memory." in found["error"]
    assert tool("gov_data", {"query": "tell me something"})["error"].startswith("gov_data: Say which record to ask")


@pytest.mark.parametrize("said, name", [
    ("has Northbrook Dental ever been sued", "court_records"), ("did my landlord file for bankruptcy", "court_records"), ("what did the supreme court decide in Roe v. Doe", "court_records"),
    ("who are my senators", "gov_data"), ("what's the status of HR 2670", "gov_data"), ("any new executive orders", "gov_data"), ("how much has Whitlock raised for her campaign", "gov_data"),
    ("what's the crime rate in Elmford", "gov_data"), ("what is inflation right now", "gov_data"), ("price of eggs these days", "gov_data"), ("how much is tuition at Elmford University", "gov_data"),
    ("is Stony Ridge national park open", "gov_data"), ("any asteroids passing earth this week", "gov_data"), ("who keeps calling from 203-555-0142", "gov_data"),
    ("how many calories in an avocado", "food_facts"), ("how much protein is in 6 oz of salmon", "food_facts"), ("nutrition facts for oat rings", "food_facts"),
    ("is there a recall on my 2019 Honda Civic", "recall_check"), ("has the Graco stroller been recalled", "recall_check"), ("any recalls on romaine lettuce", "recall_check"),
])
def test_a_first_message_that_asks_for_one_gets_its_tool(own_store, said, name):
    from src.agent_tools import lookup_tools
    from src.tool_index import ToolIndex
    assert name in lookup_tools.wanted(said)
    reached = set()
    for words, tools in ToolIndex._KEYWORD_HINTS.items():
        if any(re.search(rf"\b{re.escape(word)}\b", said.lower()) for word in words):
            reached |= tools
    assert name in reached


@pytest.mark.parametrize("said", [
    "do you recall what I told you yesterday", "I can't recall the name of that movie", "remind me to pay my bills on Friday", "the customer service representative was rude",
    "what college did the mayor go to", "write a poem about the senate of ancient Rome", "open the settings", "how many days until Friday", "my phone number is 203-555-0142, save it",
    "what's happening with my code", "protein folding explained simply", "park the car in the garage", "how do I cook rice", "is it safe to take ibuprofen with food",
])
def test_an_ordinary_message_does_not_drag_them_in(own_store, said):
    from src.agent_tools import lookup_tools
    from src.tool_index import ToolIndex
    reached = set()
    for words, tools in ToolIndex._KEYWORD_HINTS.items():
        if any(re.search(rf"\b{re.escape(word)}\b", said.lower()) for word in words):
            reached |= tools
    assert not lookup_tools.wanted(said) & set(NEW) and not reached & set(NEW)


def test_the_try_buttons(own_store, monkeypatch):
    net = Net(monkeypatch, {"/law/": {"bills": [{"type": "HR", "number": "1", "title": "An Act", "latestAction": {}}]}, "courtlistener.com": OPINIONS})
    worked, said = checks.try_it("datagov")
    assert worked and said.startswith("The government's data services answered on the shared public key: about 30 look-ups an hour")
    store.save("datagov", {"api_key": KEY})
    assert checks.try_it("datagov") == (True, "The government's data services answered with your key: about 1,000 look-ups an hour.")
    assert checks.try_it("courts") == (False, "Type in the CourtListener API token first.")
    store.save("courts", {"api_key": TOKEN})
    assert checks.try_it("courts") == (True, "CourtListener answered. Court cases and opinions are ready (a free account may ask five questions a minute).")
    assert KEY not in json.dumps(store.overview()) and TOKEN not in json.dumps(store.overview())


def test_words_the_assistant_adds_beside_a_name_do_not_lose_the_case(own_store, monkeypatch):
    assert courts.name_only("Jane Roe Elmford bankruptcy") == ("Jane Roe Elmford", "") and courts.name_only("lawsuits against Northbrook Dental") == ("Northbrook Dental", "")
    assert courts.name_only("Jane Roe Connecticut") == ("Jane Roe", "CT") and courts.name_only("Roe v. Doe") == ("Roe v. Doe", "") and courts.name_only("3:21-cv-00412") == ("3:21-cv-00412", "")
    assert courts.name_only("criminal case") == ("criminal case", "")                             # nothing would be left: asked as it stands
    store.save("courts", {"api_key": TOKEN})
    net = Net(monkeypatch, {"courtlistener.com": lambda asked: DOCKETS if 'party:("Jane Roe"~2)' in asked["params"]["q"] else {"count": 0, "results": []}})
    text, _ = courts.answer({"query": "Jane Roe Elmford bankruptcy", "court": "CT"})
    assert [one["params"]["q"].split(" OR ")[0] for one in net.asked] == ['(party:("Jane Roe Elmford"~2)', '(party:("Jane Roe"~2)']      # the town stands in no party's name: the name alone is asked
    assert text.startswith("COURT CASES for: Jane Roe\n") and "(Asked as “Jane Roe”: the dockets are searched by a party's name, and nothing can be said from them about a town.)" in text
    net.asked.clear()
    with pytest.raises(Problem, match="lists “Northbrook Dental” as a party or in a case's name in the federal courts of Connecticut"):
        courts.answer({"query": "Northbrook Dental Connecticut lawsuit"})                          # the state beside the name becomes the courts that are asked
    assert net.asked[0]["params"]["q"].endswith("ctcb)") and 'party:("Northbrook Dental"~2)' in net.asked[0]["params"]["q"]


def test_a_congress_named_by_its_number_is_the_one_asked(own_store, monkeypatch):
    monkeypatch.setattr(congress, "current", lambda: 119)
    net = Net(monkeypatch, {"/summaries": {"summaries": []}, "/bill/118/hr/6060": BILL, "/law/119": {"bills": [{"type": "HR", "number": "1", "title": "An Act", "latestAction": {"actionDate": "2026-11-23"}, "laws": []}]}})
    for args in ({"source": "congress", "query": "HR 6060", "where": "118th"}, {"source": "congress", "query": "HR 6060 in the 118th Congress"}, {"source": "congress", "query": "HR 6060", "congress": 118}):
        _gov.forget()
        net.asked.clear()
        text, _ = gov.answer(args)
        assert net.asked[0]["url"].endswith("/bill/118/hr/6060") and "this is the 118th (2023–2024)" in text, args      # wherever the model put it
    for said in ("bills passed this week", "did congress pass anything lately", "what has congress passed"):
        assert gov.answer({"source": "congress", "query": said})[0].startswith("NEW LAWS of the 119th Congress"), said
