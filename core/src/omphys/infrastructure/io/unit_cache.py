"""pint's unit registry read from a cache on disk instead of built at every start.

Building the registry (parsing pint's definitions) takes most of the time
``omphys`` needs to check a small model. pint can store the parsed definitions
(``cache_folder``), but writes them in place, so two processes starting at once
(``mpirun``) could read half a file. Here the cache is written to a folder of its
own and renamed when complete, and any problem with it (no permission, a damaged
file) gives the registry pint would have built anyway: the cache changes the time,
never the units.

The folder is the user's cache folder, one per version of pint and Python (e.g.
``~/.cache/omphys/pint-0.26.2-py3.13``); it may be deleted at any time. The
environment variable ``OMPHYS_UNIT_CACHE`` sets another parent folder, or turns
the cache off (``off``).
"""

from __future__ import annotations

import contextlib
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pint

CACHE_VARIABLE = "OMPHYS_UNIT_CACHE"
"""Environment variable with the parent folder of the cache, or ``off``."""


def unit_cache_folder() -> Path | None:
    """Return the folder of the cache for this pint and Python, or ``None`` when it is off."""
    import pint

    setting = os.environ.get(CACHE_VARIABLE, "").strip()
    if setting.lower() == "off":
        return None
    if setting:
        parent = Path(setting)
    else:
        from platformdirs import user_cache_path  # a dependency of pint

        parent = user_cache_path("omphys", appauthor=False)
    python = f"{sys.version_info.major}.{sys.version_info.minor}"
    return parent / f"pint-{pint.__version__}-py{python}"


def cached_registry() -> pint.UnitRegistry:  # type: ignore[type-arg,unused-ignore]  # generic in pint 0.25
    """Return pint's default registry, from the cache on disk when there is one."""
    import pint

    try:
        folder = unit_cache_folder()
    except Exception:  # noqa: BLE001 - no cache folder (e.g. no home): build the registry
        folder = None
    if folder is None:
        return pint.UnitRegistry()
    if folder.is_dir():
        try:
            return pint.UnitRegistry(cache_folder=folder)
        except Exception:  # noqa: BLE001 - a damaged pickle can raise anything: write it again
            shutil.rmtree(folder, ignore_errors=True)
    return _build(folder)


def _build(folder: Path) -> pint.UnitRegistry:  # type: ignore[type-arg,unused-ignore]
    """Build the registry and leave its cache in ``folder``, complete or not at all."""
    import pint

    try:
        folder.parent.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=f"{folder.name}.", dir=folder.parent))
    except OSError:
        return pint.UnitRegistry()
    try:
        registry = pint.UnitRegistry(cache_folder=staging)
        # Fails when another process was first, or the folder is in use: this one is not needed.
        with contextlib.suppress(OSError):
            staging.replace(folder)
        return registry
    except OSError:  # e.g. the disk is full
        return pint.UnitRegistry()
    finally:
        shutil.rmtree(staging, ignore_errors=True)
