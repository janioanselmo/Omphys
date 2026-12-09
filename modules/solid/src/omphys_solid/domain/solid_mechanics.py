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
\mathbf{n} = 0`).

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
(``discretization: {degree: 2}``, ADR 0017); each is verified by MMS. P1
elements are stiff in bending (shear locking): use P2 for beams and plates.

Both interfaces are quasi-static (no inertia, ADR 0018): in a transient step
the displacement is the stationary solution at each instant, with that
instant's loads and the fields it reads (a thermal stress follows the
temperature). A setup with ``dynamics: dynamic`` is solved with inertia instead
(elastodynamics, :math:`\rho \ddot{\mathbf{u}} - \nabla \cdot \boldsymbol{\sigma} =
\mathbf{f}`, generalized-alpha, ADR 0028), from rest unless a previous step or an
initial value says otherwise.

Large deformations (ADR 0031): ``solid_mechanics`` offers the option
``material_model``: ``linear_elastic`` (the default, small strains),
``saint_venant_kirchhoff`` or ``neo_hookean`` (compressible). The last two are
hyperelastic, solved in the total Lagrangian form with Newton's method, from the
same :math:`E` and :math:`\nu` (:math:`\mu` and :math:`\lambda` as above), so
they reduce to linear elasticity for small strains. Their tractions and body
forces are per unit of reference area and volume; the pressure follows the
deformed surface. Loads are applied in increments with a transient step, solved
quasi-statically at each instant from the previous one (loads that grow with
``t``). ``solid_mechanics_plane_stress`` offers no such option (plane stress
with a hyperelastic law needs the out-of-plane stretch as an extra unknown).
"""

from __future__ import annotations

from collections.abc import Iterator

from omphys.domain.expressions import Dependence
from omphys.domain.geometry import Space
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
    Source,
    SourceType,
)
from omphys.domain.shared import Identifier, InvariantViolationError, Quantity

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


def _vector(prefix: str, unit: str, what: str) -> tuple[ParameterSpec, ...]:
    """Return the optional components ``<prefix>_x``, ``_y``, ``_z`` and ``_r`` of a vector."""
    return tuple(
        _spec(
            f"{prefix}_{axis}",
            unit,
            f"{what}, {axis} component.",
            required=False,
            varies_in=SPACE_TIME,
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
    ),
    BoundaryConditionType(
        Identifier("traction"),
        BoundaryConditionKind.NEUMANN,
        _vector("traction", "Pa", "Traction (force per unit area) on the body"),
        description="Traction vector sigma . n = t; components left out are zero.",
    ),
    BoundaryConditionType(
        Identifier("pressure"),
        BoundaryConditionKind.NEUMANN,
        (
            _spec(
                "pressure",
                "Pa",
                "Pressure on the boundary; positive pushes on the body.",
                varies_in=SPACE_TIME,
            ),
        ),
        description="Normal pressure: sigma . n = -p n.",
    ),
)

SOURCES = (
    SourceType(
        Identifier("body_force"),
        _vector("force_density", "N/m**3", "Body force per unit volume"),
        description="Body force per unit volume f; components left out are zero.",
    ),
    SourceType(
        Identifier("gravity"),
        _vector("acceleration", "m/s**2", "Gravitational acceleration"),
        description="Weight rho g, with the material's density; components left out are zero.",
    ),
)

MATERIAL_PROPERTIES = (
    _spec(
        "youngs_modulus",
        "Pa",
        "Young's modulus E.",
        minimum=Quantity.of(0, "Pa"),
        exclusive_minimum=True,
    ),
    _spec(
        "poissons_ratio",
        "",
        "Poisson's ratio nu, below 0.5 (an incompressible material needs a mixed form).",
        minimum=Quantity.of(-1, ""),
        maximum=Quantity.of(0.5, ""),
        exclusive_minimum=True,
    ),
    _spec(
        "density",
        "kg/m**3",
        "Density rho, for gravity and inertia (eigenfrequency steps).",
        required=False,
        needed_by_transient=True,
    ),
)

VECTOR_PREFIXES = {
    "prescribed_displacement": "displacement",
    "traction": "traction",
    "body_force": "force_density",
    "gravity": "acceleration",
}
"""Prefix of the vector components of each condition and source."""


def solid_rules(setup: PhysicsSetup, space: Space) -> Iterator[Finding]:
    """Check a setup against the model's space (``PhysicsInterface.rules``).

    Refuses a 1D model, plane stress outside plane 2D, a vector component the
    space does not have (``traction_z`` in 2D, ``displacement_x`` when
    axisymmetric) and a ``prescribed_displacement`` without any component.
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
            if str(item.type) == "prescribed_displacement" and not any(
                name.removeprefix(f"{prefix}_") in axes for name in given
            ):
                yield Finding(
                    "prescribed_displacement gives no component; give some of "
                    + ", ".join(f"{prefix}_{a}" for a in axes),
                    (where, index),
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
    ("linear_elastic", "saint_venant_kirchhoff", "neo_hookean"),
    "linear_elastic",
    description=(
        "Constitutive model: linear_elastic (small strains), or the hyperelastic "
        "saint_venant_kirchhoff and neo_hookean (compressible), for large deformations."
    ),
)
"""The ``material_model`` option of ``solid_mechanics`` (ADR 0031)."""

SOLID_MECHANICS = PhysicsInterface(
    name=Identifier("solid_mechanics"),
    description=(
        "Elastic solid, linear or hyperelastic (material_model), stationary and natural modes: "
        "3D, 2D axisymmetric, and plane 2D in plane strain."
    ),
    variables=(DISPLACEMENT,),
    boundary_condition_types=BOUNDARY_CONDITIONS,
    source_types=SOURCES,
    material_properties=MATERIAL_PROPERTIES,
    degrees=(1, 2),
    quasi_static=True,
    rules=(solid_rules,),
    options=(MATERIAL_MODEL,),
)

SOLID_MECHANICS_PLANE_STRESS = PhysicsInterface(
    name=Identifier("solid_mechanics_plane_stress"),
    description=(
        "Linear elastic thin plate, stationary and natural modes: plane 2D in plane stress."
    ),
    variables=(DISPLACEMENT,),
    boundary_condition_types=BOUNDARY_CONDITIONS,
    source_types=SOURCES,
    material_properties=MATERIAL_PROPERTIES,
    degrees=(1, 2),
    quasi_static=True,
    rules=(solid_rules,),
)
