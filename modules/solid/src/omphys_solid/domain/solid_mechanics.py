r"""Declarative description of solid mechanics: linear elasticity and hyperelasticity.

Strong form, for the displacement :math:`\mathbf{u}` in m, small strains
:math:`\boldsymbol{\varepsilon} = \tfrac12 (\nabla \mathbf{u} + \nabla \mathbf{u}^T)`
and an isotropic linear elastic material,
:math:`\boldsymbol{\sigma} = \lambda \operatorname{tr}(\boldsymbol{\varepsilon}) \mathbf{I}
+ 2 \mu \boldsymbol{\varepsilon}` in Pa:

.. math::

    -\nabla \cdot \boldsymbol{\sigma} = \mathbf{f}

with the Lamé parameters from Young's modulus :math:`E` (Pa) and Poisson's
ratio :math:`\nu`: :math:`\mu = E / (2 (1 + \nu))`,
:math:`\lambda = E \nu / ((1 + \nu)(1 - 2 \nu))`. :math:`\mathbf{f}` (N/m³) is a
body force per unit volume, or :math:`\rho \mathbf{g}` for gravity.

Boundaries: a fixed support (:math:`\mathbf{u} = 0`), a prescribed
displacement (some or all components, the others free), a traction vector
:math:`\boldsymbol{\sigma} \mathbf{n} = \mathbf{t}` (Pa) or a pressure
:math:`\boldsymbol{\sigma} \mathbf{n} = -p \mathbf{n}` (positive pushes on the
body). Boundaries without a condition are free (:math:`\boldsymbol{\sigma}
\mathbf{n} = 0`). A traction or a pressure may share a boundary with a
prescribed displacement (or a fixed support), e.g. a roller carrying a load:
the load then acts on the free components only, since the test functions
vanish along the fixed ones, and its part along the fixed components is taken
up by the support (it shows in the reaction force, not in the displacement).

Interfaces between two regions (ADR 0020): ``elastic_interface`` joins them by a
linear spring layer without thickness. The displacement jumps by :math:`[\mathbf{u}] =
\mathbf{u}_a - \mathbf{u}_b` and the traction, continuous, is :math:`-\boldsymbol{\sigma}
\mathbf{n} = k_n ([\mathbf{u}] \cdot \mathbf{n}) \mathbf{n} + k_t [\mathbf{u}]_t`, with
:math:`\mathbf{n}` from the first region of ``between`` (:math:`a`) into the second
(:math:`b`) and the stiffnesses in N/m³. It is a bonded joint, not a contact that opens:
it resists tension as it resists compression. Linear elasticity in stationary steps only.

Vector data are given by component: ``displacement_x``, ``traction_y``,
``force_density_z``... with the coordinate names of the model's space (``x``,
``y`` in 2D; ``x``, ``y``, ``z`` in 3D; ``r``, ``z`` in 2D axisymmetric; see
:func:`components`). A component left out of a traction, a body force or
gravity is zero; left out of a prescribed displacement it is free (a roller).

Two physics interfaces share these conditions: ``solid_mechanics`` (3D, 2D
axisymmetric, and plane 2D in plane strain, :math:`\varepsilon_{zz} = 0`, for a
long body) and ``solid_mechanics_plane_stress`` (plane 2D only, in plane stress,
:math:`\sigma_{zz} = 0`, for a thin plate). Plane 2D results are per metre of
depth. The weak form lives in ``omphys_solid.infrastructure.fenicsx``. This
module is pure Python.

Natural frequencies and mode shapes come from ``eigenfrequency`` steps (ADR 0028):
:math:`\mathbf{K} \boldsymbol{\phi} = \omega^2 \mathbf{M} \boldsymbol{\phi}` with the
mass of the density, which the material then needs.

A model chooses Lagrange elements of degree 1 or 2 for the displacement
(``discretization: {degree: 1}``, ADR 0017); each is verified by MMS. P2 is the
default (ADR 0091): P1 elements are stiff in bending (shear locking).

Both interfaces are quasi-static (no inertia, ADR 0018): in a transient step
the displacement is the stationary solution at each instant, with that
instant's loads and the fields it reads (a thermal stress follows the
temperature). A setup with ``dynamics: dynamic`` is solved with inertia instead
(elastodynamics, :math:`\rho \ddot{\mathbf{u}} - \nabla \cdot \boldsymbol{\sigma} =
\mathbf{f}`, generalized-alpha, ADR 0028), from rest unless a previous step or an
initial value says otherwise.

Large deformations (ADR 0034): ``solid_mechanics`` offers the option
``material_model``: ``linear_elastic`` (the default, small strains),
``saint_venant_kirchhoff`` or ``neo_hookean`` (compressible). The last two are
hyperelastic, solved in the total Lagrangian form with Newton's method, from the
same :math:`E` and :math:`\nu` (:math:`\mu` and :math:`\lambda` as above), so
they reduce to linear elasticity for small strains. Their tractions and body
forces are per unit of reference area and volume; the pressure follows the
deformed surface. Loads are applied in increments with a transient step, solved
quasi-statically at each instant from the previous one (loads that grow with
``t``). ``solid_mechanics_plane_stress`` offers ``material_model`` too, with
``linear_elastic``, ``saint_venant_kirchhoff`` and ``neo_hookean``: the
out-of-plane stretch :math:`\lambda_3` of the thin plate follows, at each point,
from :math:`S_{33} = 0` (in closed form for Saint Venant-Kirchhoff, by a local
Newton iteration for neo-Hookean), and its thickness changes with it. With
``dynamics: dynamic`` the hyperelastic models are solved with inertia too
(nonlinear elastodynamics, :math:`\rho \ddot{\mathbf{u}} - \operatorname{Div}
\mathbf{P} = \mathbf{f}_0`): generalized-alpha with Newton's method at every
step (ADR 0028, note of 2026-12-11).

Nearly incompressible and incompressible materials (ADR 0037): the option
``formulation: mixed`` solves the displacement together with the pressure
:math:`p = -\tfrac13 \operatorname{tr} \boldsymbol{\sigma}` (Pa) on Taylor-Hood
elements (displacement P2, pressure P1; ``discretization: {degree: 2}``), which
do not lock as :math:`\nu \to 0.5`; :math:`\nu = 0.5` itself is then allowed
(exact incompressibility). It applies to ``linear_elastic`` (the same material:
:math:`\boldsymbol{\sigma} = 2 \mu \operatorname{dev} \boldsymbol{\varepsilon} - p
\mathbf{I}`, :math:`p = -K \operatorname{tr} \boldsymbol{\varepsilon}`, with the bulk
modulus :math:`K = E / (3 (1 - 2 \nu))`) and to ``incompressible_neo_hookean``, the
uncoupled neo-Hookean :math:`\psi = \tfrac{\mu}{2} (\bar I_1 - 3) + \tfrac{K}{2}
(J - 1)^2` for rubber-like materials, which needs it. The pressure is written as
the derived field ``pressure``.

Both interfaces offer ``stress_field``: ``continuous`` (the default) projects the
written stresses onto continuous Lagrange elements of the displacement's degree;
``discontinuous`` onto discontinuous Lagrange elements of one degree less (DG0 for
P1), cell by cell, so a stress that jumps between two materials keeps its jump.
"""

from __future__ import annotations

from collections.abc import Iterator

from omphys.domain.expressions import Dependence
from omphys.domain.geometry import Space
from omphys.domain.materials import ConstantModel, PropertyModel, TabulatedModel
from omphys.domain.model import SimulationModel
from omphys.domain.physics import (
    BoundaryCondition,
    BoundaryConditionKind,
    BoundaryConditionType,
    FieldRank,
    FieldVariable,
    Finding,
    ParameterSpec,
    PhysicsInterface,
    PhysicsOption,
    PhysicsSetup,
    Placement,
    Severity,
    SolvedField,
    Source,
    SourceType,
)
from omphys.domain.property_needs import (
    TIME_READ,
    missing_properties,
    models_of,
    names_read,
    space_only,
)
from omphys.domain.shared import Identifier, InvariantViolationError, Quantity
from omphys.domain.study import (
    Buckling,
    Eigenfrequency,
    Eigenvalue,
    Normalization,
    Prestress,
    Stationary,
    Step,
    Transient,
)

AXES = ("x", "y", "z", "r")
"""Every component name a vector parameter may carry; :func:`components` says which apply."""

SPACE = frozenset({Dependence.SPACE})
SPACE_TIME = frozenset({Dependence.SPACE, Dependence.TIME})
"""Loads and prescribed displacements may vary in space and time (load increments)."""


def components(space: Space) -> tuple[str, ...]:
    """Names of the vector components in a model's space: its coordinate names.

    ``("x", "y")`` in plane 2D, ``("x", "y", "z")`` in 3D and ``("r", "z")``
    in 2D axisymmetric.

    Raises
    ------
    InvariantViolationError
        For a 1D model: solid mechanics needs at least two dimensions.
    """
    if space is Space.LINE:
        msg = "solid mechanics needs a 2d, 2d_axisymmetric or 3d model, not 1d"
        raise InvariantViolationError(msg)
    return space.coordinates


def _spec(name: str, unit: str, description: str, **kw: object) -> ParameterSpec:
    return ParameterSpec(Identifier(name), unit, description=description, **kw)  # type: ignore[arg-type]


def _vector(
    prefix: str, unit: str, what: str, varies_in: frozenset[Dependence] = SPACE_TIME
) -> tuple[ParameterSpec, ...]:
    """Return the optional components ``<prefix>_x``, ``_y``, ``_z`` and ``_r`` of a vector."""
    return tuple(
        _spec(
            f"{prefix}_{axis}",
            unit,
            f"{what}, {axis} component.",
            required=False,
            varies_in=varies_in,
        )
        for axis in AXES
    )


BOUNDARY_CONDITIONS = (
    BoundaryConditionType(
        Identifier("fixed"),
        BoundaryConditionKind.DIRICHLET,
        (),
        description="Fixed support: every displacement component is zero.",
        placement=Placement.ANY,
        title="Fixed support",
        synonyms=("clamped", "built-in", "anchor"),
        symbol="fixed",
    ),
    BoundaryConditionType(
        Identifier("prescribed_displacement"),
        BoundaryConditionKind.DIRICHLET,
        _vector("displacement", "m", "Prescribed displacement"),
        description=(
            "Prescribed displacement of the components given (at least one); the others "
            "are free, so displacement_x: 0 m alone is a roller."
        ),
        placement=Placement.ANY,
        synonyms=("roller", "symmetry", "imposed"),
        symbol="guided",
    ),
    BoundaryConditionType(
        Identifier("traction"),
        BoundaryConditionKind.NEUMANN,
        _vector("traction", "Pa", "Traction (force per unit area) on the body"),
        description=(
            "Traction vector sigma . n = t; components left out are zero. It may share a "
            "boundary with a prescribed_displacement (a loaded roller): it then acts on the "
            "free components, and its part along the fixed ones goes to the reaction."
        ),
        with_essential=True,
        synonyms=("force", "load", "shear"),
        symbol="force",
    ),
    BoundaryConditionType(
        Identifier("total_force"),
        BoundaryConditionKind.NEUMANN,
        _vector(
            "force",
            "N",
            "Total force on the body, per metre of depth in plane 2D",
            frozenset({Dependence.TIME}),
        ),
        description=(
            "Total force, spread evenly over the boundaries given: the traction is the force "
            "divided by their area together, measured on the mesh before it deforms, and it "
            "keeps its direction. Components left out are zero. Instead of traction; like it, it "
            "may share a boundary with a prescribed_displacement. force_r is the outward push "
            "added up around the axis, not a net force."
        ),
        with_essential=True,
        synonyms=("load", "newtons"),
        symbol="force",
        total_of=Identifier("traction"),
    ),
    BoundaryConditionType(
        Identifier("pressure"),
        BoundaryConditionKind.NEUMANN,
        (
            _spec(
                "pressure",
                "Pa",
                "Pressure on the boundary, above that on the free faces; positive pushes on the "
                "body.",
                varies_in=SPACE_TIME,
            ),
        ),
        description=(
            "Normal pressure: sigma . n = -p n. Like traction, it may share a boundary "
            "with a prescribed_displacement; its part along the fixed components goes to "
            "the reaction."
        ),
        with_essential=True,
        synonyms=("force", "load"),
        symbol="pressure",
    ),
    BoundaryConditionType(
        Identifier("elastic_interface"),
        BoundaryConditionKind.CONTACT,
        (
            _spec(
                "normal_stiffness",
                "N/m**3",
                "Normal stiffness k_n (> 0), traction per unit of normal jump; the same in "
                "tension and in compression.",
                minimum=Quantity.of(0, "N/m**3"),
                exclusive_minimum=True,
                varies_in=SPACE_TIME,
            ),
            _spec(
                "tangential_stiffness",
                "N/m**3",
                "Tangential stiffness k_t (>= 0), traction per unit of tangential jump; 0 "
                "lets the sides slide freely.",
                minimum=Quantity.of(0, "N/m**3"),
                varies_in=SPACE_TIME,
            ),
        ),
        description=(
            "Linear springs between two regions (an adhesive, a joint): the displacement "
            "jumps and the traction is k_n and k_t times the jump. A bonded joint: it also "
            "resists tension and never opens."
        ),
        placement=Placement.INTERFACE,
        synonyms=("spring", "adhesive", "glue", "joint"),
    ),
)

ELASTIC_INTERFACE = "elastic_interface"
"""The condition that joins two regions by springs (ADR 0020)."""

SOURCES = (
    SourceType(
        Identifier("body_force"),
        _vector("force_density", "N/m**3", "Body force per unit volume"),
        description="Body force per unit volume f; components left out are zero.",
        synonyms=("volume force", "load"),
    ),
    SourceType(
        Identifier("gravity"),
        _vector("acceleration", "m/s**2", "Gravitational acceleration"),
        description="Weight rho g, with the material's density; components left out are zero.",
        synonyms=("weight",),
    ),
)

MATERIAL_PROPERTIES = (
    _spec(
        "youngs_modulus",
        "Pa",
        "Young's modulus E.",
        title="Young's modulus",
        minimum=Quantity.of(0, "Pa"),
        exclusive_minimum=True,
    ),
    _spec(
        "poissons_ratio",
        "",
        "Poisson's ratio nu; 0.5 (incompressible) only with formulation: mixed.",
        title="Poisson's ratio",
        minimum=Quantity.of(-1, ""),
        maximum=Quantity.of(0.5, ""),
        exclusive_minimum=True,
    ),
    _spec(
        "density",
        "kg/m**3",
        "Density rho, for gravity and inertia (transient steps and natural modes).",
        required=False,
        needed_by_transient=True,
    ),
)

VECTOR_PREFIXES = {
    "prescribed_displacement": "displacement",
    "traction": "traction",
    "total_force": "force",
    "body_force": "force_density",
    "gravity": "acceleration",
}
"""Prefix of the vector components of each condition and source."""


def solid_rules(setup: PhysicsSetup, space: Space) -> Iterator[Finding]:
    """Check a setup against the model's space (``PhysicsInterface.rules``).

    Refuses a 1D model, plane stress outside plane 2D, a vector component the
    space does not have (``traction_z`` in 2D, ``displacement_x`` when
    axisymmetric) and a ``prescribed_displacement`` or a ``total_force`` without any component.
    """
    if space is Space.LINE:
        yield Finding("solid mechanics needs a 2d, 2d_axisymmetric or 3d model, not 1d")
        return
    if setup.interface.name == Identifier("solid_mechanics_plane_stress") and (
        space is not Space.PLANE
    ):
        yield Finding(
            f"plane stress is for plane 2d models; use solid_mechanics on a {space.value} model"
        )
        return
    axes = components(space)
    groups: tuple[tuple[str, tuple[BoundaryCondition | Source, ...]], ...] = (
        ("boundary_conditions", setup.boundary_conditions),
        ("sources", setup.sources),
    )
    for where, items in groups:
        for index, item in enumerate(items):
            prefix = VECTOR_PREFIXES.get(str(item.type))
            if prefix is None:
                continue
            given = [str(n) for n in item.parameters.names if str(n).startswith(f"{prefix}_")]
            for name in given:
                if name.removeprefix(f"{prefix}_") not in axes:
                    yield Finding(
                        f"{item.type} gives {name}, but the components of a {space.value} "
                        f"model are {', '.join(axes)}",
                        (where, index, name),
                    )
            if str(item.type) in ("prescribed_displacement", "total_force") and not any(
                name.removeprefix(f"{prefix}_") in axes for name in given
            ):
                yield Finding(
                    f"{item.type} gives no component; give some of "
                    + ", ".join(f"{prefix}_{a}" for a in axes),
                    (where, index),
                )
    yield from _absorbed_loads(setup.boundary_conditions, axes)


LOADS = frozenset({"traction", "total_force", "pressure"})
"""Boundary loads that act only on the free components of their boundary."""


def _absorbed_loads(
    conditions: tuple[BoundaryCondition, ...], axes: tuple[str, ...]
) -> Iterator[Finding]:
    """Warn of a load on a boundary whose every component is prescribed.

    A ``traction``, ``total_force`` or ``pressure`` next to ``fixed`` (or a
    ``prescribed_displacement`` giving every component) on the same boundary
    is accepted, but the whole load goes into the reaction and moves nothing:
    most likely a mistake in the model (author's decision of 2026-12-13).
    """
    clamped: set[Identifier] = set()
    for condition in conditions:
        kind = str(condition.type)
        given = {
            str(n).removeprefix("displacement_")
            for n in condition.parameters.names
            if str(n).startswith("displacement_")
        }
        if kind == "fixed" or (kind == "prescribed_displacement" and set(axes) <= given):
            clamped.update(condition.boundaries)
    for index, condition in enumerate(conditions):
        if str(condition.type) not in LOADS:
            continue
        held = [str(b) for b in condition.boundaries if b in clamped]
        if held:
            yield Finding(
                f"{condition.type} on {', '.join(held)}, where every displacement component "
                "is prescribed: the whole load goes into the reaction and deforms nothing",
                ("boundary_conditions", index),
                severity=Severity.WARNING,
            )


DISPLACEMENT = FieldVariable(
    Identifier("displacement"),
    "m",
    rank=FieldRank.VECTOR,
    description="Displacement.",
    initial_varies_in=SPACE,
    time_order=2,
    rate_name=Identifier("velocity"),
)
"""Second order in time: the mass form is the inertia ``rho u . v`` (ADR 0028).

Initial values (``initial:``) by component or whole, constants or expressions in
space: ``displacement_x``, ``velocity_z``; components left out start at zero."""

MATERIAL_MODEL = PhysicsOption(
    Identifier("material_model"),
    ("linear_elastic", "saint_venant_kirchhoff", "neo_hookean", "incompressible_neo_hookean"),
    "linear_elastic",
    description=(
        "Constitutive model: linear_elastic (small strains), or the hyperelastic "
        "saint_venant_kirchhoff and neo_hookean (compressible), for large deformations, "
        "and incompressible_neo_hookean (uncoupled, nearly incompressible to incompressible "
        "rubber; needs formulation: mixed)."
    ),
    not_adaptive=("saint_venant_kirchhoff", "neo_hookean", "incompressible_neo_hookean"),
    choice_titles=(
        ("saint_venant_kirchhoff", "Saint Venant-Kirchhoff"),
        ("neo_hookean", "Neo-Hookean"),
        ("incompressible_neo_hookean", "Neo-Hookean (incompressible)"),
    ),
)
"""The ``material_model`` option of ``solid_mechanics`` (ADR 0034, ADR 0037)."""

PLANE_STRESS_MATERIAL_MODEL = PhysicsOption(
    Identifier("material_model"),
    ("linear_elastic", "saint_venant_kirchhoff", "neo_hookean"),
    "linear_elastic",
    description=(
        "Constitutive model of the thin plate: linear_elastic (small strains), or the "
        "hyperelastic saint_venant_kirchhoff and neo_hookean (compressible), for large "
        "deformations, with the out-of-plane stretch from S33 = 0."
    ),
    not_adaptive=("saint_venant_kirchhoff", "neo_hookean"),
    choice_titles=(
        ("saint_venant_kirchhoff", "Saint Venant-Kirchhoff"),
        ("neo_hookean", "Neo-Hookean"),
    ),
)
"""The ``material_model`` option of ``solid_mechanics_plane_stress`` (ADR 0034)."""

FORMULATION = PhysicsOption(
    Identifier("formulation"),
    ("displacement", "mixed"),
    "displacement",
    description=(
        "Unknowns: displacement only, or mixed displacement and pressure (Taylor-Hood P2-P1, "
        "discretization degree 2) for nearly incompressible and incompressible materials "
        "(poissons_ratio up to 0.5), with linear_elastic or incompressible_neo_hookean."
    ),
    not_adaptive=("mixed",),
    mixed=("mixed",),
)
"""The ``formulation`` option of ``solid_mechanics`` (ADR 0037)."""

STRESS_FIELD = PhysicsOption(
    Identifier("stress_field"),
    ("continuous", "discontinuous"),
    "continuous",
    description=(
        "Elements of the written stresses (von_mises_stress, cauchy_stress_<ij>): continuous "
        "Lagrange of the displacement's degree (smooth), or discontinuous Lagrange of one "
        "degree less (cell by cell), which keeps the stress jumps between materials."
    ),
)
"""The ``stress_field`` option of both interfaces: how the derived stresses are projected."""

PRESSURE_DIRECTION = PhysicsOption(
    Identifier("pressure_direction"),
    ("automatic", "fixed", "follows_surface"),
    "automatic",
    description=(
        "What a pressure does as the surface turns, in buckling steps and in modes with "
        "prestress: previous: follows_surface (automatic too) turns with the surface, as the "
        "pressure of a fluid, and fixed keeps its direction (a dead load). For linear_elastic; "
        "the pressure on a hyperelastic solid always follows the surface."
    ),
    title="Direction of a pressure",
    choice_titles=(("fixed", "Fixed direction"), ("follows_surface", "Follows the surface")),
    only_with=("material_model", "linear_elastic"),
)
"""The ``pressure_direction`` option of both interfaces (ADR 0081).

``automatic`` is ``follows_surface``, with a note in the steps where it counts
(:func:`following_pressure_note`)."""

MIXED_MODELS = ("linear_elastic", "incompressible_neo_hookean")
"""Material models the mixed formulation solves."""


def mixed_rules(setup: PhysicsSetup, space: Space) -> Iterator[Finding]:
    """Check the ``formulation`` option against the material model and the degree (ADR 0037).

    ``incompressible_neo_hookean`` needs ``formulation: mixed``; the mixed form
    takes ``linear_elastic`` or ``incompressible_neo_hookean``, displacement
    elements of degree 2 (Taylor-Hood with P1 pressure).
    """
    if FORMULATION not in setup.interface.options:
        return
    model = setup.option("material_model")
    mixed = setup.option("formulation") == "mixed"
    if model == "incompressible_neo_hookean" and not mixed:
        yield Finding(
            "material_model incompressible_neo_hookean is solved with the pressure as an "
            "unknown: add formulation: mixed (and discretization: {degree: 2})",
            ("options", "formulation"),
        )
        return
    if not mixed:
        return
    if model not in MIXED_MODELS:
        yield Finding(
            f"formulation mixed takes material_model {' or '.join(MIXED_MODELS)}, not {model}",
            ("options", "material_model"),
        )
    if setup.discretization.degree != 2:
        yield Finding(
            "formulation mixed uses Taylor-Hood elements (displacement P2, pressure P1): "
            f"set discretization: {{degree: 2}}, not {setup.discretization.degree}",
            ("discretization", "degree"),
        )


def elastic_interface_rules(setup: PhysicsSetup, space: Space) -> Iterator[Finding]:
    """Refuse an ``elastic_interface`` outside linear elasticity in the displacement (ADR 0020).

    The steps, solvers and couplings a jumping vector field does not take are the core's to
    refuse (:meth:`~omphys.domain.model.SimulationModel.broken_vector_refusals`).
    """
    chosen = {str(o.name): setup.option(o.name) for o in setup.interface.options}
    allowed = {"material_model": "linear_elastic", "formulation": "displacement"}
    for index, condition in enumerate(setup.boundary_conditions):
        if str(condition.type) != ELASTIC_INTERFACE:
            continue
        for name, only in allowed.items():
            if chosen.get(name, only) != only:
                yield Finding(
                    f"{ELASTIC_INTERFACE} is solved with {name}: {only} only, not "
                    f"{chosen[name]} (ADR 0020)",
                    ("boundary_conditions", index, "type"),
                )


def support_rules(setup: PhysicsSetup, space: Space) -> Iterator[Finding]:
    """Refuse a static solid with a component of the displacement that no condition prescribes.

    The whole model can then translate along it without any force, whatever its shape and its
    elastic interfaces, and the matrix is singular (``static_rules``). The run checks the rest
    (each part, rotations). A radial translation is not a rigid motion. Without any support
    the words are the same in every space: the GUI compares them to tell what fits a space.
    """
    given: set[str] = set()
    for condition in setup.boundary_conditions:
        if str(condition.type) == "fixed":
            return
        if str(condition.type) == "prescribed_displacement":
            given |= {str(n).removeprefix("displacement_") for n in condition.parameters.names}
    singular = (
        "without inertia the solve is singular, even if the loads balance; add fixed, or "
        "prescribed_displacement"
    )
    if not given:
        text = f"no condition holds the solid, which can move as a rigid body: {singular}"
    else:
        axes = () if space is Space.LINE else components(space)
        free = [axis for axis in axes if axis not in given and axis != "r"]
        if not free:
            return
        text = (
            f"no condition prescribes the displacement along {', '.join(free)}, so the solid can "
            f"move that way as a rigid body: {singular} with "
            + ", ".join(f"displacement_{axis}" for axis in free)
        )
    yield Finding(text, ("boundary_conditions",))


LARGE_DISPLACEMENT = 0.1
"""Displacement, over the longest side of the body, past which small strains no longer hold.

A cantilever whose tip goes down by a tenth of its length is off by less than one per cent.
"""

LARGE_STRAIN = 0.05
"""Mean strain of a region past which a linear law no longer holds."""


def linear_limits(
    model: SimulationModel, setup: PhysicsSetup, step: Step, solved: SolvedField
) -> Iterator[str]:
    """Say that a linear solid moved or strained too much (``PhysicsInterface.result_rules``)."""
    del model, step
    if setup.option("material_model") != "linear_elastic":
        return
    length = solved.measures.length()
    if solved.spread > LARGE_DISPLACEMENT * length:
        what = f"the solid moves by {solved.spread:.3g} m, and its longest side has {length:.3g} m"
    else:
        strains = solved.measures.strains()
        region = max(strains, key=lambda name: strains[name], default=None)
        if region is None or strains[region] <= LARGE_STRAIN:
            return
        what = f"the mean strain of region {region} is {100 * strains[region]:.3g} %"
    yield (
        f"{what}: material_model linear_elastic is for small displacements and strains, so the "
        "result is approximate at best. Check the unit of the Young's modulus and of the loads; "
        "if the body does deform that much, use a hyperelastic model such as neo_hookean"
    )


def low_degree_note(setup: PhysicsSetup, step: Step) -> str | None:
    """Say that degree 1 elements are stiff in bending, or ``None`` for a higher degree."""
    del step
    if setup.discretization.degree != 1:
        return None
    return (
        "elements of degree 1 are stiff in bending: deflections and stresses of beams, plates "
        "and thin walls may come out much too small. discretization: {degree: 2} avoids it"
    )


def mixed_buckling_rule(setup: PhysicsSetup, step: Step) -> Iterator[Finding]:
    """Refuse to scale the buckling modes of a mixed hyperelastic model by its stiffness.

    ``phi^T K phi`` is not positive for every mode there (ADR 0051).
    """
    model = setup.option("material_model")
    if (
        isinstance(step, Buckling)
        and step.normalization is Normalization.STIFFNESS
        and setup.mixed
        and model != "linear_elastic"
    ):
        yield Finding(
            f"a buckling step of material_model {model} with formulation mixed does not take "
            "normalization: stiffness (its stiffness is indefinite); use max (ADR 0051)",
            ("options", "material_model"),
        )


MIXED_RADIUS = 0.95
"""Largest ``spectral_radius`` below 1 measured with :func:`mixed_inertia_needs` (ADR 0037)."""


def mixed_inertia_needs(
    model: SimulationModel, setup: PhysicsSetup, step: Step
) -> Iterator[Finding]:
    """Refuse what a mixed form with inertia does not take (ADR 0028, ADR 0037).

    With ``spectral_radius: 1`` nothing damps the alternation, from step to step, of the
    acceleration that a constraint changing in time gives, and the pressure follows it: the
    displacement is right and the pressure is not. The constraint changes where the volume is
    not linear in the displacement, with a prescribed displacement that moves and with what a
    coupling writes. And the stiffness-proportional damping would act on the rate of the
    pressure, which the step does not have.
    """
    if not (isinstance(step, Transient) and setup.inertial and setup.mixed):
        return
    if setup.damping is not None and setup.damping.stiffness.si_value:
        yield Finding(
            "formulation mixed with inertia does not take a stiffness-proportional damping yet; "
            "give the mass-proportional one only",
            ("physics", str(setup.label), "damping", "stiffness"),
        )
    if step.spectral_radius != 1:
        return
    why = moving_volume(model, setup)
    if setup.option("material_model") != "linear_elastic":
        why = f"material_model {setup.option('material_model')}"
    if why:
        yield Finding(
            f"formulation mixed with inertia does not take spectral_radius: 1 with {why}: the "
            "pressure would alternate from step to step, undamped; use a smaller one, "
            f"at most {MIXED_RADIUS:g} (0.8 is the default)",
            ("physics", str(setup.label), "options", "formulation"),
        )


def moving_volume(model: SimulationModel, setup: PhysicsSetup) -> str:
    """Say what may change in time the volume a mixed solid has to fit; empty if nothing.

    A prescribed displacement that moves, or a coupling that writes in the solid.
    """
    if any(
        str(condition.type) == "prescribed_displacement"
        and any(_moves(value) for _, value in condition.parameters.items)
        for condition in setup.boundary_conditions
    ):
        return "a prescribed_displacement that changes in time"
    for coupling in model.couplings:
        written = {str(coupling.physics_of(role)) for role in coupling.interface.writes}
        if str(setup.label) in written:
            return f"the coupling {coupling.label}"
    return ""


def pressure_start_warning(model: SimulationModel, setup: PhysicsSetup, step: Step) -> str | None:
    """Return the warning on the first pressures of a mixed form with inertia (ADR 0037).

    The validation says it and the run writes it to the manifest. ``None`` where the pressure
    is right from the first step, as with loads only, and where the step is refused.
    """
    if not (isinstance(step, Transient) and setup.inertial and setup.mixed):
        return None
    why = moving_volume(model, setup)
    if not why or step.spectral_radius == 1:
        return None
    return (
        f"formulation mixed with inertia and {why}: the pressure of the first steps may be "
        "wrong, and with it the normal stresses and the reaction forces, where the time step "
        "is long for the pressure waves; the displacement and the von Mises stress are right. "
        "It fades in some tens of steps with spectral_radius 0.8, sooner with 0.5, later "
        "towards 1 (ADR 0037)"
    )


def mixed_start_needs(
    model: SimulationModel, setup: PhysicsSetup, step: Step
) -> Iterator[Finding]:
    """Warn of the first pressures of a mixed form (:func:`pressure_start_warning`)."""
    if text := pressure_start_warning(model, setup, step):
        yield Finding(
            text,
            ("physics", str(setup.label), "options", "formulation"),
            Severity.WARNING,
        )


def _moves(value: object) -> bool:
    """Whether a parameter may change in time: an expression of ``t`` or a field, or a table."""
    if isinstance(value, Quantity):
        return False
    depends = getattr(value, "depends_on", None)
    return depends is None or bool(set(depends()) - {Dependence.SPACE})


BUCKLING_POISSON = 0.33
"""Poisson's ratio from which :func:`compressible_buckling` warns (measured, ADR 0051)."""

BUCKLING_POISSON_SAINT_VENANT = 0.40
"""The same for ``saint_venant_kirchhoff`` (measured, ADR 0051)."""


def compressible_buckling(
    model: SimulationModel, setup: PhysicsSetup, step: Step
) -> Iterator[Finding]:
    """Warn of false negative load factors of the hyperelastic models in the displacement form.

    Their volumetric stiffness, extrapolated in the load, turns negative before the shape
    buckles when the strains of the reference load are finite. Of the constants and of the
    tables, as :func:`poisson_needs`.
    """
    if not isinstance(step, Buckling) or setup.mixed:
        return
    kind = setup.option("material_model")
    if kind == "neo_hookean":
        start = BUCKLING_POISSON
        advice = (
            "compare it with options: {material_model: incompressible_neo_hookean, "
            "formulation: mixed} and discretization: {degree: 2}"
        )
    elif kind == "saint_venant_kirchhoff":
        start = BUCKLING_POISSON_SAINT_VENANT
        advice = (
            "compare two meshes: a false factor comes nearer to zero on the finer one, the "
            "physical one stays; formulation: mixed has no form of this material model, only "
            "of incompressible_neo_hookean, which is another material"
        )
    else:
        return
    for region, material, given in models_of(model, setup, "poissons_ratio"):
        largest = _largest(given)
        if largest is not None and start * (1 - 1e-12) <= largest < 0.5:
            yield Finding(
                f"material {material.id}: buckling of material_model {kind} with "
                f"poissons_ratio {largest:g} may give false negative load factors ahead of the "
                f"physical one at finite strains, the more so on fine meshes; {advice} (ADR 0051)",
                model.property_path(region, "poissons_ratio"),
                Severity.WARNING,
            )


OPEN_SURFACE = (
    "the pressure follows the surface, and here that gives no load factors nor natural modes of "
    "the usual kind: its stiffness is not symmetric. The pressure must be uniform, and the edges "
    "of the surface it acts on held or on planes of symmetry, unless the surface is closed. "
    "Include the whole surface under the pressure, or choose options: {pressure_direction: "
    "fixed}, which keeps its direction, as versions up to 1.6.3 did in every model; for a force "
    "on a free end, a traction does too (ADR 0081)"
)
"""Refusal of a pressure that follows a surface and has no potential."""


def _turns_a_pressure(setup: PhysicsSetup, step: Step) -> bool:
    """Whether the direction of a pressure counts: a linear solid with one, in such a step."""
    return (
        (isinstance(step, Buckling) or _prestressed(step))
        and setup.option("material_model") == "linear_elastic"
        and any(str(c.type) == "pressure" for c in setup.boundary_conditions)
    )


def _prestressed(step: Step) -> bool:
    return isinstance(step, Eigenfrequency) and step.prestress is Prestress.PREVIOUS


def follows_surface(setup: PhysicsSetup, step: Step) -> bool:
    """Whether a linear elastic setup has pressures that follow the surface in a step (ADR 0081).

    They do unless the model says ``fixed``, in buckling steps and in prestressed modes.
    """
    return _turns_a_pressure(setup, step) and setup.option(PRESSURE_DIRECTION.name) != "fixed"


def pressure_direction_rules(setup: PhysicsSetup, space: Space) -> Iterator[Finding]:
    """Refuse ``pressure_direction: fixed`` written for a hyperelastic solid, which follows."""
    if (PRESSURE_DIRECTION.name, "fixed") in tuple(setup.options) and (
        model := setup.option("material_model")
    ) != "linear_elastic":
        yield Finding(
            f"the pressure on a solid of material_model {model} always follows the surface; "
            "remove pressure_direction: fixed, or use traction for a load of fixed direction "
            "(ADR 0081)",
            ("options", str(PRESSURE_DIRECTION.name)),
        )


def fixed_pressure_warning(setup: PhysicsSetup, step: Step) -> str | None:
    """Return the warning on a pressure of fixed direction in a buckling or prestressed step.

    The change of the load as the surface turns is then left out (ADR 0081). The validation says
    it and the run writes it to the manifest. A hyperelastic solid follows the surface.
    """
    if not _turns_a_pressure(setup, step) or follows_surface(setup, step):
        return None
    found = "natural frequencies" if _prestressed(step) else "load factors"
    return (
        f"the pressure keeps its direction in the {found} of this step, as a dead load. The "
        "pressure of a fluid turns with the surface, and a wall pressed from outside may then "
        "buckle under a lower load: a long thin pipe, at three quarters of the factor given here. "
        "For a pressure that turns with the surface: options: {pressure_direction: "
        "follows_surface} (ADR 0081)"
    )


def following_pressure_note(setup: PhysicsSetup, step: Step) -> str | None:
    """Return the note on a pressure that follows the surface because no choice was given.

    The factors and the frequencies of such a model were those of a fixed direction up to version
    1.6.3. The validation says it and the run writes it to the manifest.
    """
    if setup.option(PRESSURE_DIRECTION.name) != "automatic" or not follows_surface(setup, step):
        return None
    if _prestressed(step):
        return (
            "the pressure turns with the surface in the natural frequencies of this step, as that "
            "of a fluid, the default. Versions up to 1.6.3 kept its direction, which gives other "
            "frequencies: too high for a thin pipe pressed from outside, whose first one reaches "
            "zero at three quarters of the load. options: {pressure_direction: follows_surface} "
            "states the choice, and fixed gives the earlier frequencies (ADR 0081)"
        )
    return (
        "the pressure turns with the surface in the load factors of this step, as that of a "
        "fluid, the default of a buckling step. Versions up to 1.6.3 kept its "
        "direction, which may give a higher factor: a third higher for a long thin pipe pressed "
        "from outside. options: {pressure_direction: follows_surface} states the choice, and "
        "fixed gives the earlier factors (ADR 0081)"
    )


def pressure_in_modes(
    model: SimulationModel, setup: PhysicsSetup, step: Step
) -> Iterator[Finding]:
    """Say what a pressure does in a step where it matters, unless it follows by choice.

    A warning if it keeps its direction (:func:`fixed_pressure_warning`), a note if it turns by
    default (:func:`following_pressure_note`).
    """
    path = ("physics", str(setup.label), "boundary_conditions")
    if text := fixed_pressure_warning(setup, step):
        yield Finding(text, path, Severity.WARNING)
    if text := following_pressure_note(setup, step):
        yield Finding(text, path, Severity.NOTE)


ADAPTIVE_POISSON = 0.45
"""Largest Poisson's ratio of ``mesh.adaptive``, except in plane stress (ADR 0062)."""


def adaptive_poisson_refusal(largest: float) -> str | None:
    """Refuse ``mesh.adaptive`` with a Poisson's ratio above what was verified (ADR 0062).

    The validation says it of the constant ones; the solver, of those that vary in space too.
    """
    if largest <= ADAPTIVE_POISSON * (1 + 1e-12):
        return None
    return (
        f"mesh.adaptive takes a poissons_ratio of at most {ADAPTIVE_POISSON:g}, and it is "
        f"{largest:g} here: towards 0.5 its estimate falls below the error; refine with "
        "mesh.refinements instead (ADR 0062)"
    )


ELASTIC_CONSTANTS = ("youngs_modulus", "poissons_ratio")
"""The material properties of the stiffness."""


def stiffness_needs(model: SimulationModel, setup: PhysicsSetup, step: Step) -> Iterator[Finding]:
    """Refuse a stiffness that reads more than the coordinates and the fields of other physics.

    A temperature solved before or in the same step is a coefficient of the linear problem; the
    displacement, the time, a state variable or a global variable is not solved with. A
    stiffness that follows a field is not taken with inertia. The validation and the solver both
    use it.
    """
    taken = "the stiffness may vary in space and with the fields of other physics"
    for name in ELASTIC_CONSTANTS:
        for region, material, given in models_of(model, setup, name):
            reads = names_read(given) if given is not None else frozenset()
            if not reads:
                continue
            path = model.property_path(region, name)
            what = f"material {material.id}: {name} reads"
            others = [
                r for r in sorted(reads) if r != TIME_READ and _solved_elsewhere(model, setup, r)
            ]
            refused = [r for r in sorted(reads) if r not in others]
            if refused:
                listed = ", ".join("the time" if r == TIME_READ else r for r in refused)
                yield Finding(f"{what} {listed}; {taken} only", path)
            elif isinstance(step, Transient) and setup.inertial:
                yield Finding(
                    f"{what} {', '.join(others)}, and a stiffness that follows a field is not "
                    "solved with inertia yet; use dynamics: quasi_static",
                    path,
                )


def _solved_elsewhere(model: SimulationModel, setup: PhysicsSetup, name: str) -> bool:
    """Whether only physics other than ``setup`` solve a field."""
    if any(str(state.name) == name for state in model.state_variables):
        return False
    solvers = model.solvers_of(name)
    return bool(solvers) and setup.label not in solvers


def _largest(given: PropertyModel | None) -> float | None:
    """Return the largest value of a constant or a table; ``None`` for an expression."""
    if isinstance(given, ConstantModel):
        return given.value.si_value
    if isinstance(given, TabulatedModel):
        return max(value.si_value for value in given.values)
    return None


def poisson_needs(model: SimulationModel, setup: PhysicsSetup, step: Step) -> Iterator[Finding]:
    """Refuse a Poisson's ratio that reaches 0.5 without the mixed formulation (ADR 0037).

    Of the constants and of the tables; the values of an expression are not known before.
    """
    del step
    mixable = any(option.mixed for option in setup.interface.options)  # not in plane stress
    adaptive = mixable and model.mesh.adaptive is not None
    for region, material, given in models_of(model, setup, "poissons_ratio"):
        largest = _largest(given)
        path = model.property_path(region, "poissons_ratio")
        if largest is None:
            reads = ", ".join(sorted(names_read(given))) if given is not None else ""
            if adaptive and reads:
                msg = (
                    f"mesh.adaptive takes a poissons_ratio of at most {ADAPTIVE_POISSON:g}, which "
                    f"cannot be checked of an expression of {reads}; use a table (ADR 0062)"
                )
                yield Finding(f"material {material.id}: {msg}", path)
            continue
        if largest >= 0.5 and not setup.mixed:
            advice = (
                "needs the mixed formulation: options: {formulation: mixed} and "
                "discretization: {degree: 2}"
                if mixable
                else "is not solved in plane stress yet; use a value below 0.5"
            )
            yield Finding(
                f"material {material.id}: poissons_ratio 0.5 (incompressible) {advice}", path
            )
        elif adaptive and (refusal := adaptive_poisson_refusal(largest)):
            yield Finding(refusal, path)


def property_needs(model: SimulationModel, setup: PhysicsSetup, step: Step) -> Iterator[Finding]:
    """Refuse properties the step needs that are missing, or vary with more than space.

    The stiffness in every step (:func:`stiffness_needs`); the density with gravity (on every
    region of the physics), with inertia and for the natural modes.
    """
    yield from stiffness_needs(model, setup, step)
    gravity = any(str(source.type) == "gravity" for source in setup.sources)
    if gravity:
        yield from missing_properties(model, setup, ("density",), "gravity")
    inertia = isinstance(step, Transient) and setup.inertial
    if gravity or inertia or isinstance(step, Eigenfrequency | Eigenvalue):
        yield from space_only(model, setup, ("density",))


def may_read(setup: PhysicsSetup, name: str, step: Step) -> bool:
    """Tell that a stationary step without weight does not read the density (``may_read``).

    The formulation reads it for the gravity and for the mass of a transient or an eigenvalue
    step, with :func:`property_needs`, and in both cases refuses a table.
    """
    if name != "density" or not isinstance(step, Stationary):
        return True
    return any(str(source.type) != "body_force" for source in setup.sources)


SOLID_MECHANICS = PhysicsInterface(
    name=Identifier("solid_mechanics"),
    boundary_flows=(Identifier("reaction_force"),),
    description=(
        "Elastic solid, linear or hyperelastic (material_model): "
        "3D, 2D axisymmetric, and plane 2D in plane strain."
    ),
    variables=(DISPLACEMENT,),
    boundary_condition_types=BOUNDARY_CONDITIONS,
    source_types=SOURCES,
    material_properties=MATERIAL_PROPERTIES,
    degrees=(1, 2),
    preferred_degree=2,
    quasi_static=True,
    rules=(solid_rules, mixed_rules, elastic_interface_rules, pressure_direction_rules),
    step_rules=(mixed_buckling_rule,),
    static_rules=(support_rules,),
    result_rules=(linear_limits,),
    model_rules=(
        poisson_needs,
        property_needs,
        compressible_buckling,
        pressure_in_modes,
        mixed_inertia_needs,
        mixed_start_needs,
    ),
    options=(MATERIAL_MODEL, FORMULATION, STRESS_FIELD, PRESSURE_DIRECTION),
    may_read=may_read,
    adaptive_mesh=True,
    adaptive_transient=True,
    buckling=True,
    area="solid",
    synonyms=("stress", "strain", "elasticity", "structural"),
)

SOLID_MECHANICS_PLANE_STRESS = PhysicsInterface(
    name=Identifier("solid_mechanics_plane_stress"),
    boundary_flows=(Identifier("reaction_force"),),
    description=(
        "Elastic thin plate, linear or hyperelastic (material_model): plane 2D in plane stress."
    ),
    variables=(DISPLACEMENT,),
    boundary_condition_types=BOUNDARY_CONDITIONS,
    source_types=SOURCES,
    material_properties=MATERIAL_PROPERTIES,
    degrees=(1, 2),
    preferred_degree=2,
    quasi_static=True,
    rules=(solid_rules, elastic_interface_rules, pressure_direction_rules),
    static_rules=(support_rules,),
    result_rules=(linear_limits,),
    model_rules=(poisson_needs, property_needs, pressure_in_modes),
    options=(PLANE_STRESS_MATERIAL_MODEL, STRESS_FIELD, PRESSURE_DIRECTION),
    may_read=may_read,
    adaptive_mesh=True,
    adaptive_transient=True,
    buckling=True,
    title="Solid mechanics, plane stress",
    area="solid",
    synonyms=("strain", "elasticity", "structural", "thin plate"),
)
