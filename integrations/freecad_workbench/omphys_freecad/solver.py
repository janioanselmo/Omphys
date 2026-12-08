"""The Omphys solver object of the FEM workbench (``Fem::SolverOmphys``), ADR 0021.

A ``Fem::FemSolverObjectPython`` whose ``Proxy`` is :class:`Proxy`. FreeCAD's
``femsolver.run.run_fem_solver`` sends every solver type it does not know to
``Proxy.createMachine``, so the add-on adds a solver without changing FreeCAD.

:class:`Proxy` repeats the few members of ``femsolver.solverbase.Proxy`` instead
of subclassing it, so that this module imports without FreeCAD; the view
provider borrows ``solverbase.ViewProxy``'s methods when FreeCAD calls them.
"""

from __future__ import annotations

from typing import Any

from omphys_freecad.translator import ANALYSIS_TYPES, DEGREES, TIME_SCHEMES

SOLVER_TYPE = "Fem::SolverOmphys"
"""FEM type of the solver object (``Proxy.Type``)."""

_GROUP = "Omphys"

PROPERTIES: tuple[tuple[str, str, str, Any], ...] = (
    ("App::PropertyEnumeration", "AnalysisType", "Steady state or time-dependent", ANALYSIS_TYPES),
    ("App::PropertyTime", "EndTime", "End of a transient analysis", "60 s"),
    ("App::PropertyTime", "TimeStep", "Time step of a transient analysis", "1 s"),
    ("App::PropertyEnumeration", "TimeScheme", "Time integration scheme", tuple(TIME_SCHEMES)),
    ("App::PropertyInteger", "OutputEvery", "Write the fields every N time steps", 1),
    ("App::PropertyEnumeration", "ElementDegree", "Lagrange element degree (1 is P1)", DEGREES),
)
"""Properties of the solver object: (type, name, description, default or choices)."""


def add_properties(obj: Any) -> None:
    """Add the solver properties that ``obj`` does not have yet (also on file load)."""
    existing = set(getattr(obj, "PropertiesList", ()))
    for kind, name, doc, default in PROPERTIES:
        if name in existing:
            continue
        obj.addProperty(kind, name, _GROUP, doc)
        if kind == "App::PropertyEnumeration":
            choices = [str(choice) for choice in default]
            setattr(obj, name, choices)
            setattr(obj, name, choices[0])
        else:
            setattr(obj, name, default)


class Proxy:
    """Proxy of the Omphys solver object (the parts of ``solverbase.Proxy`` FEM uses)."""

    Type = SOLVER_TYPE
    BaseType = "Fem::FemSolverObjectPython"

    def __init__(self, obj: Any) -> None:
        """Attach to ``obj`` and add the solver properties."""
        obj.Proxy = self
        obj.addExtension("App::GroupExtensionPython")
        add_properties(obj)

    def onDocumentRestored(self, obj: Any) -> None:  # noqa: N802 - FreeCAD's name
        """Add properties introduced by newer versions of the add-on."""
        add_properties(obj)

    def createMachine(self, obj: Any, directory: str, testmode: bool = False) -> Any:  # noqa: N802
        """Return the ``femsolver.run.Machine`` with the Omphys tasks."""
        from femsolver import run

        from omphys_freecad import tasks

        return run.Machine(
            solver=obj,
            directory=directory,
            check=tasks.Check(),
            prepare=tasks.Prepare(),
            solve=tasks.Solve(),
            results=tasks.Results(),
            testmode=testmode,
        )

    def editSupported(self) -> bool:  # noqa: N802 - FreeCAD's name
        """No external editor for the input file."""
        return False

    def execute(self, obj: Any) -> bool:
        """Nothing to recompute."""
        return True

    def dumps(self) -> None:
        """Nothing to save with the document."""
        return None

    def loads(self, state: Any) -> None:
        """Nothing to restore."""
        return None


class ViewProxy:
    """View provider: the FEM solver task panel (``solverbase.ViewProxy``)."""

    def __init__(self, vobj: Any) -> None:
        """Attach to the view object."""
        vobj.Proxy = self
        vobj.addExtension("Gui::ViewProviderGroupExtensionPython")

    def getIcon(self) -> str:  # noqa: N802 - FreeCAD's name
        """Use the generic FEM solver icon until the add-on has its own."""
        return ":/icons/FEM_SolverStandard.svg"

    def setEdit(self, vobj: Any, mode: int = 0) -> bool:  # noqa: N802 - FreeCAD's name
        """Open the solver task panel (Check, Prepare, Solve, Results)."""
        from femsolver import solverbase

        return bool(solverbase.ViewProxy.setEdit(self, vobj, mode))

    def unsetEdit(self, vobj: Any, mode: int = 0) -> None:  # noqa: N802 - FreeCAD's name
        """Close the task panel."""
        from femsolver import solverbase

        solverbase.ViewProxy.unsetEdit(self, vobj, mode)

    def doubleClicked(self, vobj: Any) -> bool:  # noqa: N802 - FreeCAD's name
        """Open the task panel on double click."""
        from femsolver import solverbase

        return bool(solverbase.ViewProxy.doubleClicked(self, vobj))

    def attach(self, vobj: Any) -> None:
        """Nothing to set up."""

    def dumps(self) -> None:
        """Nothing to save."""
        return None

    def loads(self, state: Any) -> None:
        """Nothing to restore."""
        return None


def create(document: Any, name: str = "SolverOmphys") -> Any:
    """Add an Omphys solver object to a FreeCAD document.

    Parameters
    ----------
    document : Any
        The FreeCAD document.
    name : str, optional
        The object name.

    Returns
    -------
    Any
        The new ``Fem::FemSolverObjectPython`` object; add it to an analysis.
    """
    obj = document.addObject(Proxy.BaseType, name)
    Proxy(obj)
    import FreeCAD

    if FreeCAD.GuiUp:
        ViewProxy(obj.ViewObject)
    return obj
