"""Bring a generated song to a listening level and encode it once.

The music model's decoder writes peaks past full scale, so a file saved straight from it is clipped, and one
song comes out several dB louder than the next. The graph therefore hands over lossless audio with headroom
(FLAC, 6 dB down), and this module:

  * measures it (EBU R128 integrated loudness and true peak, with ffmpeg);
  * applies ONE gain, the same for the whole song, toward -14 LUFS, never letting the true peak pass -1 dBTP
    (a plain level change: no compressor, no limiter, nothing that alters the mix);
  * encodes MP3 once, at the encoder's best variable-bitrate setting.

If ffmpeg is missing or anything fails, the audio is passed through as it came: an unlevelled song beats none.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
from typing import Optional, Tuple

logger = logging.getLogger(__name__)

TARGET_LUFS = -14.0        # what streaming services level music to
CEILING_DBTP = -1.0        # headroom for the MP3 encoder's own overshoot
MAX_GAIN_DB = 20.0


def measure(path: str) -> Optional[Tuple[float, float]]:
    """(integrated loudness in LUFS, true peak in dBTP) of an audio file, or None when it cannot be measured."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return None
    try:
        done = subprocess.run([ffmpeg, "-hide_banner", "-nostats", "-i", path, "-af", "loudnorm=print_format=json", "-f", "null", "-"],
                              capture_output=True, text=True, timeout=300)
        found = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", done.stderr, re.S)
        if not found:
            return None
        data = json.loads(found.group(0))
        loudness, peak = float(data["input_i"]), float(data["input_tp"])
        if loudness != loudness or peak != peak or loudness < -70:        # NaN, or silence
            return None
        return loudness, peak
    except Exception:
        logger.debug("audio measure failed", exc_info=True)
        return None


def gain_for(loudness: float, peak: float) -> float:
    """The one gain (dB) that takes a song toward the target level without its peak passing the ceiling."""
    gain = min(TARGET_LUFS - loudness, CEILING_DBTP - peak)
    return max(-MAX_GAIN_DB, min(MAX_GAIN_DB, gain))


def finish(data: bytes, ext: str) -> Tuple[bytes, str]:
    """Level ``data`` (audio in container ``ext``) and return (MP3 bytes, "mp3"). On any failure: the input, unchanged."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or not data:
        return data, ext
    folder = tempfile.mkdtemp(prefix="aegis-song-")
    try:
        source = os.path.join(folder, "in." + (ext or "flac"))
        target = os.path.join(folder, "out.mp3")
        with open(source, "wb") as f:
            f.write(data)
        measured = measure(source)
        gain = gain_for(*measured) if measured else 0.0
        done = subprocess.run([ffmpeg, "-hide_banner", "-nostats", "-y", "-i", source, "-af", "volume=%.2fdB" % gain,
                               "-codec:a", "libmp3lame", "-q:a", "0", "-map_metadata", "-1", target],
                              capture_output=True, text=True, timeout=300)
        if done.returncode != 0 or not os.path.isfile(target) or os.path.getsize(target) < 1000:
            logger.warning("song finishing failed (%s); keeping the audio as it came", (done.stderr or "").strip()[-200:])
            return data, ext
        with open(target, "rb") as f:
            out = f.read()
        if measured:
            logger.info("song levelled: %.1f LUFS, peak %.1f dBTP -> gain %+.1f dB", measured[0], measured[1], gain)
        return out, "mp3"
    except Exception:
        logger.warning("song finishing failed; keeping the audio as it came", exc_info=True)
        return data, ext
    finally:
        shutil.rmtree(folder, ignore_errors=True)
