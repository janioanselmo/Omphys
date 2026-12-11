"""FreeCAD runs this file at start-up with the GUI: register the Omphys commands."""

from omphys_freecad import commands, object_commands

commands.register()
object_commands.register()
