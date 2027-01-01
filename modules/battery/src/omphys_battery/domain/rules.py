"""Checks of the battery cells that need the whole model (ADR 0065)."""

from __future__ import annotations

from collections.abc import Iterable

from omphys.domain.cosimulation import IMPLICIT_EVENTS, CoSimulationInterface
from omphys.domain.expressions import Expression
from omphys.domain.geometry import Space
from omphys.domain.model import SimulationModel
from omphys.domain.physics import Finding, Severity
from omphys.domain.shared import Identifier, did_you_mean
from omphys.domain.study import TimeScheme, Transient
from omphys_battery.domain.settings import BatterySettings, CellSettings
from omphys_heat.domain import HEAT_TRANSFER

PARAMETER_SETS = (
    "Ai2020",
    "Bonkile2024",
    "Chayambuka2022",
    "Chen2020",
    "Chen2020_composite",
    "ECM_Example",
    "Ecker2015",
    "Ecker2015_graphite_halfcell",
    "MSMR_Example",
    "Marquis2019",
    "Mohtat2020",
    "MolicelP45B_AboutEnergy2026",
    "NCA_Kim2011",
    "OKane2022",
    "OKane2022_graphite_SiOx_halfcell",
    "ORegan2022",
    "Prada2013",
    "Ramadass2004",
    "Sulzer2019",
    "Xu2019",
)
"""The sets that PyBaMM 26.12 has. A name out of them is only suspicious: a package of the user may
add its own (entry points ``pybamm_parameter_sets``), and the run asks PyBaMM itself."""


def cell_findings(model: SimulationModel) -> Iterable[Finding]:
    """Check the space, the time scheme, and each cell: its physics, sources and current."""
    setup = model.co_simulation
    assert setup is not None
    assert isinstance(setup.settings, BatterySettings)
    space = model.geometry.space
    if space not in (Space.AXISYMMETRIC, Space.SOLID):
        msg = (
            f"the heat of a cell is in W, and that of a {space.value} model is not; use "
            "2d_axisymmetric or 3d, with the whole cell in the model"
        )
        yield Finding(msg, ("interfaces", str(setup.interfaces[0].name)))
    steps = next(s for s in model.studies if s.name == setup.study).steps
    step = steps[setup.step - 1]
    assert isinstance(step, Transient)  # the core refuses any other
    if step.scheme is not TimeScheme.BACKWARD_EULER:
        msg = (
            f"a battery cell needs scheme: backward_euler; {step.scheme.value} would mix the "
            "heat of two time windows"
        )
        yield Finding(msg, ("study",))
    if setup.settings.stop_at_limit and setup.step < len(steps):
        msg = (
            f"at_limit: stop needs the last step of the study; {setup.study} has {len(steps)}, "
            "and the ones after would start at an instant not known before"
        )
        yield Finding(msg, ("at_limit",))
    if len(setup.physics) > 1:
        msg = (
            "the cells of a model heat one physics; these heat "
            f"{', '.join(str(p) for p in setup.physics)}"
        )
        yield Finding(msg, ("interfaces",))
    if setup.settings.exchange.implicit and any(model.events_of(p) for p in setup.physics):
        yield Finding(IMPLICIT_EVENTS, ("exchange",))
    for interface, cell in zip(setup.interfaces, setup.settings.cells, strict=True):
        yield from _heat_findings(model, interface)
        yield from _current_findings(cell, step)
        yield from _set_findings(cell)


def _heat_findings(model: SimulationModel, interface: CoSimulationInterface) -> Iterable[Finding]:
    """Check that the heat of a cell enters each of its regions, and once."""
    path = ("interfaces", str(interface.name))
    physics = model.physics_setup(str(interface.physics))
    if physics.interface.name != HEAT_TRANSFER.name:
        msg = (
            f"a battery cell heats a {HEAT_TRANSFER.name} physics; {interface.physics} is "
            f"{physics.interface.name}"
        )
        yield Finding(msg, (*path, "physics"))
        return
    [heat] = interface.reads
    readers: dict[Identifier, set[int]] = {region: set() for region in interface.regions}
    for item in physics.varying_values:
        assert isinstance(item.value, Expression)
        if any(datum.name == str(heat.name) for datum in item.value.external):
            assert isinstance(item.path[1], int)  # only a source may read it
            for region in physics.sources[item.path[1]].regions or interface.regions:
                readers[region].add(item.path[1])
    if cold := [str(region) for region, sources in readers.items() if not sources]:
        msg = (
            f"no source reads {heat.name} in {', '.join(cold)}, so that part of the heat of the "
            f"cell would be lost; add a heat_source with power_density: "
            f'{{expression: "{heat.name}"}}'
        )
        yield Finding(msg, (*path, "read"))
    # An error and not a warning: what two sources may share, one source can say.
    if hot := [str(region) for region, sources in readers.items() if len(sources) > 1]:
        numbers = sorted(set().union(*(s for s in readers.values() if len(s) > 1)))
        msg = (
            f"sources {', '.join(str(n + 1) for n in numbers)} of physics {interface.physics} all "
            f"read {heat.name} in {', '.join(hot)}, so the heat of the cell would enter there "
            "more than once; keep one source per region"
        )
        yield Finding(msg, (*path, "read"))


def _set_findings(cell: CellSettings) -> Iterable[Finding]:
    """Warn of a parameter set that PyBaMM does not have, which the run would refuse."""
    name = cell.parameters
    if name in PARAMETER_SETS:
        return
    msg = (
        f"PyBaMM has no parameter set {name!r}, and the run stops without it, unless a package of "
        "yours adds it"
    )
    if hint := did_you_mean(name, PARAMETER_SETS):
        msg = f"{msg}; {hint}"
    yield Finding(msg, ("interfaces", cell.name, "parameters"), Severity.WARNING)


def _current_findings(cell: CellSettings, step: Transient) -> Iterable[Finding]:
    """Say when the table of a current ends before the step, or starts after it."""
    begin, end = step.span.start.si_value, step.span.end.si_value
    if cell.current.covers(begin, end):
        return
    first, last = cell.current.times[0], cell.current.times[-1]
    msg = (
        f"the table of the current covers {first:g} s to {last:g} s and the step goes from "
        f"{begin:g} s to {end:g} s"
    )
    path = ("interfaces", cell.name, "current")
    if cell.current.must_cover:
        yield Finding(f"{msg}, with extrapolation: error", path)
    else:
        yield Finding(f"{msg}: the end values are held", path, Severity.NOTE)
