"""Analysis objects for the physics FreeCAD's own solvers lack (ADR 0039).

- **Omphys physics** (``Fem::OmphysPhysics``): one physics of an Omphys module
  that no FEM constraint describes, ``bioheat`` (module ``bio``) or ``pde``.
  Its properties are made from :mod:`omphys_freecad.catalog`, so they follow what
  the module declares; ``References`` (solids) limit it to some materials.
- **Omphys boundary condition** (``Fem::OmphysBoundary``): a condition of a
  ``pde`` physics on faces (``dirichlet`` or ``flux``).

Both are ``Fem::ConstraintPython`` objects (FEM's Python constraints, with the
``References`` selection) whose ``Proxy.Type`` names them, so the translator
(:mod:`omphys_freecad.translator`) reads them like any FEM object. Like
:mod:`omphys_freecad.solver`, the module imports without FreeCAD.
"""

from __future__ import annotations

from typing import Any

from omphys_freecad import catalog

PHYSICS_TYPE = "Fem::OmphysPhysics"
"""FEM type of the *Omphys physics* object (``Proxy.Type``)."""

BOUNDARY_TYPE = "Fem::OmphysBoundary"
"""FEM type of the *Omphys boundary condition* object (``Proxy.Type``)."""

BASE_TYPE = "Fem::ConstraintPython"
"""FreeCAD type both objects are made of."""

BOUNDARY_KINDS = ("dirichlet", "flux")
"""Conditions of a ``pde`` physics (ADR 0026): ``u = r``, or ``-n . Gamma = g - q u``."""

_GROUPS = {
    "parameter": "Parameters",
    "option": "Options",
    "material": "Tissue (every material)",
    "source": "Sources",
    "equation": "Equation",
    "coefficient": "Coefficients",
    "weak": "Equation",
}

_ENUMERATION = "App::PropertyEnumeration"
_STRING = "App::PropertyString"


def _doc(setting: catalog.Setting) -> str:
    text = setting.description
    if setting.place == "material":
        text += (
            f" For every material, unless its card has {setting.key} (or {setting.property});"
            " empty: not written."
        )
    if setting.place == "coefficient":
        forms = " and ".join(setting.forms)
        text += f" Unit: {setting.unit}; {setting.shape}; {forms} form. Empty: zero."
    elif setting.unit:
        text += f" Unit: {setting.unit}."
    return text.strip()


def physics_properties(physics: str) -> tuple[tuple[str, str, str, str, Any], ...]:
    """Properties of an *Omphys physics* object of one type.

    Returns
    -------
    tuple
        ``(type, name, group, description, default or choices)`` per property.
    """
    rows: list[tuple[str, str, str, str, Any]] = [
        (
            "App::PropertyString",
            "PhysicsType",
            "Omphys",
            "Physics type of the Omphys module (set when the object is made)",
            physics,
        ),
    ]
    for setting in catalog.settings(physics):
        group = _GROUPS.get(setting.place, "Omphys")
        if setting.choices:
            choices = (setting.default, *(c for c in setting.choices if c != setting.default))
            rows.append((_ENUMERATION, setting.property, group, _doc(setting), choices))
        else:
            rows.append((_STRING, setting.property, group, _doc(setting), setting.default))
    if physics == "pde":
        rows.append(
            (
                _STRING,
                "InitialValue",
                "Equation",
                "Initial value of the field in a transient analysis (empty: zero).",
                "",
            )
        )
    return tuple(rows)


BOUNDARY_PROPERTIES: tuple[tuple[str, str, str, str, Any], ...] = (
    (
        "App::PropertyLink",
        "Physics",
        "Omphys",
        "The Omphys physics (pde) of the condition; empty: the only one in the analysis",
        None,
    ),
    (
        _ENUMERATION,
        "Kind",
        "Omphys",
        "dirichlet: u = Value; flux: -n.Gamma = Value - Absorption u",
        BOUNDARY_KINDS,
    ),
    (
        _STRING,
        "Value",
        "Omphys",
        "dirichlet: the field's value r; flux: the inward flux g ([f]*m). A value with its "
        "unit, or an expression",
        "",
    ),
    (
        _STRING,
        "Absorption",
        "Omphys",
        "flux only: q in g - q u ([f]*m/[u]); empty: none",
        "",
    ),
)
"""Properties of the *Omphys boundary condition* object."""


def _add(obj: Any, rows: tuple[tuple[str, str, str, str, Any], ...]) -> None:
    existing = set(getattr(obj, "PropertiesList", ()))
    for kind, name, group, doc, default in rows:
        if name in existing:
            continue
        obj.addProperty(kind, name, group, doc)
        if kind == _ENUMERATION:
            choices = [str(choice) for choice in default]
            setattr(obj, name, choices)
            setattr(obj, name, choices[0])
        else:
            setattr(obj, name, default)


def _read_only(obj: Any, name: str) -> None:
    set_mode = getattr(obj, "setEditorMode", None)
    if set_mode is not None:
        set_mode(name, 1)


class PhysicsProxy:
    """Proxy of an *Omphys physics* object."""

    Type = PHYSICS_TYPE

    def __init__(self, obj: Any, physics: str) -> None:
        """Attach to ``obj`` and add the properties of ``physics``."""
        if physics not in catalog.physics_types():
            msg = f"unknown Omphys physics {physics!r}; one of {catalog.physics_types()}"
            raise ValueError(msg)
        obj.Proxy = self
        _add(obj, physics_properties(physics))
        obj.PhysicsType = physics
        _read_only(obj, "PhysicsType")

    def onDocumentRestored(self, obj: Any) -> None:  # noqa: N802 - FreeCAD's name
        """Add the properties a newer catalog introduced."""
        physics = str(getattr(obj, "PhysicsType", ""))
        if physics in catalog.physics_types():
            _add(obj, physics_properties(physics))
        _read_only(obj, "PhysicsType")

    def execute(self, obj: Any) -> None:
        """Nothing to recompute."""

    def dumps(self) -> None:
        """Nothing to save with the document."""
        return None

    def loads(self, state: Any) -> None:
        """Nothing to restore."""
        return None


class BoundaryProxy:
    """Proxy of an *Omphys boundary condition* object."""

    Type = BOUNDARY_TYPE

    def __init__(self, obj: Any) -> None:
        """Attach to ``obj`` and add the condition's properties."""
        obj.Proxy = self
        _add(obj, BOUNDARY_PROPERTIES)

    def onDocumentRestored(self, obj: Any) -> None:  # noqa: N802 - FreeCAD's name
        """Add properties introduced by newer versions of the add-on."""
        _add(obj, BOUNDARY_PROPERTIES)

    def execute(self, obj: Any) -> None:
        """Nothing to recompute."""

    def dumps(self) -> None:
        """Nothing to save with the document."""
        return None

    def loads(self, state: Any) -> None:
        """Nothing to restore."""
        return None


class ViewProxy:
    """A plain view provider with an icon (no task panel: the properties are edited)."""

    def __init__(self, vobj: Any, icon: str) -> None:
        """Attach to the view object."""
        vobj.Proxy = self
        self.icon = icon

    def getIcon(self) -> str:  # noqa: N802 - FreeCAD's name
        """One of FEM's icons."""
        return str(getattr(self, "icon", "")) or ":/icons/FEM_ConstraintHeatflux.svg"

    def attach(self, vobj: Any) -> None:
        """Nothing to set up."""

    def dumps(self) -> str:
        """Save the icon with the document."""
        return str(getattr(self, "icon", ""))

    def loads(self, state: Any) -> None:
        """Restore the icon."""
        self.icon = str(state or "")


def _gui(obj: Any, icon: str) -> None:
    import FreeCAD

    if FreeCAD.GuiUp:
        ViewProxy(obj.ViewObject, icon)


def create_physics(document: Any, physics: str, name: str = "") -> Any:
    """Add an *Omphys physics* object to a FreeCAD document.

    Parameters
    ----------
    document : Any
        The FreeCAD document.
    physics : str
        ``bioheat`` or ``pde`` (:func:`omphys_freecad.catalog.physics_types`).
    name : str, optional
        The object name; ``OmphysBioheat`` or ``OmphysPde`` by default.

    Returns
    -------
    Any
        The new object; add it to an analysis.
    """
    obj = document.addObject(BASE_TYPE, name or f"Omphys{physics.capitalize()}")
    PhysicsProxy(obj, physics)
    _gui(obj, ":/icons/FEM_ConstraintBodyHeatSource.svg")
    return obj


def create_boundary(document: Any, name: str = "OmphysBoundary") -> Any:
    """Add an *Omphys boundary condition* object to a FreeCAD document.

    Returns
    -------
    Any
        The new object; set its ``References`` (faces) and add it to an analysis.
    """
    obj = document.addObject(BASE_TYPE, name)
    BoundaryProxy(obj)
    _gui(obj, ":/icons/FEM_ConstraintTemperature.svg")
    return obj


__all__ = [
    "BOUNDARY_KINDS",
    "BOUNDARY_PROPERTIES",
    "BOUNDARY_TYPE",
    "PHYSICS_TYPE",
    "BoundaryProxy",
    "PhysicsProxy",
    "ViewProxy",
    "create_boundary",
    "create_physics",
    "physics_properties",
]
