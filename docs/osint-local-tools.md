# OSINT toolbox: the local programs

`/osint <question>` (administrators) scopes one message to the OSINT toolbox. Beside the ten look-ups that ask public
web services (`mcp_servers/osint_server.py`), ten run programs installed on this server (`mcp_servers/osint_local.py`):

| Tool | Program | What it does |
|---|---|---|
| `osint_username_deep` | Maigret | the exact handle on 50–3,000 sites (default 500), every profile found |
| `osint_email_accounts` | Holehe | which of ~120 services have an account for an email (from their sign-up/reset forms; nothing is sent) |
| `osint_lookalike_domains` | dnstwist | registered typo and look-alike domains of a domain |
| `osint_tls` | sslscan | a host's certificate (names, issuer, dates) and protocol versions |
| `osint_network_scan` | nmap | YOUR network only: devices on a private range, or open ports of one private address |
| `osint_route` | traceroute | the routers between this server and a host |
| `osint_file_metadata` | ExifTool | GPS, camera, author, software and dates hidden in an uploaded file |
| `osint_media_info` | yt-dlp | what a video page says: poster, date, length, views, tags (nothing downloaded) |
| `osint_archive_page` | ArchiveBox | keeps a full copy of a page in `/data/archive`: saved HTML, PDF, screenshot, text |
| `osint_wayback` | (web) | earliest and latest saved copy of a page in the Wayback Machine |

Rules built in: every argument is checked and passed as a list (no shell); the scanner refuses anything outside private,
tailnet and loopback space or larger than 4,096 addresses; files are examined only under uploads, workspaces, the temp
folder and `/data`; a missing program answers "not installed" with the package to install.

Where they are: system packages (`perl-image-exiftool nmap bind mtr traceroute sslscan testssl.sh mat2 mediainfo pdfgrep
binwalk`, plus `yt-dlp`, `whois`, `zbar`, `tesseract` already there) and, on the data drive, `/data/tools/bin` — one
environment per tool under `/data/tools/uv-tools` (Maigret, Sherlock, Holehe, dnstwist, waybackpy, socialscan,
Instaloader, gallery-dl, ipwhois). Add one with:

    UV_TOOL_DIR=/data/tools/uv-tools UV_TOOL_BIN_DIR=/data/tools/bin UV_PYTHON_INSTALL_DIR=/data/tools/python uv tool install --python 3.12 <name>

Another folder can be named with `AEGIS_TOOLS_BIN`. Installed but not wrapped yet (run them from Code mode or a shell):
`testssl`, `mat2` (strips metadata), `binwalk`, `mediainfo`, `pdfgrep`, `dig`, `mtr`, Sherlock, socialscan, Instaloader,
gallery-dl. Tests: `tests/test_osint_local.py` (no network, no program run).
