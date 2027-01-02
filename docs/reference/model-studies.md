# Model file: studies and solvers

The steps of `studies`: time stepping, the solver of each step, natural frequencies, decay rates
and buckling loads.
The other keys are in the [overview of the model file](model-file.md).

## Time stepping

A transient step marches from `span.start` (0 s by default) to `span.end`
with the θ scheme: `backward_euler` (first order, the default) or
`crank_nicolson` (second order; it starts with backward Euler steps, which damp
the oscillations of rough initial data).

`laminar_flow` solves the velocity with a pressure that has no time derivative, and takes
`backward_euler` or `bdf2` (second order), not `crank_nicolson`; the other physics take
`bdf2` only when solved together with a flow (they read it, or it reads them). See [transient flow](../theory/laminar-flow.md#transient-steps).

A *quasi-static* physics has no time derivative (`electric_currents`, ADR
0018): a transient step solves it as a stationary problem at each of its
instants, the first included, with the data of that instant. It needs no
`initial` value, and the scheme and `adaptive` do not apply to it.

A field with a second time derivative (the displacement of `solid_mechanics`,
ADR 0028) is integrated by **generalized-alpha** (Chung–Hulbert), second order,
whatever `scheme` says (`scheme` is for the first-order fields;
`scheme: generalized_alpha` is accepted only on steps without them).
`spectral_radius` (ρ∞ in [0, 1], default 0.8) sets its numerical dissipation:
1 conserves the energy (Newmark's average acceleration), smaller values damp the
high, mesh-dependent frequencies and hardly the low ones. Displacement and
velocity start at zero (rest) unless a previous step solves the field or an
`initial` value gives them. With `adaptive` (same keys as below) the
local error of each step is the Zienkiewicz–Xie estimate `Δt² |β − 1/6| max|a_{n+1} −
a_n|` relative to the largest displacement (`absolute_tolerance` in metres for a
displacement); one solve per attempt (the estimate is of the order of the true local
error, 0.5–1 times it). The estimate leaves out
the prescribed values, which have no error. In a
coupled group (thermal stress through
`thermal_expansion`, ADR 0018) the dynamic member is solved with the others at each
instant, its residual and coupling terms weighted `1 − α_f` at the new level and `α_f` at
the old one, with fixed or adaptive steps.

Initial values of a second-order field are given whole or by component, as constants or
expressions in space; the field's rate (`velocity` for a displacement) is an initial-only
value in the field's unit per second. Components left out start at zero:

```yaml
physics:
  solid:
    type: solid_mechanics_plane_stress
    dynamics: dynamic
    initial:
      displacement_y: {expression: "1[mm] * sin(pi * x / 2[m])"}   # or displacement: 0 m (every component)
      velocity_x: 0.1 m/s                                           # velocity, velocity_<axis>
```

A component must be one of the model's coordinates (`x`, `y`, `z`; `r`, `z` when
axisymmetric); a value for the whole vector and one of its components may not both be given.

A physics with such a field may say how transient steps treat its inertia with
`dynamics: quasi_static` (no inertia: solved as a stationary problem at each
instant, e.g. thermal stress) or `dynamics: dynamic` (generalized-alpha with the
mass of the density). Without the key, the physics' own default applies: the solid
mechanics interfaces are quasi-static by default (thermal stress follows the
temperature), so elastodynamics needs `dynamics: dynamic`.

Rayleigh damping of such a physics, `C = a_M M + b_K K` (modal ratio
`ζ(ω) = a_M/(2ω) + b_K ω/2`), is a physics setting, by coefficients or by two
(frequency, ratio) pairs:

```yaml
physics:
  solid:
    type: solid_mechanics
    dynamics: dynamic
    damping: {rayleigh: {mass: 1.2 1/s, stiffness: 2e-5 s}}   # either a coefficient may be left out
    # damping: {rayleigh: {ratios: [{frequency: 10 Hz, ratio: 0.02}, {frequency: 100 Hz, ratio: 0.02}]}}
```

A dynamic step writes the velocity next to the field (`<study>_<step>_<physics>_velocity.*`),
and the acceleration (`..._acceleration.*`) when `output: {acceleration: true}`, and lists
in `manifest.json` (`engine.dynamics`) per physics the scheme, ρ∞, the Rayleigh
coefficients and, at each output instant, the kinetic and strain energies, the work done on
the body since the start of the step and the energy the Rayleigh damping took out (`kinetic_J`,
`strain_J`, `work_J`, `dissipated_J`; J, J/m in plane 2D). They close the balance
`kinetic + strain + dissipated = kinetic₀ + strain₀ + work`, to round-off with ρ∞ = 1;
below 1 the difference is the scheme's numerical dissipation. A `pde` with `mass` lists them as
`kinetic`, `strain` (`½ a(u, u)`, of its spatial terms), `work` and `dissipated` (its `damping`
too), in the `energy_unit` of the entry: its `source_unit` times its `unit` times a volume;
with a coefficient that reads the field, the general or the weak form, `strain` counts from the
start of the step. The work counts the loads (tractions, pressures, body forces; a pressure
that follows a hyperelastic surface too) and the reactions of prescribed values that move;
`prescribed_work_J` (`prescribed_work`) is that last part, and `work_of` lists what the work
counts. Until version 1.3.0 it left out the reactions and the follower pressure. With ρ∞
below 1 the forces are those of an instant after the middle of the step, and the work is of
first order in the step. In a coupled group the couplings count as loads, except the thermal
strain of a linear solid, whose energy is part of `strain_J`. A later dynamic step of the
same physics starts from both the displacement and the velocity; any other step in between
starts it at rest.

**Fixed step** (no `adaptive` key): every step is `span.step`, the last one
shorter if needed to end at `span.end`. Results are written at the start, every
`output_every` steps and at the end.

**Adaptive step** (`adaptive` key, ADR 0023): `span.step` becomes the *output
interval*. The instants `start, start + step, ..., end` are reached exactly and
written as with a fixed step (the start, every `output_every`-th instant and
the end); between them the step size is chosen to keep the local error of each
step below the tolerance.

| Key | Default | Meaning |
|---|---|---|
| `tolerance` | `1e-4` | Relative local error allowed per step, in (0, 1): the largest nodal change between the estimate and the step, divided by the largest absolute nodal value of the field |
| `absolute_tolerance` | none | Absolute local error allowed per step, in the unit of the field (e.g. `10 mK`); a step passes when its error is at most `absolute_tolerance + tolerance * max abs(field)`; with fields of several units it bounds those of its unit only |
| `initial_step` | 1 % of `span.step` | First step tried |
| `min_step` | 1e-10 of the span | Smallest step: the run stops if the controller needs a smaller one. Never below 8 units in the last digit of the time (about 1e-9 s at 1e6 s), whatever is given |
| `max_step` | none | Largest step; steps never cross an output instant anyway |

`initial_step` and `min_step` may not exceed `span.step`, and `min_step <=
initial_step <= max_step`. `adaptive: {}` uses every default. In a step that
couples physics (ADR 0018), either strategy, each attempt solves the whole
coupled group; every field's error is measured on its own scale and the
largest decides (see [Coupled physics](../theory/multiphysics.md)); the
manifest's `coupling` entry lists the accepted steps (`adaptive.steps_s`).
Not yet for coupled physics with inertia.

How it works. Each attempt takes one step of size `h` and, from the same
start, two of `h/2` (step doubling); their difference estimates the error of
the two half-steps, which are kept if it is within the tolerance. The next step
is predicted from the ratio of tolerance and error (it grows at most three
times per step); a rejected step, or one whose Newton or linear solve fails, is
retried smaller. With Newton's method a failed solve does not fall back to the
pseudo-transient continuation: the step is retried smaller, and only at
`min_step` is the continuation tried once, as a last resort. Each attempt
costs three solves. With this "error per step"
control the error at the end scales as `tolerance^(1/2)` with backward Euler
and `tolerance^(2/3)` with Crank-Nicolson: dividing the tolerance by 100
divides the error by about 10 and 20. The tolerance is relative to the largest
value of the field: for a temperature in kelvin, `1e-4` allows about 0.03 K per
step at 300 K and 0.1 K at 1000 K. To bound the error in kelvin whatever the
level, add `absolute_tolerance` (both apply: `absolute + tolerance * max`).

`manifest.json` reports, under `engine`, `time_steps` (accepted steps),
`time_steps_rejected`, `time_steps_failed` and the smallest and largest
accepted steps, `time_step_min_s` and `time_step_max_s`.

Without a `min_step` a run may go on for hours with steps that hardly move. It says so, once in
each step of the study, when at least a third of the last 200 attempts were rejected or failed and,
at their pace, the rest of the span would take more than 100 000 attempts. The run goes on: stop it
and look for data or a rate that change abruptly at that time, or give a larger tolerance or a
`min_step`.

Steps also end where the data of the step bend or jump in time: the points of a table, and the
instants of `if`, `abs`, `min` and `max` in an expression of `t`. At most 200 are taken for each value,
the ones that change it most first; the validation warns if more than 5 % of its range is left out. A
smooth pulse, such as `exp(-((t - 14[s])/1[s])^2)`, has no such instant: set `max_step`. A fixed step
does not move, and the validation warns when it is too long for the data. The time of each transient
step starts at `span.start` (0 s if left out), not at the end of the step before; a note says so when
both read the same value.

## Solver settings

Each step may set `solver:`; omitted keys keep their defaults.

| Key | Default | Meaning |
|---|---|---|
| `linear_solver` | `direct` | `direct` (MUMPS LU), `iterative` (CG with GAMG, which gets the rigid-body motions of a solid's displacement as near-null space, or flexible GMRES where the matrix is not symmetric, ADR 0084; for the block system of a monolithic group, the same as `fieldsplit` with its defaults; for a flow, [see below](#iterative-solver-of-a-flow)) or `fieldsplit` (the block system of a monolithic group by flexible GMRES with one preconditioner block per physics; see below) |
| `fieldsplit` | | With `linear_solver: fieldsplit` only: `type` and `blocks`, below |
| `relative_tolerance` | `1e-8` | Newton stops when the residual norm has fallen by this factor, relative to the smaller of its value at the start and its value for the zero field; also `ksp_rtol` of the iterative solver |
| `absolute_tolerance` | none | Newton also stops when the residual norm is below this value, in the residual's own units (they follow the physics' data); also `ksp_atol` of the iterative solver where the matrix is symmetric, and the floor of each physics' check in a coupled group; none of them has one when it is not given (until 1.6.0 it was `1e-10`, which left small fields unsolved) |
| `max_iterations` | `25` | Newton iterations per solve (per time step in a transient step) |
| `picard_iterations` | `0` | Most Picard iterations before Newton's method, in a stationary step of a flow solved on its own: the velocity that carries the momentum is that of the last one. For a Reynolds number at which the run is slow or does not converge; 100 is a good value. Refused where no flow would take them (ADR 0033) |
| `line_search` | `backtracking` | `backtracking` shortens each Newton step until the residual falls (PETSc `bt`); `basic` always takes the full step |

`direct` asks for the memory that MUMPS estimates before it factorises, plus 20 %. Where the terms
of the equations differ by many orders of magnitude, as in a wide domain with a fluid of low
viscosity, the factors outgrow it. In a system with several fields, such as velocity and pressure,
the factorisation is then repeated with each field scaled to the same size, which removes the
cause; the solution, its residual and the tolerances are those of the system as given. Otherwise,
or if that is not enough, it is repeated with twice the memory, at most three times.
A factorisation that fits but puts off many pivots (4 % of the rows or more) may give poor solutions,
on which Newton's method may stall: it is tried once with the fields so scaled too, and they stay so
if that leaves at least a quarter fewer.
`engine.notes` says which; the pivoting and the tolerances do not change. This is
so in stationary and time steps, linear or not. Only the memory is raised in eigenvalue steps, in
the blocks of `fieldsplit` solved with `lu` and in the superposition and force solves of
electrostatics.

`line_search: basic` is for a run that stops with "the backtracking line search
found no step that lowers the residual", or that runs out of iterations with
the residual hardly falling, as with fast reactions close to equilibrium. It has no protection against a step that makes things worse, so
some problems that converge by default fail with it (surface radiation from a
bad start). It applies to every Newton solve of the step: one physics, coupled
groups (`segregated` and `monolithic`) and the continuation. The manifest
records it in `engine.newton_line_search`.

Without `absolute_tolerance`, Newton's method has no absolute test (ADR 0029):
it stops when the residual has fallen by `relative_tolerance` or when its step
is below 1e-8 of the solution (PETSc `stol`), two tests that do not depend on
the units or the size of the data. An absolute value suits one scale only:
1e-10 is round-off for a heat residual of order 1e3 W and loose for a species
slab with `D = 1e-9 m^2/s`, whose residual starts near 1e-11 mol/s and which
it accepted without iterating (until 09/12/2026 the default was `1e-10`). Set
it only knowing the residual's scale; if Newton stops by it after iterating
while the residual fell by less than 1e-4, the run warns (`RuntimeWarning`)
that it is loose for the problem. The iterative linear solver and the checks of a
coupled group follow the same rule; a physics whose residual is at the round-off
of its own terms is accepted.

A step below 1e-8 of the solution usually means that the residual is at round-off. Where it is not, the
run warns, once in each step of a study, that *Newton's method stopped too soon*: the field hardly changes
any more, but fluxes and balances may be wrong. Look for a source, a property or a rate that changes almost
at once within a very narrow range of the field, and make it more gradual.

A solve in which no step lowers the residual, so that the field stays where it was, has failed: with
`adaptive` the time step is retried smaller; otherwise the run tries the continuation and, if that fails
too, stops and says at which time. Try a smaller time step, a closer initial value or a finer mesh, and
look for a source, a property or a rate that takes huge values. Until 1.6 the run went on with the field of
the previous instant.

### Iterative solver of a flow

The direct solver is the default and the right choice for every 2D flow and for small 3D ones. In
3D its memory grows fast; `iterative` then solves the same equations in much less (ADR 0077):

```yaml
studies:
  steady:
    steps:
      - type: stationary
        physics: [flow]
        solver: {linear_solver: iterative}
```

- It takes a `laminar_flow` on its own, stationary or transient, or in one coupled group with
  `coupling_strategy: monolithic` (ADR 0080), as in natural convection. The other physics of the
  group have one scalar field each, such as the temperature or a concentration. The segregated loop
  and periodic sides are refused: use `direct`. Heat or species that the flow only carries go in a
  later step, with a solver of their own.
- Each linear system is solved to `relative_tolerance`, and the answer is that of the direct solver
  to about that. It never returns a field that did not reach it: the run stops and says what to do.
- It is made for low and moderate Reynolds numbers, and in natural convection for Rayleigh numbers
  up to about 10⁵ in a steady step. A mesh too coarse for the convection, or a steady flow far from
  the Stokes flow it starts from, makes it stop; there is no continuation as with `direct`. March to
  the steady state with a transient step, which it solves in few iterations, or refine the mesh.
- The notes of the run say how many iterations the linear systems took. Tens are normal.
- A 3D flow with 40 000 unknowns or more that ran with `direct`, and that `iterative` takes, gets a
  note that says so, with the number of unknowns. `omphys validate` cannot say it before: the
  number comes from the mesh, which it does not make.
- A 3D monolithic group with a flow gets the same note from 80 000 unknowns (ADR 0080).

The [theory of the flow](../theory/laminar-flow.md#iterative-solver) explains the method and has
the measured times, memory and limits.

### Field-split preconditioner

`linear_solver: fieldsplit` solves the linear systems of a monolithic coupled
group (ADR 0018) by flexible GMRES (`ksp_rtol` = `relative_tolerance`)
preconditioned by PETSc's `PCFIELDSPLIT`, one block per physics of the group,
in solve order. The residual of each physics is measured next to what drives
it (its own right-hand side and the effect of the other fields), so equations of
very different sizes are all solved to the tolerance. `linear_solver: iterative`
does the same for such a group, with the defaults below:

```yaml
studies:
  steady:
    coupling_strategy: monolithic
    steps:
      - type: stationary
        solver:
          linear_solver: fieldsplit
          relative_tolerance: 1e-10
          fieldsplit: {type: multiplicative, blocks: {solid: gamg}}
```

| Key | Default | Meaning |
|---|---|---|
| `fieldsplit.type` | `multiplicative` | `multiplicative` (block Gauss-Seidel), `additive` (block Jacobi) or `schur` (full block factorisation, Schur complement preconditioned with the first block's diagonal, `selfp`; groups of two physics only) |
| `fieldsplit.blocks` | `amg` for every physics | Solver of a physics' block, by label: `amg` (BoomerAMG for a scalar field; GAMG with the rigid-body modes as near-null space for a vector field), `hypre`, `gamg` or `lu` (MUMPS) |

`omphys validate` refuses it, at the line that sets it, in a step solved
`segregated`, in a step without a coupled group, with a block that names no
physics of a coupled group, and with `schur` for a group of more than two
physics; `fieldsplit:` with another `linear_solver` is refused too. A physics
of the step solved on its own uses the `iterative` solver. The manifest's
`engine.coupling[].linear_solver` records, for every monolithic step, the
solver (`type`, and `krylov`, `fieldsplit_type` and each block's
preconditioner in `blocks`), `newton_iterations`, `linear_iterations` and
`linear_iterations_per_newton`; `omphys run` prints the last two for an
iterative or field-split solver.

## Eigenvalue steps

Two step types solve `K φ = λ M φ` with the stiffness of the stationary problem
and the formulation's mass (ADR 0028), instead of marching:

- `eigenfrequency`, for physics whose field has a second time derivative (the
  displacement of `solid_mechanics`, a `pde` with `mass`, the electric field of `cavity_modes`): `λ = ω²`, reported as natural frequencies
  `f = ω / (2π)` in Hz; `around` is a frequency (default 0 Hz).
- `eigenvalue`, for physics with a first time derivative (`heat_transfer`, `bioheat`,
  `species_transport`, a `pde` with `damping`): the
  field decays as `φ e^(−λt)`; `λ` is a decay rate in 1/s, reported with the time
  constant `1/λ`; `around` is a rate (default 0 1/s).

**Damped modes.** With damping, the free motion is `u e^(λt)`, `λ = −ζω₀ ± iω₀√(1 − ζ²)`:

- *Rayleigh damping* (`damping: {rayleigh: …}` of the physics, e.g. a solid) is used in an
  `eigenfrequency` step only if the step has `damped: true` (default `false`: the undamped
  modes, and the run says that the damping is not used):

  ```yaml
  steps:
    - {type: eigenfrequency, modes: 6, damped: true}
  ```

  The modes, their shapes, `frequency`, `eigenvalue` (`ω₀²`) and modal masses stay those
  without damping, a free body included, and each gets `eigenvalue_real` and
  `eigenvalue_imaginary` (`λ`, 1/s), `damped_frequency` (Hz) and `damping_ratio`,
  `ζ = a_M/(2ω₀) + b_K ω₀/2`. With `ζ ≥ 1` the mode has the flag `overdamped` and `λ` is the
  slower of its two rates (the other is `eigenvalue / λ`). A rigid motion is reported with
  `λ = 0`; with `a_M` its speed also decays, at the rate `a_M`. Not taken
  yet: `b_K` with `formulation: mixed`.

  With `prestress: previous`, `b_K` multiplies the stiffness of the *unloaded* body, as in
  transient steps, so with it (`a_M` alone changes nothing of the above) the modes are those of
  a quadratic problem: the outputs and the limits are then those of the next item (no periodic
  constraint, which `omphys validate` says), and the modes have no modal mass.
- *A `pde` with both `mass` and `damping`* always gives its damped modes, with no key:
  `(λ² M + λ C + K) u = 0`, those of smallest `|λ|` or, with `around: f`, those closest to
  `i 2π f`, a conjugate pair counted as one
  (`problem: quadratic` in `engine.eigensolver`). See [`pde`](pde.md) for the outputs and for what
  is not taken (periodic constraints).

A step of the wrong type for a physics is refused by `omphys validate`, naming
the other type. Both find the `modes` eigenvalues closest to `around` (SLEPc,
Krylov–Schur, shift-and-invert, MUMPS LU; only the direct solver). The problem is homogeneous:
loads, sources and the values of fixed conditions are ignored; Robin terms
(convection) stay. The operator of an `eigenfrequency` step must be symmetric. A zero eigenvalue (a rigid-body motion of an unsupported
body, the uniform temperature of an insulated one) is reported as 0 and
flagged (`rigid` for frequencies, `static` for the electrostatic field of `cavity_modes`,
`time_constant: null` for rates).

The modes are written to `<study>_<physics>` (or `<study>_step<n>_<physics>`),
one instant per mode whose *time value is the mode number* (1, 2, …), and listed
in `manifest.json` under `modes` (eigenvalue in SI, frequency or decay rate,
relative residual). `normalization: mass` (the default) scales each mode so that
`φᵀ M φ = 1` (a displacement mode is then in 1/√kg); `max` makes its largest
nodal value 1. The sign makes the largest value positive. Modes of repeated
eigenvalues (symmetric parts) are any basis of their eigenspace; every copy counts as one
of the `modes` asked for.

### Modes of a field carried by a flow

With an `advection` source (or `convection` in a `pde`) the problem of an `eigenvalue` step
is not symmetric (ADR 0051), and nothing else has to be asked: `engine.eigensolver` in the
manifest says `problem: non_symmetric`. The velocity must be constant in time; one that
another physics solved in an earlier step of the study may be used.

- **Complex pairs.** A mode may oscillate while it decays. The pair `λ = s ± iω` is two
  modes in a row, `+ω` and then `−ω`, with the shapes `a` and `b` of
  `φ = a + i b`: the field is `e^(−st) (a cos ωt + b sin ωt)`, and `b` is the mode a quarter
  of a period after `a`. The flag is `oscillating`. A pair is never split, so a run may give
  one mode more than `modes`. `max` makes the largest `|φ|` 1, `mass` makes
  `aᵀ M a + bᵀ M b = 1`.
- **What is reported**, besides the entries of the other modes: `eigenvalue_imaginary` (ω, in
  1/s), `oscillation_frequency` (`|ω|/(2π)`, in Hz) and `eigenvalue_error`, an estimate of
  what rounding and the solver's tolerance may move the eigenvalue (1/s; not the error of the
  mesh). `eigenvalue` and `decay_rate` are the real part `s`.
- **Too much transport.** The error grows as `e^(vL/2D)`, `vL/D` the Péclet number of the
  whole length: about 1e-8 of the rate at 20, 1e-4 at 40, and at 80 the rates are wrong on
  any mesh. A mode whose estimate is above 1e-3 of its size has the flag `sensitive`, and the
  run notes it: do not use it.
- **Cells too large for the velocity.** Above a cell Péclet number (`v h/2D`) of 1 the rates may be far off, with or without
  stabilisation, and modes may oscillate that should not: with P1 elements in 1D, 16 to 25 % at 2. The run notes it; the flag does not see
  it. Refine the mesh until the rates stop changing.

### Buckling steps

A `buckling` step (ADR 0051) gives the linear buckling load factors of a
physics that offers a geometric stiffness (`solid_mechanics`,
`solid_mechanics_plane_stress`, linear elastic): `K φ = −λ K_σ φ`, where `K`
is the stiffness of the stationary problem and `K_σ` the geometric
(initial-stress) stiffness of the stress of the physics' solution in an
earlier step of the study, the *reference load*:

```yaml
studies:
  column:
    steps:
      - type: stationary                 # the reference load
      - type: buckling
        modes: 4                         # default 4
        normalization: max               # max (default) or stiffness (φᵀKφ = 1)
```

The reference loads times `λ` buckle the body; the manifest and the table give
`λ` (`load_factor`, dimensionless), never a load. The `modes` smallest positive
factors are reported in ascending order, then the negative ones found whose
magnitude does not exceed the largest of them, flagged `reversed` (buckling
under the reversed loads; a body in tension has only those). The step needs an
earlier step that solves the physics (`omphys validate` says so otherwise) and
a body supported against rigid motion. SLEPc solves `K_σ φ = μ K φ`,
`μ = −1/λ` (`K` positive definite, factorised once by MUMPS; the largest `|μ|`).

**What a `pressure` does as the surface turns** is a choice of the physics (ADR 0081), here and in modes with
`prestress: previous`:

```yaml
physics:
  solid:
    type: solid_mechanics
    options: {pressure_direction: fixed}
```

- `follows_surface` (the default): it turns with the surface, as the pressure of a fluid.
- `fixed`: it keeps its direction, as a dead load. The factor and the frequencies may be too high for a wall under a
  fluid: a long thin pipe pressed from outside buckles, and its first frequency reaches zero, at `3 E' I / R³`, and
  `fixed` gives `4 E' I / R³`. `omphys validate` and the run warn of it. Versions up to 1.6.3 had only this one.

Without the option (`automatic`) the pressure follows the surface, and the validation and the run say so in a note.

`follows_surface` needs a uniform pressure on a closed surface, or on one whose edges are held or on planes of symmetry.
Otherwise the run stops and says so: put the pressure on the whole surface that is under it, or choose `fixed`. For a
force at the free end of a column use `traction`. In the other steps of `linear_elastic` the two are the same.

A hyperelastic solid (`material_model` other than `linear_elastic`) has no
separate `K_σ`: its buckling step takes `K` as the tangent of the unloaded body
and `K_σ` as the change of the tangent up to the reference load. Refused for
now, with a message: physics without a geometric stiffness (or nonlinear
terms) and a tangent that is not symmetric (a pressure on a surface with a free edge). `formulation: mixed` is
solved, with `linear_elastic` and with `incompressible_neo_hookean`; the latter takes no
`normalization: stiffness` and no body enclosed by its prescribed displacements at
`ν = 0.5`, and leaves out complex factors, with a note.

With a hyperelastic model the factor is exact when it is 1, and an estimate otherwise: raise
the reference load until the factor is close to 1 when the strains are not small. Near
`ν = 0.5` use `incompressible_neo_hookean`: at finite strains the displacement form of
`neo_hookean` gives spurious negative factors. `omphys validate` warns of it from `ν = 0.33`,
where they came first in the measurements of ADR 0051; a finer mesh brings them out at a lower
`ν` (0.30 with 100 cells across), so compare a negative first factor with the mixed form.
`saint_venant_kirchhoff` does the same from `ν = 0.40`; it has no mixed form, so compare two
meshes: a false factor comes nearer to zero on the finer one, the physical one stays.

### Prestressed modes

An `eigenfrequency` step with `prestress: previous` (ADR 0051) gives the natural
frequencies about the solution of an earlier step of the study, the *prestress
state*: `(K + K_σ) φ = ω² M φ` with the geometric stiffness of its stress, or,
for a hyperelastic solid, `K_T(u₀) φ = ω² M φ` with the tangent at that
solution (the Jacobian of Newton's method). Tension raises the frequencies,
compression lowers them; at a buckling load `ω → 0`.

```yaml
studies:
  tuned:
    steps:
      - type: stationary                 # the prestress state
      - type: eigenfrequency
        modes: 6
        prestress: previous              # none (default) or previous
```

The step needs an earlier step that solves the physics (`omphys validate` says
so otherwise). Beyond a buckling load a mode has a negative `ω²`: it is
reported with `frequency: null` and the flag `unstable` (and a note), not as an
error. Without `prestress` (`none`, the default) a hyperelastic solid is
refused in an `eigenfrequency` step, with a message pointing to
`prestress: previous`.

### Eigensolver settings and the eigenvalue table

The eigensolver is set under the step's `solver` (ADR 0051, section 5):

```yaml
      - type: eigenfrequency
        modes: 8
        solver:
          tolerance: 1e-10          # relative tolerance of each pair (SLEPc eps_tol); default 1e-10
          max_iterations: 1000      # iteration limit of the eigensolver; default 1000
          options: {eps_ncv: 40}    # raw SLEPc/PETSc options, without the leading dash
```

`options` is an escape hatch: each name is set under the step's own prefix
(`omphys_<study>[_step<n>]_<physics>_`) before the solve, so it reaches the
eigensolver, its spectral transformation and their linear solver
(`st_pc_factor_mat_solver_type: mumps`, `eps_ncv: 40`); the values may be
words, numbers or `true`/`false`. Only names that start with `eps_`, `pep_` or `st_` are taken, and
none that writes or loads a file, as `eps_view`. The settings used (problem, tolerance,
iteration limit, options, converged pairs) are copied to `manifest.json` under
`engine.eigensolver`, one entry per physics and step, so the run can be
repeated. In an eigenvalue step `max_iterations` is the eigensolver's, not
Newton's.

Every run with eigenvalue steps also writes **`<name>_eigenvalues.csv`** (the
model's `name`), one row per mode of every eigenvalue step, with the columns
`study, step, physics, field, kind, mode, eigenvalue, eigenvalue_unit,
frequency_Hz, decay_rate_1_s, time_constant_s, load_factor, residual, flag`
and those of the modal mass, below; a run with modes of a field carried by a flow has
`eigenvalue_imaginary_1_s, oscillation_frequency_Hz, eigenvalue_error_1_s` at the end (values in SI; empty cells where a column does not apply; `flag` is `rigid`
for a zero natural frequency, `reversed` for a negative load factor, `oscillating` or
`sensitive` as above). Each mode
in the manifest also has `flag`, and a buckling mode `load_factor`.

A physics may report more of its modes (ADR 0051): `cavity_modes` gives `cells_per_wavelength` and, with losses, `quality_factor`, `wall_quality_factor` and `dielectric_quality_factor`. In the manifest each is a key of
the mode, with `<name>_unit` if it has a unit, and `quantities` lists their names; in the table they are the last columns. A mode
that does not have one has no key, and an empty cell.

### Participation factors and effective modal mass

Every mode of an `eigenfrequency` step of a displacement (`solid_mechanics`,
`solid_mechanics_plane_stress`), prestressed or not, also has its participation
factors and effective masses (ADR 0051), in the manifest's `modes` entries and
in the last columns of the table:

| Name | Unit | Meaning |
| --- | --- | --- |
| `participation_factor_<d>` | `participation_unit`: `kg^0.5` or `(kg/m)^0.5` | `Γ_d = φᵀ M r_d`, with `φᵀ M φ = 1` and `r_d` the unit rigid translation along `d` |
| `effective_mass_<d>` | `mass_unit`: `kg`, or `kg/m` of depth on plane 2D models | `Γ_d²` |
| `free_mass_<d>` | `mass_unit` | `r_dᵀ M r_d`, the mass the supports leave free to move along `d` |
| `total_mass` | `mass_unit` | the mass of the physics' regions |

`<d>` is `x`, `y`, `z` as the model has them; a `2d_axisymmetric` model has only `z`
(a uniform radial displacement is not a rigid motion) and its masses are those of
the full revolution. The columns are empty for `eigenvalue` and `buckling` steps.

- Over **all** the modes of the mesh the effective masses along `d` sum to
  `free_mass_<d>`, not to `total_mass`: the difference is the mass that the finite
  element mass matrix assigns to the constrained degrees of freedom, and it vanishes
  as the mesh is refined. The share `effective_mass_<d> / total_mass`, added over the
  modes computed, tells how much of the body they represent; `omphys report` gives
  that cumulative share.
- The values do not depend on `normalization`. The sign of a participation factor
  follows the sign of the mode as written, which is arbitrary.
- Modes of **repeated** (or nearly equal) frequencies are any basis of their
  eigenspace, so only the *sum* of their effective masses has a meaning.
- The summary of `omphys run` gives each mode's share `effective_mass_<d> / total_mass`
  and their sum, one line per direction; a sweep's table has the masses as
  `mode.<physics>.<n>.effective_mass_<d>`.
- With a periodic constraint that is a plain translation the masses are those of the
  cell modelled. With a rotation or `antiperiodic: true` the columns are empty, and a note says
  so: a rigid translation does not satisfy such a constraint, and what the whole body
  answers to it does not follow from its sector. The masses are then **not available**,
  which is not zero: each mode in the manifest has the reason in `modal_mass_note`, the
  run summary and the report say so, and a sweep says so in the `notes` of `sweep.json`.
- An unsupported body has all its mass in the rigid modes (add them up) and none
  in the elastic ones.

The pure eigenproblem of an operator, `−∇·(c∇u) = λu`, is an `eigenvalue`
step of a [`pde`](pde.md) with `damping: 1 s/m^2` (and the source unit
`1/m^2` of a dimensionless field): its decay rate in 1/s is numerically `λ`.

Rules for now: each physics of the step is solved on its own (no coupled groups
and no physics reading the field of another physics of the same step; fields of
earlier steps are read at their result), linear (nonlinear terms, radiation and
tabulated heat capacities are refused), without contact interfaces. Material
properties are those transient steps need (`density`, `heat_capacity`). A mode
is not a state: the next step starts from the step before the eigenvalue step.
Probes are not sampled in eigenvalue steps. On `2d_axisymmetric` models the modes
are axisymmetric; vector fields on plane 2D models have in-plane modes only.
