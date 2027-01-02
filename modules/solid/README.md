# omphys-solid

[![PyPI](https://img.shields.io/pypi/v/omphys-solid)](https://pypi.org/project/omphys-solid/)

Install: `pip install omphys-solid` (it brings the core, `omphys`); the FEM
stack that `omphys run` needs (dolfinx, PETSc, MPI, Gmsh) comes from conda-forge, see
the [Omphys README](https://github.com/janioanselmo/Omphys#readme).

Physics module: **solid mechanics**. Type `PHYSICS`; depends on no module.

Status: linear elasticity, stationary, hyperelasticity (below), and natural frequencies
(`eigenfrequency` steps, ADR 0028, PR #114; the inertia needs `density`). Physics `solid_mechanics`
(3D, `2d_axisymmetric`, and plane 2D in plane strain) and
`solid_mechanics_plane_stress` (plane 2D in plane stress). Field `displacement`
(m, a vector); isotropic material with `youngs_modulus` (Pa), `poissons_ratio`
(below 0.5; up to 0.5 with `formulation: mixed`) and, for gravity and natural modes, `density`. Conditions `fixed`,
`prescribed_displacement` (by component; the others free), `traction` (Pa, by
component) and `pressure` (Pa, normal, positive pushes); sources `body_force`
(N/m³) and `gravity` (m/s², with the density). Vector components are named after
the model's coordinates (`traction_x`, `displacement_r`, ...). Lagrange P1
or P2 (the default since 2.0; `discretization: {degree: 1}` asks for P1, ADR 0017, ADR 0091). Outputs: the
displacement, the derived field `von_mises_stress` (Pa, from the L2-projected components of
the stress, ADR 0079) and, per
boundary and component, the consistent `reaction_force_<axis>` (N, or N/m in
plane 2D).

Several materials (ticket `SOLID_MECHANICS_MODULE`): each region of the physics takes its
own material (`E`, `ν`, `density` are cell-wise fields), for every material model (verified in stationary steps);
the projected stresses are continuous by default, so they smear a jump at an interface;
`options: {stress_field: discontinuous}` writes them cell by cell (DG of one degree less than
the displacement), keeping the jump; the mixed form's pressure stays continuous (theory page,
"Several materials").

`youngs_modulus` and `poissons_ratio` may be tables or expressions of the temperature (or another
scalar field) that another physics solves, in the same step or before; not with inertia
(theory page, "A stiffness that follows the temperature").

Thermal stress comes from the coupling `thermal_expansion` of the module
`omphys-multiphysics` (PR #111): the temperature of heat transfer enters this
physics as a thermal strain (`thermal_expansion_coefficient`, `reference_temperature`).

Elastodynamics (ADR 0028): with `dynamics: dynamic`, transient steps use
generalized-alpha (`spectral_radius`), Rayleigh `damping`, initial `displacement` and
`velocity` whole or by component (`velocity_x`, expressions in space), the velocity (and on
request the acceleration) written, and the energies and the work of the loads in the
manifest; also with the thermal strain of `thermal_expansion` (a dynamic member of the
coupled loop) and with `formulation: mixed` (theory page, "The mixed form with inertia").

Hyperelasticity (ADR 0034): `options: {material_model: neo_hookean}` (compressible) or
`saint_venant_kirchhoff` on `solid_mechanics` (3D, plane strain, axisymmetric), from the same
`E` and `ν`; total Lagrangian form, Newton's method with the exact Jacobian; dead tractions and
body forces per reference area/volume, follower pressure; load increments with a transient
step and loads (or prescribed displacements) that vary with `t`; outputs the Cauchy
`von_mises_stress` and `cauchy_stress_<ij>`. Loads and prescribed displacements may vary in
time for every material model. `solid_mechanics_plane_stress` takes `material_model:
neo_hookean` or `saint_venant_kirchhoff` too (thin plates): the out-of-plane stretch comes,
at each point, from `S33 = 0` (closed form for Saint Venant-Kirchhoff, a local Newton
iteration in the UFL expression for neo-Hookean) and is written as `out_of_plane_stretch`.
With `thermal_expansion`, a hyperelastic model takes the thermal strain by the split `F = F_e
F_θ`, `F_θ = (1 + αΔT) I` (3D, plane strain, plane stress, axisymmetric).

Nearly incompressible and incompressible materials (ADR 0037): `options: {formulation:
mixed}` with `discretization: {degree: 2}` solves the displacement and the pressure on
Taylor-Hood P2-P1 elements, which do not lock as `ν → 0.5` (`ν = 0.5` allowed), with
`linear_elastic` or `material_model: incompressible_neo_hookean` (uncoupled, `ψ = μ/2 (Ī₁ − 3)
+ K/2 (J − 1)²`, large deformations); outputs the derived field `pressure` (Pa) too.
An incompressible body with its displacement prescribed all around has its pressure given
with zero mean, with a note in the run. The mixed form takes `thermal_expansion`. Example: `examples/solid/rubber_pad`.

Elastic interfaces (ADR 0020): `elastic_interface` joins two regions by linear springs
(`normal_stiffness`, `tangential_stiffness` in N/m³), so the displacement jumps there: a bonded
joint that resists tension too, not a contact that opens. Linear elasticity, stationary steps
and transient ones without inertia, also with `thermal_expansion`.

Not yet: dynamics with the mixed model or with a hyperelastic model in a coupled group,
the mixed form in a monolithic group with inertia or with a flow,
anisotropic materials.

## Decisions (Jânio, 2026-12-09)

Answers to the questions of PR #82 (`SOLID_PR82_QUESTIONS`):

- **Plane stress stays a separate physics**, `solid_mechanics_plane_stress`
  (simple and already tested), rather than a setting inside `solid_mechanics`.
- **Reaction = the force the surroundings exert on the body** through the
  boundary, the usual convention: on a support it is the support's reaction, on a
  loaded boundary the resultant of the load
  ([theory page](https://github.com/janioanselmo/Omphys/blob/main/docs/theory/solid-mechanics.md), "Reaction forces").

## Layout (ADR 0008)

| Item | Where |
| --- | --- |
| Manifest | `src/omphys_solid/manifest.py` |
| Declarative physics description (domain) | `src/omphys_solid/domain/solid_mechanics.py` |
| Weak form (FEniCSx) | `src/omphys_solid/infrastructure/fenicsx/formulation.py` |
| Theory page and tutorial | `docs/theory/solid-mechanics.md` (main docs) |
| Example | `examples/solid/cantilever/` |
| Tests | `tests/` (unit), `tests/integration/` (FEM) |
| Entry points | `pyproject.toml`: `omphys.modules`, `omphys.physics`, `omphys.fenicsx` |

## Verification (`tests/integration/`, serial and `mpirun -n 2`)

- MMS, L2 rates against h: plane strain P1 1.98, P2 2.97; plane stress P1 1.97,
  P2 2.97; 3D P1 1.93, P2 2.92; axisymmetric P1 2.07, P2 2.99.
- Bar in tension on rollers (3D, plane stress, plane strain; traction and
  pressure): displacement, von Mises stress and reaction exact to 1e-9 with P1.
- Loaded roller (`test_solid_loaded_roller.py`, `test_solid_loaded_modes.py`): a traction next to
  a prescribed component on one boundary, exact to 1e-9; MMS, L2 rates plane P1 1.94, P2 2.96; 3D
  1.93, 2.96; axisymmetric 2.01, 2.89; prestressed frequencies and buckling against exact
  solutions of the continuum in 3D and axisymmetry, eigenvalue rates 2 (P1) and 4 (P2).
- Block under its own weight (gravity and body force): reaction ρgV to 1e-10.
- Cantilever (plane stress) against Euler-Bernoulli: P1 −32 %, −7.6 %, −2.1 %
  with refinement (locking); P2 +0.06 % to +0.10 % (Timoshenko shear: +0.2 %).
- Lamé cylinder under internal pressure, plane strain: axisymmetric u_r error
  8.5e-5 (P1), 1.5e-6 (P2), von Mises 1.1e-2 (P1), 2.1e-4 (P2); 3D quarter
  (P2) 1.1e-3 and 7.9e-3; pressure resultants exact.
- Elastic interface (`test_solid_elastic_interface.py`): bars in series and pure shear to
  1e-9; MMS with a jump, L2 rates P1 2.03, P2 3.05; perfect contact as 1/k.
- Hyperelasticity (`test_solid_hyperelastic.py`): MMS with large displacements,
  neo-Hookean plane strain P1 2.00 / P2 2.97, 3D 1.96 / 2.94, axisymmetric
  2.03 / 3.07, Saint Venant-Kirchhoff plane strain 1.98 / 2.97; uniaxial stretch
  (1.5; 0.7 neo-Hookean, 0.85 Saint Venant-Kirchhoff, in increments) against the
  closed form to 1e-9 in 3D, plane strain and axisymmetric, by displacement, dead
  traction and follower pressure; small strains equal to linear elasticity.
- Two materials (`test_solid_multimaterial.py`): bar in series (plane stress, 3D,
  axisymmetric; P1 and mixed P2-P1) exact to 1e-9 (end and interface displacement,
  contraction, reaction, von Mises; mixed pressure 1e-8); layers in parallel in plane
  strain (linear, neo-Hookean, Saint Venant-Kirchhoff at stretch 1.3): reaction and
  contraction to 1e-9.
  With `stress_field: discontinuous` the von Mises (and Cauchy) range is exactly the two
  layers' values (1e-12; linear P1 and P2, both hyperelastic models), where the continuous
  projection overshoots both by about 13 %.
- Hyperelastic thermal expansion (`test_solid_hyperelastic_eigenstrain.py`; coupled runs
  in `omphys-multiphysics`): MMS with a given thermal strain up to 0.2, L2 rates P1 1.89–2.03, P2 2.93–3.08 (plane strain, plane stress, 3D, axisymmetric); free
  expansion (stretch 1 + αΔT, no stress; plane strain σ_zz of the closed form) and a bar
  held at both ends (σ11, von Mises, reactions) to 1e-13, heat coupled, both strategies.
- Hyperelastic plane stress (`test_solid_hyperelastic_plane_stress.py`): MMS with large
  displacements, neo-Hookean P1 1.98 / P2 2.97, Saint Venant-Kirchhoff P1 1.96 /
  P2 2.97; uniaxial tension of a thin plate (the 3D uniaxial state: lateral stretch =
  thickness ratio) against the closed form to 1e-9, by displacement (stretched and compressed),
  dead traction and follower pressure; small strains equal to linear plane stress.
