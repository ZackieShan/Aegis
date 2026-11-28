"""Local command-line tools behind the OSINT toolbox.

``osint_server`` asks public web services; this module runs programs installed on this
server and reads their output: Maigret (usernames, thousands of sites), Holehe (which
services know an email), dnstwist (look-alike domains), ExifTool (file metadata), sslscan
(a host's certificate and TLS), nmap (what is on YOUR OWN network — private addresses only),
traceroute, yt-dlp (what a video page says about itself) and the Wayback Machine's index.

Each program is optional: a missing one answers "not installed" with what to install. Every
argument is checked and passed as a list — nothing here goes through a shell. The Python
tools live on the data drive (``$AEGIS_TOOLS_BIN``, default ``/data/tools/bin``).
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import List, Optional, Tuple

TOOLS_BIN = os.environ.get("AEGIS_TOOLS_BIN", "/data/tools/bin")
_DOMAIN_RE = re.compile(r"^(?=.{1,253}$)(?!-)[A-Za-z0-9-]{1,63}(?<!-)(\.[A-Za-z0-9-]{1,63})+$")
_USER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,}$")
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
# The networks that are yours to scan: private ranges, the tailnet, this machine.
_OWN = [ipaddress.ip_network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16",
                                              "fc00::/7", "fe80::/10", "::1/128")]


def _find(program: str) -> Optional[str]:
    local = os.path.join(TOOLS_BIN, program)
    return local if os.access(local, os.X_OK) else shutil.which(program)


def _missing(program: str, how: str) -> str:
    return f"{program} is not installed on this server ({how})."


async def _run(args: List[str], timeout: float, cwd: Optional[str] = None) -> Tuple[int, str]:
    process = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, stdin=asyncio.subprocess.DEVNULL,
                                                   cwd=cwd, env={**os.environ, "NO_COLOR": "1", "TERM": "dumb", "PYTHONWARNINGS": "ignore"})
    try:
        out, _ = await asyncio.wait_for(process.communicate(), timeout)
    except asyncio.TimeoutError:
        process.kill()
        out, _ = await process.communicate()
        return 124, _ANSI.sub("", out.decode("utf-8", "replace"))
    return process.returncode or 0, _ANSI.sub("", out.decode("utf-8", "replace"))


def _host(value: str) -> str:
    value = re.sub(r"^[a-zA-Z]+://", "", (value or "").strip()).split("/")[0].split("?")[0].split("@")[-1]
    return value.strip().lower()


# ── people ───────────────────────────────────────────────────────────────────

async def username_deep(username: str, sites: int = 500) -> str:
    name = (username or "").strip().lstrip("@")
    if not _USER_RE.match(name):
        return "Give one username: letters, digits, dot, dash or underscore."
    program = _find("maigret")
    if not program:
        return _missing("maigret", "uv tool install maigret")
    sites = max(50, min(int(sites or 500), 3000))
    with tempfile.TemporaryDirectory() as work:
        code, out = await _run([program, name, "--top-sites", str(sites), "--timeout", "8", "--no-color", "--no-progressbar", "--no-recursion",
                                "-fo", work], timeout=240, cwd=work)
    found = []
    for line in out.splitlines():
        hit = re.match(r"\s*\[\+\]\s*([^:]+):\s*(https?://\S+)", line)
        if hit:
            found.append((hit.group(1).strip(), hit.group(2).strip()))
    if not found:
        return f"No public profile for “{name}” on the {sites} best-known sites checked" + (" (the search timed out part-way)." if code == 124 else ".")
    lines = [f"Username “{name}”: a profile with that exact name exists on {len(found)} of the {sites} sites checked"
             + (" (timed out part-way; there may be more)" if code == 124 else "") + ":"]
    lines += [f"- {site}: {url}" for site, url in found[:120]]
    lines.append("The same username on two sites is not proof of the same person — confirm with a photo, a bio or linked accounts.")
    return "\n".join(lines)


async def email_accounts(email: str) -> str:
    address = (email or "").strip()
    if not _EMAIL_RE.match(address):
        return "Give one email address."
    program = _find("holehe")
    if not program:
        return _missing("holehe", "uv tool install holehe")
    code, out = await _run([program, address, "--only-used", "--no-color", "--no-clear", "-NP"], timeout=180)
    used = [line.split("]", 1)[1].strip() for line in out.splitlines() if line.strip().startswith("[+]") and "Email used" not in line]
    limited = len([line for line in out.splitlines() if line.strip().startswith("[x]")])
    if not used:
        return f"No service among those checked reports an account for {address}" + (" (the check timed out)." if code == 124 else ".")
    return (f"Services that report an account registered to {address} ({len(used)}):\n" + "\n".join(f"- {site}" for site in used)
            + (f"\n{limited} services refused to answer (rate limits)." if limited else "")
            + "\nThis comes from each site's sign-up or password-reset form saying the address is taken; nothing was sent to the address.")


# ── domains and hosts ────────────────────────────────────────────────────────

async def lookalike_domains(domain: str) -> str:
    host = _host(domain)
    if not _DOMAIN_RE.match(host):
        return "Give a domain, e.g. example.com."
    program = _find("dnstwist")
    if not program:
        return _missing("dnstwist", "uv tool install dnstwist")
    code, out = await _run([program, "--registered", "--format", "json", "--threads", "40", host], timeout=240)
    try:
        rows = json.loads(out[out.index("["):])
    except (ValueError, json.JSONDecodeError):
        return "The look-alike search gave no readable result" + (" (it timed out)." if code == 124 else ".")
    others = [row for row in rows if row.get("fuzzer") not in ("*original", "original") and row.get("domain") != host]
    if not others:
        return f"No registered look-alike of {host} was found."
    lines = [f"Registered domains that look like {host} ({len(others)}):"]
    for row in others[:80]:
        where = ", ".join((row.get("dns_a") or [])[:2])
        mail = " — receives mail" if row.get("dns_mx") else ""
        lines.append(f"- {row.get('domain')} ({row.get('fuzzer')}): {where or 'no address'}{mail}")
    lines.append("Registered is not the same as malicious: many are parked, defensive or unrelated businesses. One that receives mail deserves a closer look.")
    return "\n".join(lines)


async def tls(host: str, port: int = 443) -> str:
    name = _host(host).split(":")[0]
    if not (_DOMAIN_RE.match(name) or _is_ip(name)):
        return "Give a host name or IP address."
    program = _find("sslscan")
    if not program:
        return _missing("sslscan", "pacman -S sslscan")
    port = int(port or 443)
    if not 1 <= port <= 65535:
        return "The port must be between 1 and 65535."
    code, out = await _run([program, "--no-colour", "--no-heartbleed", "--connect-timeout=8", f"{name}:{port}"], timeout=90)
    if "Connected to" not in out:
        return f"No TLS answer from {name}:{port}."
    keep, section = [], ""
    for line in out.splitlines():
        text = line.strip()
        if not text:
            continue
        if text.endswith(":") and not text.startswith(("Subject", "Issuer", "Altnames", "Not valid")):
            section = text
            continue
        if section.startswith("SSL/TLS Protocols") or text.startswith(("Subject:", "Issuer:", "Altnames:", "Not valid before:", "Not valid after:",
                                                                         "Signature Algorithm:", "RSA Key Strength:", "ECC Key Strength:")):
            keep.append(text)
        elif text.startswith("Preferred"):
            keep.append("Preferred cipher: " + " ".join(text.split()[1:]))
    weak = [line for line in keep if re.match(r"(SSLv2|SSLv3|TLSv1\.0|TLSv1\.1)\s+enabled", line)]
    keep = [re.sub(r"\s+", " ", line) for line in keep if line.strip(" -")]
    return (f"TLS at {name}:{port}:\n" + "\n".join(f"- {line}" for line in keep[:40])
            + ("\nOld protocol versions are still switched on: " + ", ".join(line.split()[0] for line in weak) + "." if weak else ""))


def _is_ip(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


def own_network(target: str) -> Optional[str]:
    """The target as nmap takes it, if it lies wholly inside private / tailnet / loopback space; else None."""
    text = (target or "").strip()
    try:
        net = ipaddress.ip_network(text, strict=False)
    except ValueError:
        return None
    if not any(net.version == own.version and net.subnet_of(own) for own in _OWN):
        return None
    if net.num_addresses > 4096:
        return None
    return str(net) if net.num_addresses > 1 else str(net.network_address)


async def network_scan(target: str) -> str:
    spec = own_network(target)
    if spec is None:
        return ("This scans only your own networks: give a private address or range of up to 4,096 addresses (192.168.1.0/24, 10.0.0.5, a 100.x "
                "tailnet address). Scanning someone else's host is not done here; osint_tls, osint_website and osint_dns look at a public host without probing it.")
    program = _find("nmap")
    if not program:
        return _missing("nmap", "pacman -S nmap")
    if "/" in spec:
        code, out = await _run([program, "-sn", "-n", "--host-timeout", "20s", "-oG", "-", spec], timeout=200)
        up = re.findall(r"^Host: (\S+).*Status: Up", out, re.M)
        return (f"Devices answering on {spec} ({len(up)}):\n" + "\n".join(f"- {address}" for address in up[:300])) if up else f"Nothing answered on {spec}."
    code, out = await _run([program, "-sT", "-sV", "--version-light", "-F", "-Pn", "-n", "--host-timeout", "90s", spec], timeout=150)
    ports = [line.strip() for line in out.splitlines() if re.match(r"^\d+/(tcp|udp)\s+open", line)]
    if not ports:
        return f"No open port among the 100 most common on {spec}" + (" (timed out)." if code == 124 else ".")
    return f"Open ports on {spec} (of the 100 most common):\n" + "\n".join(f"- {re.sub(r'\\s+', ' ', line)}" for line in ports)


async def route(host: str) -> str:
    name = _host(host).split(":")[0]
    if not (_DOMAIN_RE.match(name) or _is_ip(name)):
        return "Give a host name or IP address."
    program = _find("traceroute")
    if not program:
        return _missing("traceroute", "pacman -S traceroute")
    code, out = await _run([program, "-w", "2", "-q", "1", "-m", "24", name], timeout=90)
    hops = [line.strip() for line in out.splitlines()[1:] if line.strip()]
    return (f"Route from this server to {name} ({len(hops)} hops; * is a router that does not answer):\n" + "\n".join(f"- {hop}" for hop in hops)) if hops else f"No route to {name} could be traced."


# ── files, pages, video ──────────────────────────────────────────────────────

def _allowed_roots() -> List[Path]:
    roots = [Path(tempfile.gettempdir()), Path("/data")]
    try:
        from src.constants import DATA_DIR, UPLOAD_DIR
        roots += [Path(UPLOAD_DIR), Path(DATA_DIR) / "workspaces", Path(DATA_DIR) / "generated"]
    except Exception:
        pass
    return [root.resolve() for root in roots]


_SKIP_TAGS = ("ExifTool:", "File:FilePermissions", "File:Directory", "File:FileAccessDate", "File:FileInodeChangeDate", "Composite:ThumbnailImage",
              "EXIF:ThumbnailImage", "ICC_Profile:", "File:FileModifyDate")


async def file_metadata(path: str) -> str:
    target = Path(os.path.expanduser((path or "").strip())).resolve()
    if not target.is_file():
        return "That file is not there. Give the path of an uploaded file."
    if not any(root == target or root in target.parents for root in _allowed_roots()):
        return "Only uploaded files, files in a workspace and files on the data drive can be examined."
    program = _find("exiftool")
    if not program:
        return _missing("exiftool", "pacman -S perl-image-exiftool")
    code, out = await _run([program, "-j", "-G", "-a", "-c", "%.6f", "--", str(target)], timeout=60)
    try:
        tags = json.loads(out)[0]
    except (ValueError, IndexError, json.JSONDecodeError):
        return "The metadata could not be read."
    telling = ("GPS", "Make", "Model", "Serial", "Software", "Creator", "Author", "Artist", "Owner", "Copyright", "Date", "Producer", "Title", "Lens", "HostComputer",
               "Company", "LastModifiedBy", "Comment", "Description", "Location", "City", "Country")
    first, rest = [], []
    for key, value in tags.items():
        if key == "SourceFile" or any(key.startswith(skip) for skip in _SKIP_TAGS):
            continue
        text = str(value)
        if len(text) > 200 or text.startswith("(Binary data"):
            continue
        (first if any(word in key for word in telling) else rest).append(f"- {key.split(':', 1)[-1]}: {text}")
    lines = [f"Metadata in {target.name}:"] + first[:60]
    if not any("GPS" in line for line in first):
        lines.append("- No GPS position is stored in the file.")
    if rest:
        lines += ["Technical details:"] + rest[:40]
    return "\n".join(lines)


async def media_info(url: str) -> str:
    address = (url or "").strip()
    if not re.match(r"^https?://[^\s]+$", address) or address.startswith("-"):
        return "Give the web address of a video or post."
    program = _find("yt-dlp")
    if not program:
        return _missing("yt-dlp", "pacman -S yt-dlp")
    code, out = await _run([program, "-J", "--skip-download", "--no-playlist", "--no-warnings", "--socket-timeout", "15", "--", address], timeout=90)
    try:
        info = json.loads(out[out.index("{"):])
    except (ValueError, json.JSONDecodeError):
        return "That page gave no readable video details: " + (out.strip().splitlines()[-1][:200] if out.strip() else "no answer")
    stamp = str(info.get("upload_date") or "")
    when = f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}" if len(stamp) == 8 else ""
    length = info.get("duration")
    rows = [("Title", info.get("title")), ("Posted by", info.get("uploader") or info.get("channel")), ("Account page", info.get("uploader_url") or info.get("channel_url")),
            ("Posted on", when), ("Length", f"{int(length) // 60} min {int(length) % 60} s" if length else ""), ("Views", f"{info['view_count']:,}" if info.get("view_count") else ""),
            ("Likes", f"{info['like_count']:,}" if info.get("like_count") else ""), ("Site", info.get("extractor_key")), ("Place tagged", info.get("location")),
            ("Tags", ", ".join((info.get("tags") or [])[:15])), ("Description", (info.get("description") or "").strip()[:600])]
    return "What the page says about this video:\n" + "\n".join(f"- {label}: {value}" for label, value in rows if value)


async def wayback(url: str) -> str:
    import httpx

    address = (url or "").strip()
    if not address or " " in address:
        return "Give a web address."
    try:
        async with httpx.AsyncClient(timeout=25.0, follow_redirects=True) as client:
            answer = await client.get("https://web.archive.org/cdx/search/cdx", params={"url": address, "output": "json", "fl": "timestamp,statuscode",
                                                                                         "collapse": "timestamp:6", "limit": "2000"})
            rows = answer.json()[1:] if answer.status_code == 200 and answer.text.strip() else []
    except Exception as problem:
        return f"The Wayback Machine did not answer ({type(problem).__name__})."
    if not rows:
        return f"The Wayback Machine holds no copy of {address}."
    years = {}
    for stamp, _status in rows:
        years[stamp[:4]] = years.get(stamp[:4], 0) + 1
    first, last = rows[0][0], rows[-1][0]

    def link(stamp: str) -> str:
        return f"https://web.archive.org/web/{stamp}/{address}"

    return (f"Saved copies of {address} in the Wayback Machine — months with a copy, by year: " + ", ".join(f"{year}: {count}" for year, count in sorted(years.items()))
            + f"\n- Earliest: {first[:4]}-{first[4:6]}-{first[6:8]}  {link(first)}\n- Latest: {last[:4]}-{last[4:6]}-{last[6:8]}  {link(last)}"
            + f"\n- Any date: https://web.archive.org/web/*/{address}")


ARCHIVE_DIR = os.environ.get("AEGIS_ARCHIVE_DIR", "/data/archive")


async def archive_page(url: str) -> str:
    """Keep a full copy of a web page (ArchiveBox): the page as saved HTML, a PDF, a screenshot and its text."""
    address = (url or "").strip()
    if not re.match(r"^https?://[^\s]+$", address):
        return "Give the full web address of the page to keep, starting with http:// or https://."
    program = _find("archivebox")
    if not program:
        return _missing("archivebox", "uv tool install --python 3.11 archivebox")
    if not os.path.isfile(os.path.join(ARCHIVE_DIR, "index.sqlite3")):
        return f"The archive folder {ARCHIVE_DIR} has not been set up (run: archivebox init, in that folder)."
    code, out = await _run([program, "add", "--", address], timeout=240, cwd=ARCHIVE_DIR)
    folder = re.search(r"cd (" + re.escape(ARCHIVE_DIR) + r"/archive/[0-9.]+)", out)
    seen = re.findall(r"(?:^|[\s>./])archive/([0-9]{9,}(?:\.[0-9]+)?)", out)
    if folder is None and seen and os.path.isdir(os.path.join(ARCHIVE_DIR, "archive", seen[-1].rstrip("."))):
        where = os.path.join(ARCHIVE_DIR, "archive", seen[-1].rstrip("."))
    elif folder is None:                                    # already kept before: ArchiveBox names no folder then
        where = ""
        for name in sorted(os.listdir(os.path.join(ARCHIVE_DIR, "archive")), reverse=True)[:5000]:
            try:
                with open(os.path.join(ARCHIVE_DIR, "archive", name, "index.json"), encoding="utf-8") as handle:
                    if json.load(handle).get("url", "").rstrip("/") == address.rstrip("/"):
                        where = os.path.join(ARCHIVE_DIR, "archive", name)
                        break
            except (OSError, ValueError):
                continue
        if not where:
            return "The page could not be kept" + (" (it timed out)." if code == 124 else ": " + (out.strip().splitlines()[-1].strip()[:200] if out.strip() else "no answer"))
    else:
        where = folder.group(1)
    kept = [label for name, label in (("output.html", "the page as it was drawn"), ("output.pdf", "a PDF"), ("screenshot.png", "a screenshot"),
                                      ("htmltotext.txt", "its text"), ("warc", "the raw download")) if os.path.exists(os.path.join(where, name))]
    if not kept:
        return f"Nothing could be saved from {address}."
    return f"Kept a copy of {address}: {', '.join(kept)}.\nFolder on this server: {where}\nIt stays there if the page changes or disappears."


# ── what the toolbox offers ──────────────────────────────────────────────────

def installed() -> dict:
    return {name: bool(_find(program)) for name, program in (("username_deep", "maigret"), ("email_accounts", "holehe"), ("lookalike_domains", "dnstwist"),
                                                              ("tls", "sslscan"), ("network_scan", "nmap"), ("route", "traceroute"), ("file_metadata", "exiftool"), ("archive_page", "archivebox"),
                                                              ("media_info", "yt-dlp"))}


SPECS = [
    ("osint_username_deep", "Deep USERNAME search with Maigret: checks the exact handle on hundreds to thousands of sites and lists every profile found. Slower "
     "(1-4 minutes) and far wider than osint_username. Use when asked to find someone's accounts by handle.",
     {"username": {"type": "string", "description": "Username / handle (no @)"}, "sites": {"type": "integer", "description": "How many of the best-known sites to check, 50-3000 (default 500)"}},
     ["username"], lambda a: username_deep(a.get("username", ""), a.get("sites") or 500)),
    ("osint_email_accounts", "Which online services have an account registered to an EMAIL address (Holehe: about 120 services, read from their sign-up and "
     "password-reset forms; nothing is sent to the address). Use to see where an email is in use.",
     {"email": {"type": "string", "description": "Email address"}}, ["email"], lambda a: email_accounts(a.get("email", ""))),
    ("osint_lookalike_domains", "Find REGISTERED look-alike domains of a domain (typos, swapped letters, other endings) with dnstwist — for spotting phishing or "
     "impersonation of a site. Takes a minute or two.",
     {"domain": {"type": "string", "description": "Domain, e.g. example.com"}}, ["domain"], lambda a: lookalike_domains(a.get("domain", ""))),
    ("osint_tls", "A host's TLS certificate and settings (sslscan): who the certificate is issued to and by, the other names on it, its dates, and which protocol "
     "versions are on. Use to check a site's certificate or its expiry.",
     {"host": {"type": "string", "description": "Host name or IP"}, "port": {"type": "integer", "description": "Port (default 443)"}}, ["host"],
     lambda a: tls(a.get("host", ""), a.get("port") or 443)),
    ("osint_network_scan", "Scan YOUR OWN network with nmap: a private range (192.168.1.0/24) lists the devices answering; a single private address lists its open "
     "ports and services. Private, tailnet and loopback addresses only — it refuses public hosts.",
     {"target": {"type": "string", "description": "Private address or range, e.g. 192.168.1.0/24 or 192.168.1.20"}}, ["target"], lambda a: network_scan(a.get("target", ""))),
    ("osint_route", "Trace the network route from this server to a host (traceroute): each router on the way and its delay.",
     {"host": {"type": "string", "description": "Host name or IP"}}, ["host"], lambda a: route(a.get("host", ""))),
    ("osint_file_metadata", "Read the hidden METADATA of an uploaded file with ExifTool: a photo's GPS position, camera, serial number and dates; a document's author, "
     "software and edit history. Use for 'where was this photo taken', 'who made this file'.",
     {"path": {"type": "string", "description": "Path of the uploaded file on this server"}}, ["path"], lambda a: file_metadata(a.get("path", ""))),
    ("osint_media_info", "What a video or post page says about itself (yt-dlp, nothing downloaded): title, who posted it and their account, the date, length, views, tags, "
     "description. Works on YouTube and about a thousand other sites.",
     {"url": {"type": "string", "description": "Web address of the video or post"}}, ["url"], lambda a: media_info(a.get("url", ""))),
    ("osint_archive_page", "KEEP a full copy of a web page on this server (ArchiveBox): saved HTML, a PDF, a screenshot and the text, so it can be read after the "
     "page changes or is taken down. Use for 'save this page', 'archive this', 'keep a copy of'.",
     {"url": {"type": "string", "description": "Full web address of the page"}}, ["url"], lambda a: archive_page(a.get("url", ""))),
    ("osint_wayback", "Saved copies of a web page in the Internet Archive's Wayback Machine: the earliest and latest copy with links, and how many months per year have "
     "one. Use to see what a page used to say or when a site first appeared.",
     {"url": {"type": "string", "description": "Web address or domain"}}, ["url"], lambda a: wayback(a.get("url", ""))),
]
