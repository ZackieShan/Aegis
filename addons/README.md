# Add-ons

An add-on is an optional part of Aegis that lives in a folder of its own, usually a repository of its own. Aegis loads every folder here that holds an `addon.py`; nothing in Aegis names one. Take the folder away and Aegis runs without it, put it back and it is loaded at the next start.

Use one for something that belongs to one household rather than to everybody who runs Aegis: a page hosted behind Aegis's sign-in, a private tool, an experiment. Only this README and the loader (`__init__.py`) are part of Aegis; `.gitignore` leaves every other folder here alone.

## Installing one

    cd /path/to/aegis
    git clone <the add-on's repository> addons/<name>

Restart Aegis. The log says `Add-ons loaded: <name>`, or why one was left out. An add-on that fails to load never stops Aegis from starting.

## Writing one

    addons/<name>/
        __init__.py     the light half: imported by every Aegis process
        addon.py        the web half: imported by the app only

`__init__.py` says what the rest of Aegis should know even when no web app is running (a scheduled task, a script, a test):

```python
import addons

# settings of its own, and the words the settings tool knows them by
addons.settings({"<name>_model": ""}, names={"<name> model": "<name>_model"})

# a row in the app drawer, decided each time the drawer is drawn
addons.drawer(lambda home: {"name": "My page", "url": home + "<name>", "about": "What it is"})
```

`addon.py` holds one function, handed a small host:

```python
def register(host):
    host.app.include_router(my_router)             # routes and pages on the FastAPI app
    host.static("/static/<name>", my_folder)       # a folder of its own, served under an address
    host.long_requests("/api/<name>/slow")         # requests under this address may run past the usual limit
```

Everything else is ordinary Aegis: `src.auth_helpers.require_user` for the signed-in person, `src.app_helpers.serve_html_with_nonce` for a page, `src.constants.DATA_DIR` for somewhere to keep things. A page or route an add-on registers needs a sign-in like any other; only `/static` is open.

What an add-on must not do: keep a person's data in its own folder. Data goes in the Aegis data dir, which no repository carries.

## Switching them off

`AEGIS_ADDONS=off` in the environment loads none. The test suite runs that way, so that what happens to be installed on a machine never changes a test of Aegis. An add-on's own tests import it by name and run from the Aegis folder:

    python -m pytest addons/<name>/tests -q -p no:cacheprovider
