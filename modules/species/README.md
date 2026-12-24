# omphys-species

[![PyPI](https://img.shields.io/pypi/v/omphys-species)](https://pypi.org/project/omphys-species/)

Install: `pip install omphys-species` (it brings the core, `omphys`); the FEM
stack that `omphys run` needs (dolfinx, PETSc, MPI, Gmsh) comes from conda-forge, see
the [Omphys README](https://github.com/janioanselmo/Omphys#readme).

Physics module: **transport of species** by diffusion, advection and reaction.
Type `PHYSICS`; depends on no module.

Status: `species_transport`, one diluted species per setup, field
`concentration` (mol/m³) or the setup's own name (`field: c_a`, ADR 0035), so a
model holds several species coupled by reactions, material property `diffusivity` (m²/s, constant per
region or tabulated in the concentration or another physics' field; the source
`diffusion` gives it as an expression). Sources: `advection` by a given velocity (`velocity_x`, `velocity_y`,
`velocity_z`, or `velocity_r` and `velocity_z` axisymmetric; m/s, constants or
expressions), stabilised by SUPG by default (`streamline_stabilization`, 1; 0
switches it off); `reaction`, first
order (`rate_constant`, 1/s); nonlinear consumption `power_law_reaction`
(order n) and `michaelis_menten`, optionally with Arrhenius' law; `species_source` (`production_rate`, mol/(m³·s),
which may read other species' concentrations or the species' own); `immobile_exchange`, a reversible
exchange with traps or sorption sites of finite capacity (ADR 0061).
Conditions: `concentration` (also on interfaces), `molar_flux` (inward,
mol/(m²·s)), `mass_transfer` (`mass_transfer_coefficient` m/s and
`external_concentration`), `outflow`, and natural impermeability. Boundary
quantity `molar_flow` (mol/s, the consistent total flow, positive leaving).
Stationary and transient (θ scheme, fixed or adaptive step); plane 1D/2D/3D and
`2d_axisymmetric`; Lagrange P1 (default) or P2. Values may be expressions or tables
in space and time (ADR 0015).

Not yet: porous media (porosity, retardation), coupling with a computed flow or with heat.

## Decisions (Jânio, 2026-12-09)

Answers to the questions of PR #83 (`SPECIES_PR83_QUESTIONS`):

- **The conservative form stays.** A boundary without a condition blocks the
  total flux (impermeable), an outlet of the flow needs `outflow`, and
  `molar_flow` is exact
  ([theory page](https://github.com/janioanselmo/Omphys/blob/main/docs/theory/species-transport.md), "Weak form").
- **SUPG on by default.** The advection source stabilises with
  `streamline_stabilization: 1` unless the model says otherwise, since the
  added term fades where diffusion dominates. Rule: in a transient step whose
  velocity depends on time the default is off (0), because the stabilised mass
  would change in time; an explicit factor above 0 is refused there.
- **Velocity and reaction rate** stay sources per region for now;
  physics-level parameters in the core are proposed in ADR 0027.

## Nonlinear kinetics (2026-12-09, ticket `SPECIES_NONLINEAR_KINETICS`)

Design choices, pre-approved by the author until the first release (to confirm):

- **Two sources, one species:** `power_law_reaction`, r = k c_ref (c/c_ref)^n, and
  `michaelis_menten`, r = V_max c / (K_M + c). Reactions between species wait for
  `SPECIES_MULTIPLE`.
- **Units of the power law:** a parameter's unit is fixed, but k_n's unit depends on
  n, so the rate constant is in 1/s with a reference concentration c_ref (default
  1 mol/m³: then k equals the usual k_n in SI units).
- **Arrhenius without a coupling:** `activation_energy`, `reference_temperature`
  and `temperature` (all three or none, a rule of the physics); `temperature` may be
  a constant, an expression, or `{expression: temperature}`, the field of a heat
  physics read through `FenicsxContext.fields` (ADR 0018). No coupling type needed.
- **c+ = max(c, 0):** an undershoot below zero does not react (and a fractional
  power stays real). Orders between 0 and 1 have an infinite slope at c = 0, where
  Newton's method may stall (allowed, documented).

## Several species (2026-12-09, ticket `SPECIES_MULTIPLE`)

Design choices, pre-approved by the author until the first release (to confirm):

- **One setup per species, each naming its field** (`field: c_a`), a generic
  core feature that a physics opts in to (`renamable_field`, ADR 0035); the
  species formulation takes the name from the setup.
- **Reactions as expressions, no coupling module:** A → B at k c_A is a
  `reaction` (or any consumption) on A and a `species_source` with
  `production_rate: {expression: "k*c_a"}` on B. The core orders the solves
  (A, then B) or iterates a reversible pair as a coupled group (ADR 0018,
  segregated or monolithic). A production in the species' own concentration
  goes to Newton's method.
- **Diffusivity per species** through a `diffusion` source; the material's
  `diffusivity` is the default for every species of the region.
- Example: `examples/species/consecutive_reactions`; verification in
  `tests/integration/test_species_multiple.py`.

## Variable diffusivity (2026-12-09, ticket `SPECIES_VARIABLE_DIFFUSIVITY`)

Design choices, pre-approved by the author until the first release (to confirm):

- **Tables in the material, expressions in a source.** Material properties are
  constants or tables in the core, so a table of `diffusivity` in `concentration`
  or `temperature` stays in the material, and an expression goes in a new source,
  `diffusion` (parameter `diffusivity`, in space and solved fields, not in time),
  which replaces the material value in its regions. The material must still
  define `diffusivity` (the core checks every property a physics declares).
  When physics-level parameters arrive (ADR 0027) the expression may move there.
- **D(T) without a coupling:** the temperature is read through
  `FenicsxContext.fields` (ADR 0018), like σ(T) in `joule_heating`: from a heat
  physics solved in an earlier step, or iterated in a coupled group.
- **D(c) by Newton's method** with the exact UFL Jacobian; SUPG's τ takes D at
  Newton's starting concentration (fixed per cell), so the stabilised mass stays
  constant and the method consistent.

## Layout (ADR 0008)

| Item | Where |
| --- | --- |
| Manifest | `src/omphys_species/manifest.py` |
| Declarative physics description (domain) | `src/omphys_species/domain/species_transport.py` |
| Weak form and SUPG (FEniCSx) | `src/omphys_species/infrastructure/fenicsx/formulation.py` |
| Theory page and tutorial | `docs/theory/species-transport.md` (main docs) |
| Example | `examples/species/reactive_channel/` |
| Tests | `tests/` (unit), `tests/integration/` (FEM) |
| Entry points | `pyproject.toml`: `omphys.modules`, `omphys.physics`, `omphys.fenicsx` |

## Verification (`tests/integration/`, serial and `mpirun -n 2`)

- MMS, L2 rates against h (`streamline_stabilization: 0` / SUPG by default): plane 2D P1 2.01 / 2.00, P2 3.02 /
  3.02; 3D P1 2.04 / 1.94, P2 2.95 / 2.94; axisymmetric P1 2.01 / 2.01, P2 2.98 / 2.98.
  In time: backward Euler 0.98, Crank-Nicolson 2.05 (with and without SUPG).
- erfc into a semi-infinite medium (probes to 1e-3 backward Euler, 5e-5 adaptive
  Crank-Nicolson); diffusion-reaction slab, cosh (4e-5 P1, 1e-9 P2); 1D
  advection-diffusion, exponential in Pe (Galerkin at Pe 20; SUPG, explicit and by
  default, at Pe 20 and Pe 200, exact at the nodes, where Galerkin overshoots by 67 % at
  Pe 200); Danckwerts outflow with reaction;
  mass transfer slab 1D/2D/3D (exact); molar flux slab; uniform production; radial
  shell, axisymmetric (1.8e-4 P1, 4e-8 P2); the example against its plug-flow solution.
- Variable diffusivity (`test_species_variable_diffusivity.py`): Kirchhoff 1D with
  D(c) linear (expression and table), P1 nodal error 2e-11, also from a long
  transient; D(T) from a heat physics solved in a first step (table and expression),
  4e-9; MMS 2D with D(c) and Newton, P1 2.00 / 2.00, P2 3.02 / 3.02 (without / with
  SUPG).
- Nonlinear kinetics (`test_species_kinetics.py`): batch reactor, Crank-Nicolson, second
  order 9e-7, Michaelis-Menten 2e-7, Arrhenius at a constant temperature and from a heat
  physics 3e-6; steady Michaelis-Menten slab against an O(h^4) finite difference
  reference 3e-9 (P2), inflow against the first integral 2e-11; MMS 2D with both
  kinetics, P1 2.02 / 1.99, P2 3.02 / 3.02 (Galerkin / SUPG).
