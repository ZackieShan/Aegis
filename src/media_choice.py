"""Which model makes a picture or a video when the request names none ("Automatic").

In order:

1. the model the person (or the household) set — ``image_model`` / ``video_model`` — when it is being served,
   whichever engine serves it;
2. a ComfyUI workflow, when ComfyUI is up: the first of ``IMAGE_AUTO`` / ``VIDEO_AUTO`` whose files are on disk
   (quickest good one first, slow showpieces last);
3. whatever the model server (llama-swap / sd-server) offers.

ComfyUI comes before the model server on purpose. ComfyUI queues its jobs one behind another. The model server
has one seat for anything big: a second request (another picture, a prompt being improved, a chat) pushes the
running render out, and the render is lost. So the engine that cannot lose work is the default, and the model
server's own picture and video models are for somebody who picks them by name.

Before this, "Automatic" for a picture never looked at ComfyUI at all, and for a video it looked at ComfyUI
only when the model server offered no video model, which made a ``video_model`` setting naming a ComfyUI
workflow a setting that was never honoured.
"""

from __future__ import annotations

import asyncio
import logging
from typing import List, Optional

logger = logging.getLogger(__name__)

# Quickest good one first. Measured on a 120 GB unified-memory box at 1024x1024: Z-Image-Turbo ~20 s,
# FLUX.2-klein ~110 s; the 32B FLUX.2-dev entries take minutes and are never an automatic choice ahead of those.
IMAGE_AUTO = (
    "comfy-z-image-turbo",
    "comfy-flux2-klein",
    "comfy-krea2-turbo",
    "comfy-chroma-hd",
    "comfy-flux2-dev-turbo",
    "comfy-flux2-dev",
)
# Text-to-video. Five seconds at 832x480 on the same box: LTX-2 fast ~170 s with sound, Wan2.2 ~300 s silent,
# HunyuanVideo 1.5 far longer.
VIDEO_AUTO = (
    "comfy-ltx2-19b-fast",
    "comfy-wan2.2-t2v",
    "comfy-hunyuanvideo1.5-t2v",
)
# Animating a still.
VIDEO_AUTO_FROM_IMAGE = (
    "comfy-wan2.2-i2v",
    "comfy-hunyuanvideo1.5-i2v",
)


def _setting(key: str, owner: Optional[str]) -> str:
    try:
        from src.settings import get_setting, get_user_setting
        return str(get_user_setting(key, owner or "", get_setting(key, "")) or "").strip()
    except Exception:
        return ""


async def comfy_up() -> bool:
    try:
        from src import comfyui_client
        return bool(await asyncio.to_thread(comfyui_client.is_up))
    except Exception:
        return False


async def comfy_image_models() -> List[str]:
    """ComfyUI picture workflows that can run right now (empty when the engine is down)."""
    if not await comfy_up():
        return []
    try:
        from src import comfyui_workflows
        return list(comfyui_workflows.available_image_models())
    except Exception:
        return []


async def comfy_video_models() -> List[str]:
    """ComfyUI video workflows that can run right now (empty when the engine is down)."""
    if not await comfy_up():
        return []
    try:
        from src import comfyui_workflows
        return list(comfyui_workflows.available_video_models())
    except Exception:
        return []


def _first(order, available: List[str]) -> str:
    for model in order:
        if model in available:
            return model
    return ""


async def image_model(owner: Optional[str] = None) -> str:
    """The picture model for a request that named none: a ComfyUI workflow id, a model-server id, or "" to let
    the model-server path find its own (its long-standing auto-detection)."""
    preferred = _setting("image_model", owner)
    comfy = await comfy_image_models()
    if preferred:
        from src import comfyui_workflows
        if preferred not in comfyui_workflows.COMFY_IMAGE_MODELS:
            return preferred                      # a model-server id: that path resolves (or rejects) it itself
        if preferred in comfy:
            return preferred
        logger.info("image_model setting %r is not available right now (ComfyUI down or files missing); choosing another", preferred)
    return _first(IMAGE_AUTO, comfy) or (comfy[0] if comfy else "")


def video_model(owner: Optional[str], swap_models: List[str], comfy_models: List[str], from_image: bool = False) -> str:
    """The video model for a request that named none, out of the ones that can do this job (``swap_models`` from
    the model server, ``comfy_models`` from ComfyUI, both already narrowed to text-to-video or image-to-video).
    "" when there is none."""
    served = list(comfy_models) + [m for m in swap_models if m not in comfy_models]
    preferred = _setting("video_model", owner)
    if preferred and preferred in served:
        return preferred
    choice = _first(VIDEO_AUTO_FROM_IMAGE if from_image else VIDEO_AUTO, comfy_models) or (served[0] if served else "")
    if preferred and choice:
        logger.info("video_model setting %r cannot do this job right now; using %s", preferred, choice)
    return choice
