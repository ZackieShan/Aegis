# The app drawer

One list of links between the household's apps, so a new app stays its own thing and is one tap away instead of being
built into Aegis. **Link by default; integrate only when the assistant has to answer from the other app's data** (then a
small read-only tool — `omnidex` is the pattern).

- **What is in it** (`services/drawer.py`): Aegis; links added by hand (`data/drawer.json`) for apps that live elsewhere;
  every app hosted on this server and published on the tailnet (`/apps`). An address set earlier as `omnidex_url` shows too.
- **In Aegis**: "Other apps" at the end of the tools list (full app) and one row per app in the family screen's menu.
  An administrator adds and removes hand-made links in the drawer itself.
- **In any other app**: one line — `<script src="https://<aegis>/static/drawer.js" defer></script>` — puts a round
  button in a corner (`data-corner="bottom-left"` and so on; `data-button="none"` to open it yourself with
  `window.AegisDrawer.toggle()`). It draws in its own shadow root, so neither page's styles touch the other.
- **Routes**: `GET /api/drawer` (signed in), `POST /api/drawer`, `DELETE /api/drawer/{id}` (administrators),
  `GET /api/drawer/public` (no sign-in, any origin: names and addresses only — other apps' pages have no Aegis session).
- **A forwarding address**: `GET /kitchen` goes on to the drawer's app named *Kitchen* (`/kitchen?q=pound cake` arrives
  on that search). The Kitchen was a page of Aegis's own once; when it became a separate app the address was kept, so old
  bookmarks, `/kitchen` typed in a chat and "open the kitchen" still arrive. With no such app in the drawer it answers 404.

Only link apps that are reachable on the home network or the tailnet; several have no sign-in of their own.
Tests: `tests/test_drawer.py`. Tried in a headless browser from inside Aegis and from a page on another origin.
