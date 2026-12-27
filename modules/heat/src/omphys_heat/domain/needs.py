"""What the steps of heat transfer need of the materials and conditions (ADR 0040, ADR 0045).

Rules decided by the whole model, without the mesh. The model calls them (``model_rules`` of
:data:`~omphys_heat.domain.heat_transfer.HEAT_TRANSFER`), so ``omphys validate`` says them,
and the solver raises them, so a formulation built by hand gives the same message.

Pure Python.
"""

from __future__ import annotations

from collections.abc import Iterator

from omphys.domain.expressions import Dependence, Expression
from omphys.domain.materials import ExpressionModel, TabulatedModel, scalar_parts
from omphys.domain.model import SimulationModel
from omphys.domain.physics import Finding, PhysicsSetup
from omphys.domain.physics.parameters import ParameterValue
from omphys.domain.property_needs import (
    follows_solution,
    held_ends,
    missing_properties,
    models_of,
    space_only,
    transport_in_modes,
)
from omphys.domain.shared import Identifier, Quantity
from omphys.domain.study import EigenStep, Step, Transient

CONDUCTIVITY = "thermal_conductivity"
CAPACITY = ("density", "heat_capacity")
"""Material properties whose product is the heat capacity per unit volume, in J/(m^3*K)."""

EIGEN_LATER = (
    "eigenvalue steps linearised around the previous step's solution come later (ADR 0028, "
    "section 5)"
)


def reads_field(*values: ParameterValue) -> bool:
    """Whether any of the values reads a field; heat leaves its term to Newton's method."""
    return any(
        isinstance(value, Expression) and Dependence.FIELD in value.depends_on()
        for value in values
    )


def reads_time(*values: ParameterValue) -> bool:
    """Whether any of the values depends on time."""
    return any(
        isinstance(value, Expression) and Dependence.TIME in value.depends_on() for value in values
    )


def convection_is_nonlinear(h: ParameterValue, t_ext: ParameterValue) -> bool:
    """Whether a convection term goes to Newton's method: h(T), h(t) or T_ext(T).

    ``h`` multiplies the unknown, so an ``h`` that depends on time would make
    the bilinear form change in time; Newton's method takes it instead.
    """
    return reads_field(h, t_ext) or reads_time(h)


def _tabulated(model: SimulationModel, setup: PhysicsSetup) -> list[tuple[Identifier, str]]:
    """Regions that tabulate the density or the heat capacity, and which (ADR 0024)."""
    return [
        (region, name)
        for name in CAPACITY
        for region, _, given in models_of(model, setup, name)
        if isinstance(given, TabulatedModel)
    ]


def advection_needs(model: SimulationModel, setup: PhysicsSetup, step: Step) -> Iterator[Finding]:
    """Refuse an advection without a heat capacity, or whose data follow the solution.

    It needs ``density`` and ``heat_capacity`` in every step, independent of the temperature,
    the time, the states and the global variables; a conductivity that follows them only as a
    table (a reference value of it stabilises the method); and, with stabilisation asked
    for, a velocity constant in time in a transient step.
    """
    index = next((i for i, s in enumerate(setup.sources) if str(s.type) == "advection"), None)
    if index is None:
        return
    yield from missing_properties(model, setup, CAPACITY, "advection")
    changing = (
        "that does not depend on the temperature, time, a state or a global variable (ADR 0040, "
        "ADR 0045)"
    )
    for name in CAPACITY:
        if region := follows_solution(model, setup, name):
            path = model.property_path(region, name)
            yield Finding(f"advection needs {name} {changing}", path)
        else:  # in the field of another physics: read, with its end values held
            yield from held_ends(model, setup, (name,))
    if follows_solution(model, setup, CONDUCTIVITY):
        for region, _, conductivity in models_of(model, setup, CONDUCTIVITY):
            parts = scalar_parts(conductivity) if conductivity is not None else ()
            if any(isinstance(part, ExpressionModel) for part in parts):
                yield Finding(
                    "advection with streamline stabilisation needs a reference conductivity: a "
                    "thermal_conductivity given as an expression of the temperature, time, a "
                    "state or a global variable is not supported with it yet (ADR 0045); use a "
                    "table",
                    model.property_path(region, CONDUCTIVITY),
                )
                break
    parameters = setup.sources[index].parameters
    velocity = [parameters.value(n) for n in map(str, parameters.names) if n[:9] == "velocity_"]
    given = (
        parameters.value("streamline_stabilization")
        if "streamline_stabilization" in parameters
        else None
    )
    if (
        isinstance(step, Transient)
        and isinstance(given, Quantity)
        and given.si_value > 0
        and reads_time(*velocity)
        and not _tabulated(model, setup)  # their storage has no stabilised term
    ):
        yield Finding(
            "SUPG (streamline_stabilization) in a transient step needs a velocity that does not "
            "depend on time",
            ("physics", str(setup.label), "sources", index, "streamline_stabilization"),
        )


def storage_needs(model: SimulationModel, setup: PhysicsSetup, step: Step) -> Iterator[Finding]:
    """Refuse a density or a heat capacity whose stored heat the solver cannot advance.

    Both constant or varying in space; or, where some region tabulates one, constants and
    tables in a single variable per material (ADR 0024, ADR 0045).
    """
    if not isinstance(step, Transient) or setup.quasi_static:
        return
    if not _tabulated(model, setup):
        yield from space_only(model, setup, CAPACITY)
        return
    variables: dict[str, dict[str, str]] = {}  # of the tables of each region, by property
    for name in CAPACITY:
        for region, material, given in models_of(model, setup, name):
            if isinstance(given, ExpressionModel):
                yield Finding(
                    f"material {material.id}: {name} is an expression; the antiderivative of "
                    f"{', '.join(CAPACITY)} needs constants or tables (ADR 0024, ADR 0045)",
                    model.property_path(region, name),
                )
            elif isinstance(given, TabulatedModel):
                found = variables.setdefault(str(region), {})
                found[name] = str(given.variable)
                if len(set(found.values())) > 1:
                    yield Finding(
                        f"material {material.id}: {', '.join(CAPACITY)} are tabulated in "
                        f"different variables ({', '.join(sorted(found.values()))}); their "
                        "product cannot be integrated",
                        model.property_path(region, name),
                    )


def eigen_needs(model: SimulationModel, setup: PhysicsSetup, step: Step) -> Iterator[Finding]:
    """Refuse what makes the heat equation nonlinear, in an eigenvalue step (ADR 0028)."""
    if not isinstance(step, EigenStep):
        return
    label = str(setup.label)
    if region := follows_solution(model, setup, CONDUCTIVITY):
        yield nonlinear_here(
            f"{CONDUCTIVITY} that depends on the solution or on time",
            model.property_path(region, CONDUCTIVITY),
        )
    for region, name in _tabulated(model, setup)[:1]:
        yield Finding(
            f"its stored quantity is nonlinear in the field ({name} is tabulated); eigenvalue "
            "steps need it constant (ADR 0028, section 5)",
            model.property_path(region, name),
        )
    for index, condition in enumerate(setup.boundary_conditions):
        kind, p = str(condition.type), condition.parameters
        if (
            kind in ("radiation", "surface_to_surface")
            or (kind == "heat_flux" and reads_field(p.value("heat_flux")))
            or (
                kind == "convection"
                and convection_is_nonlinear(
                    p.value("heat_transfer_coefficient"), p.value("external_temperature")
                )
            )
        ):
            what = f"boundary condition {kind}"
            if kind not in ("radiation", "surface_to_surface"):
                what += " that depends on a field or, its coefficient, on time"
            yield nonlinear_here(what, ("physics", label, "boundary_conditions", index))
    for index, source in enumerate(setup.sources):
        if str(source.type) == "heat_source" and reads_field(
            source.parameters.value("power_density")
        ):
            yield nonlinear_here(
                "heat_source that depends on a field", ("physics", label, "sources", index)
            )


def advected_modes(model: SimulationModel, setup: PhysicsSetup, step: Step) -> Iterator[Finding]:
    """Refuse an advection in an eigenvalue step, or warn of it (:func:`transport_in_modes`)."""
    yield from transport_in_modes(model, setup, step, CONDUCTIVITY, CAPACITY)


def nonlinear_here(what: str, path: tuple[str | int, ...]) -> Finding:
    """Say that ``what`` makes the physics nonlinear, which an eigenvalue step does not take."""
    return Finding(f"it has nonlinear terms ({what}); {EIGEN_LATER}", path)
