"""FreeCAD runs this file at start-up with the GUI: register the Omphys solver command."""

from omphys_freecad import commands

commands.register()
