"""Checks of a battery cell that need the whole model (ADR 0065)."""

from __future__ import annotations

from collections.abc import Iterable

from omphys.domain.expressions import Expression
from omphys.domain.geometry import Space
from omphys.domain.model import SimulationModel
from omphys.domain.physics import Finding
from omphys.domain.study import TimeScheme, Transient
from omphys_heat.domain import HEAT_TRANSFER


def cell_findings(model: SimulationModel) -> Iterable[Finding]:
    """Check the space, the physics, the time scheme and that the heat of the cell is used."""
    setup = model.co_simulation
    assert setup is not None
    [interface] = setup.interfaces
    path = ("interfaces", str(interface.name))
    space = model.geometry.space
    if space not in (Space.AXISYMMETRIC, Space.SOLID):
        msg = (
            f"the heat of a cell is in W, and that of a {space.value} model is not; use "
            "2d_axisymmetric or 3d, with the whole cell in the model"
        )
        yield Finding(msg, path)
    step = next(s for s in model.studies if s.name == setup.study).steps[setup.step - 1]
    assert isinstance(step, Transient)  # the core refuses any other
    if step.scheme is not TimeScheme.BACKWARD_EULER:
        msg = (
            f"a battery cell needs scheme: backward_euler; {step.scheme.value} would mix the "
            "heat of two time windows"
        )
        yield Finding(msg, ("study",))
    physics = model.physics_setup(str(interface.physics))
    if physics.interface.name != HEAT_TRANSFER.name:
        msg = (
            f"a battery cell heats a {HEAT_TRANSFER.name} physics; {interface.physics} is "
            f"{physics.interface.name}"
        )
        yield Finding(msg, (*path, "physics"))
        return
    [heat] = interface.reads
    heated: set[object] = set()
    for item in physics.varying_values:
        assert isinstance(item.value, Expression)
        if any(datum.name == str(heat.name) for datum in item.value.external):
            assert isinstance(item.path[1], int)  # only a source may read it
            heated |= set(physics.sources[item.path[1]].regions or interface.regions)
    if cold := [str(r) for r in interface.regions if r not in heated]:
        msg = (
            f"no source reads {heat.name} in {', '.join(cold)}, so that part of the heat of the "
            f"cell would be lost; add a heat_source with power_density: "
            f'{{expression: "{heat.name}"}}'
        )
        yield Finding(msg, (*path, "read"))
