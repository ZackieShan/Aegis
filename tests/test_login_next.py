"""Sign-in sends a person on to the page they were opening, and nowhere else.

Somebody not signed in who opens a page of this app is sent to /login?next=<that path> (app.py, _login_url);
after signing in, static/login.html follows it (afterSignIn). Both ends accept only a plain path of this site.
The two pieces are lifted out of their files and run on their own: the server half as Python, the page half
in node.
"""

import json
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

_REPO = Path(__file__).resolve().parent.parent


def _login_url():
    """app.py's _login_url with the two patterns it uses, lifted out of the auth block."""
    source = (_REPO / "app.py").read_text(encoding="utf-8")
    start = source.index("    _SAFE_NEXT_PATH = ")
    end = source.index("\n\n", source.index("    def _login_url(request)", start))
    block = "\n".join(line[4:] if line.startswith("    ") else line for line in source[start:end].splitlines())
    space = {"_re": re}
    exec(block, space)
    return space["_login_url"]


def _request(path, query="", method="GET"):
    return SimpleNamespace(method=method, url=SimpleNamespace(path=path, query=query))


def test_the_server_says_where_the_person_was_going():
    login_url = _login_url()
    assert login_url(_request("/almanac")) == "/login?next=%2Falmanac"
    assert login_url(_request("/read", "book=wikipedia_en&page=A%2FB")) == "/login?next=%2Fread%3Fbook%3Dwikipedia_en%26page%3DA%252FB"
    assert login_url(_request("/almanac", "convert=5 ft")) == "/login?next=%2Falmanac"            # an odd query is dropped, the page kept
    # The front page and the sign-in page itself need no telling; nothing but a GET for a page is remembered
    assert login_url(_request("/")) == "/login" and login_url(_request("/login")) == "/login"
    assert login_url(_request("/almanac", method="POST")) == "/login"
    # A path that could be read as another host never becomes a next
    for path in ("//evil.example/x", "/\\evil.example", "/a b", "/x;y", "/é"):
        assert login_url(_request(path)) == "/login", path
    served = (_REPO / "app.py").read_text(encoding="utf-8")
    assert "return RedirectResponse(url=_login_url(request), status_code=302)" in served


@pytest.mark.skipif(not shutil.which("node"), reason="node not on PATH")
def test_the_sign_in_page_follows_only_a_path_of_this_site():
    page = (_REPO / "static" / "login.html").read_text(encoding="utf-8")
    start = page.index("  function afterSignIn() {")
    helper = page[start:page.index("\n  }\n", start) + 5]
    assert page.count("window.location.replace(afterSignIn());") == 2 and "window.location.replace('/')" not in page
    cases = [
        ("?next=%2Falmanac", "", "/almanac"),
        ("?next=%2Falmanac", "#sun", "/almanac#sun"),                 # the browser carried the tab here itself
        ("?next=%2Falmanac%23moon", "#sun", "/almanac#moon"),          # a tab named in next wins
        ("?next=%2Fread%3Fbook%3Dx%26page%3D2", "", "/read?book=x&page=2"),
        ("", "", "/"),
        ("?next=", "#x", "/"),
        ("?next=%2F%2Fevil.example%2Fx", "", "/"),                        # another host
        ("?next=https%3A%2F%2Fevil.example%2F", "", "/"),
        ("?next=%2F%5Cevil.example", "", "/"),                            # a backslash reads as a slash in a browser
        ("?next=javascript%3Aalert(1)", "", "/"),
        ("?next=%2Flogin", "", "/"),
        ("?next=%2Flogin%3Fnext%3D%2Flogin", "", "/"),
        ("?next=%2Falmanac", "#\"><script>", "/almanac"),                # an odd fragment is left behind
        ("?next=%2Falmanac%20x", "", "/"),
    ]
    script = "const cases = %s;\nconst out = [];\nfor (const [search, hash] of cases) {\n  const window = { location: { search, hash } };\n%s\n  out.push(afterSignIn());\n}\nconsole.log(JSON.stringify(out));\n" % (
        json.dumps([[c[0], c[1]] for c in cases]), helper)
    proc = subprocess.run(["node", "--input-type=module"], input=script, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert proc.returncode == 0, proc.stderr
    got = json.loads(proc.stdout.strip())
    assert got == [c[2] for c in cases], list(zip([c[0] + c[1] for c in cases], got))
