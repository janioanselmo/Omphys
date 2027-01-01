# ADR 0037: A physics may solve its field with auxiliary unknowns in one mixed element; the backend sees the field through a view (incompressible solids, u–p)

- **Status:** Accepted (pre-approved until the first version, Jânio, 2026-12-09)
- **Date:** 2026-12-10
- **Ticket:** `SOLID_MECHANICS_MODULE` (item "incompressível (forma mista u–p)")
- **Note (2026-12-24):** where the displacement is prescribed around an incompressible body,
  the pressure is known up to a constant. The core detects it from the assembled operator, for
  each separate body, and gives the pressure zero mean over the body, with a note; a physics
  opts in with `LinearForms.level`. Prescribed displacements that change the volume are an
  error above 0.1 % of the volume moved (#407).

## Context

Nearly incompressible solids (ν → 0.5, rubber, soft tissue) lock in the
displacement-only form: the volumetric stiffness λ grows without bound and the
discrete displacement cannot satisfy div u ≈ 0 without freezing. The cure is a
mixed form with the pressure as a second unknown on an inf-sup stable pair
(Taylor–Hood P2–P1). ADR 0034 listed what it needs: a two-field space, the
energy split, MMS for both fields, the pressure output.

The core solves one function per physics: `LinearForms` has one `field_name`
and one `space`; the backend writes, samples, summarises, checks against tables
and computes the consistent reactions of *that* function. ADR 0033 (proposed,
flow module) discusses "two fields in one physics" and recommends a block system
(one space per field, `blocks.py`), which changes the formulation contract,
outputs, initial values and coupling bindings, and the backend's `variables[0]`
assumptions. That is the right change for velocity and pressure of a flow, two
*fields* with their own conditions, initial values and couplings. An
incompressible solid's pressure is different: it has no boundary conditions, no
initial value, no couplings and no time derivative; it is a Lagrange multiplier
of the constraint, an auxiliary unknown, reported but never read by another
physics. PR #166 (field-split preconditioner) is changing the block machinery.

## Decision

1. **Mixed element inside one physics (core, generic, small).**
   `LinearForms.primary: int | None` (default `None`, unchanged behaviour). An
   index means `space` is a mixed space and its sub-space `primary` holds the
   field `field_name`; the other sub-spaces are auxiliary unknowns solved with
   it. The backend solves the mixed problem as any other (one function, one
   matrix, the same Newton's method, the same quasi-static load increments).
2. **A view of the field** (`omphys.infrastructure.fenicsx.mixed.FieldView`):
   wherever the backend reads "the field" of a physics solved alone, it reads the
   primary part, collapsed onto its own space: the output files, the probes,
   the field summary, the table-range monitor and the initial values (which fill
   the primary part). For the consistent reactions the view replaces the mixed
   test function `(v, q)` by `(v̂, 0)` (`ufl.replace`), the residual of the
   field's own equations, and maps the Dirichlet conditions to the collapsed
   degrees of freedom. For a space that is not mixed the view is the identity.
   The state kept between steps is the whole mixed function (a restart keeps
   the pressure); the formulation's `derived_fields` receives it and reports the
   auxiliary unknowns (the solid's `pressure`).
3. **Where it is refused, for now:** a formulation that may return a mixed space
   says so with an optional `mixed(setup) -> bool`; the backend refuses such a
   setup in coupled clusters (couplings, groups that read each other),
   eigenvalue steps, fields broken on contact interfaces and transient steps
   with inertia, with a message naming this ADR. `coupled.py`, `eigen.py` and
   `blocks.py` are untouched.
4. **Solid (module `omphys-solid`).** A second option of `solid_mechanics`,
   `formulation: displacement | mixed` (ADR 0034 options), and a fourth
   `material_model`, `incompressible_neo_hookean`:
   - `formulation: mixed` uses Taylor–Hood (displacement P2, pressure P1; the
     model must set `discretization: {degree: 2}`) and admits ν = 0.5;
   - `linear_elastic` mixed: `σ = 2μ dev ε − p I`, `p = −K tr ε` (the same
     material, `K = E / (3 (1 − 2ν))`), weak constraint `−q (tr ε + p/K)`;
   - `incompressible_neo_hookean` (needs `mixed`): the uncoupled
     `ψ = μ/2 (Ī₁ − 3) + K/2 (J − 1)²` in the perturbed Lagrangian form
     `P = P_iso − p J F⁻ᵀ`, constraint `−q (J − 1 + p/K)`; `1/K = 0` at ν = 0.5
     gives `J = 1` exactly. Total Lagrangian, Newton with the exact Jacobian;
   - outputs: displacement, `pressure` (Pa, = −tr σ / 3), `von_mises_stress`,
     the Cauchy components for the neo-Hookean, the reactions;
   - the model rules refuse `mixed` with another material model or degree, and
     with `dynamics: dynamic`; `incompressible_neo_hookean` without `mixed`.

## Alternatives considered

- **Block system (ADR 0033, option 2a)** for the solid now. Rejected *for the
  solid*: the pressure has no conditions, initial values or couplings, so the
  per-field machinery buys nothing here, while the change spans the formulation
  contract, outputs, initial values, Newton norms per block and coupling
  bindings, in the files PR #166 is changing. The flow module keeps ADR 0033's
  recommendation; the user-facing contract (field names, `pressure` output) is
  the same, so the solid can move to blocks later without changing models.
- **Penalty / reduced integration (B-bar, selective).** Rejected: B-bar for P1
  is not expressible per quadrature point in UFL without static condensation;
  a penalty still locks for low-order elements; neither gives a pressure field
  of its own with a verified rate.
- **P1–P1 stabilised (PSPG/Brezzi–Pitkäranta).** Later, as an option for large
  3D models; it needs a stabilisation parameter and is not inf-sup stable by
  itself.
- **Mixed form of the compressible `neo_hookean`** (`p = −λ ln J`). Rejected as
  the default incompressible model: its multiplier is not the hydrostatic
  pressure; the uncoupled form gives the pressure directly and is the usual
  model for nearly incompressible rubber (the "nearly incompressible" option of commercial suites).

## Consequences

- Nearly incompressible and incompressible solids, verified: MMS rates of P2–P1
  (displacement 3, pressure 2) at ν = 0.4999 and 0.5, linear and neo-Hookean;
  the P1 displacement form locks as a contrast; Lamé's cylinder and the uniaxial
  incompressible neo-Hookean against closed forms; serial and `mpirun -n 2`.
- Any physics can add auxiliary unknowns (Lagrange multipliers, a mixed Poisson
  flux) without touching the backend again; ADR 0033's block system remains the
  way for several *fields*.
- **Later:** thermal expansion of a mixed solid (`F = F_e F_θ` and the
  coupled path), inertia (Newton on generalized-α with an algebraic pressure),
  natural modes (a saddle-point eigenproblem), P1–P1 stabilised, plane-stress
  incompressible (closed-form out-of-plane stretch), other volumetric energies
  `U(J)` and models (Mooney–Rivlin).
- Large prescribed displacements still need load increments: Newton starts from
  the prescribed end values, and a P2 cell next to a boundary moved by more than
  about a third of its size starts inverted (J < 0).

**2026-12-23.** Eigenvalue steps now take the mixed form (ADR 0051, PR 6).

**2026-12-27.** Thermal expansion of the linear mixed solid, which decision 3 refused.

- *Form.* An eigenstrain ε* replaces ε by ε − ε*: `2μ dev ε*` in the momentum equation and
  its trace in the constraint, `tr ε + p/K = tr ε*`, finite at ν = 0.5 (div u = 3αΔT); `p` stays
  minus the mean stress. A thermal strain has no deviator, so it loads the constraint only. The
  module publishes the same `add(eps, v)` as the displacement form, with the mixed test function.
- *Coupled path.* `mixed_member.py`: the state is the whole mixed function; the other physics,
  the outputs and the reactions see the field only. Forces and volumes are not compared with each
  other: each kind of row converges relative to its own terms.
- *Enclosed body at ν = 0.5.* The mean expansion must match the volume given, else an error; a
  mean thermal strain below 1e-9 is error of the temperature.
- *Still refused:* a monolithic group with other physics that read each other (the block would
  need the same scales by row), `incompressible_neo_hookean` in a coupled group (next note), and
  inertia.

**2026-12-27.** Thermal expansion of `incompressible_neo_hookean`.

- *Form.* `F = F_e F_θ` with the `F_θ = (1 + αΔT) I` of `neo_hookean`, the energy per unit of
  reference volume `J_θ [ψ_iso(F_e) − p (J_e − 1) − p²/(2K)]` (Kadapa et al. 2021, eqs. 27–32,
  their `p` of the opposite sign), so `J = J_θ (1 − p/K)`; `p` stays minus the mean Cauchy stress.
- *Newton.* Full steps with the test by kind of row, then the pseudo-transient continuation the
  backend already has. With a side fixed and αΔT from −0.2 to 0.6 in one step: 5 to 8
  iterations; at 0.8 and −0.4 it stops with an error, and a transient ramp in 25 steps reaches 0.8
  and −0.6, 4 to 5 iterations a step. So no other globalisation. The round-off of a row counts
  the coordinates `F = I + ∇u` adds to the displacement: with no load yet, no residual is small
  against its own terms.
- *Enclosed body in a loop.* What does not fit is spread in every sweep and refused only with the
  final fields: before, the first sweep could refuse a body whose converged temperature fits.
- *Still refused:* the monolithic group and inertia (next note).

**2026-12-27.** Inertia (`dynamics: dynamic`), which decision 3 refused; alone and in a
segregated group (`MixedSteps`, in `mixed.py`).

- *Step.* Generalized-α (ADR 0028) with the mass on the displacement only, the momentum at the
  generalized midpoint, pressure included, and the constraint at `t_{n+1}`. With ρ∞ = 1 the
  energy, `p²/(2K)` included, balances to round-off in the linear form. *Rejected:* the
  constraint at the midpoint too, whose error at a start alternates and is never lost.
- *Start.* `M a₀ + Bᵀ p₀ = F − A u₀` with `B a₀ + C p₀/τ² = (g − B u₀)/τ²`, `τ² = β Δt²`: one
  matrix for resolved pressure waves, unresolved ones and ν = 0.5. What is left of the
  constraint corrects `u₀`; the part of `B v₀` that the step cannot follow as waves is taken out of
  `v₀`. A nonlinear constraint adds its second rate at `v₀`. Prescribed values start with the
  acceleration of their first step, where the displacement form starts them at zero: with zero, the
  pressure of the first steps did not converge.
- *Measured* (`test_solid_mixed_dynamics.py`, `test_thermal_expansion_mixed_dynamic.py`), with
  fields the elements hold exactly: order 2 of `u` and `p` with ρ∞ 0.5 to 1, ν 0.3 to 0.5, and in
  the neo-Hookean and the heated body with ρ∞ < 1 (the incompressible heated body between 80 and
  160 steps; between 40 and 80, 1.3 for the pressure and 1.7 for `u` of the neo-Hookean). At
  ν = 0.4999 the pressure waves an unresolved start leaves lower the order of the largest pressure
  error to 1 between 40 and 80 steps; it is 2 after the first steps.
- *ρ∞ = 1 refused where the constraint changes in time* (moving supports, neo-Hookean, thermal
  strain): the acceleration it gives alternates undamped and the pressure with it. Measured
  with 20, 40 and 80 steps: supports 8.1, 7.9 and 7.8 Pa for a pressure of up to 2.7 Pa, heated body
  0.44, 0.41 and 0.40; the displacement keeps order 2.
- *Refused:* stiffness-proportional damping (it needs the rate of the pressure), the
  monolithic group, periodic constraints, co-simulation.

**2026-12-28.** The monolithic group, refused by decision 3 (ADR 0018, item 3).

- *Why it was refused.* The block of that strategy judges each physics by one norm of its rows. A
  mixed solid has two kinds, forces and volumes, that no constant makes comparable from the
  start: both are zero in a body at its reference temperature.
- *Block.* The mixed function is one block of the system of `fields_block.py`, the one of groups
  with a flow. Each iteration also assembles the solid's own matrix, against whose terms the
  residual of each kind of row of the block is judged, and its change as the segregated loop does;
  no other factorisation. The other physics keep their own scales. *Rejected:* two blocks, `u` and
  `p`, with a weight each: the couplings write on the mixed function, and the weights have no
  value at the start.
- *Steps.* Full ones, for every member of such a group, then the pseudo-transient continuation: a
  line search would weigh forces against volumes.
- *Enclosed body.* The source that balances the pressure rows follows the other fields at every
  evaluation of the residual. Its derivative, of rank one per body, is added to the operator as
  that of a non-local term (ADR 0022, option C). *Rejected:* leaving it out, as first planned: 13
  iterations where 2 do, and no convergence with a stronger coupling. What does not fit is refused
  with the final fields.
- *Round-off of what is read.* The other fields are solved again in every iteration, so their
  round-off is new in each: at the reference temperature the thermal strain is only that. A row
  also passes when its residual is under 1e-15 of its terms in the fields of others
  (`Σ_j |J_ij| |x_j|`, whichever they are); measured 2e-17 to 7e-17. Without it a body at rest did
  not converge; a rise of 1e-8 K at 293 K is still solved to what its temperature is known to.
- *In the continuation* the pseudo-time term is as large as the stiffest physics, and its round-off
  is above the residual asked of a conductor: there the test of every physics of such a group
  allows the round-off (1e-13) of all its terms. The solution itself is judged without that term.
- *Limit, of every monolithic group and older than this one:* in an axisymmetric model whose data
  raise the estimated quadrature degree of the residual, the Jacobian is integrated with a lower one
  (9 and 7 in the manufactured case) and the terms in 1/r differ. Newton's method converges by a
  factor of about 5 per iteration there: 9 iterations on the coarsest mesh, where 2 do in plane
  strain, to the same solution. If that is not enough it stops with an error. *Corrected on the
  same day:* the Jacobian of such a block now takes the degree of the residual (ADR 0018, note of
  2026-12-28), and 2 iterations do.
- *Still refused in such a group:* a linear solver other than `direct` (the pressure block is
  indefinite, or zero at ν = 0.5), inertia, a physics of several fields.
- *Measured* (`test_solid_mixed_monolithic.py`), a source of heat that reads the displacement:
  manufactured solution in plane strain with ν 0.3, 0.4999 and 0.5, L2 rates 3.0 (temperature),
  3.0 (displacement) and 2.0 to 2.1 (pressure), the same about an axis; in 3D, on two meshes, 3.2,
  2.6 and 1.9; the fields of the converged segregated loop within 3e-11 (relative L2) in 15 cases,
  rubber, 3D, axisymmetric, radiation and time steps among them. Enclosed bars at ν = 0.5, two in one
  group and one in 3D, against their closed form: 6e-5 and 1.2e-4 (displacement), 2e-3 and 2.5e-3
  (pressure).
  A linear bar at ν = 0.5 takes 2 iterations, the loop 13; with 30 times that coupling, still 2,
  and the loop diverges.

**2026-12-28.** The level of the pressure when the elastic constants read a field of the same
group (correction).

- *Defect.* Whether the pressure has a free constant was decided with that field at zero, before
  anything was solved. With `E = E₀ T/T₀` the compliance is 0/0 there, which was read as "no free
  constant": a pressure of −2.7e12 Pa instead of −2.5e8 to 3.9e8, the displacement right, and no
  error. With `ν = 0.5 − c T` a constant was fixed that is not free: pressure and displacement
  wrong, and no error. In 1.3.0, 1.3.1 and 1.4.0.
- *Decision.* It is taken with the start of the fields read or, where nothing gives it, the mean of
  their prescribed values, and again with these raised by 1 % and one unit: the constant is free
  only if it is so in both. An operator that is not finite in either is an error that names the
  properties, never an answer.
- *Confirmation.* A few values prove nothing about the others, so the same test is repeated with
  the fields solved, in each instant whose fields changed; if the answer is another, the run stops.
  *Rejected:* changing the level and solving again: a ratio that crosses 0.5 in time has no single
  answer, and the case is rare.
- *Not reached by it:* one physics alone or after an earlier step (the fields are known), eigenvalue
  steps (the test is on the matrix that is solved; now an error if it is not finite) and the
  pressure of a flow (its test reads no property).

**2027-01-01.** The start of the mixed form with inertia moved a stiff part held by a soft one (correction; ticket
`MIXED_INERTIA_START`).

- *Defect.* The start of 2026-12-27 corrects `u₀` by what its pressure leaves of the constraint (`p₀/K` in a compressible
  material, where the step is longer than the pressure waves). The correction was the smallest one weighed by the mass alone,
  so it strained the stiff part. The forces of that strain, in proportion to the stiffness, entered the next of the three rounds and
  gave a larger correction. Measured in a block 1e4 times stiffer than the arm that holds it, ν = 0.3, for a motion of 1.5e-3 m:
  `u₀` of 1e-12, 5e-9 and 2e-5 m after one, two and three rounds, the same with steps of 0.05 and 5 s. So the error grew with
  the square of the contrast: 2e-4 % of the motion at 1e2, 1.6 % at 1e4, and at 1e9 the result was 1e6 times the right one. No
  message. One material was right at any stiffness, and so was a block held by an arm at ν = 0.5.
- *Decision.* The correction of `u₀` weighs `M + τ² A` in the place of `M`: to strain a stiff part costs its stiffness. It is the
  matrix of a step, so the correction is what a step would do. The equations of `a₀` and `p₀`, and the filter of `v₀`, stay. It
  takes one more factorisation, in the start only.
- *Rejected.* To leave the volume as given where ν is under 0.45, which starts a compressible body exactly as the displacement form
  does: with the decision above it changes the result by 1e-8, and it needs a limit. One round only: it
  hides the growth, and a displacement interpolated by the user is corrected less.
- *Measured* against the displacement form, largest difference over the run, relative to the largest displacement (40 steps of
  0.05 s; 10 of 5 s): contrast 1e2, 1e4 and 1e9 with ν = 0.3, 6e-5 and 2e-4; one material of 100 kPa, 3e-4; ν of 0.47, 0.49
  and 0.4999, up to 2e-3, 3e-3 and 6e-3, which the elements explain: it does not change with the contrast. With an initial velocity
  that strains the block, contrast 1 to 1e9, 3e-4. The body starts moved by 2e-8 of the motion at most.

## References

- C. Taylor, P. Hood, "A numerical solution of the Navier-Stokes equations using
  the finite element technique", *Comput. Fluids* 1(1):73–100, 1973.
  <https://doi.org/10.1016/0045-7930(73)90027-3>
- L. R. Herrmann, "Elasticity equations for incompressible and nearly
  incompressible materials by a variational theorem", *AIAA J.* 3(10):1896–1900,
  1965. <https://doi.org/10.2514/3.3277>
- J. C. Simo, R. L. Taylor, K. S. Pister, "Variational and projection methods for
  the volume constraint in finite deformation elasto-plasticity", *Comput. Methods
  Appl. Mech. Eng.* 51:177–208, 1985. <https://doi.org/10.1016/0045-7825(85)90033-7>
- G. A. Holzapfel, *Nonlinear Solid Mechanics*, Wiley, 2000, §6.4 (uncoupled
  strain energy, perturbed Lagrangian).
- D. Boffi, F. Brezzi, M. Fortin, *Mixed Finite Element Methods and Applications*,
  Springer, 2013, ch. 8 (Taylor–Hood, nearly incompressible elasticity).
  <https://doi.org/10.1007/978-3-642-36519-5>
- C. Kadapa, Z. Li, M. Hossain, J. Wang, "On the advantages of mixed formulation and
  higher-order elements for computational morphoelasticity", *J. Mech. Phys. Solids*
  148:104289, 2021. <https://doi.org/10.1016/j.jmps.2020.104289>

Editorial note (2026-12-12): product names of commercial reference codes were removed; the decision is unchanged.
