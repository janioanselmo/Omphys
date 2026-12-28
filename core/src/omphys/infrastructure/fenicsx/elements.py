"""The finite elements each physics was solved with, read from its function spaces.

A model gives a degree (ADR 0017); the family is the choice of the formulation of the physics:
Lagrange, Nédélec, or several at once (the velocity and the pressure of a flow, the
displacement and the pressure of a nearly incompressible solid). The core does not know which
physics takes which, so ``engine.elements`` of the manifest is read from the spaces that were
solved, and says the truth for a physics of any module. basix is not imported here: the elements
answer for themselves.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from omphys.domain.physics import PhysicsSetup
    from omphys.infrastructure.fenicsx.context import LinearForms

__all__ = ["ElementRecord", "describe_element", "element_groups"]

FAMILIES = {
    "P": "Lagrange",
    "N1E": "Nédélec (first kind)",
    "N2E": "Nédélec (second kind)",
    "RT": "Raviart-Thomas",
    "BDM": "Brezzi-Douglas-Marini",
    "CR": "Crouzeix-Raviart",
}
"""Usual names of the families of basix; another one keeps the name basix gives it."""


def describe_element(element: Any) -> dict[str, Any]:
    """Return the family and the degree of an element that is not mixed.

    Parameters
    ----------
    element : Any
        A basix.ufl element; of a vector field, the blocked element of its components.
    """
    family = FAMILIES.get(element.family_name, element.family_name)
    if element.discontinuous:
        family = f"discontinuous {family}"
    return {"family": family, "degree": int(element.degree)}


def element_groups(spaces: Mapping[str, Any], primary: int | None = None) -> list[dict[str, Any]]:
    """Return the elements of the fields of a physics, those with the same element together.

    Parameters
    ----------
    spaces : mapping
        The dolfinx space of each solved field, by its name.
    primary : int, optional
        For one field in a mixed space (:attr:`LinearForms.primary`), the index of its
        element. The others are of unknowns the formulation adds, and have no field.

    Returns
    -------
    list of dict
        ``family``, ``degree`` and ``fields``: the names, or an empty list and
        ``auxiliary: true`` for the elements of the auxiliary unknowns.
    """
    groups: list[dict[str, Any]] = []

    def add(element: Any, name: str | None) -> None:
        entry = describe_element(element)
        if name is None:
            entry["auxiliary"] = True
        for group in groups:
            if all(group.get(k) == entry.get(k) for k in ("family", "degree", "auxiliary")):
                break
        else:
            group = {**entry, "fields": []}
            groups.append(group)
        if name is not None:
            group["fields"].append(name)

    for name, space in spaces.items():
        element = space.ufl_element()
        if primary is None:
            add(element, name)
            continue
        parts = list(element.sub_elements)
        add(parts[primary], name)
        for index, part in enumerate(parts):
            if index != primary:
                add(part, None)
    return groups


class ElementRecord:
    """The elements of every physics of a run, for ``engine.elements`` of the manifest."""

    def __init__(self) -> None:
        """Start with no physics."""
        self.entries: list[dict[str, Any]] = []

    def add(
        self, setup: PhysicsSetup, spaces: Mapping[str, Any], primary: int | None = None
    ) -> None:
        """Record a solved physics; once, unless another step took other elements.

        The parameters are those of :func:`element_groups`.
        """
        entry = {"physics": str(setup.label), "elements": element_groups(spaces, primary)}
        if entry not in self.entries:
            self.entries.append(entry)

    def add_forms(self, setup: PhysicsSetup, forms: LinearForms) -> None:
        """Record a physics solved for one field, maybe in a mixed space."""
        self.add(setup, {forms.field_name: forms.space}, forms.primary)
