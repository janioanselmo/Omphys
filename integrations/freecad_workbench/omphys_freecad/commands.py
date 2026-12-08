"""FreeCAD GUI command that adds the Omphys solver to the active analysis.

Registered by ``InitGui.py`` when FreeCAD starts with its GUI. The command
joins the FEM workbench's *Solve* toolbar and menu through a workbench
manipulator, next to CalculiX, Elmer, Mystran and Z88.
"""

from __future__ import annotations

from typing import Any

COMMAND_NAME = "Omphys_SolverOmphys"
"""FreeCAD command name."""


class AddSolverCommand:
    """Add an Omphys solver object to the active FEM analysis."""

    def GetResources(self) -> dict[str, str]:  # noqa: N802 - FreeCAD's name
        """Icon, menu text and tooltip."""
        return {
            "Pixmap": ":/icons/FEM_SolverStandard.svg",
            "MenuText": "Solver Omphys",
            "ToolTip": "Creates an Omphys solver (FEniCSx; heat transfer)",
        }

    def IsActive(self) -> bool:  # noqa: N802 - FreeCAD's name
        """Active when there is an active analysis."""
        import FemGui

        return FemGui.getActiveAnalysis() is not None

    def Activated(self) -> None:  # noqa: N802 - FreeCAD's name
        """Create the solver inside the active analysis."""
        import FemGui
        import FreeCAD

        from omphys_freecad import solver

        document = FreeCAD.ActiveDocument
        document.openTransaction("Create Omphys solver")
        FemGui.getActiveAnalysis().addObject(solver.create(document))
        document.commitTransaction()
        document.recompute()


class FemManipulator:
    """Put the command in the FEM workbench's Solve toolbar and menu."""

    def modifyToolBars(self) -> list[dict[str, str]]:  # noqa: N802 - FreeCAD's name
        """Append the command to the *Solve* toolbar of the FEM workbench."""
        if not _in_fem_workbench():
            return []
        return [{"append": COMMAND_NAME, "toolBar": "Solve"}]

    def modifyMenuBar(self) -> list[dict[str, str]]:  # noqa: N802 - FreeCAD's name
        """Insert the command after the Z88 solver in the FEM *Solve* menu."""
        if not _in_fem_workbench():
            return []
        return [{"insert": COMMAND_NAME, "menuItem": "FEM_SolverZ88", "after": ""}]


def _in_fem_workbench() -> bool:
    import FreeCADGui

    workbench: Any = FreeCADGui.activeWorkbench()
    return bool(workbench is not None and workbench.name() == "FemWorkbench")


def register() -> None:
    """Register the command and the manipulator with FreeCAD's GUI."""
    import FreeCADGui

    FreeCADGui.addCommand(COMMAND_NAME, AddSolverCommand())
    FreeCADGui.addWorkbenchManipulator(FemManipulator())
