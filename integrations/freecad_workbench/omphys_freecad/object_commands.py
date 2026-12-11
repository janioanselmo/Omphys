"""FreeCAD GUI commands that add the Omphys analysis objects (ADR 0039).

*Omphys physics: bioheat*, *Omphys physics: PDE* and *Omphys boundary condition*
add an object of :mod:`omphys_freecad.objects` to the active analysis; the
solids (physics) or faces (boundary condition) selected in the 3D view become its
``References``. They go into the FEM *Solve* menu after *Check Omphys engine*,
anchored on the add-on's own command, which only the FEM workbench's menu holds.
"""

from __future__ import annotations

from typing import Any

from omphys_freecad.commands import CHECK_COMMAND_NAME

BIOHEAT_COMMAND = "Omphys_PhysicsBioheat"
"""FreeCAD command that adds a bioheat *Omphys physics*."""

PDE_COMMAND = "Omphys_PhysicsPde"
"""FreeCAD command that adds a pde *Omphys physics*."""

BOUNDARY_COMMAND = "Omphys_Boundary"
"""FreeCAD command that adds an *Omphys boundary condition*."""


def selected_references(prefix: str) -> list[tuple[Any, tuple[str, ...]]]:
    """Return the selected sub-elements named ``prefix...`` (``Solid``, ``Face``)."""
    import FreeCADGui

    references = []
    for selection in FreeCADGui.Selection.getSelectionEx():
        names = tuple(n for n in selection.SubElementNames if n.startswith(prefix))
        if names:
            references.append((selection.Object, names))
    return references


class _AddObject:
    """Add an object to the active analysis, with the selection as its ``References``."""

    menu = ""
    tooltip = ""
    icon = ""
    prefix = ""

    def GetResources(self) -> dict[str, str]:  # noqa: N802 - FreeCAD's name
        """Icon, menu text and tooltip."""
        return {"Pixmap": self.icon, "MenuText": self.menu, "ToolTip": self.tooltip}

    def IsActive(self) -> bool:  # noqa: N802 - FreeCAD's name
        """Active when there is an active analysis."""
        import FemGui

        return FemGui.getActiveAnalysis() is not None

    def make(self, document: Any) -> Any:
        """Create the object."""
        raise NotImplementedError

    def Activated(self) -> None:  # noqa: N802 - FreeCAD's name
        """Create the object inside the active analysis and select it."""
        import FemGui
        import FreeCAD
        import FreeCADGui

        document = FreeCAD.ActiveDocument
        references = selected_references(self.prefix)
        document.openTransaction(f"Create {self.menu}")
        obj = self.make(document)
        if references:
            obj.References = references
        FemGui.getActiveAnalysis().addObject(obj)
        document.commitTransaction()
        document.recompute()
        FreeCADGui.Selection.clearSelection()
        FreeCADGui.Selection.addSelection(obj)


class AddBioheatCommand(_AddObject):
    """Add a Pennes bioheat physics (module ``bio``)."""

    menu = "Omphys physics: bioheat"
    tooltip = (
        "Pennes bioheat (blood perfusion, metabolic heat, Arrhenius damage, SAR): the thermal "
        "constraints of the analysis act on it. Select solids to limit it; needs omphys-bio"
    )
    icon = ":/icons/FEM_ConstraintBodyHeatSource.svg"
    prefix = "Solid"

    def make(self, document: Any) -> Any:
        """Create a bioheat *Omphys physics*."""
        from omphys_freecad import objects

        return objects.create_physics(document, "bioheat")


class AddPdeCommand(_AddObject):
    """Add a scalar PDE in coefficient or general form (module ``pde``)."""

    menu = "Omphys physics: PDE"
    tooltip = (
        "A scalar PDE in coefficient or general form, with units; its conditions are Omphys "
        "boundary conditions. Select solids to limit it"
    )
    icon = ":/icons/FEM_ConstraintBodyHeatSource.svg"
    prefix = "Solid"

    def make(self, document: Any) -> Any:
        """Create a pde *Omphys physics*."""
        from omphys_freecad import objects

        return objects.create_physics(document, "pde")


class AddBoundaryCommand(_AddObject):
    """Add a boundary condition of a PDE (``dirichlet`` or ``flux``)."""

    menu = "Omphys boundary condition"
    tooltip = "A dirichlet or flux condition of an Omphys PDE on the selected faces"
    icon = ":/icons/FEM_ConstraintTemperature.svg"
    prefix = "Face"

    def make(self, document: Any) -> Any:
        """Create an *Omphys boundary condition*."""
        from omphys_freecad import objects

        return objects.create_boundary(document)


COMMANDS: dict[str, type[_AddObject]] = {
    BIOHEAT_COMMAND: AddBioheatCommand,
    PDE_COMMAND: AddPdeCommand,
    BOUNDARY_COMMAND: AddBoundaryCommand,
}
"""The commands, by name, in menu order."""


class ObjectsManipulator:
    """Put the commands in the FEM *Solve* menu, after *Check Omphys engine*."""

    def modifyMenuBar(self) -> list[dict[str, str]]:  # noqa: N802 - FreeCAD's name
        """Insert each command after the previous one, the first after *Check Omphys engine*."""
        entries = []
        anchor = CHECK_COMMAND_NAME
        for name in COMMANDS:
            entries.append({"insert": name, "menuItem": anchor, "after": ""})
            anchor = name
        return entries


def register() -> None:
    """Register the commands and their manipulator with FreeCAD's GUI."""
    import FreeCADGui

    for name, command in COMMANDS.items():
        FreeCADGui.addCommand(name, command())
    FreeCADGui.addWorkbenchManipulator(ObjectsManipulator())
