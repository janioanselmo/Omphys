"""FEniCSx adapter (phase 1): implements the ``SolverBackend`` port.

Planned files: ``backend.py`` (``FenicsxSolverBackend``) and ``solvers.py``
(PETSc SNES/KSP configuration). Weak forms do not live here: each module ships
its own formulation under ``<module>/infrastructure/fenicsx/`` (ADR 0002, 0008).
"""
