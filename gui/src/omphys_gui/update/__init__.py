"""New versions of the program and what the old ones leave behind (ADR 0074).

Nothing here uses Qt or the rest of Omphys: the window gives what it knows and shows what comes
back.

- :mod:`~omphys_gui.update.notice` reads the signed list of files of the latest release; any
  program may take it, with :mod:`~omphys_gui.update.versions` and a
  :class:`~omphys_gui.update.notice.Source` of its own;
- :mod:`~omphys_gui.update.versions` says which of two versions came first;
- :mod:`~omphys_gui.update.installed` tells how this Omphys was installed;
- :mod:`~omphys_gui.update.old_versions` finds and removes the earlier versions on Windows, and
  :mod:`~omphys_gui.update.uninstaller` knows when a removal stands still;
- :mod:`~omphys_gui.update.engine_setup` installs the engine for an interface that has none, after
  :mod:`~omphys_gui.update.this_pc` has looked at the PC.
"""
