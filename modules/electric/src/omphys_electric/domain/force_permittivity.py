"""Which permittivities give the electrostatic force on a body (ADR 0049, decision 5).

The force is a volume integral that reads the gradient of the permittivity, so the permittivity
must be continuous in each region and may not respond to the field. The model calls
:func:`force_needs` (``model_rules``), so ``omphys validate`` says it, and the solver raises the
reasons of :func:`force_refusals`.

Pure Python.
"""

from __future__ import annotations

from collections.abc import Collection, Iterator

from omphys.domain.expressions import (
    TABLE_TIME,
    TIME,
    Call,
    Conditional,
    Derivative,
    Expression,
    Interpolation,
    Node,
    Table,
    Variable,
)
from omphys.domain.expressions.nodes import walk
from omphys.domain.materials import (
    ExpressionModel,
    PrincipalModel,
    PropertyModel,
    TabulatedModel,
    scalar_parts,
)
from omphys.domain.model import SimulationModel
from omphys.domain.physics import Finding, PhysicsSetup
from omphys.domain.property_needs import models_of
from omphys.domain.study import Step

PERMITTIVITY = "relative_permittivity"


def reports_forces(setup: PhysicsSetup) -> bool:
    """Whether the setup asks for the force on the conductors."""
    return setup.option("maxwell_force") == "conductors"


def force_needs(model: SimulationModel, setup: PhysicsSetup, step: Step) -> Iterator[Finding]:
    """Refuse a permittivity for which the force on a conductor or a body does not hold."""
    if not (reports_forces(setup) or setup.bodies):
        return
    own = str(setup.interface.variables[0].name)
    regions = set(model.regions_of(setup))
    carriers = [
        label
        for label in (setup.label, *(model.solved_with(setup.label, step) or ()))
        if set(model.regions_of(model.physics_setup(label))) == regions  # on one mesh
    ]
    states = {str(s.name) for label in carriers for s in model.state_variables_of(label)}
    uniform = {str(g.name) for g in model.global_variables}
    for region, material, given in models_of(model, setup, PERMITTIVITY):
        for reason in force_refusals(given, own, states, uniform) if given is not None else ():
            yield Finding(
                f"maxwell_force: the {PERMITTIVITY} of {material.id} {reason} (ADR 0049)",
                model.property_path(region, PERMITTIVITY),
            )


def force_refusals(
    given: PropertyModel, own: str, states: Collection[str], uniform: Collection[str]
) -> Iterator[str]:
    """Reasons why a permittivity has no usable gradient, in words.

    Accepted: constants (also tensors), and tables and expressions that are continuous in each
    region: of the coordinates, the time, the global variables and the fields of other physics
    (continuous in each region; a contact breaks them only on interfaces, where the weights
    are zero).

    Parameters
    ----------
    given : PropertyModel
        The permittivity of a material.
    own : str
        The potential the physics solves.
    states : collection of str
        State variables it may read.
    uniform : collection of str
        Names with one value for the whole model (the global variables).
    """
    expressions: list[Expression] = []
    reads: set[str] = set()
    for part in scalar_parts(given):
        if isinstance(part, TabulatedModel):
            reads.add(str(part.variable))
        elif isinstance(part, ExpressionModel):
            expressions.append(part.expression)
    if isinstance(given, PrincipalModel):
        expressions.extend(given.orientation.expressions)
    for expression in expressions:
        reads.update(expression.fields)
    if own in reads:
        yield (
            f"reads {own}: the force on a dielectric that responds nonlinearly to the field "
            "needs another stress; it may read the coordinates, the time and other fields"
        )
    for read in sorted(reads.intersection(states)):
        yield f"reads the state variable {read}, which has no gradient"
    for expression in expressions:
        nodes = walk(expression.root)
        if any(isinstance(n, Derivative) or _is_gradient(n) for n in nodes):
            yield f"reads the gradient of a field ({expression}), which jumps between cells"
        if any(_may_jump(n, uniform) for n in nodes):
            yield (
                f"may jump inside a region ({expression}): write a continuous change with min "
                "and max instead of if, and a jump as two regions"
            )


def _is_gradient(node: Node) -> bool:
    return isinstance(node, Call) and node.function == "grad"


def _may_jump(node: Node, uniform: Collection[str]) -> bool:
    """Whether a node is an ``if`` (or a table with steps) decided by something not uniform."""
    if isinstance(node, Conditional):
        decided_by = {n.name for n in walk(node.condition) if isinstance(n, Variable)}
    elif isinstance(node, Table) and node.interpolation is Interpolation.PREVIOUS:
        decided_by = {node.variable}
    else:
        return False
    return bool(decided_by - {TIME, TABLE_TIME, *uniform})
