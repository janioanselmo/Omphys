# ADR 0051: The eigenvalue study after ADR 0028: buckling and prestressed modes through one optional formulation hook, second-order and mixed fields, SLEPc settings and a modes table

- **Status:** Accepted (Jânio, 2026-12-13: *"concordo com as sete recomendações, pode aceitar a ADR 0051"*)
- **Date:** 2026-12-13
- **Ticket:** `EIGEN_SLEPC` (ADR 0050, class 1 tool, "generic eigenvalue study, own ADR")
- **Note (2026-12-24):** the undetermined constant is now fixed for each separate body, by one
  auxiliary unknown each, not only when the whole mesh is enclosed (#407).

## Context

ADR 0050 (third-party open-source tools by licence class, accepted 2026-12-13) lists
SLEPc/slepc4py (BSD-2-Clause) as a class 1 tool, first in the order, with its own ADR.
SLEPc is not new to Omphys: the generic eigenvalue study was decided in ADR 0028
(accepted 2026-12-09) and implemented in PRs #106, #108 and #114 (ticket `EIGEN_STUDIES`,
closed 09/12/2026). What exists on `main` today:

- **Domain.** `Eigenfrequency` and `Eigenvalue` steps (`core/src/omphys/domain/study/study.py:163`
  and `:229`, union `EigenStep` at `:286`, `Normalization` at `:130`) with `modes`, `around`,
  `normalization` (`mass` or `max`), `physics`, `solver`; `FieldVariable.time_order` (1 or 2)
  decides which step type a physics accepts.
- **Schema.** `EigenfrequencyDoc` and `EigenvalueDoc` (`core/src/omphys/application/dto/schema.py:547`
  and `:558`), members of the discriminated `StepDoc` (`:569`); documented in
  `docs/reference/model-file.md:727` ("Eigenvalue steps").
- **Port.** `EigenSolver` (`core/src/omphys/application/ports/eigen.py`), a `typing.Protocol`
  taking opaque engine matrices `stiffness`, `mass` and an `EigenRequest(count, target,
  tolerance, prefix)`, returning `EigenPairs(values, vectors, residuals, converged)`.
- **Adapter.** `SlepcEigenSolver` (`core/src/omphys/infrastructure/fenicsx/eigen.py:61`):
  `GHEP`, Krylov–Schur, shift-and-invert, `KSP preonly` + MUMPS LU, `eps_tol = 1e-10`,
  options overridable from the command line under the prefix `omphys_<stem>_`;
  `slepc4py` and `petsc4py` imported inside `solve` (`:79`). `solve_modes` (`:177`) takes `K`
  from the formulation's stationary `a` and `M` from its `mass` (the form of the highest
  time derivative), applies the Dirichlet conditions as homogeneous ones with diagonal 1 in
  `K` and 0 in `M` (`:254`–`:257`, option D1 of ADR 0028: constrained dofs go to infinity),
  uses a default shift of `−1e-6 max_i K_ii/M_ii` so free bodies factorise, mass-normalises
  (`φᵀMφ = 1`) and fixes the sign (`normalise_mode`, `:319`).
- **Dispatch.** The backend solves each physics of an eigenvalue step alone
  (`core/src/omphys/infrastructure/fenicsx/backend.py:365`, `_solve_modes` at `:654`).
- **Outputs.** One field file per physics and step, a "time series" whose time is the mode
  number (`output.write(mode, float(number))`, `eigen.py:279`); the manifest's `modes` list
  (`core/src/omphys/application/use_cases/run_model.py:204`, `_mode_entry`) with
  `eigenvalue` in SI and `eigenvalue_unit` (`1/s^2` or `1/s`), `frequency` (Hz) and `rigid`,
  or `decay_rate` and `time_constant`, and the relative `residual`. There is no CSV of the
  eigenvalues. The `matrices.py`/`MatrixReport` of the capacitance work is not on `main`.
- **Verification already in place** (ADR 0028 notes): heat slab rates 2.00 (P1) and
  3.99–4.00 (P2); axial bar rates 2.01–2.05 (P1) and 4.05–4.09 (P2); 3D cantilever 40.814 Hz
  (+0.11 % from Euler–Bernoulli); first mode shape to 2.7e-6; serial equals `mpirun -n 2`
  to 1e-10 Hz (`modules/solid/tests/integration/test_solid_modes.py`,
  `modules/heat/tests/integration/test_heat_eigenvalue.py`).
- **Stack.** `environment.yml:19` lists `slepc4py` ("eigenvalue studies (ADR 0028)");
  `conda-lock.yml` pins `slepc 3.25.2` (`:3846`) and `slepc4py 3.25.2` (`:3867`, linux-64),
  the versions measured in the engine environment. Nothing needs adding.

So the solid module does **not** refuse natural modes in general. What is still refused,
each with its message, is the scope ADR 0028 §5–§6 left for later:

1. **Mixed displacement–pressure solid** (ADR 0037),
   `modules/solid/src/omphys_solid/infrastructure/fenicsx/formulation.py:874`–`:878`:
   *"physics {label}: formulation mixed is not solved with inertia or for natural modes yet
   (ADR 0037)"*.
2. **Nonlinear physics** (hyperelastic solid, any `nonlinear` term), `eigen.py:236`–`:241`:
   *"physics {label}: it has nonlinear terms; {kind} steps linearised around the previous
   step's solution come later (ADR 0028, section 5)"*.
3. **Prestressed modes and linear buckling** (ADR 0028 §6, answer 10: "a note after the
   first five PRs"): no geometric stiffness anywhere (`grep buckl|prestress` finds nothing).
4. **Second-order `pde` fields** (`e_a`, ADR 0026): `PdeFormulation.mass` refuses the `mass`
   coefficient, `modules/pde/src/omphys_pde/infrastructure/fenicsx/formulation.py:185`–`:189`
   (*"a transient step needs a second-order time scheme for mass (e_a), which Omphys does not
   have yet (ADR 0026)"*), and no `pde` field has `time_order = 2`, so a wave-type `pde`
   cannot have an `eigenfrequency` step although generalized-α now exists (ADR 0028 PR 7).
5. **Coupled physics, contact-broken fields, cross-sub-domain reads**,
   `backend.py:674`–`:690`.
6. **Solver settings.** Only `linear_solver: direct` is accepted; tolerance and SLEPc
   options are reachable only from the command line.
7. **Derived modal quantities.** No participation factors or effective modal mass (ADR 0028
   §6), no table of eigenvalues outside `manifest.json`.

The forces are those of ADR 0028: the core knows no concrete physics (rule 2: `core/` never
imports `omphys_<module>`), so whatever the solid needs (a geometric stiffness) must reach the
core as an optional formulation hook, like `storage`, `stored_energy`, `discrete_gradient` and
`nonlocal_terms` already do (`core/src/omphys/infrastructure/fenicsx/context.py:526`–`:633`);
the domain stays pure Python, the port a `Protocol`, SLEPc imported late in
`infrastructure/`; YAML stays `schema_version: 1` (additions only); every capability is
verified against analytic results with convergence rates (rule 6).

## Decision

Keep ADR 0028 as the decision on the eigenvalue study, its port and its adapter; this ADR
**extends** it. `EIGEN_SLEPC` delivers the items below; the line of ADR 0050's inventory is
corrected to "imported, eigenvalue steps (ADR 0028)" by the main session.

### 1. One generalised problem, three step types

Every eigenvalue step solves `A φ = λ B φ` with symmetric `A`, `B` assembled from the
formulation's forms; the step type says which forms and how `λ` is read:

| Step | `A` | `B` | `λ` | Reported |
| --- | --- | --- | --- | --- |
| `eigenvalue` (exists) | `K` | `M` (first order) | decay rate, 1/s | `decay_rate`, `time_constant` |
| `eigenfrequency` (exists) | `K` (+ `K_σ` with prestress) | `M` (second order) | `ω²`, rad²/s² | `frequency = √λ / 2π` in Hz |
| `buckling` (new) | `K` | `−K_σ` | load factor, 1 | `load_factor`, critical loads |

`K` is the bilinear form `a` of `stationary`, `M` the form of `mass`, `K_σ` the geometric
(initial-stress) stiffness of the new hook (§2). A generic `pde` gets the same steps from its
coefficients: `d_a` gives `eigenvalue`, `e_a` gives `eigenfrequency` (§4). No fourth kind
with a user-chosen unit: the pure eigenproblem `−∇·(c∇u) = λ u` is an `eigenvalue` step of a
`pde` with `d_a = 1 s` (documented in the how-to), whose `λ` in 1/s is numerically the
eigenvalue of the operator.

### 2. Port and formulation hook

- **Port** (`application/ports/eigen.py`, still a `Protocol`, opaque matrices):
  `EigenSolver.solve(a, b, request)`; `EigenRequest` gains `problem: EigenProblem`
  (`SYMMETRIC_DEFINITE`, the default and today's `GHEP` with `B` semi-definite;
  `BUCKLING`, `B` indefinite, see §3) and `options: Mapping[str, str]` (§5). Parameter names
  `stiffness`, `mass` become `a`, `b`; the dataclasses stay frozen and slotted.
- **Hook** (`context.py`, optional, discovered with `getattr` like `storage`):
  `geometric_stiffness(context, setup, space, state) -> form | None`, the bilinear form
  `k_σ(u, v) = ∫ σ₀ : (∇uᵀ ∇v) dx` of the stress `σ₀` of the previous step's solution
  `state` (on axisymmetric models with the `2πr` measure and the hoop term). Only
  `omphys-solid` implements it in this ADR; a physics without it gets *"physics {label}:
  {type} with prestress needs a geometric stiffness, which its formulation does not offer"*.
- **Nonlinear physics.** With `prestress: previous`, a physics with `nonlinear` terms
  (hyperelastic solid) uses as `A` the **tangent** of its residual at the previous step's
  solution (the exact UFL Jacobian the Newton solver already builds), which contains the
  geometric stiffness; the hook is then not called. Without prestress a nonlinear physics is
  still refused, with the message pointing to `prestress: previous`. Physics whose stored
  quantity depends on the field (`storage`) or with non-local terms stay refused.

### 3. Buckling and prestressed modes

- **YAML** (`schema_version: 1`, additions only):

  ```yaml
  studies:
    column:
      steps:
        - type: stationary                 # the reference load (prestress state)
        - type: buckling
          modes: 4                         # default 4
          physics: [solid]
          normalization: max               # max (default) or stiffness (φᵀKφ = 1)
    tuned:
      steps:
        - type: stationary
        - type: eigenfrequency
          modes: 6
          prestress: previous              # none (default) or previous
  ```

  `buckling` requires a previous step that solves the physics (the domain refuses it
  otherwise); `prestress: previous` likewise.
- **Buckling solve.** `K φ = −λ K_σ φ` is rewritten `K_σ φ = μ K φ` with `μ = −1/λ`: `B = K`
  is symmetric positive definite once the body is supported (diagonal 1 on Dirichlet rows),
  `A = K_σ` is indefinite with diagonal 0 on Dirichlet rows (so those dofs give `μ = 0`,
  `λ = ∞`, never found). SLEPc `GHEP`, Krylov–Schur, spectral transformation `shift` with
  `σ = 0` (operator `K⁻¹K_σ`, one MUMPS factorisation of `K`), largest magnitude `μ`. The
  reported modes are the `modes` smallest positive `λ`; negative `λ` (buckling under
  reversed load) are listed after them, flagged `reversed`. A singular `K` (unsupported
  body) fails the factorisation and is reported as *"buckling needs a body supported
  against rigid motion"*. Critical loads are `λ` times the previous step's loads; the
  manifest gives `λ`, never a load it would have to guess.
- **Prestressed frequencies.** `A = K + K_σ` (or the tangent), `B = M`, solved as today.
  A negative `ω²` (prestress beyond a buckling load) is reported with `frequency: null` and
  a note "unstable under this prestress", not as an error.

### 4. Second-order `pde` and mixed solid

- **`pde` with `e_a`** (ADR 0026, ADR 0028 PR 7): its field gets `time_order = 2` when
  `mass` is given and not zero; `mass(...)` returns `e_a u v dx` (+ `d_a` refused in an
  `eigenfrequency` step: damped modes are §8); the transient side follows ADR 0028's
  generalized-α path in the same PR series.
- **Mixed solid (ADR 0037).** Allowed in `eigenfrequency` and `buckling`: `M` and `K_σ` are
  zero on the pressure block, which gives eigenvalues at infinity exactly like Dirichlet rows
  under shift-and-invert; the mode file holds the displacement only (the pressure of a mode
  is not written). The solid's `mass` stops refusing it for eigenvalue steps (it still
  refuses inertia in transient steps until ADR 0037 is extended).
- **Still refused**, with the current messages: coupled physics in one eigenvalue step,
  contact-broken fields (ADR 0020), fields read across sub-domains (ADR 0025).

### 5. Solver settings

`solver` of an eigenvalue step accepts `tolerance` (SLEPc `eps_tol`, default 1e-10),
`max_iterations` (default 1000) and `options`, a flat mapping of SLEPc/PETSc options without
the leading dash, set under the step's prefix before `setFromOptions` (escape hatch:
`{eps_ncv: 40, st_pc_factor_mat_solver_type: mumps}`); the options used are copied into the
manifest's `engine` section. Since 1.6.2 only names that start with `eps_`, `pep_` or `st_` are
taken, with numbers or words as values, and none that writes or loads a file: a model may come from
somebody else. `linear_solver: iterative` stays refused (the message names
LOBPCG): an iterative eigensolver is its own decision when a benchmark needs it (question 6).

### 6. Outputs

- **Fields:** unchanged (one file per physics and step, time = mode number; ADR 0028 §4).
  Buckling modes go to `<stem>_<study>_<step>_<physics>` like the others.
- **Table:** `<stem>_eigenvalues.csv`, one per run, one row per mode of every eigenvalue
  step: `study, step, physics, field, kind, mode, eigenvalue, eigenvalue_unit, frequency_Hz,
  decay_rate_1_s, time_constant_s, load_factor, residual, flag` (`rigid`, `reversed`,
  `unstable` or empty). Written by rank 0 from the reduced values; the manifest's `modes`
  list is unchanged and gains `load_factor` and `flag`.
- **Modal mass** (eigenfrequency, vector second-order field, mass normalisation): for each
  coordinate direction `d` of the model's space with a rigid translation `r_d` (the field set
  to the unit vector `e_d`), the participation factor `Γ_d = φᵀ M r_d` and the effective mass
  `Γ_d²` (kg, or kg/m in plane 2D), plus the total `r_dᵀ M r_d`, in the manifest and CSV
  (`2d_axisymmetric`: `z` only). This uses only the field's rank and components, no physics.

### 7. Parallel and layers

- **MPI.** PETSc matrices and vectors only; norms, dot products, the diagonal ratio and the
  sign rule reduced as today; CSV and manifest written on rank 0. Every verification test
  runs serial and under `mpirun -n 2` (≤ 2 processes in the shared WSL environment).
- **Layers (import-linter unchanged).** `domain/study`: `Buckling` value object
  (`@dataclass(frozen=True, slots=True)`), `Prestress` enum, `EigenStep` becomes
  `Eigenfrequency | Eigenvalue | Buckling`; validation (previous step, time order, modes ≥ 1)
  in pure Python. `application`: `EigenRequest`/`EigenProblem` in the port module,
  `BucklingDoc` and the new keys in the schema, conversion in `convert.py`, the manifest and
  CSV entries in `run_model.py`. `infrastructure/fenicsx/eigen.py`: the only place that
  imports `slepc4py`/`petsc4py`, inside functions. `omphys-solid` implements
  `geometric_stiffness` in its `infrastructure/fenicsx/formulation.py`; the core calls it
  through `getattr` and never imports `omphys_solid`.

### 8. Out of scope (own ADRs when wanted)

Coupled (monolithic) modes, such as piezoelectric or fluid–structure, after the monolithic
blocks of ADR 0018; damped (since done, see Notes) and gyroscopic modes (quadratic problem,
SLEPc `PEP`); harmonic
response and modal superposition (complex scalars or real 2×2 blocks); acoustic and
electromagnetic modes (they reuse §1 once those physics exist; curl–curl needs Nédélec
elements and a gradient-null-space treatment, its own note); nonlinear (post-) buckling by
arc-length continuation.

## Verification (rule 6)

Eigenproblems have no manufactured solution in the usual sense; the rule is met by analytic
spectra with **observed convergence rates** (eigenvalue error `O(h^{2p})` for smooth modes:
2 for P1, 4 for P2) and, for the new form, a consistency check. Each test serial and
`mpirun -n 2`, results equal to 1e-10 relative, about 1e-8 relative on slender bodies
(see the note of 2026-12-13).

1. **Laplacian, generic `pde`** (`eigenvalue`, `d_a = 1 s`, `c = 1`, Dirichlet): unit
   square `λ = π²(m² + n²)`, including the double eigenvalue (1,2)/(2,1) compared as an
   eigenspace (projection), not as vectors; unit cube `λ₁ = 3π²`; rates 2 and 4 on three
   meshes.
2. **Second-order `pde`** (`e_a`, membrane): `ω = π √(c/e_a) √(m² + n²)` on the unit square,
   rates 2 and 4; serial and parallel.
3. **Axial bar and cantilever** (existing, ADR 0028): kept as regression.
4. **Linear buckling, Euler columns** (3D or plane-stress strip, P2): pinned–pinned
   `P = π²EI/L²`, fixed–free `π²EI/(4L²)`, within the slenderness correction (Timoshenko)
   and with rate 4 of `λ` on a slender strip; plate strip under uniaxial compression
   against the classical plate formula.
5. **Prestressed frequencies:** pinned–pinned beam under axial load `P`, first mode
   `ω² = ω₀² (1 − P/P_cr)` (exact for Euler–Bernoulli); tension raises, compression lowers,
   `P = P_cr` gives `ω → 0`; beyond it the `unstable` flag.
6. **Consistency of `K_σ`:** on a prestressed state `u₀ = ε w`, the Saint
   Venant–Kirchhoff tangent minus the linear `K`, minus the initial-displacement stiffness
   `K_u` (the terms linear in `∇u₀` of the strain variation) equals the solid's `K_σ` to
   second order (`‖K_T − K − K_u − K_σ‖ = O(ε²)`, observed slope 2); without `K_u` the
   difference is only `O(ε)` (see the note of 2026-12-13). The hyperelastic path of §2
   reproduces test 5.
7. **Modal mass:** on a small mesh with all modes, `Σ Γ_d²` equals the total mass to 1e-10;
   cantilever first mode `Γ²/m → 0.613` (Euler–Bernoulli).
8. **Mixed solid:** at `ν = 0.3` the frequencies equal the displacement P2 ones within the
   discretisation error; at `ν = 0.4999` the first frequency stays within 1 % of the
   compressible limit trend (no locking) where P1 displacement locks.

## Notes

**2026-12-13, corrections decided by the author (Jânio) after PRs 1 and 3.**

1. *Test 6.* As first written, "the tangent minus `K` equals `K_σ` to `O(ε²)`" is
   false: the Saint Venant–Kirchhoff tangent at `u₀` is `K + K_σ + K_u + O(ε²)`, and the
   initial-displacement stiffness `K_u` is itself `O(ε)`. The slope 2 is obtained only
   after subtracting `K_u` too; without it the observed slope is 1. The item now says so,
   and `modules/solid/tests/integration/test_solid_buckling.py` checks both slopes.
2. *Serial and parallel.* The target "serial equals `mpirun -n 2` to 1e-10" holds for
   compact bodies; on slender ones (the `L/h = 50` columns and beams of tests 4 and 5)
   the conditioning of `K` grows like `(L/h)²` and the factorisations differ in their
   pivot order, so the two runs agree to between 1e-9 and 1e-8 relative (PR 4 measured
   7e-10 on the load factor and 1e-9 on `ω²/ω₀²` of the `L/h = 50` beam). The target is
   1e-10 in general and about 1e-8 on slender bodies; no test asks the two runs, or a run
   and a quantity computed from the same matrices by another path, to agree closer than
   that.
3. *PR 4 (`prestress: previous`).* For a nonlinear physics, the buckling step takes
   `K = K_T(0)` and `K_σ ≈ K_T(u₀) − K_T(0)` (the change of the tangent from the unloaded
   body to the reference load, extrapolated linearly in the load factor; it holds `K_u`
   as well, `O(ε)` smaller than `K_σ`); a prestressed `eigenfrequency` step takes
   `A = K_T(u₀)` as §2 says. A tangent must be symmetric for `GHEP`: a follower pressure
   makes it non-symmetric and is refused with a message.

**2026-12-23, modal mass (PR 5).** How §6 was read where it leaves a choice:

1. *`M` and the total.* `M` is the matrix of the eigenproblem, 0 on the rows and columns
   of the constrained degrees of freedom, so `Σ Γ_d² = r_dᵀ M r_d` holds exactly over all
   the modes. That sum (`free_mass_<d>`) is the mass of the body less the share assembled
   on the constrained degrees of freedom; the mass of the body itself (`total_mass`, the
   form `m(r, r)` without conditions) is reported too, and is the denominator of the
   61.3 % of test 7. The coupling block of `M` between free and constrained degrees of
   freedom (what a moving support would add to the load) is left out, as the sum rule
   requires; on the axial bar `Γ_1²/m` still converges to `8/π²` at the rates of the
   eigenvalues, 2.0 (P1) and 4.0 (P2).
2. *Normalisation.* `Γ_d` is always that of the mode scaled to `φᵀMφ = 1`, also with
   `normalization: max`; its sign is that of the mode written.
3. *Which fields.* Vector fields of time order 2 **in a unit of length**: for another
   unit `φᵀ M r` would not be a mass. The core still knows no concrete physics.
4. *Outputs.* Flat keys in each entry of the manifest's `modes` (`omphys bench` can check
   them), the same names as columns after `flag` in the CSV, with `mass_unit` and
   `participation_unit`; a table with the cumulative share in `omphys report`.
5. *Where they show (later the same day).* The run summary (shares of the total mass, one
   line per direction), the sweep's table (`mode.<physics>.<n>.effective_mass_<d>`) and a
   table of the GUI. Where a rotated or antiperiodic constraint leaves no masses, each mode
   has the reason in `modal_mass_note`, and all of them say "not available", never zero.

**2026-12-23, repeated eigenvalues.** Krylov–Schur starts from one vector and finds further
copies of a repeated eigenvalue only through rounding, so it could return one mode of a pair and
then the next eigenvalue, with no warning (four modes asked of a 120° sector: 57.30, 189.49, 193.08,
200.08 instead of 57.30, 189.49, 189.49, 193.08; a dense solve and a run on two processes gave the
latter). The adapter now deflates the pairs found and looks again for one more, with the same
factorisation, until the next is not nearer than the last kept: one short extra search per
step when nothing was missed.

**2026-12-23, PR 6 (mixed solid).** `formulation: mixed` is solved in `eigenfrequency` steps
(also with `prestress: previous`, linear and `incompressible_neo_hookean`) and in `buckling`
steps with `linear_elastic`; modes are written, scaled and given their modal mass by the
displacement alone. `K` is indefinite in the mixed form, so `K_σ φ = μ K φ` is not a definite
pencil as decision 2 assumes, but SLEPc iterates only on `x = K⁻¹ K_σ y`, and there
`xᵀ K x = fᵀ (K⁻¹)_uu f ≥ 0` because `K_σ` acts on the displacement only. The change of the
tangent of `incompressible_neo_hookean` also acts on the pressure, the argument fails (the
solver does stop with an error), and that buckling step is refused with a message. At
`ν = 0.5` with every normal displacement prescribed, a constant pressure is a null vector of
`K` and of `M` (or `K_σ`), so `K − sM` is singular for every `s`: the factorisation ends in
a round-off pivot, and the residuals passed on one machine and failed on another. The core
now looks for that vector (`K z` against the same rows without cancellation) and, if it is
there, sets one pressure unknown to zero, as a prescribed value: this chooses the constant,
which no other unknown sees, and keeps the matrix symmetric, the layout and the eigenvalues.
Deflating or projecting the vector out was not chosen: the matrix to factorise stays
singular and needs MUMPS' null-pivot threshold as well. Not covered: a model of several
separate bodies, some of them enclosed.

**2026-12-23, PR 2 (second-order `pde`).** As decided in section 4, for `eigenfrequency`
steps. The transient side (generalized-α, with `d_a` as its damping form) is left for a
later PR and stays refused by `omphys validate`. Every eigenvalue step now checks the
symmetry of its matrix, not only those that take a tangent: a linear operator with
convection was given to the symmetric solver, which returned wrong rates (10 % off on a 1D
case with a cell Péclet number of 0.025) with large residuals and no warning.

**2026-12-27, transport by a velocity (non-symmetric problem).** An `eigenvalue` step of a
field carried by a flow (`advection` of heat, bioheat and species; `convection` of a `pde`) has a
matrix that is not symmetric. It was refused; it is now solved:

1. *How it is asked.* No new key. The step measures the asymmetry of `K` as before: up to
   1e-10 (relative, Frobenius) it is the symmetric problem of this ADR, with the same solver
   and the same results; above, `GNHEP`, Krylov–Schur with the same shift-and-invert
   (`problem: non_symmetric` in `engine.eigensolver`). The modes found are the closest to
   `around` in the complex plane, `|λ − σ|`. `eigenfrequency` and `buckling` steps still
   refuse such a matrix (a follower pressure gives a complex `ω²`, flutter: another
   reading of the results). A velocity that depends on time has no modes and is refused.
2. *Complex pairs.* `K` and `M` are real, so a complex `λ = s + iω` comes with its conjugate:
   the field `e^(−st) (a cos ωt + b sin ωt)`, `φ = a + ib`. A pair is two modes of the list, as
   any two eigenvalues are: the first (`+ω`) writes `a`, the second (`−ω`) `b`, which together
   span its motion with real fields and no new file format. `eigenvalue` and `decay_rate` stay
   the real part, `s`; the entries of a non-symmetric problem add `eigenvalue_imaginary` (1/s),
   `oscillation_frequency` (`|ω|/2π`, Hz) and `eigenvalue_error` (item 4), and the flag
   `oscillating`. The table gets the three columns only when the run has such modes. Order:
   ascending `s`. A pair is never split: when the last mode asked for is one of a pair, the other
   comes too.
3. *Normalisation.* `mass`: `aᵀMa + bᵀMb = 1`; `max`: the largest `|φ|` is 1. The phase, free
   in a complex mode, makes `φ` real and positive where `|φ|` is largest (for a real mode,
   the sign rule of ADR 0028). With SUPG both matrices hold its terms, so the method stays consistent.
4. *Sensitivity.* The eigenvalues of a non-symmetric matrix may be ill-conditioned: with a
   velocity `v` along a length `L`, as `e^(vL/2D)`. At `vL/D = 80` a residual of 1e-10 goes
   with rates 10 % off and false complex pairs. So the problem of the transposed matrices is solved
   too (one more factorisation), and each mode reports the largest of three estimates:
   the condition number `κ = ‖Mᵀψ‖ ‖φ‖ / |ψᵀMφ|` (`ψ` its left vector) times the solver's
   tolerance and `|λ − σ|`; the first-order shift `|ψᵀ(Kφ − λMφ)| / |ψᵀMφ|` of the residual as
   computed; and the distance to the eigenvalue of the transposed problem. Measured on a bar
   at `vL/D` = 20, 40 and 80: errors 2e-9, 4e-6 and 4e-2, estimates 6e-8, 2e-4 and above 1.
   A mode whose estimate passes 1e-3 of `|λ|` is flagged `sensitive`,
   with a note. SLEPc's own two-sided solver was tried first: it failed at that `vL/D` and
   returned a wrong left vector for a complex pair. The estimate is about the algebra, not the mesh.
5. *Repeated eigenvalues.* As in the symmetric problem, the modes found are deflated and
   the solver looks again; a copy found this way is made an eigenvector by adding the combination
   of the others that cancels its residual.
6. *Left out.* Follower loads and flutter; damped modes (`PEP`); pseudospectra; modes of
   a flow itself, or of coupled physics.

**2026-12-27, buckling of `incompressible_neo_hookean`.** Refused since PR 6 (note of
2026-12-23), now solved as the other hyperelastic models: `K = K_T(0)`,
`K_σ = K_T(u₀, p₀) − K_T(0)`, on displacement and pressure.

1. *Why not `GHEP`.* Both matrices are indefinite. With `K_σ = [[ΔA, ΔBᵀ], [ΔB, 0]]` the
   argument of 2026-12-23 fails, since `ΔB` (the change of `cof F`) acts on the pressure.
   Eliminating the pressure does not help: `A(λ) + B(λ)ᵀ C⁻¹ B(λ)` is quadratic in `λ`, and at
   `ν = 0.5` there is no `C⁻¹`. No shift gives a definite matrix either. Dropping `ΔB` would
   give a definite problem, but not the tangent, and the factor would no longer be exact at the
   critical load.
2. *What is solved.* `K φ = λ (−K_σ) φ` as a general problem (`problem: indefinite`; the solver
   of the note above on transport): Krylov–Schur on `K⁻¹ K_σ`, one factorisation of `K`, the
   `λ` closest to zero, copies of repeated ones included. The matrices are symmetric, so the
   left vectors are the right ones and the transposed problem is not solved. SLEPc's `GHIEP`
   was not chosen: its Lanczos iterates in an indefinite product, which may break down.
3. *What is reported.* The real `λ`, in the order of section 3. A complex pair is no load
   factor: it is left out, with a note when it is nearer than the last factor reported. A note
   also names the factors that rounding may move by more than 1e-3.
4. *What it means.* The linear extrapolation in `λ` is exact at `λ = 1`: with the critical load as
   reference the factor is 1 whatever the strain. Far from 1 with finite strains it is an
   estimate, as for the other hyperelastic models; repeat with a larger reference load.
5. *Refused.* `normalization: stiffness` (`φᵀKφ` may be negative), in `omphys validate`; a body
   that its prescribed values enclose at `ν = 0.5` (its pressure level is undetermined), in the
   run, which alone can tell; as every mixed solid, couplings, periodic constraints
   and elastic interfaces.
6. *Seen on the way.* The displacement form of `neo_hookean` near `ν = 0.5` is not a substitute
   at finite strains: extrapolated linearly, the volumetric part of the tangent leaves a term
   `K (λ − λ²)`, `K` the bulk modulus, which gives spurious negative factors close to zero that
   hide the physical one (block at `ν = 0.49`, 0.3 `μ` of compression: −0.37 and no positive
   factor; mixed form: 2.06).

   *Where they start* (2026-12-27; the same block, 0.4 m high; P2). The finer the mesh, the lower
   the `ν` at which a spurious factor is nearer zero than the physical one. Under 0.36 `μ`, 76 to
   93 % of the critical load, the lowest `ν` measured with one, by cells across the block (at 100
   cells only 0.30 was measured; at 64, none at 0.30, 0.25 and 0.20):

   | Cells across | 4 | 8 | 16 | 32 | 64 | 100 |
   | --- | --- | --- | --- | --- | --- | --- |
   | `ν` | 0.43 | 0.39 | 0.37 | 0.33 | 0.31 | 0.30 |

   They come nearer with the load too, relative to the physical factor. At 32 cells, spurious and
   physical factor: `ν = 0.40`, −11.4 and 13.1 under 0.03 `μ`, −1.43 and 2.11 under 0.2 `μ`;
   `ν = 0.49`, −3.1 and 4.3 under 0.03 `μ`, −0.26 and no positive one under 0.2 `μ`. The mixed
   form gave no factor ahead of the physical one from `ν = 0.33` to 0.49. `omphys validate` warns
   from `ν = 0.33`, the onset with up to 32 cells across. It cannot know the strain at the
   reference load: a slender column at `ν = 0.49` has no spurious factor among the first.
   In plane stress one came first only at `ν = 0.49` with 32 cells (measured at 0.33, 0.40 and
   0.49).

   `saint_venant_kirchhoff` does the same, later: under 0.25 `μ`, 0.90 to 1.08 times the critical
   load, with 32 cells the spurious and physical factors are −2.27 and 0.93 at `ν = 0.30`, −1.10
   and 1.06 at 0.39, −1.00 and 1.07 at 0.40, −0.72 and 1.11 at 0.43; with 16 cells a spurious one
   comes first at 0.43, not at 0.40, and with 4 and 8 cells at none up to 0.43. The warning
   starts at `ν = 0.40`, the same criterion. It has no mixed form (`incompressible_neo_hookean`
   is another law), so the warning advises two meshes: the physical factor changed by less than
   0.7 % from 4 to 32 cells, the spurious one at `ν = 0.40` from −1.81 (8 cells) to −1.00.

**2026-12-27, damped modes** (`EIGEN_SLEPC`; section 8 left them for an ADR of their own, but
nothing of the structure changes: no new step, key, port or hook).

1. *Problem.* An `eigenfrequency` step of a formulation whose `viscous_damping` (ADR 0028) gives a
   form `c` solves `(λ² M + λ C + K) u = 0`, `u e^(λt)`. Today that is a `pde` with `mass` and
   `damping`. Without the form nothing changes, neither the solve nor the outputs.
2. *Solver.* SLEPc's `PEP`: TOAR, scalar scaling, by inversion of `K` (one MUMPS LU of the size of
   `K`; a linearisation would factorise twice that). `K` is factorised as a general matrix, so an
   indefinite one (an unstable equilibrium) is taken. The scaling matters: without it a bar of 60
   steel elements lost five digits (2e-7 against 5e-13).
3. *Which modes.* Those of smallest `|λ|`. PETSc is built with real numbers, so no shift can be
   put near `iω`: `around` is refused.
4. *One pair, one mode.* Twice the modes asked for, and one more, are sought, so no pair is
   cut at the limit. (An `eigenvalue` step lists the two members of a pair, as its modes are
   counted in real vectors.) `eigenvalue` stays in 1/s² as `|λ|²`; `λ`, the damped frequency and
   the damping ratio have their own keys; the imaginary parts of the shapes have their own file.
5. *Free bodies are refused,* with any damping. With `C = 0`, or proportional to `K`, the zero is
   a double eigenvalue with one vector, and came out as a pair at ±0.003 i, a slow oscillation
   that does not exist. With `C` proportional to `M` it comes out right (0 and `−a_M`), but
   telling the cases apart needs the action of `C` on every rigid motion. The test is relative:
   the smallest `μ` of `K x = μ M x` against 1e-12 of `max K_ii / M_ii`. A body held by a spring is
   solved down to that limit; at it, the rounding of `K` moves `λ` by about 1e-4 of its size.
6. *Nothing lost in silence.* `PEP` has no deflation, so the search is repeated from other random
   vectors until one brings nothing new; two and three equal bars give every copy. The rows
   of prescribed values give eigenvalues at infinity, which come as large numbers: they are told
   by `K⁻¹(λ² M + λ C) u`, zero for them and `−u` for a mode. The residual alone does not tell
   them: that of the slow mode of a softly held body is also of order 1. A pair left out below
   the last mode given, fewer modes than asked for and an unfinished search are noted.
7. *Error.* The matrices are symmetric, so the left vector is the right one: `λ` moves by
   `uᵀ r / uᵀ(2λM + C)u`. The divisor vanishes at critical damping, where the error reported grows
   from 1e-10 to about 5e-4 of `λ`; above 1e-3 the mode is `sensitive`.
8. *Rayleigh damping of a solid* (`damping: {rayleigh: …}`) is **not** used in `eigenfrequency`
   steps, and up to 1.3.1 the run did not say so; it does now. Using it changes the output of
   existing models (no modal mass, other keys): a decision of its own.
9. *Left out,* and refused: `around`, `prestress: previous`, periodic constraints, mixed
   formulations, a Rayleigh damping next to the coefficient, a negative constant `mass` or
   `damping`, modal mass; gyroscopic terms and a damping that depends on the frequency.

**2026-12-27, the Rayleigh damping of a solid** (point 8 of the note above).

1. *Key.* `damped: true` in the `eigenfrequency` step, false by default. The coefficients are
   the physics' already; what is missing is whether this step uses them, a property of the
   step like `prestress`. Not `true` by itself: outputs of existing models would change.
2. *Closed form.* `C = a_M M + b_K K` is diagonal in the undamped modes, so each `ω²` gives its `λ`
   from `λ² + (a_M + b_K ω²) λ + ω² = 0`. No `PEP`: free bodies, `around`, periodic constraints and
   modal mass are kept, and the shapes are real. Against `PEP` on the same matrices it agrees to
   1e-7 (2D and 3D).
3. *One row per undamped mode,* overdamped or not, with the slower of two real rates. (By
   `|λ|`, as in `PEP`, the slow rates of the highest modes of the mesh, which tend to `1 / b_K`,
   would come among the lowest modes.) `frequency` and `eigenvalue` stay those without damping.
4. *Refused:* `b_K` in the mixed form, which transient steps refuse too.
5. *About a prestress* `C` is that of transient steps, `a_M M + b_K K_0` with the stiffness `K_0` of
   the unloaded body (for a nonlinear model, its tangent at `u = 0`), while the step has
   `K_0 + K_σ` or the tangent at `u_0`. With `a_M` alone the closed form holds. With `b_K` it does
   not, and `PEP` solves the problem, without periodic constraints nor modal mass. Half the buckling load would
   halve the damping `b_K` gives, were it taken from the loaded stiffness.

**2026-12-27, damped modes around a frequency and of free bodies** (replaces points 3 and 5 of the
first of these notes).

1. *Around `w`.* With `A` the first-order operator, `w² (A² + w²)⁻¹ = w Im (A − i w)⁻¹` is real and
   largest at the `λ` closest to `±i w`. `EPS` (Krylov–Schur) finds its eigenvectors with solves of
   `K − w² M + i w C`, factorised once as a real matrix of twice the size, and the `λ` are those of
   the problem projected on them. A PETSc with complex numbers would be a second
   installation; `PEP` with a real shift near `w` converges to the wrong side of the plane.
2. *Free bodies.* The rigid motions are found first, by the undamped problem, and given as modes
   with `λ = 0`. `PEP` then works from a small shift (1e-5 of the fastest frequency of the mesh),
   and what it finds near zero with a rigid vector is one of these zeros, double or not, and is left
   out. The decay `−a` of a rigid speed is a mode of its own. One slower than 5e-7 of the
   fastest frequency of the mesh is refused, as the double zero comes out at about 1e-8 of it.
3. *Constrained rows* are cleared from the vectors before the residual is taken. Their 1 in `K`
   hid the modes of a field with small coefficients (`K` of 1e-6), which were refused or
   left out with a note; for the same reason the scaling of `PEP` is given, not left to SLEPc.
4. *Sure of the last mode.* A search ranks the eigenvalues by its own measure, so more are
   asked for until none not found can be nearer than the last one given; if that takes more
   than 16 times the first number, a note says so.
5. *What is a mode.* In a thin body that bends, the terms of `K u` cancel and the relative residual
   of a mode may pass 1e-2; the second mode of a beam was left out, with
   a note. A pair is now also a mode if an inverse iteration moves its vector by less than 1e-2.
   Searches from zero and around a frequency then agree on that beam to 1e-7.
6. *Copies.* The vectors of a repeated `λ` are made orthogonal, those of the first search too: a
   search may give two that hardly differ (a smallest singular value of 0.009 among three copies,
   the worst of 20 random starts). Each is checked again as a mode afterwards. Undamped copies
   come out orthogonal in the mass product already.
7. *Digits and error.* `λ` gets one step to the Rayleigh quotient `uᵀ(λ²M + λC + K)u = 0`, with `u`
   turned to be as real as it can. In a free bar with `λ = −1 ± 15900 i` the decay went from 7e-6
   off to 7e-11, and the error reported, which had just covered the first, keeps the size of the
   step. Around a frequency, `λ` may be a mean of eigenvalues close to each other, with nothing
   left to first order: the error is then taken from an inverse iteration.
8. *A part without mass* made the projected problem of a search around a frequency singular; it is
   inverted about a real number now.
9. *LAPACK* may refuse to put in order eigenvalues almost equal, as those of equal bodies (once in
   20 random starts, three bars, two processes): the search then starts from another vector.

**2026-12-28, quantities of each mode** (asked for by the cavity modes of ADR 0072).

An eigenvalue step gives the same table for every physics: frequency, residual and, for a displacement, the modal mass. What a
physics knows of its own modes (the cells per wavelength at the frequency of each, a quality factor) had no way out, and what a
formulation leaves in `context.notes` was dropped.

1. *Hook.* An optional method of the formulation, `mode_quantities(context, setup, mode, eigenvalue)`, returns a list of
   `ModeQuantity(name, unit, value)`, in SI. The core calls it for each mode, in the order they are written, after the
   normalisation; the eigenvalue is exactly 0 for a mode at zero. What a mode does not have is left out of its list, never given as zero.
2. *Real modes only.* It is not called for complex ones: damped modes, and those of a field carried by a flow.
3. *Outputs, only added to* (ADR 0056). In the manifest's `modes` entry, a flat key per quantity, as for the modal mass, with
   `<name>_unit` if it has a unit, and `quantities`, the list of the names; a name that the entry already has is an error. The same names
   are the last columns of `<name>_eigenvalues.csv`, one more line per quantity in the summary of `omphys run`, and
   `mode.<physics>.<n>.<name>` in a sweep.
4. *Notes.* `context.notes` goes to the run's notes for a formulation that has the method. The others keep the output they have
   today, to the letter; passing on the notes they leave is a change of their own.
5. *A mode at zero* is flagged `rigid`, which is right for a solid and wrong for an electrostatic field between two conductors. The field
   says it: `FieldVariable.zero_mode`, `rigid` by default, is the flag. The key `rigid` stays, and is true only for a rigid motion.

**2026-12-28, notes of every physics.** It replaces the last sentence of point 4 above: `context.notes` goes to the run's notes whatever the
formulation, also for damped modes. Only notes: frequencies, tables and files stay as they are.

1. *What was dropped.* In `eigenvalue` steps, since 1.3.0: the cell Péclet number of a carried field, for `pde` a warning, and the
   degree too high for its velocity. In every step, since 1.0.0: local axes that vary in space (ADR 0048).
2. *Why it matters.* Bar of 1 m with both ends fixed, 20 cells, first rate against $v^2/4D + D \pi^2$: with P1 elements, and without
   stabilisation, it is 25 % off at a cell Péclet number of 2 and 81 % at 4, and the run said nothing.
3. *Text.* "The solution may oscillate" is for a solution. In these steps the note says that the decay rates may be far off and that
   modes may oscillate that should not, above a cell Péclet number of 1, with stabilisation too (16 % off at 2).
4. *Velocity of an earlier step.* It is known here before the forms are built, so the number is computed then.
5. *The flag `sensitive` does not see this error,* and stays as it is. It estimates what rounding and the solver do to the eigenvalues of the
   matrices, not how far the matrices are from the equation. With P1 and a cell Péclet number above 1 the two neighbours
   of a node enter with opposite signs, so the eigenvalues are complex and well conditioned. Their real parts start at $3 D / h^2$ (1200 1/s above)
   and do not depend on the velocity at all, and the estimate is small. With P2 or stabilisation the matrices are closer to the
   equation, whose modes grow as $e^{vx/2D}$, and the flag appears for that reason. No flag is no proof of a good mesh.

**2026-12-28, damped modes against a free decay.** Tests only; nothing of the solver changes.

1. *Decay of a transient step.* The terms $e^{\lambda t}$ in the probes of a transient step, found by the matrix pencil method, against the $\lambda$ of
   the first two modes of the same mesh. A step of the trapezoidal rule (`spectral_radius: 1`) multiplies a term by
   $(2 + \lambda \Delta t) / (2 - \lambda \Delta t)$, so its error can be taken out:

   | Model | As sampled | Without the error of the step |
   | --- | --- | --- |
   | String held at both ends, one half damped | 1.2e-3 | 3e-14 |
   | The same, free, modes around 0.7 Hz | 1.4e-3 | 5e-9 |
   | Cantilever in plane stress, Rayleigh damping of both kinds | 8.3e-3 | 1.6e-8 |

2. *A failure of LAPACK* (point 9 above). A search that fails after its solve starts again on the same solver and gives the same modes, none
   of three copies lost, from zero and around a frequency. The non-symmetric problem has no second start: it stops with the error
   of PETSc and gives no mode. No failure came up there in 180 problems of two to six equal bodies, on one and on two processes.

**2026-12-28, damped modes about a state** (replaces, for `prestress: previous`, point 9 of the first note on damped modes).

1. *Equation that reads its field.* A `pde` with `mass` and `damping` takes `prestress: previous`: `(λ² M + λ C + K_T(u₀)) u = 0`. `mass` and `damping`
   vary in space only, so the state enters by the tangent alone, and the solver is the same.
2. *Measured,* on a bar, against references that do not use the solver. Uniform state ($u + u^3 = 2$, so $\omega_n^2 = (n \pi)^2 + 4$): 6e-6 for
   three modes with cells of 0.05 m, degree 2. A state that varies ($-u'' + u^3 = 40$, zero at the ends, one half damped), cells of 0.025 m: within 2e-6 of finite
   differences on 200 cells, extrapolated; its closest mode without the state is 0.37 1/s away. An unstable state has a mode that grows, flagged `unstable`.
3. *Equation that does not read its field.* `omphys validate` refuses `prestress: previous` with damping, as before, now because the state would
   change nothing.
4. *Rayleigh damping, prestress and a periodic constraint.* With $b_K$ the run always stopped, but only after the stationary step. `omphys validate` now
   says it, by the rule the solver uses. Seven models tried in 1.4.0, in 2D and 3D, all stopped (ADR 0056: nothing that ran is refused). With
   $a_M$ alone it is solved, as before.

**2026-12-28, a state that changes nothing** (extends point 3 of the note above to equations without damping).

A linear `pde` with `mass` and `prestress: previous` always stopped, but only after the stationary step, for lack of a geometric stiffness.
`omphys validate` now says it, with or without damping. The rule is the solver's: there is a tangent when a coefficient or a condition reads the field, or
when a term of the stiffness reads time or a state or global variable. The modes are then those at the end of the step before; a coefficient of time
with damping, refused until now, is taken too.

**2027-01-01, the error of a solve that fails** (correction; ticket `EIGEN_DESTROY_ERROR`). The solver was freed before its failure
became the error of the run, and PETSc may refuse: a solve that stops between two vectors leaves the matrix of SLEPc's small
dense problem (`DS`) in use. Every process then gave "error 58" in place of the real one. Seen with the buckling of a body without supports, the
inner product of which is its singular stiffness: a zero of it has the sign of the round-off, so the solve stops at the
first vector (freed without error) or at a later one. Now the first failure is always the one raised; the small problem is left in
memory, and anything else that cannot be freed goes as a note to that failure. After a good solve an error of freeing is raised, as before.

## Alternatives considered

- **A new generic study replacing ADR 0028's steps** (`{type: eigenvalue, kind: ...}`):
  rejected; the two step types are accepted, documented, tested and in users' files.
  `buckling` is a third step type, in the same style.
- **The physics hands the core assembled `(A, B)` matrices:** rejected; the backend already
  owns assembly, Dirichlet handling (D1) and the shift policy, and a form-level hook keeps
  sub-meshes, axisymmetry and MPI in one place.
- **Buckling by shift-and-invert on `(K, −K_σ)`:** `B` indefinite violates `GHEP`, and
  `GHIEP` or `GNHEP` lose the symmetric Lanczos guarantees; the `K_σ φ = μ K φ` form keeps
  `GHEP` with an SPD `B`. Kept as question 1.
- **Remove the Dirichlet dofs instead of diagonal 1/0:** rejected in ADR 0028 (D1) for the
  same reasons (index maps, parallel layout); unchanged.
- **Separate CSV per step:** more files for nothing; one table filtered by `study, step`.
- **Write the derived fields (stress) of each mode:** scale-dependent; still on request only.

## Consequences

- Structural users get buckling loads, prestressed frequencies and modal mass from the same
  YAML and outputs; `pde` gets wave-type modes; mixed nearly incompressible solids get modes.
- One new optional hook in the formulation contract; modules that do not implement it are
  unchanged. The port changes its parameter names and gains two request fields (internal,
  one adapter).
- ADR 0050's inventory line needs the correction above (main session).
- The verification list adds about eight integration tests, each also under MPI.

**PR plan (small, each with its tests):** (1) port and settings: `EigenRequest.problem` and
`options`, `solver.tolerance/max_iterations/options`, `<stem>_eigenvalues.csv`;
tests 1 and 3; (2) `pde` second-order field and test 2; (3) `buckling` step,
`geometric_stiffness` in `omphys-solid`, tests 4 and 6; (4) `prestress: previous` (linear and
tangent), test 5; (5) modal mass, test 7; (6) mixed solid, test 8.

## Open questions for the author

Answered by the author on 2026-12-13: all seven recommendations accepted, and they are
now part of the decision.

1. **Buckling formulation.** `K_σ φ = μ K φ` (`GHEP`, `B = K` SPD) or shift-and-invert on
   `(K, −K_σ)`? *Recommendation:* the first; the second kept as a test cross-check.
2. **Step name.** `buckling` or `linear_buckling`? *Recommendation:* `buckling` (the only
   eigenvalue buckling there is; nonlinear buckling would be a continuation study).
3. **Prestress default.** `prestress: none` unless asked, or `previous` automatically after a
   stationary step? *Recommendation:* `none`: existing results do not change and the
   prestress is visible in the file.
4. **Raw SLEPc/PETSc options in YAML.** Allow `solver.options`? *Recommendation:* yes, as an
   escape hatch, copied to the manifest so a run is reproducible.
5. **Modal mass.** Always for vector second-order fields, or on request? *Recommendation:*
   always (a few dot products per mode).
6. **Iterative eigensolver** (LOBPCG or generalized Davidson with AMG) for large 3D models.
   *Recommendation:* not now; open a ticket when a benchmark exceeds MUMPS' memory.
7. **Order.** *Recommendation:* PR 1 and PR 3 first (they serve the solid module and the
   Laplacian checks), then 4, 2, 5, 6; all after the 1.0.1 fixes.
