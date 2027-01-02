r"""Near-null space of a physics for algebraic multigrid (GAMG).

Smoothed-aggregation multigrid builds its coarse spaces from the functions the
operator, without its boundary conditions, (almost) maps to zero: the constant
for a scalar diffusion, the rigid-body motions for elasticity. PETSc's GAMG
assumes one constant per component when it is told nothing, which leaves out
the rotations, and the iterations then grow as the mesh is refined.

The core does not know which functions those are: a formulation may define
``near_nullspace`` (:class:`NearNullspaceModes`), which returns them as functions
of the coordinates. The core interpolates them on the space of the unknown,
orthonormalises them (:func:`orthonormal_vectors`) and attaches them to the
matrix with ``MatSetNearNullSpace`` (:class:`NearNullspace`). Only the
preconditioner changes: the system, its solution and the direct solver do not.

dolfinx and petsc4py are imported inside the functions.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext
from typing import TYPE_CHECKING, Any, Protocol

from omphys.domain.physics import PhysicsSetup

if TYPE_CHECKING:
    from omphys.infrastructure.fenicsx.context import FenicsxContext, FenicsxFormulation

__all__ = [
    "Mode",
    "NearNullspace",
    "NearNullspaceModes",
    "near_nullspace",
    "orthonormal_vectors",
    "orthonormalised",
]

Mode = Callable[[Any], Any]
"""A field as dolfinx interpolates it: coordinates ``(3, n)`` in m to values ``(size, n)``."""

DEPENDENT = 1.0e-8
"""Fraction of a mode left after removing the others below which it adds nothing."""


class NearNullspaceModes(Protocol):
    """Optional part of a ``FenicsxFormulation``: the functions its operator nearly annihilates."""

    def near_nullspace(
        self, context: FenicsxContext, setup: PhysicsSetup, space: Any
    ) -> Sequence[Mode] | None:
        """Return the modes, linearly independent, of any scale; ``None`` for PETSc's default.

        Called only when the linear systems are solved with algebraic multigrid.

        Parameters
        ----------
        context : FenicsxContext
            The same context given to ``stationary``.
        setup : PhysicsSetup
            The physics being formulated.
        space : Any
            The space of the unknown.
        """
        ...


def orthonormal_vectors(matrix: Any, space: Any, modes: Sequence[Mode]) -> list[Any]:
    """Interpolate ``modes`` on ``space`` and orthonormalise them, as vectors of ``matrix``.

    A mode that depends on the previous ones is left out (:func:`orthonormalised`).
    The vectors have the matrix' row layout and block size and
    no ghosts (GAMG reads the owned values only). Collective.
    """
    from dolfinx import fem

    function = fem.Function(space)
    owned = space.dofmap.index_map.size_local * space.dofmap.index_map_bs
    vectors: list[Any] = []
    for mode in modes:
        function.interpolate(mode)
        vector = matrix.createVecLeft()
        vector.array[:] = function.x.array[:owned]
        vectors.append(vector)
    return orthonormalised(vectors)


def orthonormalised(vectors: Sequence[Any]) -> list[Any]:
    """Orthonormalise PETSc vectors in place; those that depend on the others are destroyed.

    Gram-Schmidt with a second pass, each vector scaled first, so that the size
    of the body does not matter and its distance from the origin matters little
    (dolfinx's ``la.orthonormalize`` makes one pass and tests an absolute norm,
    which refuses the rotations of a body of about 1 nm). Collective.
    """
    kept: list[Any] = []
    for vector in vectors:
        size = vector.norm()
        if size > 0:
            vector.scale(1 / size)
            for _ in range(2):
                for other in kept:
                    vector.axpy(-vector.dot(other), other)
            size = vector.norm()
        if size <= DEPENDENT:
            vector.destroy()
            continue
        vector.scale(1 / size)
        kept.append(vector)
    return kept


class NearNullspace:
    """The near-null space of one unknown, ready to attach to its matrices.

    Also a ``ProblemPreconditioner`` of ``NewtonSolver``, which attaches it to
    the Jacobian of Newton's method and to that of its continuation.

    Parameters
    ----------
    space : Any
        The space of the unknown (the constrained one with periodic conditions).
    modes : sequence of Mode
        The functions that span it.
    """

    def __init__(self, space: Any, modes: Sequence[Mode]) -> None:
        """Keep the space and the modes; the vectors are built for each matrix."""
        self.space = space
        self.modes = list(modes)

    def attach(self, matrix: Any) -> None:
        """Attach the near-null space to ``matrix``, which keeps its own reference. Collective."""
        from petsc4py import PETSc

        vectors = orthonormal_vectors(matrix, self.space, self.modes)
        built = PETSc.NullSpace().create(vectors=vectors, comm=matrix.comm)
        matrix.setNearNullSpace(built)
        for item in (built, *vectors):  # left to Python, MPI would never free them
            item.destroy()

    def configure(self, problem: Any) -> None:
        """Attach it to the matrix of a dolfinx (or ``dolfinx_mpc``) problem."""
        self.attach(problem.A)

    def scope(self) -> AbstractContextManager[None]:
        """Nothing is needed around a solve."""
        return nullcontext()


def near_nullspace(
    formulation: FenicsxFormulation,
    context: FenicsxContext,
    setup: PhysicsSetup,
    space: Any,
    options: Mapping[str, Any],
) -> NearNullspace | None:
    """Return the near-null space the formulation offers, or ``None``.

    ``None`` too when ``options`` (PETSc's) do not choose GAMG: the direct
    solver is left alone.
    """
    hook = getattr(formulation, "near_nullspace", None)
    if hook is None or options.get("pc_type") != "gamg":
        return None
    modes = hook(context, setup, space)
    return NearNullspace(space, modes) if modes else None
