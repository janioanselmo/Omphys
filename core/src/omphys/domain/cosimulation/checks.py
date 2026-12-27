"""Check a co-simulation against the rest of the model (ADR 0053, decision 9)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from typing import TYPE_CHECKING

from omphys.domain.expressions import (
    CONSTANTS,
    COORDINATES,
    TABLE_TIME,
    TIME,
    Expression,
)
from omphys.domain.geometry import Space
from omphys.domain.shared import Identifier
from omphys.domain.study import Transient

if TYPE_CHECKING:
    from omphys.domain.model import SimulationModel
    from omphys.domain.physics import PhysicsSetup

Located = tuple[str, tuple[str | int, ...]]
"""A message and where the problem is in the model file."""

BLOCK = "co_simulation"

IMPLICIT_EVENTS = (
    "events (ADR 0043) are not available with an implicit co-simulation; use an explicit "
    "coupling scheme"
)
"""Refusal of the events of a co-simulated physics whose time windows may be repeated."""

CONDITION = ("boundary_conditions", "boundary condition")
"""Where an external field of an interface of boundaries is read, and how that is called."""


def _listing(names: Iterable[object]) -> str:
    return ", ".join(str(n) for n in names) or "none"


def co_simulation_problems(model: SimulationModel, taken: Iterable[str]) -> list[Located]:
    """Return every problem of the model's co-simulation and of the external data it reads.

    Parameters
    ----------
    model : SimulationModel
        The model; without a co-simulation only stray external data are reported.
    taken : iterable of str
        Names of the model's fields and variables, which an external field may not repeat.
    """
    return [
        *_step_problems(model),
        *_interface_problems(model, {*taken, *COORDINATES, TIME, TABLE_TIME, *CONSTANTS}),
        *_reading_problems(model),
    ]


def _step_problems(model: SimulationModel) -> list[Located]:
    """Check the co-simulated step: it exists, is transient and solves the interfaces' physics."""
    setup = model.co_simulation
    if setup is None:
        return []
    problems: list[Located] = []
    if model.geometry.space is Space.AXISYMMETRIC:
        # The reasons hold for surface meshes only (ADR 0065, decision 4).
        problems.extend(
            (
                f"co-simulation interface {interface.name}: an interface of boundaries is not "
                "available on 2d_axisymmetric models; model the part in 3d",
                (BLOCK, "interfaces", str(interface.name)),
            )
            for interface in setup.interfaces
            if not interface.on_regions
        )
    study = next((s for s in model.studies if s.name == setup.study), None)
    if study is None:
        listed = _listing(s.name for s in model.studies)
        msg = f"co-simulation: unknown study {setup.study}; studies: {listed}"
        return [*problems, (msg, (BLOCK, "study"))]
    if not 1 <= setup.step <= len(study.steps):
        msg = (
            f"co-simulation: study {study.name} has no step {setup.step} "
            f"(steps: 1 to {len(study.steps)})"
        )
        return [*problems, (msg, (BLOCK, "step"))]
    step = study.steps[setup.step - 1]
    if not isinstance(step, Transient):
        msg = (
            f"co-simulation needs a transient step, but step {setup.step} of study "
            f"{study.name} is not one"
        )
        problems.append((msg, (BLOCK, "step")))
    problems.extend(
        (
            f"co-simulation: step {setup.step} of study {study.name} does not solve physics "
            f"{label}",
            (BLOCK, "step"),
        )
        for label in setup.physics
        if step.physics and label not in step.physics
    )
    if refusal := setup.several_physics_refusal():
        other = next(i for i in setup.interfaces if i.physics != setup.physics[0])
        problems.append((refusal, (BLOCK, "interfaces", str(other.name), "physics")))
    if isinstance(step, Transient):
        for cluster in model.solve_order(step, model.solve_plan(study, step)):
            labels = [label for group in cluster for label in group]
            if model.solved_coupled(labels) and (refusal := setup.group_refusal(labels)):
                first = next(i for i in setup.interfaces if i.physics in labels)
                problems.append((refusal, (BLOCK, "interfaces", str(first.name), "physics")))
    solved = {p.label: p for p in model.physics if not step.physics or p.label in step.physics}
    for interface in setup.interfaces:
        physics = solved.get(interface.physics)
        if physics is None:
            continue
        where = "in a co-simulation"
        # The model says it of a vector field that jumps, with all its rules.
        broken = None if physics.solves_vector else physics.broken_refusal(where)
        if refusal := (
            physics.several_fields_refusal(where) or physics.mixed_refusal(where) or broken
        ):
            path = (BLOCK, "interfaces", str(interface.name), "physics")
            problems.append((f"co-simulation interface {interface.name}: {refusal}", path))
    return problems


def _interface_problems(model: SimulationModel, taken: set[str]) -> list[Located]:
    """Check each interface: outer boundaries or regions, a known physics, free names."""
    setup = model.co_simulation
    if setup is None:
        return []
    problems: list[Located] = []
    labels = {p.label: p for p in model.physics}
    for name, count in Counter(i.name for i in setup.interfaces).items():
        if count > 1:
            problems.append((f"co-simulation interface {name} is declared twice", (BLOCK,)))
    seen: set[Identifier] = set()
    owner: dict[Identifier, Identifier] = {}  # the interface of each region
    for interface in setup.interfaces:
        where = f"co-simulation interface {interface.name}"
        path = (BLOCK, "interfaces", str(interface.name))
        if interface.physics not in labels:
            msg = f"{where}: unknown physics {interface.physics}; physics: {_listing(labels)}"
            problems.append((msg, (*path, "physics")))
        for boundary in interface.boundaries:
            if not model.geometry.has_boundary(boundary):
                listed = _listing(model.geometry.boundary_names)
                msg = f"{where}: unknown boundary {boundary}; boundaries: {listed}"
                problems.append((msg, path))
            elif model.geometry.boundary(boundary).is_interface:
                msg = f"{where}: {boundary} is an internal interface; use outer boundaries"
                problems.append((msg, path))
        for region in interface.regions:
            if region not in model.geometry.region_names:
                listed = _listing(model.geometry.region_names)
                msg = f"{where}: unknown region {region}; regions: {listed}"
                problems.append((msg, (*path, "regions")))
            elif interface.physics in labels and region not in _solved_in(
                model, labels[interface.physics]
            ):
                msg = f"{where}: physics {interface.physics} is not solved in region {region}"
                problems.append((msg, (*path, "regions")))
            if owner.setdefault(region, interface.name) != interface.name:
                msg = f"{where}: region {region} already is in interface {owner[region]}"
                problems.append((msg, (*path, "regions")))
        for external in interface.reads:
            read = (*path, "read")
            if external.name in seen:
                msg = f"{where}: external field {external.name} is declared twice"
                problems.append((msg, read))
            seen.add(external.name)
            if str(external.name) in taken:
                msg = f"{where}: the name {external.name} is taken; choose another"
                problems.append((msg, read))
    return problems


def _solved_in(model: SimulationModel, physics: PhysicsSetup) -> tuple[Identifier, ...]:
    """Regions where a physics is solved: its own, or all of the model."""
    return physics.regions or model.geometry.region_names


def _reading_problems(model: SimulationModel) -> list[Located]:
    """Check that only conditions, or sources, on an interface read its data, in its step."""
    setup = model.co_simulation
    declared = (
        {} if setup is None else {str(f.name): (i, f) for i in setup.interfaces for f in i.reads}
    )
    problems: list[Located] = []
    readers: set[Identifier] = set()
    for physics in model.physics:
        for item in physics.varying_values:
            assert isinstance(item.value, Expression)
            where = f"physics {physics.label}, {item.owner}: {item.name}"
            path = ("physics", str(physics.label), *item.path)
            for datum in item.value.external:
                readers.add(physics.label)
                if datum.name not in declared:
                    msg = f"{where} reads {datum.name}, which no co-simulation interface declares"
                    problems.append((msg, path))
                    continue
                interface, external = declared[datum.name]
                if datum.dimension != external.dimension:
                    msg = (
                        f"{where} reads {datum.name} as {datum.dimension}, but it is declared "
                        f"in {external.unit}"
                    )
                    problems.append((msg, path))
                kind, named = ("sources", "source") if interface.on_regions else CONDITION
                if item.path[0] != kind or not isinstance(item.path[1], int):
                    msg = f"{where} reads {datum.name}; only a {named} may"
                    problems.append((msg, path))
                    continue
                if interface.on_regions:
                    used = physics.sources[item.path[1]].regions or _solved_in(model, physics)
                    given = interface.regions
                else:
                    used = physics.boundary_conditions[item.path[1]].boundaries
                    given = interface.boundaries
                outside = [name for name in used if name not in given]
                if physics.label != interface.physics or outside:
                    msg = (
                        f"{where} reads {datum.name}, which is given only on "
                        f"{_listing(given)} of physics {interface.physics}"
                    )
                    problems.append((msg, path))
    if setup is None:
        return problems
    for study in model.studies:
        for number, step in enumerate(study.steps, start=1):
            if study.name == setup.study and number == setup.step:
                continue
            solved = [r for r in sorted(readers) if not step.physics or r in step.physics]
            if solved:
                msg = (
                    f"study {study.name}, step {number}: physics {_listing(solved)} reads "
                    "external fields, which exist only in the co-simulated step"
                )
                problems.append((msg, ("studies", str(study.name), "steps", number - 1)))
    return problems
