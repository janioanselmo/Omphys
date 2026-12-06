"""omphys: open, modular multiphysics simulation for STEM.

The core package is physics-agnostic. Physics and application modules are
separate packages that register themselves through the ``omphys.modules``
entry-point group (see ADR 0008).

``omphys`` is a provisional name (see ``CLAUDE.md`` for how to rename it).
"""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("omphys")
except PackageNotFoundError:  # pragma: no cover - running from a source tree
    __version__ = "0.0.0+unknown"

__all__ = ["__version__"]
