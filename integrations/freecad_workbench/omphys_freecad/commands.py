"""FreeCAD GUI commands: add the Omphys solver to the active analysis, check the engine.

Registered by ``InitGui.py`` when FreeCAD starts with its GUI. The solver
command joins the FEM workbench's *Solve* toolbar and menu through a workbench
manipulator, next to CalculiX, Elmer, Mystran and Z88; *Check Omphys engine*
follows it in the menu.
"""

from __future__ import annotations

from typing import Any

COMMAND_NAME = "Omphys_SolverOmphys"
"""FreeCAD command name."""

CHECK_COMMAND_NAME = "Omphys_CheckEngine"
"""FreeCAD command that checks the engine (*Check engine*)."""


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


class CheckEngineCommand:
    """Run ``omphys --version`` and ``omphys modules`` and report (ADR 0030, §3.4)."""

    def GetResources(self) -> dict[str, str]:  # noqa: N802 - FreeCAD's name
        """Menu text and tooltip."""
        return {
            "MenuText": "Check Omphys engine",
            "ToolTip": "Checks that the Omphys engine runs and matches the add-on's version",
        }

    def IsActive(self) -> bool:  # noqa: N802 - FreeCAD's name
        """Return True: the check needs no analysis."""
        return True

    def Activated(self) -> None:  # noqa: N802 - FreeCAD's name
        """Run the check; the details go to the Report view, the verdict to a dialog."""
        import FreeCAD
        from PySide import QtGui

        from omphys_freecad import tasks
        from omphys_freecad.check import check_engine

        try:
            config, engine = tasks.runner_settings()
        except ValueError as problem:
            FreeCAD.Console.PrintError(f"Omphys: {problem}\n")
            QtGui.QMessageBox.critical(None, "Omphys engine", str(problem))
            return
        result = check_engine(config, engine=engine)
        for line in result.lines:
            FreeCAD.Console.PrintMessage(line + "\n")
        for warning in result.warnings:
            FreeCAD.Console.PrintWarning(f"Omphys: {warning}\n")
        for error in result.errors:
            FreeCAD.Console.PrintError(f"Omphys: {error}\n")
        text = check_summary(result.engine_version, result.warnings, result.errors)
        if result.errors:
            QtGui.QMessageBox.critical(None, "Omphys engine", text)
        elif result.warnings:
            QtGui.QMessageBox.warning(None, "Omphys engine", text)
        else:
            QtGui.QMessageBox.information(None, "Omphys engine", text)


def check_summary(version: str, warnings: list[str], errors: list[str]) -> str:
    """Return the dialog text of *Check engine*; the details are in the Report view."""
    head = f"Omphys {version} answered." if version else "The Omphys engine did not answer."
    body = [f"Error: {e}" for e in errors] + [f"Warning: {w}" for w in warnings]
    return "\n\n".join([head, *body, "Details in the Report view."])


class FemManipulator:
    """Put the commands in the FEM workbench's Solve toolbar and menu."""

    def modifyToolBars(self) -> list[dict[str, str]]:  # noqa: N802 - FreeCAD's name
        """Append the solver command to the *Solve* toolbar of the FEM workbench."""
        if not _in_fem_workbench():
            return []
        return [{"append": COMMAND_NAME, "toolBar": "Solve"}]

    def modifyMenuBar(self) -> list[dict[str, str]]:  # noqa: N802 - FreeCAD's name
        """Insert the commands after the Z88 solver in the FEM *Solve* menu."""
        if not _in_fem_workbench():
            return []
        return [
            {"insert": COMMAND_NAME, "menuItem": "FEM_SolverZ88", "after": ""},
            {"insert": CHECK_COMMAND_NAME, "menuItem": COMMAND_NAME, "after": ""},
        ]


def _in_fem_workbench() -> bool:
    import FreeCADGui

    workbench: Any = FreeCADGui.activeWorkbench()
    return bool(workbench is not None and workbench.name() == "FemWorkbench")


def register() -> None:
    """Register the command and the manipulator with FreeCAD's GUI."""
    import FreeCADGui

    FreeCADGui.addCommand(COMMAND_NAME, AddSolverCommand())
    FreeCADGui.addCommand(CHECK_COMMAND_NAME, CheckEngineCommand())
    FreeCADGui.addWorkbenchManipulator(FemManipulator())
