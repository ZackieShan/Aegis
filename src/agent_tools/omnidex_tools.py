"""``omnidex``: what the household's OmniDex kiosk is tracking — aircraft overhead, vessels, today's catches. Read-only (``services/omnidex``)."""

import asyncio

from src.agent_tools.almanac_tools import _args, _fail, _ok, _text

TOOL = "omnidex"


class OmniDexTool:
    async def execute(self, content: str, ctx: dict) -> dict:
        from services import omnidex

        args = _args(content)
        what = omnidex.topic(_text(args, "what", "about", "topic", "_text") or "sky")
        if not what:
            return _fail(TOOL, 'takes JSON: {"what": "sky"} — one of ' + ", ".join(f"{name} ({about})" for name, about in omnidex.WHAT.items()) + ".")
        try:
            return _ok(await asyncio.to_thread(omnidex.report, what))
        except omnidex.Unreachable as problem:
            return {"output": f"{problem} Say so plainly; do not guess what is overhead.", "exit_code": 0}
        except ValueError as problem:
            return _fail(TOOL, problem)
