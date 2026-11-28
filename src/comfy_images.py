"""A picture made on a ComfyUI workflow and put in the gallery.

One function for every way a picture is asked for (the Studio's Create screen, /image, a chat that says "make
me a picture of ..."), so that all of them can use the ComfyUI models and all of them record the result the
same way. It mirrors ``ai_interaction.do_generate_image``'s result (image_url / image_id / ...), so callers
need no special casing.
"""

from __future__ import annotations

import base64
import logging
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

DEFAULT_SIZE = "1024x1024"
# The most pixels one picture may have. The engine's memory use does not grow in step with the picture: measured
# on Z-Image-Turbo, 25 GB at 1024x1024, 31 GB at 1280x1280, and at 1536x1536 past 40 GB with no end in sight,
# which beside a loaded chat model put a 124 GB machine into swap. A larger request is scaled down to fit, in
# its own proportions; bigger pictures are what the upscaler is for.
MAX_PIXELS = 1_700_000


def _dims(size: str) -> tuple:
    """(width, height) for a "WxH" request: each side 256 to 2048, the whole within MAX_PIXELS, multiples of 16."""
    try:
        w, h = (int(x) for x in str(size).lower().split("x"))
    except (TypeError, ValueError):
        return 1024, 1024
    w, h = max(256, min(2048, w)), max(256, min(2048, h))
    if w * h > MAX_PIXELS:
        scale = (MAX_PIXELS / float(w * h)) ** 0.5
        w, h = max(256, int(w * scale)), max(256, int(h * scale))
    return w // 16 * 16, h // 16 * 16


async def generate(model: str, prompt: str, *, owner: Optional[str] = None, session_id: Optional[str] = None,
                   style: Optional[Dict[str, Any]] = None, size: str = "", seed: Optional[int] = None,
                   steps: Optional[int] = None, negative_prompt: str = "") -> Dict[str, Any]:
    """Render ``prompt`` on the ComfyUI picture workflow ``model`` and store it. Returns the same keys the
    model-server path does, or {"error": ...}. Style affixes apply without <lora:> tags: ComfyUI graphs do not
    parse them (that is an sd-server / A1111 prompt convention)."""
    from src import comfyui_client, style_presets
    from src.constants import GENERATED_IMAGES_DIR

    styled = style_presets.styled_prompt(style, prompt, with_loras=False)
    if seed is None and style and style.get("seed") is not None:
        seed = int(style["seed"])
    if steps is None and style and style.get("steps") is not None:
        steps = int(style["steps"])
    w, h = _dims(size or (style or {}).get("size") or DEFAULT_SIZE)
    negative = negative_prompt or (style or {}).get("negative_prompt", "")

    result = await comfyui_client.render_image(
        model, prompt=styled, negative_prompt=negative,
        width=w, height=h, seed=seed, steps=steps,
        owner=owner, session_id=session_id,
    )
    if result.get("error"):
        return {"error": result["error"]}

    out_dir = Path(GENERATED_IMAGES_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{uuid.uuid4().hex[:12]}.png"
    (out_dir / filename).write_bytes(base64.b64decode(result["b64_json"]))

    image_id = ""
    try:
        from src.database import SessionLocal, GalleryImage
        image_id = str(uuid.uuid4())
        db = SessionLocal()
        db.add(GalleryImage(
            id=image_id, filename=filename, prompt=styled, model=model,
            size=f"{w}x{h}", quality="comfyui",
            session_id=session_id, owner=owner,
        ))
        db.commit()
        db.close()
    except Exception as e:
        logger.warning("comfy gallery record failed: %s", e)
        image_id = ""

    out = {
        "results": f"Generated image for: {styled[:100]}",
        "image_url": f"/api/generated-image/{filename}",
        "image_id": image_id or None,
        "image_prompt": styled,
        "image_model": model,
        "image_size": f"{w}x{h}",
        "image_quality": "comfyui",
        "image_seed": result.get("seed"),
    }
    if style:
        out["image_style"] = style.get("id")
    return out
