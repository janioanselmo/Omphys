"""Periodic constraints in the FEniCSx backend (ADR 0052), through ``dolfinx_mpc``.

This is the only module that imports ``dolfinx_mpc``, and only inside its
functions (infrastructure rule), so that the package installs, and
``omphys validate`` runs, without it. ``dolfinx_mpc`` is a conda-forge package
that follows the dolfinx minor version; it is a run dependency of the conda
environment, not of the PyPI wheel.

The constrained solve is added in steps (ADR 0052, "Consequences"); until the
stationary path lands, a model with ``constraints:`` stops at the start of the
solve with a message that says so.
"""

from __future__ import annotations

import importlib

from omphys.application.ports.simulation import SimulationError
from omphys.domain.model import SimulationModel

MISSING = (
    "periodic constraints need the package dolfinx_mpc (conda install -c conda-forge dolfinx_mpc)"
)
"""Message when a model has constraints and ``dolfinx_mpc`` is not installed."""


def require_constraints_support(model: SimulationModel) -> None:
    """Stop before solving a model whose constraints the backend cannot impose yet.

    Does nothing for a model without ``constraints:``.

    Raises
    ------
    SimulationError
        If the model has constraints: ``dolfinx_mpc`` is missing, or the
        constrained solve is not available yet.
    """
    if not model.constraints:
        return
    try:
        importlib.import_module("dolfinx_mpc")
    except ImportError as error:
        raise SimulationError(MISSING) from error
    names = ", ".join(str(c.name) for c in model.constraints)
    msg = (
        f"periodic constraint(s) {names}: the model is valid, but solving with periodic "
        "constraints is not available yet (ADR 0052; the stationary solve comes next)"
    )
    raise SimulationError(msg)
