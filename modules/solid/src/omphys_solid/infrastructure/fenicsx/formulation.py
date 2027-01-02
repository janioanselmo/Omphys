r"""Elasticity for FEniCSx: linear (stationary, natural modes) and hyperelastic.

Weak form, for the displacement :math:`\mathbf{u}` in m and every test function
:math:`\mathbf{v}` whose components vanish where the displacement is prescribed:

.. math::

    \int_\Omega \boldsymbol{\sigma}(\mathbf{u}) : \boldsymbol{\varepsilon}(\mathbf{v}) \, dx
    = \int_\Omega \mathbf{f} \cdot \mathbf{v} \, dx
    + \sum_{\text{traction}} \int_\Gamma \mathbf{t} \cdot \mathbf{v} \, ds
    - \sum_{\text{pressure}} \int_\Gamma p \, \mathbf{n} \cdot \mathbf{v} \, ds

with :math:`\boldsymbol{\sigma} = \lambda \operatorname{tr}(\boldsymbol{\varepsilon})
\mathbf{I} + 2 \mu \boldsymbol{\varepsilon}`. Plane strain (``solid_mechanics`` on a
plane 2D model) uses the 2D tensors with :math:`\lambda` and :math:`\mu`; plane stress
(``solid_mechanics_plane_stress``) replaces :math:`\lambda` with
:math:`\lambda^* = 2 \lambda \mu / (\lambda + 2 \mu)`. On ``2d_axisymmetric`` models
the displacement is :math:`(u_r, u_z)`, the strain gains the hoop term
:math:`\varepsilon_{\theta\theta} = u_r / r` and the context's measures carry the
weight :math:`2 \pi r`, so integrals are over the solid of revolution. A node on
the axis needs :math:`u_r = 0` (``prescribed_displacement`` with
``displacement_r: 0 m`` on the axis boundary).

After solving, the backend reports for each named boundary the consistent reaction
force by component, ``reaction_force_x``, ``_y``, ``_z`` (or ``_r``, ``_z``): the
force the surroundings exert on the body through the boundary, from the residual of
the weak form (``BoundaryReaction``), in N (3D, axisymmetric) or N/m (plane 2D, per
metre of depth). On a support it is the support's reaction; on a loaded boundary,
the resultant of the load. Over all boundaries the forces balance the body forces
exactly. On an axisymmetric model ``reaction_force_z`` is the axial force on the
whole surface of revolution and ``reaction_force_r`` the integral of the radial
traction (not a net force: that is zero by symmetry).

The von Mises stress, :math:`\sigma_{vm} = \sqrt{\tfrac32 \mathbf{s} : \mathbf{s}}`
with :math:`\mathbf{s}` the deviatoric part of the 3D stress tensor (with
:math:`\sigma_{zz} = \lambda (\varepsilon_{xx} + \varepsilon_{yy})` in plane strain,
0 in plane stress, and :math:`\sigma_{\theta\theta}` when axisymmetric), is the derived
field ``von_mises_stress`` (Pa). The components of the stress are projected (:math:`L^2`)
onto continuous Lagrange elements of the displacement's degree (or, with ``stress_field:
discontinuous``, discontinuous ones of one degree less, see below), and the root is taken
where a value is read: at the nodes, at a probe, at the quadrature points of a mean (ADR 0079).

Eigenstrains (inelastic strains such as the thermal strain
:math:`\alpha (T - T_{ref}) \mathbf{I}`) come from couplings (ADR 0018): the
formulation puts in its context's ``store``, under :data:`EIGENSTRAIN_KEY`, a
function ``add(eps, v)`` that records a 3x3 eigenstrain :math:`\boldsymbol{\varepsilon}^*`
(components :math:`x, y, z`, or :math:`r, z, \theta` when axisymmetric) and returns the
integrand :math:`\boldsymbol{\sigma}^* : \boldsymbol{\varepsilon}(\mathbf{v})`, with
:math:`\boldsymbol{\sigma}^*` the stress the eigenstrain would cause if fully
restrained (in plane strain with its :math:`zz` component, in plane stress with
:math:`\lambda^*`). The coupling subtracts that integrand from the residual, so the
stress is :math:`\boldsymbol{\sigma}(\mathbf{u}) - \boldsymbol{\sigma}^*`; the von
Mises stress and the reactions include it. dolfinx and ufl are imported inside the
methods.

Hyperelasticity (``material_model: saint_venant_kirchhoff`` or ``neo_hookean``,
ADR 0034) is written in the total Lagrangian form, on the reference
configuration: with the deformation gradient :math:`\mathbf{F} = \mathbf{I} +
\nabla \mathbf{u}` (3x3; :math:`F_{zz} = 1` in plane strain, :math:`F_{\theta\theta}
= 1 + u_r / r` when axisymmetric) and the first Piola-Kirchhoff stress
:math:`\mathbf{P}(\mathbf{F})` of the model,

.. math::

    \int_\Omega \mathbf{P}(\mathbf{F}) : \nabla \mathbf{v} \, dX
    + \sum_{\text{pressure}} \int_\Gamma p \, J \mathbf{F}^{-T} \mathbf{N}
    \cdot \mathbf{v} \, dS
    = \int_\Omega \mathbf{f}_0 \cdot \mathbf{v} \, dX
    + \sum_{\text{traction}} \int_\Gamma \mathbf{t}_0 \cdot \mathbf{v} \, dS

(:math:`\nabla \mathbf{v}` with the hoop term :math:`v_r / r` when axisymmetric).
The traction, the body force and the weight are dead loads per unit of reference
area or volume (nominal); the pressure follows the deformed surface. The residual
goes to the backend as nonlinear terms (:class:`NonlinearTerms`), so Newton's
method runs with the exact Jacobian UFL derives from it. Models:

- Saint Venant-Kirchhoff: :math:`\mathbf{P} = \mathbf{F} \mathbf{S}`, :math:`\mathbf{S}
  = \lambda \operatorname{tr}(\mathbf{E}) \mathbf{I} + 2 \mu \mathbf{E}`,
  :math:`\mathbf{E} = (\mathbf{F}^T \mathbf{F} - \mathbf{I}) / 2`;
- compressible neo-Hookean (:math:`\psi = \tfrac{\mu}{2} (I_1 - 3) - \mu \ln J +
  \tfrac{\lambda}{2} (\ln J)^2`): :math:`\mathbf{P} = \mu (\mathbf{F} - \mathbf{F}^{-T}) +
  \lambda \ln J \, \mathbf{F}^{-T}`, :math:`J = \det \mathbf{F}`;

both with the Lamé parameters of :math:`E` and :math:`\nu`, so both reduce to linear
elasticity for small strains. The von Mises stress is that of the Cauchy stress
:math:`\boldsymbol{\sigma} = J^{-1} \mathbf{P} \mathbf{F}^T` (in the deformed
configuration, at the material points: the output is on the reference mesh), and
the Cauchy components are written as ``cauchy_stress_<ij>`` (``xx``, ``yy``,
``zz``, ``xy``, ``xz``, ``yz`` in 3D; ``xx``, ``yy``, ``xy`` and the out-of-plane
``zz`` in plane strain; ``rr``, ``zz``, ``rz`` and the hoop ``hoop`` when
axisymmetric). The reaction forces are those of the residual: the force on the
deformed body, in N (or N/m). Natural modes are refused with a hyperelastic
model (the backend refuses nonlinear terms there).

Hyperelastic dynamics (``dynamics: dynamic``): the inertia :math:`\int_\Omega
\rho_0 \ddot{\mathbf{u}} \cdot \mathbf{v} \, dX` (reference density, from
:meth:`SolidFenicsxFormulation.mass`) joins the residual above, and the backend
advances it by generalized-alpha with Newton's method at every step, the internal
forces at :math:`\mathbf{u}_{n+1-\alpha_f}` (ADR 0028, note of 2026-12-11). The
manifest's energies use the strain energy :math:`\int_\Omega \psi(\mathbf{C}) \,
dX` (:meth:`SolidFenicsxFormulation.stored_energy`), :math:`\mathbf{C} =
\mathbf{F}^T \mathbf{F}`: Saint Venant-Kirchhoff :math:`\psi = \tfrac{\lambda}{2}
(\operatorname{tr} \mathbf{E})^2 + \mu \, \mathbf{E} : \mathbf{E}`, neo-Hookean as
above (:math:`\ln J = \tfrac12 \ln \det \mathbf{C}`); in plane stress the in-plane
:math:`\mathbf{C}_2` with the stretch of :math:`S_{33} = 0` (Saint Venant-Kirchhoff
with :math:`\lambda^*`; neo-Hookean with :math:`I_1 = \operatorname{tr}
\mathbf{C}_2 + \lambda_3^2`, :math:`J = J_2 \lambda_3`), the energy whose
derivative is the plane stress law. With ``rho_inf = 1`` the step's internal force
is a discrete gradient of :math:`\psi`: :math:`\mathbf{F}_m \bar{\mathbf{S}}`, with
the second Piola-Kirchhoff stress averaged along the straight path from
:math:`\mathbf{C}_n` to :math:`\mathbf{C}_{n+1}`
(:meth:`SolidFenicsxFormulation.discrete_gradient`; Gonzalez 2000, the average
vector field of Quispel and McLaren 2008; for Saint Venant-Kirchhoff the
energy-momentum method of Simo and Tarnow 1992), so the energy of a free body is
conserved to Newton's tolerance; the midpoint rule let it grow. The follower pressure
has no energy in general: it is a load (``NonlinearTerms.loads``), whose work the
manifest counts with that of the dead loads.

An eigenstrain :math:`\boldsymbol{\varepsilon}^*` (thermal expansion) enters a
hyperelastic model by the multiplicative split of the deformation gradient
(Lu and Pister 1975; Holzapfel, *Nonlinear Solid Mechanics*, 2000, section 6.10;
Vujošević and Lubarda 2002), :math:`\mathbf{F} = \mathbf{F}_e \mathbf{F}_s` with the
stress-free stretch :math:`\mathbf{F}_s = \mathbf{I} + \boldsymbol{\varepsilon}^*`:
for the thermal strain, :math:`\mathbf{F}_s = (1 + \alpha \Delta T) \mathbf{I}`, the
linear (secant) law, so a free body stretches by exactly :math:`1 + \alpha \Delta T`,
the definition of the secant coefficient. The strain energy per unit of reference
volume is :math:`J_s \psi(\mathbf{F}_e)`, so

.. math::

    \mathbf{P} = J_s \, \mathbf{P}_e(\mathbf{F} \mathbf{F}_s^{-1}) \, \mathbf{F}_s^{-T},
    \qquad \boldsymbol{\sigma} = J^{-1} \mathbf{P} \mathbf{F}^T
    = J_e^{-1} \mathbf{P}_e \mathbf{F}_e^T,

with :math:`\mathbf{P}_e` the model's stress above and :math:`J_s = \det \mathbf{F}_s`.
In plane strain :math:`F_{zz} = 1` while :math:`F_{s,zz} = 1 + \varepsilon^*_{zz}`
(the restrained thickness); in plane stress :math:`S_{33} = 0` is solved for the
elastic stretch :math:`\lambda_{3e}` of :math:`\mathbf{F}_{e2} = \mathbf{F}_2
\mathbf{F}_{s2}^{-1}` and :math:`\lambda_3 = F_{s,33} \lambda_{3e}`. The extension
point is the same as for linear elasticity: ``add(eps, v)`` returns
:math:`(\mathbf{P}(\mathbf{F}) - \mathbf{P}(\mathbf{F}; \mathbf{F}_s)) : \nabla
\mathbf{v}`, which the coupling subtracts from the residual, so the residual has
:math:`\mathbf{P}(\mathbf{F}; \mathbf{F}_s)` in the coupling's regions; it is
integrated with the measure ``store[MEASURE_KEY](regions)`` (the quadrature of the
hyperelastic forms). A hyperelastic setup takes one eigenstrain; the Cauchy and
von Mises stresses and the reactions include it.

Hyperelastic plane stress (``solid_mechanics_plane_stress``): the thin plate's
deformation gradient is :math:`\mathbf{F} = \operatorname{diag}(\mathbf{F}_2,
\lambda_3)`, with the in-plane :math:`\mathbf{F}_2 = \mathbf{I} + \nabla \mathbf{u}`
and the out-of-plane stretch :math:`\lambda_3` (the thickness ratio) eliminated,
point by point, by :math:`S_{33} = 0`; the forms keep the 2D unknowns and the
in-plane block :math:`\mathbf{P}_2` of the stress (:math:`P_{33} = 0`). With
:math:`\mathbf{C}_2 = \mathbf{F}_2^T \mathbf{F}_2`, :math:`J_2 = \det \mathbf{F}_2`
and the Lamé parameters of the 3D material:

- Saint Venant-Kirchhoff, in closed form: :math:`E_{33} = -\tfrac{\lambda}{\lambda +
  2 \mu} \operatorname{tr} \mathbf{E}_2`, so :math:`\lambda_3^2 = 1 - \tfrac{\lambda}
  {\lambda + 2 \mu} (\operatorname{tr} \mathbf{C}_2 - 2)` and :math:`\mathbf{P}_2 =
  \mathbf{F}_2 (\lambda^* \operatorname{tr} \mathbf{E}_2 \mathbf{I} + 2 \mu
  \mathbf{E}_2)`, the 2D law with :math:`\lambda^* = 2 \lambda \mu / (\lambda + 2 \mu)`
  of linear plane stress;
- neo-Hookean: :math:`S_{33} = 0` is :math:`\mu (\lambda_3^2 - 1) + \lambda \ln (J_2
  \lambda_3) = 0`, solved for :math:`y = \ln \lambda_3^2` by :data:`STRETCH_NEWTON_STEPS`
  Newton steps written into the UFL expression, from the small-strain root
  :math:`y_0 = -2 \lambda \ln J_2 / (\lambda + 2 \mu)` (the function :math:`\mu (e^y -
  1) + \tfrac{\lambda}{2} y + \lambda \ln J_2` is convex and increasing, so the steps
  converge monotonically; six reach round-off for :math:`0.2 \le J_2 \le 10`); then
  :math:`\mathbf{P}_2 = \mu (\mathbf{F}_2 - \lambda_3^2 \mathbf{F}_2^{-T})`.

Newton's Jacobian is UFL's derivative of that residual, the stretch included (the
consistent tangent). The traction and the body force are per unit of reference
area and volume (the reference thickness, 1 m); the follower pressure acts on the
deformed edge, whose area :math:`J \mathbf{F}^{-T} \mathbf{N}` carries
:math:`\lambda_3`. The stretch is written as the derived field
``out_of_plane_stretch`` (dimensionless), next to the Cauchy stress (``xx``,
``yy``, ``xy``; ``zz`` is zero).

Mixed displacement-pressure formulation (``formulation: mixed``, ADR 0037), for
nearly incompressible and incompressible materials: the unknowns are the
displacement :math:`\mathbf{u}` (vector P2) and the pressure :math:`p` (P1, Pa),
Taylor-Hood elements, inf-sup stable, so neither locks as :math:`\nu \to 0.5`.
With :math:`\mu = E / (2 (1 + \nu))` and the bulk compliance :math:`1/K = 3 (1 - 2
\nu) / E` (zero at :math:`\nu = 0.5`: exact incompressibility), for every
:math:`(\mathbf{v}, q)`:

- ``linear_elastic`` (the same material as the displacement form):

  .. math::

      \int_\Omega 2 \mu \operatorname{dev} \boldsymbol{\varepsilon}(\mathbf{u}) :
      \boldsymbol{\varepsilon}(\mathbf{v}) - p \operatorname{tr}
      \boldsymbol{\varepsilon}(\mathbf{v}) - q \left(\operatorname{tr}
      \boldsymbol{\varepsilon}(\mathbf{u}) + \frac{p}{K}\right) dx = L(\mathbf{v}),

  so :math:`\boldsymbol{\sigma} = 2 \mu \operatorname{dev} \boldsymbol{\varepsilon} -
  p \mathbf{I}` and :math:`p = -K \operatorname{tr} \boldsymbol{\varepsilon} = -\tfrac13
  \operatorname{tr} \boldsymbol{\sigma}` (3x3 tensors: :math:`\varepsilon_{zz} = 0` in
  plane strain, the hoop strain when axisymmetric);
- ``incompressible_neo_hookean``, the uncoupled neo-Hookean :math:`\psi =
  \tfrac{\mu}{2} (\bar I_1 - 3) + \tfrac{K}{2} (J - 1)^2`, :math:`\bar I_1 = J^{-2/3}
  \operatorname{tr}(\mathbf{F}^T \mathbf{F})`, in the perturbed Lagrangian form
  (total Lagrangian, Newton's method):

  .. math::

      \int_\Omega \left(\mathbf{P}_{iso} - p J \mathbf{F}^{-T}\right) : \nabla \mathbf{v}
      - q \left(J - 1 + \frac{p}{K}\right) dX = \text{loads},
      \qquad \mathbf{P}_{iso} = \mu J^{-2/3} \left(\mathbf{F} - \tfrac13 I_1
      \mathbf{F}^{-T}\right),

  so the Cauchy stress is :math:`J^{-1} \mathbf{P}_{iso} \mathbf{F}^T - p \mathbf{I}` and
  :math:`p = -K (J - 1)` its pressure; for small strains it is the linear form above.

The forms are on one mixed space (``LinearForms.primary`` 0): the backend writes,
samples and summarises the displacement and reports the reactions of the momentum
equations (:class:`~omphys.infrastructure.fenicsx.mixed.FieldView`); the pressure is
the derived field ``pressure`` (Pa), next to the von Mises stress (and the Cauchy
components of the neo-Hookean). At :math:`\nu = 0.5`, with the normal displacement
prescribed on the whole boundary of a body, a uniform pressure does no work and the
equations leave it undetermined: the core gives it zero mean there
(:mod:`~omphys.infrastructure.fenicsx.free_level`), with the words of
:func:`pressure_note` and :func:`volume_error`. Inertia and contact interfaces are refused
with the mixed form for now.

An eigenstrain :math:`\boldsymbol{\varepsilon}^*` enters the linear mixed form through both
equations, :math:`\boldsymbol{\varepsilon}` being replaced by :math:`\boldsymbol{\varepsilon}
- \boldsymbol{\varepsilon}^*`: ``add(eps, v)`` returns :math:`2 \mu \operatorname{dev}
\boldsymbol{\varepsilon}^* : \boldsymbol{\varepsilon}(\mathbf{v}) - q \operatorname{tr}
\boldsymbol{\varepsilon}^*`, with ``v`` the mixed test function. A thermal strain has no
deviator, so it loads the constraint alone: :math:`\operatorname{tr} \boldsymbol{\varepsilon}
+ p / K = 3 \alpha \Delta T`, finite at :math:`\nu = 0.5`, and :math:`p` is still minus the
mean stress.

The ``incompressible_neo_hookean`` takes it by the split :math:`\mathbf{F} = \mathbf{F}_e
\mathbf{F}_s` of the other hyperelastic models, with the same :math:`\mathbf{F}_s`: the energy
per unit of reference volume is :math:`J_s [\tfrac{\mu}{2} (\bar I_1(\mathbf{F}_e) - 3) - p
(J_e - 1) - p^2 / (2 K)]` (Kadapa, Li, Hossain and Wang, *J. Mech. Phys. Solids* 148, 2021,
104289, equations 27 to 32, for growth and with the opposite sign of :math:`p`), so

.. math::

    \mathbf{P} = J_s \, \mathbf{P}_{iso}(\mathbf{F} \mathbf{F}_s^{-1}) \, \mathbf{F}_s^{-T}
    - p J \mathbf{F}^{-T}, \qquad
    -\int_\Omega q \left(J - J_s \left(1 - \frac{p}{K}\right)\right) dX = 0 ,

and :math:`J = J_s` at :math:`\nu = 0.5`; :math:`p = -K (J_e - 1)` is still minus the mean
Cauchy stress. For small strains it is the linear form above.

Elastic interfaces (``elastic_interface``, ADR 0020): the displacement has one continuous
space per group of regions, and the springs couple the groups. With :math:`[\mathbf{u}] =
\mathbf{u}_a - \mathbf{u}_b` the jump and :math:`\mathbf{n}` the normal from the first
region :math:`a` into the second :math:`b`, the left-hand side gains

.. math::

    \int_\Gamma k_n ([\mathbf{u}] \cdot \mathbf{n}) ([\mathbf{v}] \cdot \mathbf{n})
    + k_t [\mathbf{u}]_t \cdot [\mathbf{v}]_t \, dS, \qquad
    [\mathbf{u}]_t = [\mathbf{u}] - ([\mathbf{u}] \cdot \mathbf{n}) \mathbf{n},

symmetric and linear, in tension as in compression. The stresses are projected onto one
continuous space per group, so they jump at the interface too. An eigenstrain is added once
per group, into its residual, and once to the whole field, for the stresses.

Every form reads :math:`E`, :math:`\nu` and :math:`\rho` as cell-wise fields
of the regions' materials (``FenicsxContext.material_field``); :math:`E` and :math:`\nu`
that read a field of another physics (a temperature) are UFL expressions of its current
values, a coefficient of the same linear problem, integrated with the degree of
:data:`QUADRATURE_EXTRA`. Each region of the
physics may then have its own material; the displacement is continuous across their
interfaces. By default (``stress_field: continuous``) the stresses are projected
onto continuous Lagrange elements, which smear a jump of the exact stress at an
interface; ``stress_field: discontinuous`` projects them onto discontinuous Lagrange
elements of one degree less than the displacement's (DG0 for P1), cell by cell, so
the jump stays: for linear elasticity with P1 on straight-sided cells the stress
is constant in each cell, and the DG0 field is the stress itself. The mixed form's
pressure (the P1 unknown) stays continuous.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from functools import partial
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.physics import PhysicsSetup
from omphys.domain.property_needs import models_of, names_read
from omphys.domain.shared import Identifier, InvariantViolationError, UnknownEntityError
from omphys.infrastructure.fenicsx import (
    BoundaryIntegrand,
    BoundaryReaction,
    DerivedField,
    FenicsxContext,
    LevelReport,
    LinearForms,
    NonlinearTerms,
)
from omphys.infrastructure.fenicsx.blocks import BrokenField, contact_interfaces
from omphys.infrastructure.fenicsx.combination import Combination
from omphys.infrastructure.fenicsx.context import LoadStiffness, WeightedMeasure
from omphys.infrastructure.fenicsx.near_nullspace import Mode
from omphys.infrastructure.fenicsx.supports import RigidMotions
from omphys_solid.domain import ELASTIC_INTERFACE, components
from omphys_solid.domain.solid_mechanics import (
    ELASTIC_CONSTANTS,
    OPEN_SURFACE,
    adaptive_poisson_refusal,
    fixed_pressure_warning,
    following_pressure_note,
    follows_surface,
    low_degree_note,
    poisson_needs,
    pressure_start_warning,
    stiffness_needs,
)

FIELD = "displacement"
EIGENSTRAIN_KEY = "solid.eigenstrain"
"""Key, in ``FenicsxContext.store``, of the function that adds an eigenstrain (see above)."""
FORCE_UNITS = {"m^2": "N", "m": "N/m"}
"""Unit of the boundary force, by the unit of the boundary measure."""
VOLUME_UNITS = {"m^2": "m^3", "m": "m^2"}
"""Unit of the volume (area in plane 2D, per depth), by the unit of the boundary measure."""
MATERIAL_MODEL = "material_model"
"""Option of the setup that picks the constitutive model (ADR 0034)."""
LINEAR = "linear_elastic"
HYPERELASTIC = ("saint_venant_kirchhoff", "neo_hookean", "incompressible_neo_hookean")
"""Material models solved in the total Lagrangian form (large deformations)."""
FORMULATION = "formulation"
"""Option of the setup that picks the unknowns: ``displacement`` or ``mixed`` (ADR 0037)."""
MIXED = "mixed"
PRESSURE = "pressure"
"""Name of the pressure of the mixed form, a derived field."""
QUADRATURE_EXTRA = 2
"""Quadrature degree of the hyperelastic forms, and of the linear ones whose stiffness follows a
field: twice the element degree plus this."""
STRETCH_NEWTON_STEPS = 6
"""Newton steps for the out-of-plane stretch of neo-Hookean plane stress (module docstring)."""
STRETCH = "out_of_plane_stretch"
"""Name of the derived field of hyperelastic plane stress: the thickness ratio lambda_3."""
MEASURE_KEY = EIGENSTRAIN_KEY + ".measure"
"""Key, in ``FenicsxContext.store``, of ``measure(regions)``: the volume measure of the
eigenstrain integrand (with the quadrature of the stiffness: :data:`QUADRATURE_EXTRA`)."""
DISPLACEMENT_KEY = EIGENSTRAIN_KEY + ".displacement"
"""Key, in ``FenicsxContext.store``, of the displacement of a hyperelastic setup (its
eigenstrain integrand depends on it)."""
PATH_POINTS = {
    1: ((0.5, 1.0),),
    3: (
        (0.5 - 0.5 * (3 / 5) ** 0.5, 5 / 18),
        (0.5, 8 / 18),
        (0.5 + 0.5 * (3 / 5) ** 0.5, 5 / 18),
    ),
}
"""Gauss-Legendre points and weights on [0, 1] of the stress average of ``discrete_gradient``."""
STRESS_FIELD = "stress_field"
"""Option of the setup that picks the elements of the written stresses."""
DISCONTINUOUS = "discontinuous"
SUPPORT_ADVICE = (
    "Hold each part with fixed, or with prescribed_displacement of the components that move, on "
    "one of its boundaries{joint}; supports that only stop the free motions carry no force "
    "when the loads balance"
)
"""What to do about parts whose supports leave a rigid motion free; ``joint``, with springs."""


class SolidFenicsxFormulation:
    """Vector Lagrange finite elements for linear elasticity.

    Parameters
    ----------
    degree : int or None, optional
        Fixed polynomial degree of the displacement, which then ignores the
        model's (for scripts and tests that build forms by hand). ``None``
        (the default, and the published formulations) follows the model.
    plane_stress : bool, optional
        Plane stress on plane 2D models (``solid_mechanics_plane_stress``);
        ``False`` gives plane strain there (``solid_mechanics``).
    """

    def __init__(self, degree: int | None = None, *, plane_stress: bool = False) -> None:
        """Store the fixed element degree, if any, and the plane hypothesis."""
        if degree is not None and degree < 1:
            msg = f"degree must be at least 1, got {degree}"
            raise ValueError(msg)
        self.degree = degree
        self.plane_stress = plane_stress
        self.supports_axisymmetric = not plane_stress
        """Plane strain's interface also solves 2d_axisymmetric models; plane stress does not."""

    def element_degree(self, context: FenicsxContext) -> int:
        """Degree of the displacement: the fixed one, or else the model's."""
        return self.degree if self.degree is not None else context.degree

    def axes(self, context: FenicsxContext) -> tuple[str, ...]:
        """Names of the displacement's components in the model's space.

        Raises
        ------
        SimulationError
            For a 1D model, or plane stress on a model that is not plane 2D.
        """
        space = context.model.geometry.space
        try:
            names = components(space)
        except InvariantViolationError as error:
            raise SimulationError(f"physics {context.setup.label}: {error}") from error
        if self.plane_stress and (context.axisymmetric or len(names) != 2):
            msg = (
                f"physics {context.setup.label}: plane stress is for plane 2d models; "
                f"use solid_mechanics on a {space.value} model"
            )
            raise SimulationError(msg)
        return names

    def follows_fields(self, context: FenicsxContext) -> bool:
        """Whether E or nu read a field of another physics (module docstring)."""
        return any(context.material_reads(name) for name in ELASTIC_CONSTANTS)

    def elastic_constants(self, context: FenicsxContext) -> tuple[Any, Any]:
        """Return Young's modulus, in Pa, and Poisson's ratio.

        Cell-wise fields, or UFL expressions of the fields of other physics that the materials
        read, with their current values: at every iterate of a coupled group, and the last
        ones of a physics solved before.

        Raises
        ------
        SimulationError
            If a material lacks a property, or gives it as what the validation refuses
            (:func:`~omphys_solid.domain.solid_mechanics.stiffness_needs`).
        """
        for finding in stiffness_needs(context.model, context.setup, context.step):
            raise SimulationError(finding.message, finding.path)
        young, nu = (
            context.material_expression(name, {})
            if context.material_reads(name)
            else context.material_field(name)
            for name in ELASTIC_CONSTANTS
        )
        return young, nu

    def volume(self, context: FenicsxContext, regions: tuple[Identifier, ...] = ()) -> Any:
        """Volume measure of the linear forms.

        Where E or nu read a field, with the quadrature of :data:`QUADRATURE_EXTRA` unless the
        model fixes one: UFL's estimate grows with every factor of lambda and mu.
        """
        dx = context.dx(regions)
        if context.quadrature or not self.follows_fields(context):
            return dx
        return with_degree(dx, 2 * self.element_degree(context) + QUADRATURE_EXTRA)

    def lame(self, context: FenicsxContext, *, reduced: bool = True) -> tuple[Any, Any]:
        """Return the Lamé parameters (lambda, or lambda* in plane stress, and mu), in Pa.

        ``reduced=False`` gives the 3D lambda in plane stress too (hyperelasticity
        solves for the out-of-plane stretch with it).

        Raises
        ------
        SimulationError
            If a material lacks a property, tabulates it, or has nu = 0.5.
        """
        young, nu = self.elastic_constants(context)
        for finding in poisson_needs(context.model, context.setup, context.step):
            raise SimulationError(finding.message, finding.path)  # the validation says it too
        mu = young / (2 * (1 + nu))
        lam = young * nu / ((1 + nu) * (1 - 2 * nu))
        if self.plane_stress and reduced:
            lam = 2 * lam * mu / (lam + 2 * mu)
        return lam, mu

    def material_model(self, setup: PhysicsSetup) -> str:
        """Return the setup's ``material_model`` (``linear_elastic`` where there is no option)."""
        try:
            return setup.option(MATERIAL_MODEL)
        except UnknownEntityError:  # an interface without the option (scripts, tests)
            return LINEAR

    def mixed(self, setup: PhysicsSetup) -> bool:
        """Whether the setup is solved with the displacement and the pressure (ADR 0037)."""
        try:
            return setup.option(FORMULATION) == MIXED
        except UnknownEntityError:  # plane stress offers no choice
            return False

    def discontinuous(self, setup: PhysicsSetup) -> bool:
        """Whether the stresses are written cell by cell (``stress_field: discontinuous``)."""
        try:
            return setup.option(STRESS_FIELD) == DISCONTINUOUS
        except UnknownEntityError:  # an interface without the option (scripts, tests)
            return False

    def stress_element(self, setup: PhysicsSetup, degree: int) -> tuple[str, int]:
        """Element of the written stresses: Lagrange of ``degree``, or DG of ``degree - 1``."""
        if self.discontinuous(setup):
            return ("DG", degree - 1)
        return ("Lagrange", degree)

    def shear_and_compliance(self, context: FenicsxContext) -> tuple[Any, Any]:
        """Return the shear modulus mu (Pa) and the bulk compliance 1/K = 3 (1 - 2 nu) / E (1/Pa).

        The compliance is zero at nu = 0.5 (exact incompressibility), where the
        Lamé lambda is infinite: the mixed form never uses lambda.
        """
        young, nu = self.elastic_constants(context)
        return young / (2 * (1 + nu)), 3 * (1 - 2 * nu) / young

    def strain_3d(self, context: FenicsxContext, u: Any) -> Any:
        """Small strain as a 3x3 tensor (``eps_zz = 0`` in plane strain)."""
        import ufl

        eps = self.strain(context, u)
        if eps.ufl_shape[0] == 3:
            return eps
        return ufl.as_matrix([[eps[0, 0], eps[0, 1], 0], [eps[1, 0], eps[1, 1], 0], [0, 0, 0]])

    def isochoric_piola(self, F: Any, mu: Any) -> Any:  # noqa: N803
        """First Piola-Kirchhoff stress of mu/2 (J^(-2/3) I1 - 3), in Pa (module docstring)."""
        import ufl

        first = ufl.tr(F.T * F)
        return mu * ufl.det(F) ** (-2.0 / 3.0) * (F - first / 3 * ufl.inv(F).T)

    def mixed_piola(
        self,
        F: Any,  # noqa: N803
        p: Any,
        mu: Any,
        compliance: Any,
        eigenstrain: Any = None,
    ) -> tuple[Any, Any]:
        """Stress and constraint of ``incompressible_neo_hookean`` (module docstring).

        Returns ``J_s P_iso(F F_s^-1) F_s^-T - p J F^-T`` (Pa) and ``J - J_s (1 - p / K)``;
        ``F_s = I`` without an ``eigenstrain`` (3x3).
        """
        import ufl

        J = ufl.det(F)  # noqa: N806
        pressure = p * J * ufl.inv(F).T
        if eigenstrain is None:
            return self.isochoric_piola(F, mu) - pressure, J - 1 + compliance * p
        strained = ufl.Identity(3) + eigenstrain
        inverse, volume = ufl.inv(strained), ufl.det(strained)
        elastic = volume * self.isochoric_piola(F * inverse, mu) * inverse.T
        return elastic - pressure, J - volume * (1 - compliance * p)

    def taylor_hood(self, context: FenicsxContext, size: int) -> Any:
        """Mixed element of the displacement (vector, the degree) and the pressure (one less).

        Raises
        ------
        SimulationError
            If the displacement degree is below 2.
        """
        import basix.ufl

        degree = self.element_degree(context)
        if degree < 2:
            msg = (
                f"physics {context.setup.label}: formulation mixed uses Taylor-Hood elements "
                f"(displacement P2, pressure P1): set discretization: {{degree: 2}}, not {degree}"
            )
            raise SimulationError(msg)
        cell = context.mesh.basix_cell()
        return basix.ufl.mixed_element(
            [
                basix.ufl.element("Lagrange", cell, degree, shape=(size,)),
                basix.ufl.element("Lagrange", cell, degree - 1),
            ]
        )

    def hyperelastic(self, setup: PhysicsSetup) -> bool:
        """Whether the setup is solved in the total Lagrangian form (large deformations)."""
        return self.material_model(setup) in HYPERELASTIC

    def gradient_3d(self, context: FenicsxContext, u: Any) -> Any:
        """3x3 gradient of a vector: zero out of plane, hoop ``u_r / r`` when axisymmetric."""
        import ufl

        g = ufl.grad(u)
        if context.dimension == 3 and not context.axisymmetric:
            return g
        hoop = u[0] / context.radius if context.axisymmetric else 0
        return ufl.as_matrix([[g[0, 0], g[0, 1], 0], [g[1, 0], g[1, 1], 0], [0, 0, hoop]])

    def deformation_gradient(self, context: FenicsxContext, u: Any) -> Any:
        """Deformation gradient F = I + grad u, 3x3 (``F_zz = 1`` in plane strain)."""
        import ufl

        return ufl.Identity(3) + self.gradient_3d(context, u)

    def piola(self, setup: PhysicsSetup, F: Any, lam: Any, mu: Any) -> Any:  # noqa: N803
        """First Piola-Kirchhoff stress P(F) of the setup's hyperelastic model, in Pa.

        Raises
        ------
        SimulationError
            For a model that is not hyperelastic.
        """
        import ufl

        model = self.material_model(setup)
        if model == "neo_hookean":
            inverse_t = ufl.inv(F).T
            return mu * (F - inverse_t) + lam * ufl.ln(ufl.det(F)) * inverse_t
        if model == "saint_venant_kirchhoff":
            green = (F.T * F - ufl.Identity(3)) / 2
            return F * (lam * ufl.tr(green) * ufl.Identity(3) + 2 * mu * green)
        msg = f"physics {setup.label}: material_model {model} is not hyperelastic"
        raise SimulationError(msg)

    def stretch_squared(self, setup: PhysicsSetup, F2: Any, lam: Any, mu: Any) -> Any:  # noqa: N803
        """Square of the out-of-plane stretch of plane stress, from S33 = 0 (module docstring).

        ``F2`` is the in-plane 2x2 deformation gradient; ``lam`` the 3D lambda.

        Raises
        ------
        SimulationError
            For a model that is not hyperelastic (or not offered in plane stress).
        """
        import ufl

        model = self.material_model(setup)
        if model == "saint_venant_kirchhoff":
            return 1 - lam / (lam + 2 * mu) * (ufl.tr(F2.T * F2) - 2)
        if model == "neo_hookean":
            return _neo_hookean_stretch(ufl.ln(ufl.det(F2)), lam, mu)
        msg = f"physics {setup.label}: material_model {model} is not solved in plane stress"
        raise SimulationError(msg)

    def plane_stress_piola(
        self,
        setup: PhysicsSetup,
        F2: Any,  # noqa: N803
        stretch_squared: Any,
        lam: Any,
        mu: Any,
    ) -> Any:
        """In-plane 2x2 block of the first Piola-Kirchhoff stress of plane stress, in Pa.

        ``lam`` is the 3D lambda; ``stretch_squared`` is that of
        :meth:`stretch_squared` (the neo-Hookean stress uses it).
        """
        import ufl

        if self.material_model(setup) == "neo_hookean":
            return mu * (F2 - stretch_squared * ufl.inv(F2).T)
        green = (F2.T * F2 - ufl.Identity(2)) / 2
        reduced = 2 * lam * mu / (lam + 2 * mu)
        return F2 * (reduced * ufl.tr(green) * ufl.Identity(2) + 2 * mu * green)

    def kinematics(
        self,
        context: FenicsxContext,
        setup: PhysicsSetup,
        u: Any,
        lam: Any,
        mu: Any,
        eigenstrain: Any = None,
    ) -> tuple[Any, Any, Any]:
        """Return F, P (3x3) and the out-of-plane stretch of a hyperelastic displacement setup.

        ``lam`` is the 3D lambda. The stretch is ``None`` outside plane stress;
        in plane stress ``F`` carries it and ``P`` has ``P33 = 0`` (module docstring).
        With a 3x3 ``eigenstrain``, ``F = F_e F_s`` with ``F_s = I + eigenstrain``
        and ``P = J_s P_e(F F_s^-1) F_s^-T`` (module docstring); in plane stress
        ``F_s`` is block diagonal, its in-plane block and ``F_s33``.
        """
        import ufl

        if not self.plane_stress:
            F = self.deformation_gradient(context, u)  # noqa: N806
            if eigenstrain is None:
                return F, self.piola(setup, F, lam, mu), None
            strained = ufl.Identity(3) + eigenstrain
            inverse = ufl.inv(strained)
            elastic = self.piola(setup, F * inverse, lam, mu)
            return F, ufl.det(strained) * elastic * inverse.T, None
        F2 = ufl.Identity(2) + ufl.grad(u)  # noqa: N806
        elastic2: Any = F2
        inverse2: Any = None
        volume: Any = None
        thickness: Any = None
        if eigenstrain is not None:
            strained2 = ufl.as_matrix(
                [[1 + eigenstrain[0, 0], eigenstrain[0, 1]],
                 [eigenstrain[1, 0], 1 + eigenstrain[1, 1]]]
            )  # fmt: skip
            thickness = 1 + eigenstrain[2, 2]
            inverse2 = ufl.inv(strained2)
            elastic2 = F2 * inverse2
            volume = ufl.det(strained2) * thickness
        squared = self.stretch_squared(setup, elastic2, lam, mu)
        stretch = ufl.sqrt(squared)
        P2 = self.plane_stress_piola(setup, elastic2, squared, lam, mu)  # noqa: N806
        if eigenstrain is not None:
            stretch = thickness * stretch
            P2 = volume * P2 * inverse2.T  # noqa: N806
        F = ufl.as_matrix(  # noqa: N806
            [[F2[0, 0], F2[0, 1], 0], [F2[1, 0], F2[1, 1], 0], [0, 0, stretch]]
        )
        P = ufl.as_matrix([[P2[0, 0], P2[0, 1], 0], [P2[1, 0], P2[1, 1], 0], [0, 0, 0]])  # noqa: N806
        return F, P, stretch

    def cauchy(self, context: FenicsxContext, u: Any, lam: Any, mu: Any) -> Any:
        """Cauchy stress J^-1 P F^T (3x3, deformed configuration) of a hyperelastic setup, Pa.

        ``lam`` is the 3D lambda (``lame(context, reduced=False)``).
        """
        import ufl

        F, P, _ = self.kinematics(  # noqa: N806
            context, context.setup, u, lam, mu, self._eigenstrain(context)
        )
        return P * F.T / ufl.det(F)

    def strain(self, context: FenicsxContext, u: Any) -> Any:
        """Small strain tensor: 2x2 or 3x3, and 3x3 with the hoop term when axisymmetric."""
        import ufl

        if not context.axisymmetric:
            return ufl.sym(ufl.grad(u))
        g = ufl.grad(u)
        r = context.radius
        return ufl.as_matrix(
            [
                [g[0, 0], (g[0, 1] + g[1, 0]) / 2, 0],
                [(g[0, 1] + g[1, 0]) / 2, g[1, 1], 0],
                [0, 0, u[0] / r],
            ]
        )

    def stress(self, context: FenicsxContext, u: Any, lam: Any, mu: Any) -> Any:
        """Stress tensor of the forms (the in-plane one on plane 2D models)."""
        import ufl

        eps = self.strain(context, u)
        return lam * ufl.tr(eps) * ufl.Identity(eps.ufl_shape[0]) + 2 * mu * eps

    def eigenstress(self, context: FenicsxContext, eps: Any, lam: Any, mu: Any) -> Any:
        """Stress of a fully restrained 3x3 eigenstrain, in the forms' shape, in Pa.

        3D and axisymmetric: ``lam tr(eps) I + 2 mu eps``. Plane strain: the
        in-plane part, with the 3D trace (``eps_zz`` is restrained). Plane
        stress (``lam`` is lambda*): the in-plane part with the in-plane trace.
        """
        import ufl

        if context.axisymmetric or context.dimension == 3:
            return lam * ufl.tr(eps) * ufl.Identity(3) + 2 * mu * eps
        plane = ufl.as_matrix([[eps[0, 0], eps[0, 1]], [eps[1, 0], eps[1, 1]]])
        trace = ufl.tr(plane) if self.plane_stress else ufl.tr(eps)
        return lam * trace * ufl.Identity(2) + 2 * mu * plane

    def _eigenstrains(self, context: FenicsxContext) -> list[Any]:
        """Return the eigenstrains the couplings added to this context (empty if none)."""
        found: list[Any] = context.store.get(EIGENSTRAIN_KEY + ".list", [])
        return found

    def _eigenstrain(self, context: FenicsxContext) -> Any:
        """Return the eigenstrain of a hyperelastic setup (at most one), or ``None``."""
        found = self._eigenstrains(context)
        return found[0] if found else None

    def _publish_eigenstrain(self, context: FenicsxContext) -> None:
        """Put the function ``add(eps, v)`` into the context's store (module docstring)."""
        import ufl

        added: list[Any] = []
        context.store[EIGENSTRAIN_KEY + ".list"] = added

        def add(eps: Any, v: Any) -> Any:
            if self.hyperelastic(context.setup):
                return hyperelastic(eps, v)
            if self.mixed(context.setup):
                return mixed(eps, v)
            added.append(eps)
            lam, mu = self.lame(context)  # again: the members' functions, not placeholders
            return ufl.inner(self.eigenstress(context, eps, lam, mu), self.strain(context, v))

        def mixed(eps: Any, test: Any) -> Any:
            """``2 mu dev(eps) : eps(v) - q tr(eps)``, with the mixed test function."""
            added.append(eps)
            mu, _ = self.shear_and_compliance(context)
            v, q = ufl.split(test)
            shear = 2 * mu * ufl.inner(ufl.dev(eps), self.strain_3d(context, v))
            return shear - q * ufl.tr(eps)

        def hyperelastic(eps: Any, v: Any) -> Any:
            """``(P(F) - P(F; F_s)) : grad v``: the coupling subtracts it (module docstring).

            In the mixed form, the difference of the constraint's integrands too.
            """
            u = context.store.get(DISPLACEMENT_KEY)
            if u is None:  # pragma: no cover - the backend builds the residual first
                msg = (
                    f"physics {context.setup.label}: the hyperelastic residual must be built "
                    "before an eigenstrain is added"
                )
                raise SimulationError(msg)
            if added:
                msg = (
                    f"physics {context.setup.label}: material_model "
                    f"{self.material_model(context.setup)} takes one eigenstrain (one "
                    "thermal_expansion coupling), not several"
                )
                raise SimulationError(msg)
            added.append(eps)
            if self.mixed(context.setup):
                displacement, p = ufl.split(u)
                w, q = ufl.split(v)
                F = self.deformation_gradient(context, displacement)  # noqa: N806
                law = (F, p, *self.shear_and_compliance(context))
                cold, volume = self.mixed_piola(*law)
                hot, grown = self.mixed_piola(*law, eps)
                return ufl.inner(cold - hot, self.gradient_3d(context, w)) - q * (volume - grown)
            lam, mu = self.lame(context, reduced=False)
            _, free, _ = self.kinematics(context, context.setup, u, lam, mu)
            _, strained, _ = self.kinematics(context, context.setup, u, lam, mu, eps)
            return ufl.inner(free - strained, self.gradient_3d(context, v))

        def measure(regions: tuple[Identifier, ...]) -> Any:
            """Volume measure of the integrand of ``add`` over ``regions``."""
            if self.hyperelastic(context.setup):
                return with_degree(
                    context.dx(regions), 2 * self.element_degree(context) + QUADRATURE_EXTRA
                )
            return self.volume(context, regions)

        context.store[EIGENSTRAIN_KEY] = add
        context.store[MEASURE_KEY] = measure

    def stress_3d(self, context: FenicsxContext, u: Any, lam: Any, mu: Any) -> Any:
        """Full 3x3 stress tensor, with sigma_zz of plane strain (0 in plane stress).

        The eigenstrains added by couplings are subtracted (module docstring).
        """
        import ufl

        sigma = self.stress(context, u, lam, mu)
        eigen = self._eigenstrains(context)
        for eps in eigen:
            sigma = sigma - self.eigenstress(context, eps, lam, mu)
        if sigma.ufl_shape[0] == 3:
            return sigma
        zz = 0 if self.plane_stress else lam * ufl.tr(self.strain(context, u))
        if not self.plane_stress:
            for eps in eigen:
                zz = zz - (lam * ufl.tr(eps) + 2 * mu * eps[2, 2])
        return ufl.as_matrix(
            [
                [sigma[0, 0], sigma[0, 1], 0],
                [sigma[1, 0], sigma[1, 1], 0],
                [0, 0, zz],
            ]
        )

    def _vector(
        self,
        context: FenicsxContext,
        setup: PhysicsSetup,
        owner: str,
        p: Any,
        prefix: str,
        axes: tuple[str, ...],
    ) -> Any:
        """UFL vector of the components ``<prefix>_<axis>`` given in ``p``; the others are zero.

        Raises
        ------
        SimulationError
            If a component does not belong to the model's space.
        """
        import ufl

        _check_axes(setup, owner, p, prefix, axes)
        values = [
            context.value(p.value(f"{prefix}_{a}")) if f"{prefix}_{a}" in p else 0.0 for a in axes
        ]
        return ufl.as_vector(values)

    def stationary(self, context: FenicsxContext, setup: PhysicsSetup) -> LinearForms:
        """Build ``a(u, v) = L(v)`` and the displacement conditions.

        Raises
        ------
        SimulationError
            For a 1D model, an unknown condition, or a component outside the
            model's space.
        """
        import numpy as np
        import ufl
        from dolfinx import default_scalar_type, fem

        axes = self.axes(context)
        size = len(axes)
        self._publish_eigenstrain(context)
        mixed = self.mixed(setup)
        for say in (low_degree_note, fixed_pressure_warning, following_pressure_note):
            if text := say(setup, context.step):
                context.notes.append(f"physics {setup.label}: {text}")
        if mixed:  # displacement and pressure on one Taylor-Hood space (ADR 0037)
            if warning := pressure_start_warning(context.model, setup, context.step):
                context.notes.append(f"physics {setup.label}: {warning}")
            space = context.function_space(self.taylor_hood(context, size))
            displacements = space.sub(0)
            trial, test = ufl.TrialFunction(space), ufl.TestFunction(space)
            u, p = ufl.split(trial)
            v, q = ufl.split(test)
        else:
            space = context.function_space(("Lagrange", self.element_degree(context), (size,)))
            displacements = space
            trial = u = ufl.TrialFunction(space)
            test = v = ufl.TestFunction(space)
        dx = context.dx()
        zero = fem.Constant(context.mesh, default_scalar_type(0.0))
        hyperelastic = self.hyperelastic(setup)
        if hyperelastic:  # the whole internal force is in the nonlinear terms
            a = zero * ufl.inner(trial, test) * dx
        elif mixed:
            mu, compliance = self.shear_and_compliance(context)
            eu, ev = self.strain_3d(context, u), self.strain_3d(context, v)
            a = (
                2 * mu * ufl.inner(ufl.dev(eu), ev)
                - p * ufl.tr(ev)
                - q * ufl.tr(eu)
                - compliance * p * q
            ) * self.volume(context)
        else:
            if not self.plane_stress:  # lambda* stays finite as nu goes to 0.5
                _check_adaptive_mesh(context)
            lam, mu = self.lame(context)
            strained = ufl.inner(self.stress(context, u, lam, mu), self.strain(context, v))
            a = strained * self.volume(context)
        rhs: Any = zero * v[0] * dx
        bcs = []
        held = []  # boundaries and components of each essential condition (ADR 0062)
        n = ufl.FacetNormal(context.mesh)
        for condition in setup.boundary_conditions:
            kind = str(condition.type)
            p = condition.parameters
            owner = f"boundary condition {kind}"
            if kind == "fixed":
                held.append((condition.boundaries, tuple(range(size))))
            if kind == "fixed" and mixed:
                bcs.append(_fixed_bc(context, displacements, condition.boundaries))
            elif kind == "fixed":
                dofs = context.boundary_dofs(space, condition.boundaries)
                bcs.append(fem.dirichletbc(np.zeros(size, dtype=default_scalar_type), dofs, space))
            elif kind == "prescribed_displacement":
                _check_axes(setup, owner, p, "displacement", axes)
                given = [i for i, a in enumerate(axes) if f"displacement_{a}" in p]
                if not given:
                    msg = (
                        f"physics {setup.label}: prescribed_displacement on "
                        f"{', '.join(map(str, condition.boundaries))} gives no component; "
                        f"give some of {', '.join('displacement_' + a for a in axes)}"
                    )
                    raise SimulationError(msg)
                held.append((condition.boundaries, tuple(given)))
                for i in given:
                    value = p.value(f"displacement_{axes[i]}")
                    bcs.append(
                        _component_bc(context, displacements, i, condition.boundaries, value)
                    )
            elif kind == "traction":
                t = self._vector(context, setup, owner, p, "traction", axes)
                rhs += ufl.dot(t, v) * context.ds(condition.boundaries)
            elif kind == "total_force":
                _check_axes(setup, owner, p, "force", axes)
                along = [i for i, a in enumerate(axes) if f"force_{a}" in p]
                totals = [p.value(f"force_{axes[i]}") for i in along]
                degree = space.ufl_element().embedded_superdegree
                spread = context.spread(totals, condition.boundaries, kind, degree)
                t_i = sum((t * v[i] for i, t in zip(along, spread, strict=True)), 0 * v[0])
                rhs += t_i * context.ds(condition.boundaries)
            elif kind == "pressure":
                if hyperelastic:
                    continue  # a follower load: in the nonlinear terms
                pressure = context.value(p.value("pressure"))
                rhs += -pressure * ufl.dot(n, v) * context.ds(condition.boundaries)
            elif kind == ELASTIC_INTERFACE:
                continue  # couples the groups: in contact
            else:
                msg = (
                    f"physics {setup.label}: boundary condition {kind} is not supported by "
                    "the FEniCSx solid mechanics formulation"
                )
                raise SimulationError(msg)
        for source in setup.sources:
            kind = str(source.type)
            p = source.parameters
            owner = f"source {kind}"
            if kind == "body_force":
                f = self._vector(context, setup, owner, p, "force_density", axes)
                rhs += ufl.dot(f, v) * context.dx(source.regions)
            elif kind == "gravity":
                g = self._vector(context, setup, owner, p, "acceleration", axes)
                rho = context.material_field("density")
                rhs += rho * ufl.dot(g, v) * context.dx(source.regions)
            else:
                msg = (
                    f"physics {setup.label}: source {kind} is not supported by the FEniCSx "
                    "solid mechanics formulation"
                )
                raise SimulationError(msg)
        if not mixed:
            return LinearForms(FIELD, space, a, rhs, bcs, held=held)
        unit = VOLUME_UNITS[context.boundary_measure_unit]
        strains = self._eigenstrains(context)  # the couplings add theirs later
        level = LevelReport(
            pressure_note,
            partial(volume_error, unit, strains),
            lambda: STRAIN_NOISE if strains else 0.0,
            unclear_pressure,
            changed_pressure,
        )
        return LinearForms(FIELD, space, a, rhs, bcs, primary=0, level=level)

    def contact(
        self, context: FenicsxContext, setup: PhysicsSetup, spaces: Mapping[Identifier, Any]
    ) -> Any:
        """Build the springs of every ``elastic_interface`` (module docstring).

        ``k_n ([u] . n)([v] . n) + k_t [u]_t . [v]_t`` over the interface, with ``[u]`` the
        displacement of the first region less that of the second. ``None`` without one.

        ``context`` is that of the whole field, where an eigenstrain added to it is what the
        stresses subtract; the groups' residuals take it through their own contexts.
        """
        import ufl

        self._publish_eigenstrain(context)
        form: Any = None
        for condition in setup.boundary_conditions:
            if str(condition.type) != ELASTIC_INTERFACE:
                continue
            k_n = context.value(condition.parameters.value("normal_stiffness"))
            k_t = context.value(condition.parameters.value("tangential_stiffness"))
            for name in condition.boundaries:
                first, second = context.interface_sides(name)
                n = context.interface_normal(name)
                u = ufl.TrialFunction(spaces[first])("+") - ufl.TrialFunction(spaces[second])("-")
                v = ufl.TestFunction(spaces[first])("+") - ufl.TestFunction(spaces[second])("-")
                normal = ufl.dot(u, n) * ufl.dot(v, n)
                term = (k_n * normal + k_t * (ufl.dot(u, v) - normal)) * context.dS([name])
                form = term if form is None else form + term
        return form

    def mass(self, context: FenicsxContext, setup: PhysicsSetup, space: Any) -> Any:
        """Build the inertia ``m(u, v) = rho u . v dx`` (ADR 0028), in kg/m^3 times the field.

        Used by eigenfrequency steps and by the generalized-alpha scheme of
        transient (elastodynamic) steps; on axisymmetric models the measure
        carries ``2 pi r``. In the mixed form the
        pressure has no inertia: its rows and columns are zero.

        Raises
        ------
        SimulationError
            If a material lacks ``density``.
        """
        import ufl

        u, v = self._displacements(setup, space)
        rho = context.material_field("density")
        return rho * ufl.inner(u, v) * context.dx()

    def geometric_stiffness(
        self, context: FenicsxContext, setup: PhysicsSetup, space: Any, state: Any
    ) -> Any:
        r"""Build the initial-stress stiffness of a buckling step (ADR 0051, section 2).

        :math:`k_\sigma(u, v) = \int \sigma_0 : (\nabla u^T \nabla v) \, dx`, the
        second variation of the Green-Lagrange strain under the linear-elastic
        stress :math:`\sigma_0` of ``state`` (the previous step's displacement),
        in N/m (N/m^2 per metre of depth in plane 2D): the 3x3 stress (with
        :math:`\sigma_{zz}` of plane strain, which meets no out-of-plane gradient)
        and the 3x3 gradients of :meth:`gradient_3d` (the hoop term
        :math:`\sigma_{\theta\theta} u_r v_r / r^2` and the ``2 pi r`` measure on
        axisymmetric models). In the mixed form ``state`` holds the pressure too,
        the stress is :meth:`mixed_stress`, and the pressure's rows and columns are zero.

        Raises
        ------
        SimulationError
            For a hyperelastic setup: its tangent already holds this term, and
            the core's eigenvalue steps take the tangent of :meth:`nonlinear`
            instead of calling this method.
        """
        import ufl

        if self.hyperelastic(setup):
            msg = (
                f"physics {setup.label}: material_model {self.material_model(setup)} has no "
                "separate geometric stiffness: the tangent of its nonlinear terms holds it, "
                "and buckling and prestressed steps use that tangent (ADR 0051)"
            )
            raise SimulationError(msg)
        if self.mixed(setup):
            sigma = self.mixed_stress(context, *ufl.split(state))
        else:
            lam, mu = self.lame(context)
            sigma = self.stress_3d(context, state, lam, mu)
        u, v = self._displacements(setup, space)
        gu, gv = self.gradient_3d(context, u), self.gradient_3d(context, v)
        return ufl.inner(sigma, gu.T * gv) * self.volume(context)

    def load_stiffness(
        self, context: FenicsxContext, setup: PhysicsSetup, space: Any
    ) -> LoadStiffness | None:
        r"""Build the stiffness of the pressures that follow the surface (ADR 0081).

        :math:`k_p(u, v) = \int p \, (\nabla \cdot u \, n - \nabla u^T n) \cdot v \, ds`, the
        derivative at :math:`u = 0` of :math:`p J F^{-T} n \cdot v` (:meth:`_follower`). Only
        derivatives along the surface are left in it. In plane stress the change of the
        thickness of the plate, of the size of the strain, is left out with the other terms
        of that size (the initial displacement). ``None`` without such a pressure.
        """
        import ufl

        if not follows_surface(setup, context.step):
            return None
        u, v = self._displacements(setup, space)
        gu = self.gradient_3d(context, u)
        normal = ufl.FacetNormal(context.mesh)
        flat = normal.ufl_shape[0] == 2
        n3 = ufl.as_vector([normal[0], normal[1], 0]) if flat else normal
        v3 = ufl.as_vector([v[0], v[1], 0]) if flat else v
        turned = ufl.dot(ufl.tr(gu) * n3 - ufl.dot(gu.T, n3), v3)
        # A polynomial on each side of a cell, although its factors are not: exact at this degree.
        geometric = context.mesh.geometry.cmaps[0].degree
        quadrature = 2 * self.element_degree(context) + 2 * geometric
        form: Any = 0
        for condition in setup.boundary_conditions:
            if str(condition.type) == "pressure":
                pressure = context.value(condition.parameters.value("pressure"))
                form += (
                    pressure * turned * with_degree(context.ds(condition.boundaries), quadrature)
                )
        return LoadStiffness(form, OPEN_SURFACE)

    def _displacements(self, setup: PhysicsSetup, space: Any) -> tuple[Any, Any]:
        """Trial and test displacements on ``space`` (their part of a mixed one)."""
        import ufl

        trial, test = ufl.TrialFunction(space), ufl.TestFunction(space)
        if self.mixed(setup):
            return ufl.split(trial)[0], ufl.split(test)[0]
        return trial, test

    def mixed_stress(self, context: FenicsxContext, u: Any, p: Any) -> Any:
        """3x3 stress of the linear mixed form, ``2 mu dev(eps) - p I``, in Pa.

        ``eps`` is the strain less the eigenstrains, whose traces are already in ``p``.
        """
        import ufl

        mu, _ = self.shear_and_compliance(context)
        eps = self.strain_3d(context, u)
        for strain in self._eigenstrains(context):
            eps = eps - strain
        return 2 * mu * ufl.dev(eps) - p * ufl.Identity(3)

    def near_nullspace(
        self, context: FenicsxContext, setup: PhysicsSetup, space: Any
    ) -> list[Mode] | None:
        """Return the rigid-body motions, the near-null space of elasticity (for multigrid).

        The translations along the axes and the infinitesimal rotations: three
        modes in a 2D model, six in 3D. ``None`` for formulation mixed, whose space
        also holds the pressure.

        On an axisymmetric model only the axial translation is stress-free, but
        all three plane motions are given: away from the axis the others cost
        little energy over an aggregate of a few cells, which is what multigrid
        needs, and with the axial translation alone the coarse spaces hold no
        radial displacement (the iterations then grow with refinement, beyond
        those without any mode).
        """
        if self.mixed(setup):
            return None
        return rigid_body_motions(len(self.axes(context)))

    def rigid_motions(self, context: FenicsxContext, setup: PhysicsSetup) -> RigidMotions:
        """Return the motions without strain, which the supports must stop.

        Every translation and rotation; on an axisymmetric model the axial translation only.
        """
        axes = self.axes(context)
        shifts: tuple[int, ...] = tuple(range(len(axes)))
        turns = {"z": (0, 1)} if len(axes) == 2 else {"x": (1, 2), "y": (2, 0), "z": (0, 1)}
        if context.axisymmetric:
            shifts, turns = (1,), {}
        joined = any(str(c.type) == ELASTIC_INTERFACE for c in setup.boundary_conditions)
        joint = ", or give its elastic_interface a tangential_stiffness" if joined else ""
        advice = SUPPORT_ADVICE.format(joint=joint)
        return RigidMotions(axes, shifts, turns, advice, self.hyperelastic(setup))

    def nonlinear(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> NonlinearTerms | None:
        """Return the hyperelastic residual (module docstring); ``None`` for linear elasticity.

        ``P(F) : grad v`` over the body plus the follower pressure ``p J F^-T N . v``
        on its boundaries; Newton starts from zero displacement. The integrals use
        quadrature of degree ``2 p + 2`` (:data:`QUADRATURE_EXTRA`): UFL's estimate
        for the rational integrand (``F^-1``, ``ln J``) grows with every factor.
        """
        if not self.hyperelastic(setup):
            return None
        import ufl
        from mpi4py import MPI

        context.store[DISPLACEMENT_KEY] = u  # for an eigenstrain (thermal expansion)
        if self.mixed(setup):  # incompressible_neo_hookean (ADR 0037)
            displacement, p = ufl.split(u)
            v, q = ufl.split(ufl.TestFunction(u.function_space))
            degree = u.function_space.sub(0).ufl_element().embedded_superdegree
            quadrature = 2 * degree + QUADRATURE_EXTRA
            mu, compliance = self.shear_and_compliance(context)
            F = self.deformation_gradient(context, displacement)  # noqa: N806
            P, constraint = self.mixed_piola(F, p, mu, compliance)  # noqa: N806
            dx = with_degree(context.dx(), quadrature)
            form = ufl.inner(P, self.gradient_3d(context, v)) * dx
            form += -q * constraint * dx
            form += self._follower(context, setup, F, v, quadrature)
            mesh = context.mesh  # F = I + grad u: u is added to the coordinates
            size = mesh.comm.allreduce(abs(mesh.geometry.x).max(initial=0.0), op=MPI.MAX)
            return NonlinearTerms(form, 0.0, float(size))
        v = ufl.TestFunction(u.function_space)
        quadrature = 2 * u.function_space.ufl_element().embedded_superdegree + QUADRATURE_EXTRA
        lam, mu = self.lame(context, reduced=False)
        F, P, _ = self.kinematics(context, setup, u, lam, mu)  # noqa: N806
        dx = with_degree(context.dx(), quadrature)
        form = ufl.inner(P, self.gradient_3d(context, v)) * dx
        follower = self._follower(context, setup, F, v, quadrature)
        if isinstance(follower, int):  # 0 without pressures
            return NonlinearTerms(form, 0.0)
        return NonlinearTerms(form + follower, 0.0, loads=follower)

    def stored_energy(self, context: FenicsxContext, setup: PhysicsSetup, u: Any) -> Any | None:
        """Return the strain energy of a hyperelastic setup, in J (J/m in plane 2D).

        ``integral of psi(C) dX`` over the reference body (module docstring),
        with the quadrature of the hyperelastic forms; in the mixed form, of the
        isochoric part, plus ``p^2 / (2 K)``. ``None`` for linear elasticity
        (whose energy is ``1/2 u.K u``).

        Raises
        ------
        SimulationError
            With an eigenstrain (its energy is not offered yet).
        """
        if not self.hyperelastic(setup):
            return None
        self._refuse_eigenstrain(context, "the strain energy")
        if self.mixed(setup):
            import ufl

            displacement, p = ufl.split(u)
            mu, compliance = self.shear_and_compliance(context)
            F = self.deformation_gradient(context, displacement)  # noqa: N806
            stretch = ufl.det(F) ** (-2 / 3) * ufl.inner(F, F)
            density = mu / 2 * (stretch - 3) + compliance / 2 * p**2
            degree = u.function_space.sub(0).ufl_element().embedded_superdegree
            return density * with_degree(context.dx(), 2 * degree + QUADRATURE_EXTRA)
        lam, mu = self.lame(context, reduced=False)
        _, C = self.stretch_tensors(context, u)  # noqa: N806
        return self.energy_density(setup, C, lam, mu) * self._measure(context, u)

    def discrete_gradient(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any, previous: Any
    ) -> Any | None:
        r"""Return the energy-conserving internal force of a step from ``previous`` to ``u``.

        The average of the stress along the straight path in the right
        Cauchy-Green tensor (the average vector field discrete gradient; Gonzalez
        2000 for the frame-invariant use of ``C``): ``P = F_m S``, ``F_m = (F_n +
        F_{n+1}) / 2`` and

        .. math::

            \mathbf{S} = \int_0^1 2 \frac{\partial \psi}{\partial \mathbf{C}}
            (\mathbf{C}_n + s \Delta \mathbf{C}) \, ds,
            \qquad \Delta \mathbf{C} = \mathbf{F}_m^T \Delta \mathbf{F}
            + \Delta \mathbf{F}^T \mathbf{F}_m,

        so that ``S : dC / 2 = psi(C_{n+1}) - psi(C_n)`` and ``(u - previous) . N =
        E(u) - E(previous)`` at every quadrature point of the body. The integral in
        ``s`` is Gauss-Legendre (:data:`PATH_POINTS`): exact for Saint
        Venant-Kirchhoff, whose ``S`` is linear in ``C`` (one point, the
        energy-momentum method of Simo and Tarnow 1992), and to ``O(|dC|^7)`` for
        neo-Hookean. ``dC`` is formed from ``dF = grad(u - previous)``, so no
        difference of nearly equal energies or stresses is taken (a quotient by
        ``dC : dC`` amplified their round-off and stalled Newton's method on small
        vibrations). The follower pressure is taken at the midpoint displacement.
        ``None`` for linear elasticity and the mixed form.
        """
        if not self.hyperelastic(setup) or self.mixed(setup):
            return None
        import ufl

        self._refuse_eigenstrain(context, "the energy-conserving step")
        lam, mu = self.lame(context, reduced=False)
        old_f, old_c = self.stretch_tensors(context, previous)
        new_f, _ = self.stretch_tensors(context, u)
        middle_f = (old_f + new_f) / 2
        step_f = new_f - old_f  # grad(u - previous): linear in the displacements
        change = middle_f.T * step_f + step_f.T * middle_f
        linear = self.material_model(setup) == "saint_venant_kirchhoff"
        stress: Any = 0
        for point, weight in PATH_POINTS[1 if linear else 3]:
            at = ufl.variable(old_c + point * change)
            stress = stress + weight * 2 * ufl.diff(self.energy_density(setup, at, lam, mu), at)
        v = ufl.TestFunction(u.function_space)
        grad_v = ufl.grad(v) if self.plane_stress else self.gradient_3d(context, v)
        form = ufl.inner(middle_f * stress, grad_v) * self._measure(context, u)
        quadrature = 2 * u.function_space.ufl_element().embedded_superdegree + QUADRATURE_EXTRA
        F, _, _ = self.kinematics(context, setup, u, lam, mu)  # noqa: N806
        follower = self._follower(context, setup, F, v, quadrature)
        if not isinstance(follower, int):  # 0 without pressures
            form += ufl.replace(follower, {u: (u + previous) / 2})
        return form

    def stretch_tensors(self, context: FenicsxContext, u: Any) -> tuple[Any, Any]:
        """Return ``F`` and ``C = F^T F``: 3x3, or the in-plane 2x2 blocks in plane stress."""
        import ufl

        if self.plane_stress:
            F = ufl.Identity(2) + ufl.grad(u)  # noqa: N806
        else:
            F = self.deformation_gradient(context, u)  # noqa: N806
        return F, F.T * F

    def energy_density(self, setup: PhysicsSetup, C: Any, lam: Any, mu: Any) -> Any:  # noqa: N803
        """Strain energy per unit of reference volume psi(C) of the hyperelastic model, J/m^3.

        ``C`` is the 3x3 right Cauchy-Green tensor, or in plane stress its in-plane
        2x2 block, whose energy is that of the 3D model with the out-of-plane
        stretch of ``S33 = 0`` (module docstring); ``lam`` is the 3D lambda.

        Raises
        ------
        SimulationError
            For a model that is not hyperelastic.
        """
        import ufl

        model = self.material_model(setup)
        size = C.ufl_shape[0]
        if model == "saint_venant_kirchhoff":
            green = (C - ufl.Identity(size)) / 2
            reduced = 2 * lam * mu / (lam + 2 * mu) if size == 2 else lam
            return reduced / 2 * ufl.tr(green) ** 2 + mu * ufl.inner(green, green)
        if model == "neo_hookean":
            log_j = ufl.ln(ufl.det(C)) / 2
            first = ufl.tr(C)
            if size == 2:
                squared = _neo_hookean_stretch(log_j, lam, mu)
                first += squared
                log_j += ufl.ln(squared) / 2
            return mu / 2 * (first - 3) - mu * log_j + lam / 2 * log_j**2
        msg = f"physics {setup.label}: material_model {model} is not hyperelastic"
        raise SimulationError(msg)

    def _measure(self, context: FenicsxContext, u: Any) -> Any:
        """Volume measure with the fixed quadrature of the hyperelastic forms."""
        quadrature = 2 * u.function_space.ufl_element().embedded_superdegree + QUADRATURE_EXTRA
        return with_degree(context.dx(), quadrature)

    def _refuse_eigenstrain(self, context: FenicsxContext, what: str) -> None:
        """Raise if a coupling added an eigenstrain (its energy is not offered yet)."""
        if self._eigenstrains(context):
            msg = (
                f"physics {context.setup.label}: {what} of a hyperelastic model with an "
                "eigenstrain (thermal expansion) is not available yet"
            )
            raise SimulationError(msg)

    def _follower(
        self,
        context: FenicsxContext,
        setup: PhysicsSetup,
        F: Any,  # noqa: N803
        v: Any,
        quadrature: int,
    ) -> Any:
        """Return the follower pressures ``p J F^-T N . v`` on the setup's boundaries (or 0).

        ``F`` is 3x3; in plane stress its ``F33`` is the out-of-plane stretch, so
        ``J`` counts the thinner (or thicker) edge.
        """
        import ufl

        form: Any = 0
        normal = ufl.FacetNormal(context.mesh)
        n3 = normal if normal.ufl_shape[0] == 3 else ufl.as_vector([normal[0], normal[1], 0])
        v3 = v if len(v.ufl_shape) and v.ufl_shape[0] == 3 else ufl.as_vector([v[0], v[1], 0])
        area = ufl.det(F) * ufl.inv(F).T * n3  # J F^-T N: the deformed area vector
        for condition in setup.boundary_conditions:
            if str(condition.type) == "pressure":
                pressure = context.value(condition.parameters.value("pressure"))
                ds = with_degree(context.ds(condition.boundaries), quadrature)
                form += pressure * ufl.dot(area, v3) * ds
        return form

    def boundary_quantities(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> list[BoundaryIntegrand | BoundaryReaction]:
        """Return the reaction force through each boundary, by component.

        ``reaction_force_<axis>``: the consistent force the surroundings exert
        on the body, from the residual of the weak form (``inward``).
        """
        unit = FORCE_UNITS[context.boundary_measure_unit]
        return [
            BoundaryReaction(f"reaction_force_{a}", unit, component=i, inward=True)
            for i, a in enumerate(self.axes(context))
        ]

    def derived_fields(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> list[DerivedField]:
        """Return the von Mises stress, from components projected onto :meth:`stress_element`.

        It is computed from the components where it is read (ADR 0079): the root of a projection
        cannot be negative, the projection of a root can.

        A hyperelastic setup also gets the components of the Cauchy stress
        (``cauchy_stress_<ij>``, module docstring), and in plane stress the
        ``out_of_plane_stretch``; a mixed one (ADR 0037) its
        pressure (``pressure``, the P1 unknown itself), and ``u`` is then the
        mixed function of the displacement and the pressure. With an
        ``elastic_interface`` the stress jumps there: it is continuous within each group
        of regions only (discontinuous elements of the same degree on the whole mesh).
        """
        import ufl

        hyperelastic = self.hyperelastic(setup)
        stretch = None
        if self.mixed(setup):
            displacement, p = ufl.split(u)
            degree = u.function_space.sub(0).ufl_element().embedded_superdegree
            if hyperelastic:
                F = self.deformation_gradient(context, displacement)  # noqa: N806
                P, _ = self.mixed_piola(  # noqa: N806
                    F, p, *self.shear_and_compliance(context), self._eigenstrain(context)
                )
                sigma = P * F.T / ufl.det(F)
            else:
                sigma = self.mixed_stress(context, displacement, p)
            pressure = DerivedField(PRESSURE, "Pa", u.sub(1).collapse())
        else:
            lam, mu = self.lame(context, reduced=not hyperelastic)
            degree = u.function_space.ufl_element().embedded_superdegree
            if hyperelastic:
                F, P, stretch = self.kinematics(  # noqa: N806
                    context, setup, u, lam, mu, self._eigenstrain(context)
                )
                sigma = P * F.T / ufl.det(F)
            else:
                sigma = self.stress_3d(context, u, lam, mu)
            pressure = None
        written = cauchy_components(context)
        if self.plane_stress:  # sigma_zz = 0 by construction
            written.pop("zz")
        expressions = [sigma[i, j] for i, j in written.values()]
        if stretch is not None:
            expressions.append(stretch)
        joints = contact_interfaces(setup)
        if joints and not self.discontinuous(setup):
            projected = project_by_group(context, joints, expressions, degree)
        else:
            element = self.stress_element(setup, degree)
            projected = project_together(context, expressions, element)
        stresses = dict(zip(written, projected, strict=False))
        root = Combination(tuple(stresses.values()), von_mises_rule(tuple(written.values())))
        derived = [DerivedField.combined("von_mises_stress", "Pa", root)]
        if pressure is not None:
            derived.append(pressure)
        if stretch is not None:
            derived.append(DerivedField(STRETCH, "", projected[-1]))
        if hyperelastic:
            derived += [
                DerivedField(f"cauchy_stress_{name}", "Pa", stress)
                for name, stress in stresses.items()
            ]
        return derived


def pressure_note(regions: tuple[str, ...]) -> str:
    """Note of a run where the pressure of the mixed form is known up to a constant."""
    where = f" ({', '.join(regions)})" if regions else ""
    return (
        f"the displacement is prescribed around an incompressible body{where}, so its pressure "
        "is known up to a constant: it is given with zero mean over the body, and the normal "
        "stresses and reactions follow from that choice (a free or loaded side, or "
        "poissons_ratio below 0.5, would set the level)"
    )


def unclear_pressure(regions: tuple[str, ...]) -> str:
    """Error where the compliance is not a number: the pressure may have a level or not."""
    where = f" of {', '.join(regions)}" if regions else ""
    return (
        "the displacement is prescribed around the whole body, and its bulk compliance "
        f"3 (1 - 2 poissons_ratio) / youngs_modulus{where} is not a finite number, so whether its "
        "pressure is known only up to a constant cannot be told; make youngs_modulus positive at "
        "the initial and at the prescribed values of the fields it reads (an initial value may "
        "be all that is missing), or leave a side free or loaded"
    )


def changed_pressure(free: bool, regions: tuple[str, ...]) -> str:
    """Error where poissons_ratio became 0.5, or left it, with a field it reads."""
    where = f" ({', '.join(regions)})" if regions else ""
    change = "became 0.5" if free else "left 0.5"
    return (
        f"poissons_ratio {change} in a body enclosed by prescribed displacements{where}, with the "
        "fields it reads: its pressure is known up to a constant only at 0.5, and the level was "
        "chosen before the solution; use a poissons_ratio that is 0.5 always or never, give an "
        "initial value close to the solution, or leave a side free or loaded"
    )


STRAIN_NOISE = 1e-9
"""Mean thermal strain of an enclosed incompressible body that is error of its temperature."""


def volume_error(
    unit: str, eigenstrains: Sequence[Any], value: float, regions: tuple[str, ...]
) -> str:
    """Error for displacements that change the volume of an enclosed incompressible body.

    ``value`` is minus the change of volume, in ``unit``: the constraint's rows are
    ``-q (tr eps)`` or ``-q (J - 1)``. With ``eigenstrains`` (those of the couplings so far), it
    is their growth less that change.
    """
    where = f" ({', '.join(regions)})" if regions else ""
    if eigenstrains:
        return (
            f"an incompressible body{where} is enclosed by prescribed displacements, and its "
            f"thermal expansion does not fit: the growth of the material and that of the space "
            f"it is given differ by {value:.6g} {unit}; leave a side free or loaded, or use "
            "poissons_ratio below 0.5"
        )
    return (
        "the displacements prescribed around an incompressible body"
        f"{where} change the volume by {-value:.6g} {unit}, which it cannot "
        "follow; make them keep the volume, leave a side free or loaded, or use "
        "poissons_ratio below 0.5"
    )


def _neo_hookean_stretch(log_area: Any, lam: Any, mu: Any) -> Any:
    """Square of the out-of-plane stretch of neo-Hookean plane stress, for ``ln J_2``.

    The root of ``mu (lambda_3^2 - 1) + lam ln(J_2 lambda_3) = 0`` (module docstring).
    """
    import ufl

    y = -2 * lam * log_area / (lam + 2 * mu)
    for _ in range(STRETCH_NEWTON_STEPS):
        value = mu * (ufl.exp(y) - 1) + lam * y / 2 + lam * log_area
        y = y - value / (mu * ufl.exp(y) + lam / 2)
    return ufl.exp(y)


def rigid_body_motions(dimension: int) -> list[Mode]:
    """Return the translations and infinitesimal rotations in ``dimension`` (2 or 3) axes.

    Functions of the coordinates ``(3, n)``, giving ``(dimension, n)`` values:
    unit translations, and the rotation ``(-x_j, x_i)`` in each plane ``(i, j)``.
    """
    import numpy as np

    def translation(axis: int, x: Any) -> Any:
        values = np.zeros((dimension, x.shape[1]))
        values[axis] = 1.0
        return values

    def rotation(i: int, j: int, x: Any) -> Any:
        values = np.zeros((dimension, x.shape[1]))
        values[i], values[j] = -x[j], x[i]
        return values

    planes = [(i, j) for i in range(dimension) for j in range(i + 1, dimension)]
    return [
        *(partial(translation, axis) for axis in range(dimension)),
        *(partial(rotation, i, j) for i, j in planes),
    ]


def with_degree(measure: Any, degree: int) -> Any:
    """Return the same measure (weighted or not) with a fixed quadrature degree."""
    if isinstance(measure, WeightedMeasure):
        return WeightedMeasure(measure.measure(degree=degree), measure.weight)
    return measure(degree=degree)


def cauchy_components(context: FenicsxContext) -> dict[str, tuple[int, int]]:
    """Names and indices (in the 3x3 tensor) of the Cauchy stress components written."""
    if context.axisymmetric:
        return {"rr": (0, 0), "zz": (1, 1), "rz": (0, 1), "hoop": (2, 2)}
    if context.dimension == 3:
        return {
            "xx": (0, 0),
            "yy": (1, 1),
            "zz": (2, 2),
            "xy": (0, 1),
            "xz": (0, 2),
            "yz": (1, 2),
        }
    return {"xx": (0, 0), "yy": (1, 1), "xy": (0, 1), "zz": (2, 2)}


def von_mises_rule(places: Sequence[tuple[int, int]]) -> Callable[..., Any]:
    """Return the von Mises stress as a function of the components at ``places`` of the tensor.

    Components not listed are zero. It is written with differences and squares, so its values
    are never negative and a uniform pressure cancels exactly.
    """

    def rule(*values: Any) -> Any:
        stress = dict(zip(places, values, strict=True))
        a, b, c = (stress.get((i, i), 0.0) for i in range(3))
        shear = sum(value**2 for (i, j), value in stress.items() if i != j)
        return (0.5 * ((a - b) ** 2 + (b - c) ** 2 + (c - a) ** 2) + 3.0 * shear) ** 0.5

    return rule


def project_together(
    context: FenicsxContext, expressions: Sequence[Any], element: tuple[str, int]
) -> list[Any]:
    """L2 projections of scalar UFL expressions onto one space of the mesh, as functions.

    The right-hand sides come from one form and the mass matrix is assembled once. Their
    quadrature has the degree of the displacement forms, enough for the products of polynomials;
    UFL's estimate is far too high for the rational stresses of hyperelasticity. The integrals are
    over the plane section, unweighted, on axisymmetric models too.

    Raises
    ------
    SimulationError
        If a solve does not converge.
    """
    import ufl

    dx = ufl.dx(domain=context.mesh)
    return _project(context, context.mesh, expressions, element, dx)


def project_by_group(
    context: FenicsxContext,
    interfaces: Sequence[Identifier],
    expressions: Sequence[Any],
    degree: int,
) -> list[Any]:
    """L2 projections that are continuous except across ``interfaces`` (ADR 0020).

    :func:`project_together` onto continuous Lagrange elements on each group of regions joined by
    other faces, gathered without loss in discontinuous elements on the whole mesh.
    """
    import ufl
    from dolfinx import fem

    broken = BrokenField(context, interfaces)
    space = fem.functionspace(context.mesh, ("DG", degree))
    cells = ufl.Measure("dx", domain=context.mesh, subdomain_data=context.cell_tags)
    parts = []
    for group in broken.contexts:
        dx = cells(tuple(context.region_tag(r) for r in group.regions()))
        parts.append(_project(context, group.submesh, expressions, ("Lagrange", degree), dx))
    return [
        broken.gather(of_groups, fem.Function(space)) for of_groups in zip(*parts, strict=True)
    ]


def _project(
    context: FenicsxContext,
    mesh: Any,
    expressions: Sequence[Any],
    element: tuple[str, int],
    dx: Any,
) -> list[Any]:
    """Project ``expressions`` onto ``element`` on ``mesh`` over ``dx`` (see project_together).

    Conjugate gradients with a Jacobi preconditioner solve the mass matrix, in parallel too,
    without a direct solver.
    """
    import numpy as np
    import ufl
    from dolfinx import fem, la
    from dolfinx.fem import petsc
    from petsc4py import PETSc

    together = fem.functionspace(mesh, (*element, (len(expressions),)))
    space, first = together.sub(0).collapse()
    w, q = ufl.TrialFunction(space), ufl.TestFunction(space)
    matrix = petsc.assemble_matrix(context.form(w * q * dx))
    matrix.assemble()
    quadrature = 2 * (element[1] + (element[0] == "DG")) + QUADRATURE_EXTRA
    load = ufl.inner(ufl.as_vector(list(expressions)), ufl.TestFunction(together))
    loads = fem.assemble_vector(context.form(load * dx(degree=quadrature)))
    loads.scatter_reverse(la.InsertMode.add)
    solver = PETSc.KSP().create(mesh.comm)
    solver.setOperators(matrix)
    solver.setType(PETSc.KSP.Type.CG)
    solver.getPC().setType(PETSc.PC.Type.JACOBI)
    solver.setTolerances(rtol=1e-12, atol=1e-30, max_it=2000)
    solution, right = matrix.createVecs()
    owned = np.asarray(first).ravel()[: space.dofmap.index_map.size_local]
    found = []
    try:
        for index in range(len(expressions)):
            right.setArray(loads.array[owned + index])
            function = fem.Function(space)
            solver.solve(right, solution)
            reason = solver.getConvergedReason()
            if reason < 0:
                msg = f"projection did not converge (PETSc reason {reason})"
                raise SimulationError(msg)
            function.x.array[: len(owned)] = solution.getArray(readonly=True)
            function.x.scatter_forward()
            found.append(function)
    finally:
        for item in (solver, solution, right, matrix):
            item.destroy()
    return found


def _check_axes(
    setup: PhysicsSetup, owner: str, p: Any, prefix: str, axes: tuple[str, ...]
) -> None:
    """Raise if ``p`` has a component ``<prefix>_<axis>`` outside the model's axes."""
    extra = [
        str(name)
        for name in p.names
        if str(name).startswith(f"{prefix}_") and str(name).removeprefix(f"{prefix}_") not in axes
    ]
    if extra:
        msg = (
            f"physics {setup.label}: {owner} gives {', '.join(extra)}, but the model's "
            f"components are {', '.join(axes)}"
        )
        raise SimulationError(msg)


def _check_adaptive_mesh(context: FenicsxContext) -> None:
    """Refuse ``mesh.adaptive`` where Poisson's ratio is above what was verified (ADR 0062).

    Towards 0.5 the estimate falls below the true error: half of it at 0.49 with P2. The
    validation has checked every value of the tables, so any one of them will do here.
    """
    import numpy as np
    from dolfinx import fem
    from mpi4py import MPI

    if context.model.mesh.adaptive is None:
        return
    tables = {
        name: fem.Constant(context.mesh, 0.0)
        for _, _, given in models_of(context.model, context.setup, "poissons_ratio")
        if given is not None
        for name in names_read(given)
    }
    space = fem.functionspace(context.mesh, ("DG", 1))
    nu = fem.Function(space)
    ratio = context.material_expression("poissons_ratio", tables)
    nu.interpolate(fem.Expression(ratio, space.element.interpolation_points))
    largest = context.mesh.comm.allreduce(float(np.max(nu.x.array, initial=-1.0)), op=MPI.MAX)
    if refusal := adaptive_poisson_refusal(largest):
        msg = f"physics {context.setup.label}: {refusal}"
        raise SimulationError(msg, ("mesh", "adaptive"))


def _fixed_bc(context: FenicsxContext, space: Any, boundaries: tuple[Identifier, ...]) -> Any:
    """Return a fixed support on the displacement sub-space of a mixed space (all zero)."""
    from dolfinx import fem

    collapsed, _ = space.collapse()
    facets = context.boundary_facets(boundaries)
    dofs = fem.locate_dofs_topological((space, collapsed), context.dimension - 1, facets)
    return fem.dirichletbc(fem.Function(collapsed), dofs, space)


def _component_bc(
    context: FenicsxContext,
    space: Any,
    index: int,
    boundaries: tuple[Identifier, ...],
    value: Any,
) -> Any:
    """Dirichlet condition on one component of the displacement (constant or varying in space)."""
    from dolfinx import fem

    sub = space.sub(index)
    collapsed, _ = sub.collapse()
    facets = context.boundary_facets(boundaries)
    dofs = fem.locate_dofs_topological((sub, collapsed), context.dimension - 1, facets)
    prescribed = fem.Function(collapsed)
    context.interpolate(prescribed, value, "a prescribed displacement", follow_time=True)
    return fem.dirichletbc(prescribed, dofs, sub)


SOLID_FENICSX = SolidFenicsxFormulation()
"""``solid_mechanics``: 3D, 2D axisymmetric and plane strain; the model sets the degree."""

SOLID_PLANE_STRESS_FENICSX = SolidFenicsxFormulation(plane_stress=True)
"""``solid_mechanics_plane_stress``: plane 2D in plane stress; the model sets the degree."""
