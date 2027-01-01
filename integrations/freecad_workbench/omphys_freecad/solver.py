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

from omphys_freecad import ICON_FILE, catalog
from omphys_freecad.translator import (
    ANALYSIS_TYPES,
    COUPLING_CHOICES,
    COUPLING_STRATEGIES,
    DEGREES,
    PHYSICS_CHOICES,
    PHYSICS_TYPES,
    TIME_SCHEMES,
)

SOLVER_TYPE = "Fem::SolverOmphys"
"""FEM type of the solver object (``Proxy.Type``)."""

_GROUP = "Omphys"

PROPERTIES: tuple[tuple[str, str, str, Any], ...] = (
    (
        "App::PropertyEnumeration",
        "AnalysisType",
        "Steady state, time-dependent, or natural frequencies (solid only)",
        ANALYSIS_TYPES,
    ),
    ("App::PropertyTime", "EndTime", "End of a transient analysis", "60 s"),
    ("App::PropertyTime", "TimeStep", "Time step of a transient analysis", "1 s"),
    ("App::PropertyEnumeration", "TimeScheme", "Time integration scheme", tuple(TIME_SCHEMES)),
    ("App::PropertyInteger", "OutputEvery", "Write the fields every N time steps", 1),
    ("App::PropertyEnumeration", "ElementDegree", "Lagrange element degree (1 is P1)", DEGREES),
    ("App::PropertyInteger", "EigenmodesCount", "Natural modes of an Eigenfrequency analysis", 6),
    (
        "App::PropertyEnumeration",
        "Physics",
        "Physics to solve: auto takes those of the constraints (thermal, mechanical, electric)",
        PHYSICS_CHOICES,
    ),
    (
        "App::PropertyEnumeration",
        "Coupling",
        "auto couples the physics that meet (thermal expansion, Joule heating); none does not",
        COUPLING_CHOICES,
    ),
    (
        "App::PropertyEnumeration",
        "CouplingStrategy",
        "How coupled physics are solved: one after the other to a fixed point, or together",
        COUPLING_STRATEGIES,
    ),
    *(
        (
            "App::PropertyEnumeration",
            option.property,
            f"Solid mechanics only. {option.description}",
            (option.default, *(c for c in option.choices if c != option.default)),
        )
        for option in catalog.solver_options(PHYSICS_TYPES["solid"])
    ),
    (
        "App::PropertyStringList",
        "ExtraYaml",
        "YAML laid over the model file the add-on writes (one line per entry): mappings merge, "
        "other values replace, null removes; checked by omphys validate in Prepare",
        [],
    ),
)
"""Properties of the solver object: (type, name, description, default or choices)."""

NEW_DEGREE = "2"
"""``ElementDegree`` of a new solver object (ADR 0091): degree 1 is too stiff in bending."""


def add_properties(obj: Any) -> None:
    """Add the solver properties that ``obj`` does not have yet (also on file load).

    The choices start at the first one: for ``ElementDegree`` that is 1, what a document without
    it had; a new solver object then goes to ``NEW_DEGREE``.

    An enumeration that exists gets the choices of this version of the add-on
    (``Eigenfrequency`` was added to ``AnalysisType``), keeping its value.
    """
    existing = set(getattr(obj, "PropertiesList", ()))
    for kind, name, doc, default in PROPERTIES:
        if name in existing:
            if kind == "App::PropertyEnumeration":
                _refresh_choices(obj, name, [str(choice) for choice in default])
            continue
        obj.addProperty(kind, name, _GROUP, doc)
        if kind == "App::PropertyEnumeration":
            choices = [str(choice) for choice in default]
            setattr(obj, name, choices)
            setattr(obj, name, choices[0])
        else:
            setattr(obj, name, default)


def _refresh_choices(obj: Any, name: str, choices: list[str]) -> None:
    read = getattr(obj, "getEnumerationsOfProperty", None)
    if read is None or list(read(name) or ()) == choices:
        return
    value = str(getattr(obj, name))
    setattr(obj, name, choices)
    setattr(obj, name, value if value in choices else choices[0])


def _show_saved_frames(solver: Any) -> None:
    """Make the solver's pipelines show the ``Frame`` they were saved with.

    FreeCAD (1.1.4) restores the property but shows the data of the first frame until the
    pipeline itself is recomputed.
    """
    parent = getattr(solver, "getParentGroup", lambda: None)()
    for obj in getattr(parent, "Group", ()):
        if not obj.isDerivedFrom("Fem::FemPostPipeline"):
            continue
        if not obj.Name.startswith(f"{solver.Name}_"):
            continue
        if len(obj.getEnumerationsOfProperty("Frame") or []) > 1:
            obj.recompute()
            obj.purgeTouched()


class Proxy:
    """Proxy of the Omphys solver object (the parts of ``solverbase.Proxy`` FEM uses)."""

    Type = SOLVER_TYPE
    BaseType = "Fem::FemSolverObjectPython"

    def __init__(self, obj: Any) -> None:
        """Attach to ``obj`` and add the solver properties."""
        obj.Proxy = self
        obj.addExtension("App::GroupExtensionPython")
        add_properties(obj)
        obj.ElementDegree = NEW_DEGREE

    def onDocumentRestored(self, obj: Any) -> None:  # noqa: N802 - FreeCAD's name
        """Add properties introduced by newer versions of the add-on; show the saved frames."""
        add_properties(obj)
        _show_saved_frames(obj)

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
        """Path of the Omphys icon."""
        return ICON_FILE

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
