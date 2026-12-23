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
from omphys.domain.physics import FieldRank
from omphys.domain.shared import Identifier
from omphys.domain.study import Transient

if TYPE_CHECKING:
    from omphys.domain.model import SimulationModel

Located = tuple[str, tuple[str | int, ...]]
"""A message and where the problem is in the model file."""

BLOCK = "co_simulation"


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
        msg = "co-simulation is not available on 2d_axisymmetric models; model the part in 3d"
        problems.append((msg, (BLOCK,)))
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
    return problems


def _interface_problems(model: SimulationModel, taken: set[str]) -> list[Located]:
    """Check that each interface is on outer boundaries of a known physics, with free names."""
    setup = model.co_simulation
    if setup is None:
        return []
    problems: list[Located] = []
    labels = {p.label: p for p in model.physics}
    for name, count in Counter(i.name for i in setup.interfaces).items():
        if count > 1:
            problems.append((f"co-simulation interface {name} is declared twice", (BLOCK,)))
    seen: set[Identifier] = set()
    for interface in setup.interfaces:
        where = f"co-simulation interface {interface.name}"
        path = (BLOCK, "interfaces", str(interface.name))
        physics = labels.get(interface.physics)
        if physics is None:
            msg = f"{where}: unknown physics {interface.physics}; physics: {_listing(labels)}"
            problems.append((msg, (*path, "physics")))
        elif interface.reads and physics.interface.variables[0].rank is not FieldRank.SCALAR:
            msg = f"{where}: physics {interface.physics} is a vector; only scalars are read yet"
            problems.append((msg, (*path, "read")))
        for boundary in interface.boundaries:
            if not model.geometry.has_boundary(boundary):
                listed = _listing(model.geometry.boundary_names)
                msg = f"{where}: unknown boundary {boundary}; boundaries: {listed}"
                problems.append((msg, path))
            elif model.geometry.boundary(boundary).is_interface:
                msg = f"{where}: {boundary} is an internal interface; use outer boundaries"
                problems.append((msg, path))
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


def _reading_problems(model: SimulationModel) -> list[Located]:
    """Check that only conditions on an interface read its data, and only in its step."""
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
                if item.path[0] != "boundary_conditions" or not isinstance(item.path[1], int):
                    msg = f"{where} reads {datum.name}; only a boundary condition may"
                    problems.append((msg, path))
                    continue
                condition = physics.boundary_conditions[item.path[1]]
                outside = [b for b in condition.boundaries if b not in interface.boundaries]
                if physics.label != interface.physics or outside:
                    msg = (
                        f"{where} reads {datum.name}, which is given only on "
                        f"{_listing(interface.boundaries)} of physics {interface.physics}"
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
