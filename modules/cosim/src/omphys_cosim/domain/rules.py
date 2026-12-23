"""Checks of a co-simulation through preCICE that need the whole model (ADR 0053, decision 9)."""

from __future__ import annotations

from collections.abc import Iterable

from omphys.domain.model import SimulationModel
from omphys.domain.physics import FieldRank, Finding
from omphys_cosim.domain.settings import PreciceSettings


def exchange_findings(model: SimulationModel) -> Iterable[Finding]:
    """Check that every field written is the scalar field its interface's physics solves.

    The name of a flow is checked when the run starts: only the formulation knows it.
    """
    setup = model.co_simulation
    assert setup is not None
    settings = setup.settings
    assert isinstance(settings, PreciceSettings)
    physics = {i.name: i.physics for i in setup.interfaces}
    solved = {p.label: p.interface.variables[0] for p in model.physics}
    by_name = {str(name): solved[label] for name, label in physics.items()}
    for interface in settings.interfaces:
        variable = by_name[interface.name]
        for written in interface.writes:
            path = ("interfaces", interface.name, "write", written.data)
            if variable.rank is not FieldRank.SCALAR:
                yield Finding(f"{written.data}: only scalar fields are exchanged yet", path)
            elif not written.flow and written.source != str(variable.name):
                msg = (
                    f"{written.data}: the physics of interface {interface.name} solves "
                    f"{variable.name}, not {written.source}"
                )
                yield Finding(msg, (*path, "field"))
