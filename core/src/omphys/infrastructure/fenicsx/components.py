"""Components of the vector fields that other physics read (ADR 0063).

An expression has no vectors: it reads the velocity of a flow, or the displacement of
a solid, by component, ``<field>_<coordinate>``. The names are those of
:func:`~omphys.domain.physics.vector_components`.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Any

from omphys.domain.physics import PhysicsSetup, components_read

if TYPE_CHECKING:
    from omphys.infrastructure.fenicsx.context import FenicsxContext


def with_components(fields: Mapping[str, Any], coordinates: Iterable[str]) -> dict[str, Any]:
    """Return the fields, and after them the components of each vector one, by name.

    Parameters
    ----------
    fields : mapping of str to Any
        dolfinx functions (or UFL expressions) by field name.
    coordinates : iterable of str
        Coordinate names of the model's space, in order.

    Returns
    -------
    dict of str to Any
        A component is an indexed UFL expression of its function (no copy: it follows
        the function). A field called like a component keeps the name.
    """
    names = tuple(coordinates)
    found = dict(fields)
    for name, value in fields.items():
        if len(getattr(value, "ufl_shape", ())) != 1:
            continue
        for index, coordinate in enumerate(names):
            found.setdefault(f"{name}_{coordinate}", value[index])
    return found


def divergence_note(
    context: FenicsxContext,
    setup: PhysicsSetup,
    values: Mapping[str, object],
    degree: int,
    consequence: str,
) -> str | None:
    """Return a note when a field has too high a degree for the velocity that carries it.

    The velocity of an incompressible flow of degree k (Taylor-Hood) has a divergence
    orthogonal to the polynomials of degree k - 1 only, those of its pressure. A field of
    at most that degree keeps both its global balance and a constant state exactly; one of a
    higher degree keeps one of them (ADR 0063).

    Parameters
    ----------
    context : FenicsxContext
        The physics' context, with the velocity in its ``fields``.
    setup : PhysicsSetup
        The physics that is carried.
    values : mapping of str to object
        The velocity's components by coordinate, as the model gives them.
    degree : int
        Degree of the carried field.
    consequence : str
        What is then only approximate, for the note.
    """
    read = components_read(values, setup.other_fields)
    if read is None or not read[0].divergence_free:
        return None
    name = str(read[0].name)
    if name not in context.fields:
        return None
    carrier = context.fields[name].ufl_function_space().ufl_element().embedded_superdegree
    if degree < carrier:
        return None
    return (
        f"physics {setup.label}: elements of degree {degree} carried by a {name} of degree "
        f"{carrier}, whose divergence is zero only against degree {carrier - 1}: {consequence}; "
        f"degree {carrier - 1} here, or {degree + 1} for the {name}, makes it exact"
    )
