"""Take the folders of a computer out of a text, for what goes to somebody else.

The report of ``omphys report`` and that of the graphical interface use it. It imports nothing
heavy, so a window can import it as it starts.
"""

from __future__ import annotations

from omphys.application.private import GONE, Private, base_name, is_path, without_library

__all__ = ["GONE", "Private", "base_name", "is_path", "without_library"]
