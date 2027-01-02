r"""Field-split preconditioner of a monolithic block system (ADR 0018, note of 2026-12-09).

The block system of a monolithic coupled group (:class:`~omphys.infrastructure.
fenicsx.coupled._Block`) is one PETSc matrix (``kind = "mpi"``): on each
process the owned rows of the first physics, then those of the second, and so
on. ``solver: {linear_solver: fieldsplit}`` solves its linear systems with
flexible GMRES preconditioned by PETSc's ``PCFIELDSPLIT``, one split per
physics, whose index sets (:func:`split_index_sets`) are those contiguous
ranges:

.. math::

    \begin{bmatrix} A_{00} & A_{01} \\ A_{10} & A_{11} \end{bmatrix}
    \begin{bmatrix} x_0 \\ x_1 \end{bmatrix} =
    \begin{bmatrix} b_0 \\ b_1 \end{bmatrix}.

- ``additive``: block Jacobi, :math:`P^{-1} = \mathrm{diag}(\tilde A_{00}^{-1},
  \tilde A_{11}^{-1})`;
- ``multiplicative`` (the default): block Gauss-Seidel in the group's solve
  order, :math:`x_0 = \tilde A_{00}^{-1} b_0`, then :math:`x_1 = \tilde
  A_{11}^{-1} (b_1 - A_{10} x_0)`;
- ``schur`` (two physics): full block factorisation with the Schur complement
  :math:`S = A_{11} - A_{10} A_{00}^{-1} A_{01}` preconditioned by
  :math:`A_{11} - A_{10}\,\mathrm{diag}(A_{00})^{-1} A_{01}` (``selfp``).

:math:`\tilde A_{ii}^{-1}` is one application of the block's solver
(:class:`~omphys.domain.study.BlockSolver`): an algebraic multigrid V-cycle
(BoomerAMG for a scalar field; GAMG for a vector field, with the rigid-body
modes as near-null space, :func:`rigid_body_modes`) or an LU factorisation
(MUMPS). Each is a fixed linear operator, but flexible GMRES is used so that
inexact sub-solves never mislead the Krylov method; it is right-preconditioned,
so its stopping test is on the true residual, each physics on its own scale
(:class:`~omphys.infrastructure.fenicsx.balanced.BalancedSolver`).

dolfinx's ``NonlinearProblem`` removes the options it was given once its SNES
has read them, but the sub-solvers are created later (when the
preconditioner is first set up, inside a solve): their options are put in
PETSc's options database around each solve (:meth:`FieldSplit.scope`) and
removed afterwards. petsc4py and dolfinx are imported inside the functions.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any

from omphys.domain.study import BlockSolver, FieldSplitSettings, FieldSplitType

__all__ = ["FieldSplit", "block_solver", "rigid_body_modes", "split_index_sets"]

GMRES_RESTART = 100
"""Krylov vectors kept by the outer flexible GMRES before it restarts."""


def block_solver(chosen: BlockSolver, vector: bool) -> str:
    """Return the PETSc preconditioner of a block: ``hypre``, ``gamg`` or ``lu``.

    :attr:`BlockSolver.AMG` becomes BoomerAMG (``hypre``) for a scalar field
    and GAMG for a vector field (with the rigid-body near-null space).
    """
    if chosen is BlockSolver.AMG:
        return "gamg" if vector else "hypre"
    return str(chosen.value)


def split_index_sets(spaces: Sequence[Any], start: int) -> list[Any]:
    """Index sets of the blocks of a ``kind="mpi"`` block matrix, on this process.

    Parameters
    ----------
    spaces : sequence
        The space of each block, in order.
    start : int
        First row this process owns (``A.getOwnershipRange()[0]``).

    Returns
    -------
    list of PETSc.IS
        For each block, the contiguous range of its owned rows, with the
        space's block size (so a vector field's split knows its components).
    """
    from petsc4py import PETSc

    sets = []
    offset = start
    for space in spaces:
        bs = space.dofmap.index_map_bs
        size = space.dofmap.index_map.size_local * bs
        index_set = PETSc.IS().createStride(size, first=offset, step=1, comm=space.mesh.comm)
        index_set.setBlockSize(bs)
        sets.append(index_set)
        offset += size
    return sets


def rigid_body_modes(space: Any) -> tuple[Any, list[Any]]:
    """Return the rigid-body modes of a vector space as a PETSc near-null space.

    The translations along each axis and the rotations (one in 2D, three in
    3D), orthonormalised; the near-null space of linear elasticity, which
    smoothed-aggregation multigrid (GAMG) needs to build good coarse spaces.
    In a 2D axisymmetric model only the axial translation is a rigid motion;
    the others still describe the low-energy modes AMG has to represent.

    Returns
    -------
    tuple
        The ``PETSc.NullSpace`` and its vectors.
    """
    import numpy as np
    from petsc4py import PETSc

    from omphys.infrastructure.fenicsx.near_nullspace import orthonormalised

    index_map, bs = space.dofmap.index_map, space.dofmap.index_map_bs
    owned = index_map.size_local
    x = space.tabulate_dof_coordinates()[:owned]
    count = {1: 1, 2: 3, 3: 6}[bs]
    modes = np.zeros((count, owned, bs))
    for axis in range(bs):
        modes[axis][:, axis] = 1.0
    if bs == 2:
        modes[2][:, 0], modes[2][:, 1] = -x[:, 1], x[:, 0]
    elif bs == 3:
        modes[3][:, 0], modes[3][:, 1] = -x[:, 1], x[:, 0]
        modes[4][:, 1], modes[4][:, 2] = -x[:, 2], x[:, 1]
        modes[5][:, 0], modes[5][:, 2] = x[:, 2], -x[:, 0]
    basis = []
    for mode in modes:
        vector = PETSc.Vec().create(space.mesh.comm)
        vector.setSizes((owned * bs, None), bsize=bs)
        vector.setType("standard")
        vector.array[:] = mode.reshape(-1)
        basis.append(vector)
    vectors = orthonormalised(basis)
    nullspace = PETSc.NullSpace().create(vectors=vectors, comm=space.mesh.comm)
    return nullspace, vectors


class FieldSplit:
    """The field-split preconditioner of one monolithic block system (see the module docstring).

    Parameters
    ----------
    settings : FieldSplitSettings
        How the blocks are combined and their solvers.
    labels : sequence of str
        The physics of each block, in order (the split names).
    spaces : sequence
        The space of each block, in order.
    fixed : sequence, optional
        For each block, its entries owned by this process that are prescribed values.
    """

    def __init__(
        self,
        settings: FieldSplitSettings,
        labels: Sequence[str],
        spaces: Sequence[Any],
        fixed: Sequence[Any] = (),
    ) -> None:
        """Choose each block's solver from the settings and the field's rank."""
        self.settings = settings
        self.labels = list(labels)
        self.spaces = list(spaces)
        self.fixed = list(fixed)
        self.solvers = [
            block_solver(settings.solver_of(label), space.dofmap.index_map_bs > 1)
            for label, space in zip(self.labels, self.spaces, strict=True)
        ]
        self._prefixes: list[str] = []
        self._options: dict[str, Any] = {}  # those of options()
        self._written: list[str] | None = None  # option keys put in the database by scope()

    def options(self, base: dict[str, Any]) -> dict[str, Any]:
        """Return the SNES options with the outer Krylov method and the field split.

        ``base`` gives the tolerances (``ksp_rtol``, ``ksp_atol``) of the
        iterative solver; its preconditioner is replaced.
        """
        kind = self.settings.type
        options = {
            key: value
            for key, value in base.items()
            if not key.startswith(("ksp_", "pc_")) or key in ("ksp_rtol", "ksp_atol")
        }
        options.update(
            {
                "ksp_type": "fgmres",
                "ksp_gmres_restart": GMRES_RESTART,
                "pc_type": "fieldsplit",
                "pc_fieldsplit_type": kind.value,
            }
        )
        if kind is FieldSplitType.SCHUR:
            options["pc_fieldsplit_schur_fact_type"] = "full"
            options["pc_fieldsplit_schur_precondition"] = "selfp"
        self._options = options
        return dict(options)

    def sub_options(self) -> dict[str, str]:
        """Options of the sub-solvers, relative to the SNES prefix."""
        options: dict[str, str] = {}
        names = [f"fieldsplit_{label}_" for label in self.labels]
        if self.settings.type is FieldSplitType.SCHUR:
            names.append(f"fieldsplit_{self.labels[0]}_inner_")
        solvers = [*self.solvers, self.solvers[0]]
        for name, solver in zip(names, solvers, strict=False):
            options[f"{name}ksp_type"] = "preonly"
            options[f"{name}pc_type"] = solver
            if solver == "hypre":
                options[f"{name}pc_hypre_type"] = "boomeramg"
            elif solver == "lu":
                options[f"{name}pc_factor_mat_solver_type"] = "mumps"
        return options

    def configure(self, problem: Any) -> None:
        """Make a block ``NonlinearProblem`` solve its linear systems with this preconditioner.

        :class:`~omphys.infrastructure.fenicsx.balanced.BalancedSolver` does, which measures each
        physics on its own scale. :meth:`options` comes before.
        """
        from omphys.infrastructure.fenicsx.balanced import BalancedSolver

        snes = problem.solver
        prefix = snes.getOptionsPrefix() or ""
        sizes = [
            space.dofmap.index_map.size_local * space.dofmap.index_map_bs for space in self.spaces
        ]
        solver = BalancedSolver(sizes, self.fixed, self._options, prefix, self._split)
        solver.install(snes.getKSP())
        if prefix in self._prefixes:  # a new solver in the place of one that broke
            return
        self._prefixes.append(prefix)
        if self._written is not None:  # built inside a solve (the continuation's problem)
            self._write(prefix)

    def _split(self, solver: Any) -> None:
        """Give the preconditioner of a ``KSP`` its splits and near-null spaces."""
        from omphys.infrastructure.fenicsx.krylov import prepare_linear_solver

        pc = solver.getPC()
        sets = split_index_sets(self.spaces, pc.getOperators()[0].getOwnershipRange()[0])
        kept = list(sets)
        for index_set, space, chosen in zip(sets, self.spaces, self.solvers, strict=True):
            if chosen == "gamg" and space.dofmap.index_map_bs > 1:
                nullspace, vectors = rigid_body_modes(space)
                index_set.compose("nearnullspace", nullspace)
                kept.extend([nullspace, *vectors])
        pc.setFieldSplitIS(*zip(self.labels, sets, strict=True))
        for item in kept:  # the preconditioner keeps them
            item.destroy()
        prepare_linear_solver(solver, self.spaces)

    def _write(self, prefix: str) -> None:
        """Put the sub-solvers' options of one SNES prefix in PETSc's database."""
        from petsc4py import PETSc

        assert self._written is not None
        database = PETSc.Options()
        for key, value in self.sub_options().items():
            database[prefix + key] = value
            self._written.append(prefix + key)

    @contextmanager
    def scope(self) -> Iterator[None]:
        """Put the sub-solvers' options in PETSc's database for a solve, then remove them."""
        from petsc4py import PETSc

        self._written = []
        try:
            for prefix in self._prefixes:
                self._write(prefix)
            yield
        finally:
            database = PETSc.Options()
            for key in self._written:
                database.delValue(key)
            self._written = None

    def describe(self) -> dict[str, Any]:
        """Return what the manifest records: the split's type and each block's solver."""
        return {
            "fieldsplit_type": self.settings.type.value,
            "blocks": dict(zip(self.labels, self.solvers, strict=True)),
        }
