"""The OSINT toolbox's local programs (mcp_servers/osint_local.py).

What must hold, with no network and none of the programs run:
  * the scanner takes only private, tailnet and loopback addresses, and no range larger than 4,096;
  * a username, email, domain or web address that is not one is refused before any program starts
    (so nothing that looks like an option reaches a command line);
  * a file outside the upload, workspace and data-drive folders is not examined;
  * a program that is not installed is reported as such, with what to install;
  * every local tool is offered by the toolbox and has a handler.
"""
import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "mcp_servers"))
import osint_local as local  # noqa: E402


def run(coro):
    return asyncio.run(coro)


def test_only_your_own_network_is_scanned():
    for mine in ("192.168.1.0/24", "192.168.1.20", "10.0.0.5", "172.16.4.0/22", "100.101.102.103", "127.0.0.1", "fd00::1"):
        assert local.own_network(mine), mine
    for not_mine in ("8.8.8.8", "1.1.1.0/24", "example.com", "192.168.0.0/16", "10.0.0.0/8", "0.0.0.0/0", "172.32.0.1", "100.128.0.1", "", "192.168.1.1; rm -rf /"):
        assert local.own_network(not_mine) is None, not_mine
    assert local.own_network("192.168.1.7/24") == "192.168.1.0/24" and local.own_network("10.1.2.3") == "10.1.2.3"
    assert "only your own networks" in run(local.network_scan("8.8.8.8"))


def test_what_is_not_a_name_never_reaches_a_command_line(monkeypatch):
    started = []
    monkeypatch.setattr(local, "_run", lambda *a, **k: started.append(a) or (_ for _ in ()).throw(AssertionError("a program was started")))
    for answer in (run(local.username_deep("--help")), run(local.username_deep("a b")), run(local.username_deep("")), run(local.email_accounts("-x@y")),
                   run(local.email_accounts("not an email")), run(local.lookalike_domains("--registered")), run(local.lookalike_domains("nodots")),
                   run(local.tls("-h")), run(local.tls("example.com", 70000)), run(local.route("$(id)")), run(local.media_info("--exec id")),
                   run(local.media_info("file:///etc/passwd")), run(local.wayback("two words")), run(local.archive_page("example.com")), run(local.archive_page("--help"))):
        assert answer.startswith(("Give ", "The port")), answer
    assert started == []


def test_only_uploaded_and_data_drive_files_are_examined(tmp_path, monkeypatch):
    assert "Only uploaded files" in run(local.file_metadata("/etc/hostname"))
    assert "not there" in run(local.file_metadata(str(tmp_path / "missing.jpg")))
    inside = tmp_path / "photo.jpg"
    inside.write_bytes(b"x")
    monkeypatch.setattr(local, "_find", lambda program: None)
    assert "exiftool is not installed" in run(local.file_metadata(str(inside)))        # allowed (a temp folder) — and says what is missing


def test_a_missing_program_is_said_to_be_missing(monkeypatch):
    monkeypatch.setattr(local, "_find", lambda program: None)
    assert "maigret is not installed" in run(local.username_deep("someone")) and "uv tool install maigret" in run(local.username_deep("someone"))
    assert "holehe is not installed" in run(local.email_accounts("a@example.com"))
    assert "nmap is not installed" in run(local.network_scan("192.168.1.1"))
    assert not any(local.installed().values())


def test_results_are_read_from_the_programs_output(monkeypatch):
    monkeypatch.setattr(local, "_find", lambda program: "/bin/true")

    async def fake(args, timeout, cwd=None):
        if "--top-sites" in args:
            return 0, "[*] Checking\n[+] GitHub: https://github.com/someone\n[-] Reddit: Not found\n[+] Keybase: https://keybase.io/someone\n"
        if "--only-used" in args:
            return 0, "[+] github.com\n[x] twitter.com\n[+] Email used, [-] Email not used\n"
        return 0, "Host: 192.168.1.1 ()\tStatus: Up\nHost: 192.168.1.9 ()\tStatus: Up\n"

    monkeypatch.setattr(local, "_run", fake)
    users = run(local.username_deep("someone", 100))
    assert "exists on 2 of the 100 sites" in users and "- GitHub: https://github.com/someone" in users and "Reddit" not in users and "not proof" in users
    mail = run(local.email_accounts("a@example.com"))
    assert "(1):\n- github.com" in mail and "1 services refused" in mail and "nothing was sent" in mail
    assert run(local.network_scan("192.168.1.0/24")).startswith("Devices answering on 192.168.1.0/24 (2):")


def test_the_toolbox_offers_every_local_tool():
    pytest.importorskip("mcp")
    import osint_server

    offered = {tool.name for tool in asyncio.run(osint_server.list_tools())}
    for name, about, props, required, handler in local.SPECS:
        assert name in offered and name in osint_server._DISPATCH and set(required) <= set(props) and len(about) > 40
    assert len(local.SPECS) == 10 and {"osint_whois", "osint_username"} <= offered
