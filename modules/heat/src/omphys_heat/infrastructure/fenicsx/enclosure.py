r"""Radiation enclosures of the heat formulation (ADR 0022, PR 4: ``patches: boundaries``).

Each enclosure of the ``surface_to_surface`` conditions of a setup becomes a
:class:`RadiationEnclosure`: one patch per named boundary, with a dolfinx constant
holding the patch's irradiation :math:`G_i` (W/m²). The heat residual gets, on each
radiating boundary :math:`\Gamma_i`,

.. math::

    \int_{\Gamma_i} \varepsilon_i \sigma T^4 v \, ds - \int_{\Gamma_i} \varepsilon_i G_i v \, ds,

emission local (a hot spot radiates more) and irradiation uniform over the patch.
:meth:`RadiationEnclosure.update` computes, from the temperature, the patch-mean emitted
powers :math:`E_i = (1/A_i) \int_{\Gamma_i} \varepsilon_i \sigma T^4 ds` and solves the
radiosity balance (:func:`~omphys_heat.infrastructure.radiation.radiosity.irradiation`)
for :math:`G`; the backend calls it before every residual evaluation of Newton's method
(a :class:`~omphys.infrastructure.fenicsx.NonlocalTerm`). :meth:`RadiationEnclosure.jacobian`
gives the derivative of the irradiation term, of rank at most the number of patches
(ADR 0022 option C, see :class:`~omphys.infrastructure.fenicsx.LowRankJacobian`):
with :math:`M = I - F\,\mathrm{diag}(1 - \varepsilon)`,

.. math::

    \frac{\partial G_i}{\partial T}[\delta T]
        = \sum_j (M^{-1} F)_{ij} \frac{1}{A_j}
          \int_{\Gamma_j} 4 \varepsilon_j \sigma T^3 \delta T \, ds,

so the residual's derivative adds :math:`\sum_{ij} \ell_i K_{ij} r_j^\mathsf{T}` with
:math:`\ell_i(v) = \int_{\Gamma_i} \varepsilon_i v\,ds`,
:math:`r_j(v) = \int_{\Gamma_j} 4 \varepsilon_j \sigma T^3 v\,ds` and
:math:`K = -M^{-1} F\,\mathrm{diag}(1/A)`. The net radiation leaving
boundary :math:`i`, :math:`\int_{\Gamma_i} \varepsilon_i (\sigma T^4 - G_i) ds`, is
reported as ``net_radiation`` (W; W/m on plane 2D models).

The first update prepares the enclosure:

- the facets of its boundaries are collected on every process, oriented outwards
  from the solid (towards the cavity), and gathered, so the radiating geometry is
  replicated (ADR 0022 §4);
- :func:`~omphys_heat.domain.surface_to_surface.check_patch_count`;
- the view factors (``discretization.surface_to_surface``: method and rays), read
  from the cache when it holds them (``cache/`` next to the results, or the shared
  directory given), otherwise computed with the facet rows distributed among the
  processes and written to the cache by the first process; on 2D axisymmetric models
  the boundary is revolved into
  :data:`~omphys_heat.infrastructure.radiation.view_factors.AXISYMMETRIC_SECTORS`
  sectors;
- :func:`~omphys_heat.domain.surface_to_surface.check_closure` on each closed surface
  (the 98 % check), then the reciprocity and summation correction.

dolfinx, mpi4py and numpy are imported inside the functions.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.physics import PhysicsSetup
from omphys.domain.shared import Identifier, InvariantViolationError
from omphys.infrastructure.fenicsx import FenicsxContext, LowRankJacobian
from omphys_heat.domain.surface_to_surface import (
    CONDITION,
    SOLVED_PATCHES,
    Enclosure,
    PatchKind,
    SurfaceToSurfaceSettings,
    check_closure,
    check_patch_count,
    enclosures,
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
    """Return the enclosures of the setup, built once per context and unknown.

    Raises
    ------
    SimulationError
        For patches the solver does not support yet (``facets``, ``{size: ...}``).
    """
    if not any(bc.type == CONDITION for bc in setup.boundary_conditions):
        return []
    stored = context.store.get(STORE_KEY)
    if stored is not None and stored[0] is u:
        return list(stored[1])
    settings = setup.discretization.section(CONDITION)
    if not isinstance(settings, SurfaceToSurfaceSettings):
        settings = SurfaceToSurfaceSettings()
    if settings.patches.value not in SOLVED_PATCHES:
        given = "{size: ...}" if settings.patches is PatchKind.SIZE else settings.patches.value
        default = " (the default)" if settings.patches is PatchKind.FACETS else ""
        msg = (
            f"physics {setup.label}: surface_to_surface with patches: {given}{default} is "
            "validated but not solved yet (ADR 0022 PR 5); give "
            "discretization.surface_to_surface.patches: boundaries for one patch per named "
            "boundary (uniform irradiation on each)"
        )
        raise SimulationError(msg)
    found = [RadiationEnclosure(context, e, settings, u) for e in enclosures(setup)]
    context.store[STORE_KEY] = (u, found)
    return found


class RadiationEnclosure:
    """One enclosure with one patch per named boundary (see the module docstring).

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
        """Create the irradiation constants; the geometry waits for the first update."""
        import numpy as np
        from dolfinx import default_scalar_type, fem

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
        self.irradiation = [
            fem.Constant(context.mesh, default_scalar_type(0.0)) for _ in enclosure.surfaces
        ]
        self.solves = 0
        self._ready = False
        self._details: dict[str, Any] = {}
        self._factors: Any = None
        self._ambient: Any = None
        self._areas: Any = None
        self._emitted: Any = None
        self._emission: list[Any] = []
        self._coupling: Any = None
        self._left: tuple[Any, ...] = ()
        self._right: tuple[Any, ...] = ()

    @property
    def name(self) -> str:
        """What the term is, for messages."""
        return f"surface-to-surface radiation in enclosure {self.enclosure.name}"

    def residual(self, u: Any, v: Any) -> Any:
        """``sum_i eps_i sigma u^4 v ds_i - eps_i G_i v ds_i``, W (per m on plane 2D models)."""
        form: Any = None
        for surface, g in zip(self.enclosure.surfaces, self.irradiation, strict=True):
            eps = surface.emissivity.si_value
            ds = self.context.ds([surface.boundary])
            term = eps * (STEFAN_BOLTZMANN * u**4 - g) * v * ds
            form = term if form is None else form + term
        return form

    def net_radiation(self, u: Any) -> dict[str, Any]:
        """Integrand of the net radiation leaving each boundary, ``eps (sigma u^4 - G)``."""
        return {
            str(surface.boundary): surface.emissivity.si_value * (STEFAN_BOLTZMANN * u**4 - g)
            for surface, g in zip(self.enclosure.surfaces, self.irradiation, strict=True)
        }

    def update(self, u: Any) -> None:
        """Set each irradiation constant from the temperature ``u`` (collective).

        Raises
        ------
        SimulationError
            On the first call, if the enclosure cannot be prepared (see the module
            docstring); later, if the balance is singular.
        """
        import numpy as np
        from dolfinx import fem
        from mpi4py import MPI

        from omphys_heat.infrastructure.radiation import irradiation

        if not self._ready:
            self._prepare()
        del u  # the forms are compiled on self.u, which holds the values
        local = np.array([fem.assemble_scalar(form) for form in self._emission], dtype=float)
        emitted = self.context.mesh.comm.allreduce(local, op=MPI.SUM) / self._areas
        try:
            g = irradiation(
                self._factors, self._ambient, self.emissivity, emitted, self.ambient_power
            )
        except np.linalg.LinAlgError as error:
            msg = (
                f"{self.name}: the radiosity balance is singular (a closed enclosure whose "
                "surfaces all have zero emissivity)"
            )
            raise SimulationError(msg) from error
        for constant, value in zip(self.irradiation, g, strict=True):
            constant.value = value
        self._emitted = emitted
        self.solves += 1

    def jacobian(self) -> LowRankJacobian:
        """Return the derivative of :meth:`residual` through the irradiation, at ``self.u``.

        See the module docstring; called by the backend after :meth:`update` (which
        prepares the enclosure), so the coupling matrix is known.
        """
        return LowRankJacobian(self._left, self._coupling, self._right)

    def report(self) -> dict[str, Any]:
        """Manifest entry: surfaces, view factors, corrections, cache and radiosity solves."""
        surfaces = []
        g = [float(c.value) for c in self.irradiation]
        net = []
        for i, surface in enumerate(self.enclosure.surfaces):
            flow = float(self._areas[i] * (self._emitted[i] - self.emissivity[i] * g[i]))
            net.append(flow)
            ambient = surface.ambient_temperature
            surfaces.append(
                {
                    "boundary": self.names[i],
                    "emissivity": float(self.emissivity[i]),
                    "ambient_temperature_K": None if ambient is None else ambient.si_value,
                    "area": float(self._areas[i]),
                    "irradiation_W_m2": g[i],
                    "net_radiation": flow,
                    "ambient_factor": float(self._ambient[i]),
                    "view_factors": {
                        other: float(self._factors[i, j]) for j, other in enumerate(self.names)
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
        rays = "" if details["method"] == "unobstructed" else f" with {details['rays']} rays"
        closed = "closed" if self.closed.all() else "open"
        summary = (
            f"enclosure {self.enclosure.name}, {len(self.names)} surfaces ({closed}, one patch "
            f"per boundary): view factors {details['method']}{rays} over {details['facets']} "
            f"facets in {details['seconds']:.3g} s ({cached}); corrections {corrections}; "
            f"{self.solves} radiosity solves; net radiation sums to {sum(net):.3g}"
        )
        return {
            "kind": str(CONDITION),
            "enclosure": str(self.enclosure.name),
            "patches": PatchKind.BOUNDARIES.value,
            "surfaces": surfaces,
            "net_radiation_sum": sum(net),
            "view_factors": details,
            "radiosity_solves": self.solves,
            "summary": summary,
        }

    # ------------------------------------------------------------------ set-up

    def _prepare(self) -> None:
        """Geometry, view factors (cache), checks and correction; compile the emission forms."""
        import numpy as np
        from dolfinx import fem
        from mpi4py import MPI

        from omphys_heat.infrastructure.radiation import (
            AXISYMMETRIC_SECTORS,
            OpenEnclosureError,
            ViewFactors,
            correct_view_factors,
        )

        context = self.context
        comm = context.mesh.comm
        name = self.enclosure.name
        try:
            check_patch_count(name, len(self.names), self.settings)
        except InvariantViolationError as error:
            raise SimulationError(str(error)) from error
        surface = _surface_mesh(context, self.names)
        sectors = AXISYMMETRIC_SECTORS if context.axisymmetric else None
        started = time.perf_counter()
        view_factors, cache = self._view_factors(surface, sectors)
        seconds = comm.allreduce(time.perf_counter() - started, op=MPI.MAX)
        one = fem.Constant(context.mesh, np.float64(1.0))
        areas = []
        self._emission = []
        for i, boundary in enumerate(self.enclosure.surfaces):
            ds = context.ds([boundary.boundary])
            areas.append(fem.assemble_scalar(context.form(one * ds)))
            eps = float(self.emissivity[i])
            self._emission.append(context.form(eps * STEFAN_BOLTZMANN * self.u**4 * ds))
        self._areas = comm.allreduce(np.array(areas, dtype=float), op=MPI.SUM)
        exchange = view_factors.exchange_areas
        symmetric = 0.5 * (exchange + exchange.T)
        sums = symmetric.sum(axis=1) / view_factors.areas
        # The balance uses the areas of the finite element boundary (E_i, net radiation):
        # the factors are corrected for reciprocity and summation in those areas, so the
        # net radiation of a closed enclosure is conserved exactly. They equal the facet
        # areas in 2D and 3D; on axisymmetric models the revolved facets are a little
        # smaller than the surface of revolution (by O(sectors^-2)).
        in_areas = ViewFactors(
            self._areas[:, None] * view_factors.factors,
            self._areas,
            view_factors.key,
            view_factors.occluded,
            view_factors.patch_order,
        )
        try:
            for i, boundary in enumerate(self.enclosure.surfaces):
                if self.closed[i]:
                    check_closure(boundary.boundary, name, float(sums[i]), self.settings)
            corrected = correct_view_factors(
                in_areas, closed=self.closed, tolerance=self.settings.closure_tolerance
            )
        except (InvariantViolationError, OpenEnclosureError) as error:
            raise SimulationError(str(error)) from error
        self._factors = corrected.factors
        self._ambient = corrected.ambient_factors
        self._compile_jacobian()
        facet_areas = float(np.abs(view_factors.areas / self._areas - 1).max())
        self._details = {
            "method": self.settings.view_factors,
            "rays": self.settings.rays,
            "occluded": bool(view_factors.occluded),
            "facets": surface.n_facets,
            **({"sectors": sectors} if sectors is not None else {}),
            "seconds": round(seconds, 3),
            "cache": cache,
            "row_sums": [float(x) for x in sums],
            "facet_area_difference": facet_areas,
            "reciprocity_correction": corrected.reciprocity_correction,
            "summation_correction": corrected.summation_correction,
            "closure_residual": corrected.closure_residual,
            "ambient_factor_min": float(corrected.ambient_factors.min()),
            "ambient_factor_max": float(corrected.ambient_factors.max()),
            "negative_ambient": [self.names[a] for a in corrected.negative_ambient],
        }
        self._ready = True

    def _compile_jacobian(self) -> None:
        """Forms and coupling matrix of :meth:`jacobian` (see the module docstring)."""
        import numpy as np
        import ufl

        n = self.emissivity.size
        system = np.eye(n) - self._factors * (1.0 - self.emissivity)[None, :]
        try:
            self._coupling = -np.linalg.solve(system, self._factors) / self._areas[None, :]
        except np.linalg.LinAlgError:  # update raises the clear message
            self._coupling = np.zeros((n, n))
        v = ufl.TestFunction(self.u.function_space)
        left, right = [], []
        for i, surface in enumerate(self.enclosure.surfaces):
            ds = self.context.ds([surface.boundary])
            eps = float(self.emissivity[i])
            left.append(self.context.form(eps * v * ds))
            right.append(self.context.form(4 * eps * STEFAN_BOLTZMANN * self.u**3 * v * ds))
        self._left = tuple(left)
        self._right = tuple(right)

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


def _surface_mesh(context: FenicsxContext, boundaries: list[str]) -> Any:
    """Return the facets of ``boundaries``, towards the cavity, gathered on every process.

    Each named boundary is one patch, in the order given. Facets are those each process
    owns, so every facet comes once.

    Raises
    ------
    SimulationError
        If a boundary has no facet, or the mesh's cells are not supported.
    """
    import numpy as np
    from dolfinx.mesh import entities_to_geometry

    from omphys_heat.infrastructure.radiation import SurfaceMesh

    mesh = context.mesh
    topology = mesh.topology
    tdim = topology.dim
    fdim = tdim - 1
    cell_name = topology.cell_type.name
    vertices = _FACET_VERTICES.get(cell_name)
    if vertices is None or tdim < 2:  # pragma: no cover - the model refuses 1D
        msg = f"surface_to_surface radiation is not available on {cell_name} cells"
        raise SimulationError(msg)
    topology.create_connectivity(fdim, tdim)
    facet_to_cell = topology.connectivity(fdim, tdim)
    owned = topology.index_map(fdim).size_local
    x = mesh.geometry.x[:, :tdim]  # a 2D mesh lies in the plane z = 0
    dofmap = mesh.geometry.dofmaps[0]
    coordinates = []
    patches = []
    for index, name in enumerate(boundaries):
        facets = context.facet_tags.find(context.boundary_tag(Identifier(name)))
        facets = facets[facets < owned]
        if facets.size == 0:
            coordinates.append(np.zeros((0, min(vertices, 3), tdim)))
            continue
        nodes = entities_to_geometry(mesh, fdim, facets.astype(np.int32))[:, :vertices]
        if vertices == 4:  # quadrilateral: dolfinx numbers it 0 1 / 2 3, make it cyclic
            nodes = nodes[:, [0, 1, 3, 2]]
        coords = x[nodes]
        cells = np.array([facet_to_cell.links(f)[0] for f in facets])
        inside = x[dofmap[cells]].mean(axis=1)
        outward = coords.mean(axis=1) - inside
        flip = np.einsum("nd,nd->n", _normals(coords), outward) < 0
        coords[flip] = coords[flip][:, _REVERSED[vertices]]
        if vertices == 4:
            coords = np.concatenate([coords[:, [0, 1, 2]], coords[:, [0, 2, 3]]])
        coordinates.append(coords)
        patches.append(np.full(coords.shape[0], index, dtype=np.int64))
    local = (
        np.concatenate(coordinates) if coordinates else np.zeros((0, tdim, tdim)),
        np.concatenate(patches) if patches else np.zeros(0, dtype=np.int64),
    )
    gathered = mesh.comm.allgather(local)
    coords = np.concatenate([c for c, _ in gathered])
    patch = np.concatenate([p for _, p in gathered])
    counts = np.bincount(patch, minlength=len(boundaries))
    empty = [boundaries[i] for i in np.nonzero(counts == 0)[0]]
    if empty:
        msg = f"surface_to_surface boundary {empty[0]} has no facet on the mesh"
        raise SimulationError(msg)
    n = coords.shape[0]
    k = coords.shape[1]
    return SurfaceMesh(
        coords.reshape(-1, tdim), np.arange(n * k, dtype=np.int64).reshape(n, k), patch
    )


def _normals(coords: Any) -> Any:
    """Unnormalised normals of segments (left of ``v0 -> v1``) or polygons (right hand)."""
    import numpy as np

    if coords.shape[-1] == 2:
        tangent = coords[:, 1] - coords[:, 0]
        return np.stack([-tangent[:, 1], tangent[:, 0]], axis=-1)
    return np.cross(coords[:, 1] - coords[:, 0], coords[:, 2] - coords[:, 0])
