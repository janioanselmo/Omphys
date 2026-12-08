"""Helpers shared by the adapters that need the FEM engine (conda: dolfinx, Gmsh, MPI, PETSc)."""

from __future__ import annotations

from omphys.application.ports.simulation import SimulationError


def engine_missing(error: ImportError) -> SimulationError:
    """Turn a failed import of the FEM engine into a message for the user.

    Parameters
    ----------
    error : ImportError
        The error raised by the late import.

    Returns
    -------
    SimulationError
        Names the missing package and how to get the engine.
    """
    name = error.name or str(error)
    return SimulationError(
        f"the FEM engine is not available ({name} is not installed); "
        "install it with conda (environment.yml) or use the Docker image, "
        "e.g. on Windows run inside WSL2 (scripts/setup-wsl.sh)"
    )
