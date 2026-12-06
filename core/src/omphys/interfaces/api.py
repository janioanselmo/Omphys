"""Public Python API.

Keep this module small and stable (SemVer, RNF-10): it is what notebooks,
scripts, the CLI and future GUIs rely on.
"""

from __future__ import annotations

from omphys import __version__
from omphys.application.use_cases.list_modules import ModuleReport, list_modules
from omphys.infrastructure.plugins.entry_points import EntryPointModuleSource


def installed_modules() -> ModuleReport:
    """Return the installed modules and any problem found with them.

    Examples
    --------
    >>> from omphys.interfaces.api import installed_modules
    >>> report = installed_modules()
    >>> isinstance(report.ok, bool)
    True
    """
    return list_modules(EntryPointModuleSource(core_version=__version__))
