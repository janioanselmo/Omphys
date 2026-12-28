r"""Radiation enclosures of the heat formulation (ADR 0022, PRs 4 to 6).

Each enclosure of the ``surface_to_surface`` conditions of a setup becomes a
:class:`RadiationEnclosure`. Its radiating boundary facets are grouped into *patches*
(``discretization.surface_to_surface.patches``): one per facet (``facets``, the
default), facets agglomerated to a size (``{size: ...}``,
:func:`~omphys_heat.infrastructure.radiation.patches.agglomerate`) or one per named
boundary (``boundaries``). The irradiation :math:`G` (W/m²) is a piecewise constant
function on a sub-mesh of the radiating facets (DG0, one value per facet, equal on the
facets of a patch), used in the boundary integrals of the parent mesh through the
sub-mesh's entity map (:attr:`~omphys.infrastructure.fenicsx.FenicsxContext.entity_maps`).
The heat residual gets, on each radiating boundary :math:`\Gamma_b`,

.. math::

    \int_{\Gamma_b} \varepsilon_b \sigma T^4 v \, ds - \int_{\Gamma_b} \varepsilon_b G v \, ds,

emission local (a hot spot radiates more) and irradiation uniform over each patch.
:meth:`RadiationEnclosure.update` computes, from the temperature, the patch-mean emitted
powers :math:`E_a = (1/A_a) \int_a \varepsilon \sigma T^4 ds` (one vector assembly on
the sub-mesh's DG0 space, summed into patches) and solves the radiosity balance for
:math:`G` (:class:`~omphys_heat.infrastructure.radiation.radiosity.RadiositySolver`:
dense inverse once for up to ``DIRECT_LIMIT`` patches, GMRES above); the backend calls
it before every residual evaluation of Newton's method (a
:class:`~omphys.infrastructure.fenicsx.NonlocalTerm`).
:meth:`RadiationEnclosure.jacobian` gives the derivative of the irradiation term (ADR
0022 option C) as a :class:`~omphys.infrastructure.fenicsx.FactoredJacobian`
:math:`L\,C\,R^\mathsf{T}`: :math:`L` and :math:`R` are the sparse matrices of
:math:`\int \varepsilon v w\,ds` and :math:`\int 4 \varepsilon \sigma T^3 v w\,ds`
(:math:`w` the DG0 functions of the facets) and :math:`C = P K P^\mathsf{T}`, with
:math:`P` the facet-to-patch sum, :math:`K = -M^{-1} F\,\mathrm{diag}(1/A)` and
:math:`M = I - F\,\mathrm{diag}(1 - \varepsilon)`, applied without forming it. The net
radiation leaving boundary :math:`b`, :math:`\int_{\Gamma_b} \varepsilon_b (\sigma T^4 -
G) ds`, is reported as ``net_radiation`` (W; W/m on plane 2D models).

The first update prepares the enclosure:

- the facets each process owns are collected, oriented outwards from the solid
  (towards the cavity), and gathered, so the radiating geometry is replicated on every
  process (ADR 0022 §4), in the order of the processes; the patches are formed on the
  gathered facets, from the geometry only;
- :func:`~omphys_heat.domain.surface_to_surface.check_patch_count`;
- the view factors (``discretization.surface_to_surface``: method and rays), read
  from the cache when it holds them (``cache/`` next to the results, or the shared
  directory given), otherwise computed with the facet rows distributed among the
  processes and written to the cache by the first process; on 2D axisymmetric models
  the boundary is revolved into
  :data:`~omphys_heat.infrastructure.radiation.view_factors.AXISYMMETRIC_SECTORS`
  sectors (:data:`~omphys_heat.infrastructure.radiation.view_factors.CURVED_SECTORS` of
  curved ones). On second-order cells with a curved side (``mesh.geometric_order: 2``) the
  facets keep their middle nodes, and the factors are those of the curved facets;
- :func:`~omphys_heat.domain.surface_to_surface.check_closure` on each closed boundary
  (with its patch that sees least of the enclosure), then the reciprocity and
  summation correction in the finite element areas of the patches.

dolfinx, mpi4py and numpy are imported inside the functions.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.physics import PhysicsSetup
from omphys.domain.shared import InvariantViolationError
from omphys.infrastructure.fenicsx import FactoredJacobian, FenicsxContext
from omphys_heat.domain.surface_to_surface import (
    CONDITION,
    Enclosure,
    PatchKind,
    SurfaceToSurfaceSettings,
    check_closure,
    check_patch_count,
    enclosures,
    radiation_across_contacts,
    radiation_in_a_group,
    radiation_limits,
)

STEFAN_BOLTZMANN = 5.670374419e-8
"""Stefan-Boltzmann constant, in W/(m^2*K^4) (exact in the 2019 SI)."""

STORE_KEY = "surface_to_surface"
"""Key of the enclosures in ``FenicsxContext.store``."""

_FACET_VERTICES = {
    "interval": 1,
    "triangle": 2,
    "quadrilateral": 2,
    "tetrahedron": 3,
    "hexahedron": 4,
}
"""Vertices of a facet of each cell type."""

_REVERSED = {2: [1, 0], 3: [0, 2, 1], 4: [0, 3, 2, 1]}
"""Vertex order that turns a facet over (segment, triangle, cyclic quadrilateral)."""


def radiation_enclosures(
    context: FenicsxContext, setup: PhysicsSetup, u: Any
) -> list[RadiationEnclosure]:
    """Return the enclosures of the setup, built once per context.

    They are built on the first ``u`` given (the unknown of Newton's method, which
    their update and Jacobian forms use) and returned for any later ``u`` too: after
    a transient step the backend asks for the boundary quantities with the state
    function, a copy of the unknown, and they must use the irradiation of that solve.

    Raises
    ------
    SimulationError
        If the temperature jumps on an interface or is solved in a coupled group, or for the
        cells, constraints and settings of :func:`radiation_limits` (the validation says
        them too).
    """
    if not any(bc.type == CONDITION for bc in setup.boundary_conditions):
        return []
    stored = context.store.get(STORE_KEY)
    if stored is not None:
        return list(stored[1])
    for rule in (radiation_across_contacts, radiation_in_a_group, radiation_limits):
        for finding in rule(context.model, setup, context.step):
            raise SimulationError(finding.message, finding.path)
    settings = setup.discretization.section(CONDITION)
    if not isinstance(settings, SurfaceToSurfaceSettings):
        settings = SurfaceToSurfaceSettings()
    found = [RadiationEnclosure(context, e, settings, u) for e in enclosures(setup)]
    context.store[STORE_KEY] = (u, found)
    return found


class RadiationEnclosure:
    """One enclosure: its patches, irradiation, update and Jacobian (module docstring).

    Parameters
    ----------
    context : FenicsxContext
        The heat physics' context.
    enclosure : Enclosure
        Its surfaces, emissivities and ambients.
    settings : SurfaceToSurfaceSettings
        ``discretization.surface_to_surface``.
    u : Any
        The temperature function the forms are written on.
    """

    def __init__(
        self,
        context: FenicsxContext,
        enclosure: Enclosure,
        settings: SurfaceToSurfaceSettings,
        u: Any,
    ) -> None:
        """Build the sub-mesh of the radiating facets and the irradiation on it (collective)."""
        import numpy as np
        from dolfinx import fem
        from dolfinx import mesh as dmesh

        self.context = context
        self.enclosure = enclosure
        self.settings = settings
        self.u = u
        self.names = [str(s.boundary) for s in enclosure.surfaces]
        self.emissivity = np.array([s.emissivity.si_value for s in enclosure.surfaces])
        self.ambient_power = np.array(
            [
                0.0
                if s.ambient_temperature is None
                else STEFAN_BOLTZMANN * s.ambient_temperature.si_value**4
                for s in enclosure.surfaces
            ]
        )
        self.closed = np.array([not s.is_open for s in enclosure.surfaces])
        mesh = context.mesh
        if (order := mesh.geometry.cmaps[0].degree) > 2:
            msg = (
                f"{self.name}: the view factors are those of first and second-order cells, not of "
                f"order {order}"
            )
            raise SimulationError(msg)
        fdim = mesh.topology.dim - 1
        tags = [context.boundary_tag(s.boundary) for s in enclosure.surfaces]
        local = np.unique(
            np.concatenate([context.facet_tags.find(t) for t in tags]).astype(np.int32)
        )
        submesh, entity_map, _, _ = dmesh.create_submesh(mesh, fdim, local)
        context.entity_maps.append(entity_map)
        owned = submesh.topology.index_map(fdim).size_local
        self._parent = entity_map.sub_topology_to_topology(np.arange(owned, dtype=np.int32), False)
        self.space = fem.functionspace(submesh, ("DG", 0))
        self._dofs = np.asarray(self.space.dofmap.list[:owned, 0], dtype=np.int64)
        boundary_of_tag = {int(t): i for i, t in enumerate(tags)}
        facet_tags = context.facet_tags
        tag_of = dict(zip(facet_tags.indices.tolist(), facet_tags.values.tolist(), strict=True))
        self._boundary = np.array(
            [boundary_of_tag[tag_of[int(f)]] for f in self._parent], dtype=np.int64
        )
        self.g = fem.Function(self.space, name="irradiation")
        self.solves = 0
        self._ready = False
        self._details: dict[str, Any] = {}
        self._offset = 0
        self._mine = slice(0, 0)
        self._patch: Any = None  # patch of every gathered facet
        self._patch_boundary: Any = None
        self._solver: Any = None
        self._factors: Any = None
        self._ambient: Any = None
        self._areas: Any = None
        self._emitted: Any = None
        self._irradiation: Any = None
        self._emission: Any = None
        self._left: Any = None
        self._right: Any = None

    @property
    def name(self) -> str:
        """What the term is, for messages."""
        return f"surface-to-surface radiation in enclosure {self.enclosure.name}"

    @property
    def irradiation(self) -> tuple[Any, ...]:
        """The coefficients of the term: the irradiation function (W/m²)."""
        return (self.g,)

    def residual(self, u: Any, v: Any) -> Any:
        """``sum_b eps_b (sigma u^4 - G) v ds_b``, W (per m on plane 2D models)."""
        form: Any = None
        for surface in self.enclosure.surfaces:
            eps = surface.emissivity.si_value
            ds = self.context.ds([surface.boundary])
            term = eps * (STEFAN_BOLTZMANN * u**4 - self.g) * v * ds
            form = term if form is None else form + term
        return form

    def net_radiation(self, u: Any) -> dict[str, Any]:
        """Integrand of the net radiation leaving each boundary, ``eps (sigma u^4 - G)``."""
        return {
            str(s.boundary): s.emissivity.si_value * (STEFAN_BOLTZMANN * u**4 - self.g)
            for s in self.enclosure.surfaces
        }

    def update(self, u: Any) -> None:
        """Set the irradiation from the temperature ``u`` (collective).

        Raises
        ------
        SimulationError
            On the first call, if the enclosure cannot be prepared (see the module
            docstring).
        """
        import numpy as np
        from dolfinx import fem

        if not self._ready:
            self._prepare()
        del u  # the forms are compiled on self.u, which holds the values
        vector = fem.assemble_vector(self._emission)
        vector.scatter_reverse(_add())
        powers = self._gather(vector.array[self._dofs])
        emitted = np.bincount(self._patch, powers, minlength=self._areas.size) / self._areas
        try:
            g = self._solver.irradiation(emitted)
        except np.linalg.LinAlgError as error:
            msg = f"{self.name}: the radiosity balance cannot be solved: {error}"
            raise SimulationError(msg) from error
        self.g.x.array[self._dofs] = g[self._patch[self._mine]]
        self.g.x.scatter_forward()
        self._emitted = emitted
        self._irradiation = g
        self.solves += 1

    def jacobian(self) -> FactoredJacobian:
        """Return the derivative of :meth:`residual` through the irradiation, at ``self.u``.

        See the module docstring; called by the backend after :meth:`update` (which
        prepares the enclosure).
        """
        return FactoredJacobian(self._left, self._coupling, self._right)

    def report(self) -> dict[str, Any]:
        """Manifest entry: surfaces, view factors, corrections, cache and radiosity solves."""
        import numpy as np

        n = len(self.names)
        areas, g, emitted = self._areas, self._irradiation, self._emitted
        by = self._patch_boundary
        flows = areas * (emitted - self.emissivity[by] * g)
        area_b = np.bincount(by, areas, minlength=n)
        between = np.zeros((n, n))
        np.add.at(between, (by[:, None], by[None, :]), areas[:, None] * self._factors)
        surfaces = []
        net = []
        for i, surface in enumerate(self.enclosure.surfaces):
            mine = by == i
            flow = float(flows[mine].sum())
            net.append(flow)
            ambient = surface.ambient_temperature
            surfaces.append(
                {
                    "boundary": self.names[i],
                    "emissivity": float(self.emissivity[i]),
                    "ambient_temperature_K": None if ambient is None else ambient.si_value,
                    "area": float(area_b[i]),
                    "patches": int(mine.sum()),
                    "irradiation_W_m2": float((areas[mine] * g[mine]).sum() / area_b[i]),
                    "net_radiation": flow,
                    "ambient_factor": float((areas[mine] * self._ambient[mine]).sum() / area_b[i]),
                    "view_factors": {
                        other: float(between[i, j] / area_b[i])
                        for j, other in enumerate(self.names)
                    },
                }
            )
        details = self._details
        corrections = (
            f"reciprocity {details['reciprocity_correction']:.2g}, summation "
            f"{details['summation_correction']:.2g}"
        )
        cache = details["cache"]
        cached = "no cache" if cache is None else ("cache hit" if cache["hit"] else "cache miss")
        shape = "curved facets" if details.get("curved") else "facets"
        rays = "" if details["method"] == "unobstructed" else f" with {details['rays']} rays"
        closed = "closed" if self.closed.all() else "open"
        kind = {
            PatchKind.BOUNDARIES: "one per boundary",
            PatchKind.FACETS: "one per facet",
            PatchKind.SIZE: f"of about {self.settings.patch_size}",
        }[self.settings.patches]
        solver = self._solver
        radiosity = "dense inverse" if solver.direct else f"GMRES, {solver.iterations} iterations"
        summary = (
            f"enclosure {self.enclosure.name}, {n} surfaces ({closed}, {areas.size} patches "
            f"{kind}): view factors {details['method']}{rays} over {details['facets']} "
            f"{shape} in {details['seconds']:.3g} s ({cached}); corrections {corrections}; "
            f"{self.solves} radiosity solves ({radiosity}); net radiation sums to "
            f"{sum(net):.3g}"
        )
        return {
            "kind": str(CONDITION),
            "enclosure": str(self.enclosure.name),
            "patches": self.settings.patches.value,
            "patch_count": int(areas.size),
            "surfaces": surfaces,
            "net_radiation_sum": sum(net),
            "view_factors": details,
            "radiosity_solves": self.solves,
            "radiosity": {
                "method": "direct" if solver.direct else "gmres",
                "gmres_iterations": int(solver.iterations),
            },
            "summary": summary,
        }

    # ------------------------------------------------------------------ set-up

    def _gather(self, local: Any) -> Any:
        """Return the values of every radiating facet, in the gathered order (collective)."""
        import numpy as np

        return np.concatenate(self.context.mesh.comm.allgather(np.asarray(local, dtype=float)))

    def _coupling(self, values: Any, transpose: bool) -> Any:
        """``P K P^T`` (or ``P K^T P^T``) on the owned values of the DG0 space (collective)."""
        import numpy as np

        facets = self._gather(values[self._dofs])
        patches = np.bincount(self._patch, facets, minlength=self._areas.size)
        image = self._solver.coupling(patches, transpose)
        out = np.zeros(len(values))
        out[self._dofs] = image[self._patch[self._mine]]
        return out

    def _prepare(self) -> None:
        """Geometry, patches, view factors (cache), checks, correction and the solver."""
        import numpy as np
        from mpi4py import MPI

        from omphys_heat.infrastructure.radiation import (
            AXISYMMETRIC_SECTORS,
            CURVED_SECTORS,
            OpenEnclosureError,
            RadiositySolver,
            ViewFactors,
            agglomerate,
            correct_view_factors,
        )

        context = self.context
        comm = context.mesh.comm
        name = self.enclosure.name
        coords, middle, boundary, counts = _facet_geometry(context, self._parent, self._boundary)
        offset = int(sum(counts[: comm.rank]))
        self._mine = slice(offset, offset + counts[comm.rank])
        empty = [self.names[i] for i in range(len(self.names)) if not (boundary == i).any()]
        if empty:
            msg = f"surface_to_surface boundary {empty[0]} has no facet on the mesh"
            raise SimulationError(msg)
        kind = self.settings.patches
        if kind is PatchKind.BOUNDARIES:
            patch = boundary.copy()
        elif kind is PatchKind.FACETS:
            patch = np.arange(boundary.size, dtype=np.int64)
        else:
            assert self.settings.patch_size is not None
            patch = agglomerate(coords, boundary, self.settings.patch_size.si_value)
        n_patches = int(patch.max()) + 1
        patch_boundary = np.zeros(n_patches, dtype=np.int64)
        patch_boundary[patch] = boundary
        try:
            check_patch_count(name, n_patches, self.settings)
        except InvariantViolationError as error:
            raise SimulationError(str(error)) from error
        surface = _surface_mesh(coords, middle, patch)
        curved = middle is not None
        sectors = None
        if context.axisymmetric:
            sectors = CURVED_SECTORS if curved else AXISYMMETRIC_SECTORS
        started = time.perf_counter()
        view_factors, cache = self._view_factors(surface, sectors)
        seconds = comm.allreduce(time.perf_counter() - started, op=MPI.MAX)
        areas = self._compile_forms(patch, n_patches)
        exchange = view_factors.exchange_areas
        sums = 0.5 * (exchange + exchange.T).sum(axis=1) / view_factors.areas
        # The balance uses the areas of the finite element boundary (E_a, net radiation):
        # the factors are corrected for reciprocity and summation in those areas, so the
        # net radiation of a closed enclosure is conserved exactly. They equal the facet
        # areas in 2D and 3D; on axisymmetric models the revolved facets are a little
        # smaller than the surface of revolution (by O(sectors^-2), O(sectors^-4) curved).
        in_areas = ViewFactors(
            areas[:, None] * view_factors.factors,
            areas,
            view_factors.key,
            view_factors.occluded,
            view_factors.patch_order,
        )
        try:
            for i, s in enumerate(self.enclosure.surfaces):
                if self.closed[i]:
                    worst = float(sums[patch_boundary == i].min())
                    check_closure(s.boundary, name, worst, self.settings)
            corrected = correct_view_factors(
                in_areas,
                closed=self.closed[patch_boundary],
                tolerance=self.settings.closure_tolerance,
            )
        except (InvariantViolationError, OpenEnclosureError) as error:
            raise SimulationError(str(error)) from error
        self._factors = corrected.factors
        self._ambient = corrected.ambient_factors
        self._areas = areas
        self._patch = patch
        self._patch_boundary = patch_boundary
        started = time.perf_counter()
        try:
            self._solver = RadiositySolver(
                self._factors,
                self._ambient,
                self.emissivity[patch_boundary],
                areas,
                self.ambient_power[patch_boundary],
            )
        except np.linalg.LinAlgError as error:
            msg = (
                f"{self.name}: the radiosity balance is singular (a closed enclosure whose "
                "surfaces all have zero emissivity)"
            )
            raise SimulationError(msg) from error
        set_up = comm.allreduce(time.perf_counter() - started, op=MPI.MAX)
        weighted = view_factors.areas * sums
        row_sums = [
            float(
                weighted[patch_boundary == i].sum() / view_factors.areas[patch_boundary == i].sum()
            )
            for i in range(len(self.names))
        ]
        negative = sorted({self.names[patch_boundary[a]] for a in corrected.negative_ambient})
        self._details = {
            "method": self.settings.view_factors,
            "rays": self.settings.rays,
            "occluded": bool(view_factors.occluded),
            "facets": int(boundary.size),
            **({"curved": True} if curved else {}),
            **({"sectors": sectors} if sectors is not None else {}),
            "seconds": round(seconds, 3),
            "radiosity_set_up_seconds": round(set_up, 3),
            "cache": cache,
            "row_sums": row_sums,
            "facet_area_difference": float(np.abs(view_factors.areas / areas - 1).max()),
            "reciprocity_correction": corrected.reciprocity_correction,
            "summation_correction": corrected.summation_correction,
            "closure_residual": corrected.closure_residual,
            "ambient_factor_min": float(corrected.ambient_factors.min()),
            "ambient_factor_max": float(corrected.ambient_factors.max()),
            "negative_ambient": negative,
        }
        self._ready = True

    def _compile_forms(self, patch: Any, n_patches: int) -> Any:
        """Compile the emission and Jacobian forms; return the finite element patch areas.

        The areas are those of the boundary measure (``2 pi r ds`` on axisymmetric
        models), facet by facet, summed into patches.
        """
        import numpy as np
        import ufl
        from dolfinx import fem

        context = self.context
        v = ufl.TestFunction(self.u.function_space)
        w = ufl.TestFunction(self.space)
        trial = ufl.TrialFunction(self.space)
        one: Any = 1
        if context.mesh.geometry.cmaps[0].degree > 1:
            # The measure of a curved facet is not a polynomial. The zero term gives the areas
            # the quadrature degree of the emitted power, so the balance closes to round-off.
            one = 1 + fem.Constant(context.mesh, 0.0) * self.u**4
        area: Any = 0
        emission: Any = 0
        left: Any = 0
        right: Any = 0
        for i, s in enumerate(self.enclosure.surfaces):
            ds = context.ds([s.boundary])
            eps = float(self.emissivity[i])
            area = area + one * w * ds
            emission = emission + eps * STEFAN_BOLTZMANN * self.u**4 * w * ds
            left = left + eps * v * trial * ds
            right = right + 4 * eps * STEFAN_BOLTZMANN * self.u**3 * v * trial * ds
        vector = fem.assemble_vector(context.form(area))
        vector.scatter_reverse(_add())
        facet_areas = self._gather(vector.array[self._dofs])
        self._emission = context.form(emission)
        self._left = context.form(left)
        self._right = context.form(right)
        return np.bincount(patch, facet_areas, minlength=n_patches)

    def _view_factors(
        self, surface: Any, sectors: int | None
    ) -> tuple[Any, dict[str, Any] | None]:
        """Return the raw view factors, from the cache or computed, and the cache report."""
        from omphys_heat.infrastructure.radiation import (
            ViewFactorSettings,
            cache_file_name,
            compute_axisymmetric_view_factors,
            compute_view_factors,
            load_view_factors,
            save_view_factors,
            view_factor_key,
        )

        comm = self.context.mesh.comm
        settings = ViewFactorSettings(method=self.settings.view_factors, rays=self.settings.rays)
        directory = self._cache_directory()
        path = None
        loaded = None
        if directory is not None:
            key = view_factor_key(surface, settings, sectors)
            path = directory / cache_file_name(key)
            if comm.rank == 0:
                loaded = load_view_factors(path, surface, key)
            loaded = comm.bcast(loaded, root=0)
        if loaded is not None:
            result = loaded
        else:
            try:
                if sectors is None:
                    result = compute_view_factors(surface, settings, comm=comm)
                else:
                    result = compute_axisymmetric_view_factors(
                        surface, sectors, settings, comm=comm
                    )
            except ValueError as error:
                msg = f"{self.name}: view factors cannot be computed: {error}"
                raise SimulationError(msg) from error
        if path is None:
            return result, None
        written = loaded is None
        note = None
        if written and comm.rank == 0:
            try:
                save_view_factors(path, result)
            except OSError as error:  # the run goes on without the cache
                note = f"not written: {error}"
        note = comm.bcast(note, root=0)
        cache: dict[str, Any] = {"key": result.key, "hit": loaded is not None, "file": str(path)}
        if note is not None:
            cache["note"] = note
        return result, cache

    def _cache_directory(self) -> Path | None:
        """Where the view factors are cached: ``None`` without a cache."""
        if not self.settings.cache:
            return None
        if self.settings.cache_directory is not None:
            directory = Path(self.settings.cache_directory).expanduser()
            if not directory.is_absolute() and self.context.base_dir is not None:
                directory = self.context.base_dir / directory
            return directory
        if self.context.output_dir is None:
            return None
        return self.context.output_dir / "cache"


def _add() -> Any:
    """Dolfinx's insert mode that adds ghost contributions to their owners."""
    from dolfinx import la

    return la.InsertMode.add


def _facet_geometry(
    context: FenicsxContext, facets: Any, boundary: Any
) -> tuple[Any, Any, Any, list[int]]:
    """Nodes (towards the cavity) and boundary of the radiating facets, gathered.

    ``facets`` are the parent mesh's facets this process owns, ``boundary`` their
    boundary index. Returns the gathered vertices, shape ``(n, k, dim)`` (``k`` = 2
    segments, 3 triangles, 4 quadrilaterals in cyclic order), their middle nodes, the gathered
    boundary indices and the number of facets of each process. The middle nodes, shape
    ``(n, m, dim)``, are those of the edges in the order of the vertices (``m`` = 1 or 3);
    ``None`` where every facet is flat.

    Raises
    ------
    SimulationError
        If the mesh's cells are not supported.
    """
    import numpy as np
    from dolfinx.mesh import entities_to_geometry

    mesh = context.mesh
    topology = mesh.topology
    tdim = topology.dim
    fdim = tdim - 1
    cell_name = topology.cell_type.name
    vertices = _FACET_VERTICES.get(cell_name)
    if vertices is None or tdim < 2:  # pragma: no cover - the model refuses 1D
        msg = f"surface_to_surface radiation is not available on {cell_name} cells"
        raise SimulationError(msg)
    curved = mesh.geometry.cmaps[0].degree > 1
    if curved and vertices == 4:  # pragma: no cover - no reader or mesher makes them
        msg = "surface_to_surface radiation is not available on second-order hexahedra"
        raise SimulationError(msg)
    topology.create_connectivity(fdim, tdim)
    facet_to_cell = topology.connectivity(fdim, tdim)
    x = mesh.geometry.x[:, :tdim]  # a 2D mesh lies in the plane z = 0
    dofmap = mesh.geometry.dofmaps[0]
    if facets.size:
        nodes = entities_to_geometry(mesh, fdim, facets.astype(np.int32))[:, :vertices]
        if vertices == 4:  # quadrilateral: dolfinx numbers it 0 1 / 2 3, make it cyclic
            nodes = nodes[:, [0, 1, 3, 2]]
        coords = x[nodes]
        cells = np.array([facet_to_cell.links(f)[0] for f in facets])
        inside = x[dofmap[cells]].mean(axis=1)
        outward = coords.mean(axis=1) - inside
        flip = np.einsum("nd,nd->n", _normals(coords), outward) < 0
        coords[flip] = coords[flip][:, _REVERSED[vertices]]
    else:
        coords = np.zeros((0, vertices, tdim))
    middle = _middle_nodes(mesh, coords, facets) if curved else None
    gathered = mesh.comm.allgather((coords, middle, np.asarray(boundary, dtype=np.int64)))
    every = np.concatenate([c for c, _, _ in gathered])
    middles = None
    if middle is not None:
        middles = np.concatenate([m for _, m, _ in gathered])
        if np.abs(middles - _chord_middles(every)).max(initial=0.0) <= 1e-10 * np.ptp(every):
            middles = None
    return (
        every,
        middles,
        np.concatenate([b for _, _, b in gathered]),
        [int(c.shape[0]) for c, _, _ in gathered],
    )


def _chord_middles(coords: Any) -> Any:
    """Middle nodes of flat facets with the vertices ``coords`` (:func:`_facet_geometry`)."""
    import numpy as np

    if coords.shape[1] == 2:
        return coords.mean(axis=1, keepdims=True)
    return 0.5 * (coords + np.roll(coords, -1, axis=1))


def _middle_nodes(mesh: Any, coords: Any, facets: Any) -> Any:
    """Middle nodes of the owned facets of a second-order mesh (:func:`_facet_geometry`).

    ``coords`` are the facets' vertices, in the order wanted. The cell's map is evaluated at the
    middles of the facet in the reference cell, so no numbering of the nodes is assumed.
    """
    import basix
    import numpy as np

    topology = mesh.topology
    tdim = topology.dim
    k = coords.shape[1]
    middles = np.empty_like(_chord_middles(coords))
    if not facets.size:
        return middles
    topology.create_connectivity(tdim, tdim - 1)
    cell_facets = topology.connectivity(tdim, tdim - 1)
    facet_cells = topology.connectivity(tdim - 1, tdim)
    kind = basix.CellType[topology.cell_type.name]
    corners = basix.geometry(kind)
    local_facets = basix.topology(kind)[tdim - 1]
    x = mesh.geometry.x[:, :tdim]
    dofmap = mesh.geometry.dofmaps[0]
    element = mesh.geometry.cmaps[0]
    reference = [corners[np.asarray(f)] for f in local_facets]
    shapes = [
        _basis_at(element, np.concatenate([r, _chord_middles(r[None])[0]]), dofmap.shape[1])
        for r in reference
    ]
    for n, facet in enumerate(facets):
        cell = facet_cells.links(facet)[0]
        local = int(np.nonzero(cell_facets.links(cell) == facet)[0][0])
        nodes = shapes[local] @ x[dofmap[cell]]
        # Turn the facet's edges to the order of ``coords``.
        away = np.linalg.norm(coords[n][:, None] - nodes[None, :k], axis=-1)
        order = away.argmin(axis=1)
        if k == 2:
            middles[n] = nodes[k:]
            continue
        for e in range(k):
            pair = {int(order[e]), int(order[(e + 1) % k])}
            edge = next(i for i in range(k) if {i, (i + 1) % k} == pair)
            middles[n, e] = nodes[k + edge]
    return middles


def _basis_at(element: Any, points: Any, n: int) -> Any:
    """Values ``(p, n)`` of a coordinate element's ``n`` basis functions at reference points.

    The images of the points under the maps whose nodes are the columns of the identity. Values
    within round-off of 0 and 1 are made exact, so nodes come out as they are.
    """
    import numpy as np

    values = np.empty((points.shape[0], n))
    for column in range(n):
        nodes = np.zeros((n, points.shape[1]))
        nodes[column, 0] = 1.0
        values[:, column] = element.push_forward(points, nodes)[:, 0]
    near = np.rint(values)
    return np.where(np.abs(values - near) < 1e-12, near, values)


def _surface_mesh(coords: Any, middle: Any, patch: Any) -> Any:
    """Return the library's surface, quadrilaterals split in two triangles of one patch.

    ``middle`` are the middle nodes of curved facets, or ``None`` (:func:`_facet_geometry`).
    """
    import numpy as np

    from omphys_heat.infrastructure.radiation import SurfaceMesh

    if coords.shape[1] == 4:
        coords = np.concatenate([coords[:, [0, 1, 2]], coords[:, [0, 2, 3]]])
        patch = np.concatenate([patch, patch])
    n, k, dim = coords.shape
    return SurfaceMesh(
        coords.reshape(-1, dim), np.arange(n * k, dtype=np.int64).reshape(n, k), patch, middle
    )


def _normals(coords: Any) -> Any:
    """Unnormalised normals of segments (left of ``v0 -> v1``) or polygons (right hand)."""
    import numpy as np

    if coords.shape[-1] == 2:
        tangent = coords[:, 1] - coords[:, 0]
        return np.stack([-tangent[:, 1], tangent[:, 0]], axis=-1)
    return np.cross(coords[:, 1] - coords[:, 0], coords[:, 2] - coords[:, 0])
