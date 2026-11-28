"""The reader: library documents opened for reading on Aegis's own page, with
a shelf, highlights and notes. See ``docs/reader.md``.
"""

from . import content, shelf
from .content import ReaderError

__all__ = ["content", "shelf", "ReaderError"]
