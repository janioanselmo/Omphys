# Model file: couplings, states and co-simulation

How one physics acts on another, equations solved at every point or for the whole model, events
and other programs that run together with Omphys.
The other keys are in the [overview of the model file](model-file.md).

## Couplings between physics

Physics are coupled in two ways (ADR 0018; theory in
[Coupled physics: Joule heating and thermal stress](../theory/multiphysics.md)):

- **By the data.** A material table or an expression of one physics may be
  written in a field another physics solves (`electrical_conductivity`
  tabulated in `temperature`). Nothing else is needed.
- **By a coupling entry**, from a `COUPLING` module (`omphys modules` lists
  them, with each role and the fields its physics must solve), which adds
  terms to some physics:

```yaml
couplings:
  joule:                                   # label
    type: joule_heating                    # module omphys-multiphysics
    physics: {electric: electric, heat: heat}   # role: physics label
    regions: [wire]                        # optional; default: regions shared by the physics
```

A role may take several physics, each under a name that the coupling knows
(`species: {E: c_e, P: c_p}`), may be optional, and a coupling may read a data file beside the
model file; `omphys modules` says which.

| Coupling | Roles (field) | Reads | Writes | Reports |
| --- | --- | --- | --- | --- |
| `joule_heating` | `electric` (`electric_potential`; property `electrical_conductivity`), `heat` (`temperature`) | the potential | D σ\|∇V\|² into `heat` (W/m³) | `joule_power` per region and total, at every output instant of a transient step |
| `electromagnetic_heating` | `electric` (`electric_field_real` and `electric_field_imag`; properties `dielectric_loss`, `electrical_conductivity`), `heat` (`temperature`) | the field of the wave | D (ωε₀ε″ + σ)\|E\|²/2 into `heat` (W/m³), and D times the power of each `surface_impedance` into its surface (W/m²) | `electromagnetic_power` per region and total and `electromagnetic_wall_power` per wall and total, with D, at every output instant of a transient step |
| `thermal_expansion` | `heat` (`temperature`), `solid` (`displacement`; property `thermal_expansion_coefficient`, 1/K) | the temperature | thermal strain α(T − T_ref)**I** into `solid` (thermal stress) | (the solid's reactions and von Mises stress include it) |
| `reactions` | `species` (several, each under the name of a species of the file; a concentration of any name), `heat` (`temperature`; optional), `temperature` (`temperature`; optional) | the concentrations and the temperature | Σ ν r into each species (mol/(m³·s)), −Σ Δh r into `heat` (W/m³) | `reaction_rate_1`, … (one per reaction, with its equation) and `reaction_heat`, per region and total, at every output instant of a transient step |

`joule_heating` takes the optional `duty_factor` D (dimensionless, in [0, 1], 1 by
default; ADR 0040): the source is the mean over a pulse cycle, D σ|∇V|², with V the
potential during a pulse. Write it as a fraction, as the pulse width times the
repetition rate (`duty_factor: 100 us * 1 kHz`), or as an expression in x and t.

`electromagnetic_heating` (ADR 0072) takes the same `duty_factor`. **Its role `electric` needs a physics that
solves `electric_field_real` and `electric_field_imag`: only `electromagnetic_waves`, of the module
`omphys-rf`, which is in development and in no release yet.** The wave is solved first, in the same
stationary step or in an earlier one, with properties that do not depend on the temperature; see
[Losses and heat](../theory/electromagnetic-waves.md#losses-and-heat).

Where the electric physics has an `electrical_contact` or a `thin_resistive_layer`,
`joule_heating` also deposits the power of the contact, D (V_first − V_second)²/R_c
(W/m²), on the interface: half on each side. The partition matters only with a
`thermal_contact` on the same interface; otherwise the temperature is continuous. A
side left out of the coupling's `regions` gets nothing; the heat physics must apply on
both sides. That power is reported as the electric physics' `contact_power` (without D),
not in `joule_power`. Such a model is solved with `coupling_strategy: segregated` (the
default).

`thermal_expansion` takes the parameter `reference_temperature` (K or °C, required):
the temperature at which the body is free of thermal strain.

```yaml
couplings:
  expansion:
    type: thermal_expansion
    physics: {heat: heat, solid: solid}
    reference_temperature: 20 degC
```

α is the material's `thermal_expansion_coefficient` (secant, about
`reference_temperature`): a constant, a table in `temperature`, or an expression of the temperature,
the coordinates and the fields of other physics. In every form it multiplies T − T_ref and is not
integrated; a tangent coefficient [has to be converted](../how-to/compute-thermal-stress.md). The solid
physics (`solid_mechanics`, `solid_mechanics_plane_stress`) is quasi-static: in a
transient step of the heat physics it is solved at every instant with that
instant's temperature.

Either field may jump on an interface: the temperature across a `thermal_contact`, in any step,
and the displacement across an `elastic_interface`, in stationary steps and in transient ones
without inertia ([elastic interface](model-physics.md#elastic-interface)). Each side expands with its own temperature.

`reactions` (module `omphys-chemistry`, ADR 0064) needs `file`, the reaction file that
`python -m omphys_chemistry ... --reactions` writes, relative to the model file. Every species of the
file is bound to one physics, and no other. The temperature of the rates comes from one place: the
physics of the role `heat`, which also receives the heat of reaction; that of the role
`temperature`, which receives nothing; or the parameter `temperature` (K or °C, a value or an
expression in x and t). The run does not need Cantera, and the manifest records the file, its
SHA-256 and the reactions (`coupling_data`). Rate constants that depend on the pressure are
in the file at one pressure and one carrier gas, some as tables in the temperature; the manifest then
reports the volume where the temperature was outside them (`outside_rate_tables`).

```yaml
couplings:
  kinetics:
    type: reactions
    file: reactions.yml
    physics:
      species: {E: c_e, P: c_p, "NO": c_no}   # quotes: YAML reads a bare NO as false
      heat: heat
```

See [Use a reaction mechanism](../how-to/use-a-reaction-mechanism.md) and, for the equations,
[Reaction kinetics](../theory/reaction-kinetics.md).

Each step solves its physics by **coupled groups** (physics that read each
other, directly or through a chain); `omphys validate` prints the order and
what each physics reads. A step or a study chooses the strategy and its
settings:

```yaml
studies:
  main:
    coupling_strategy: segregated          # segregated (default) | monolithic
    steps:
      - type: stationary
        coupling_strategy: segregated      # optional; overrides the study's
        coupling: {tolerance: 1e-6, max_iterations: 30, relaxation: 1.0}   # the defaults
```

| `coupling_strategy` | How a coupled group is solved |
| --- | --- |
| `segregated` (default) | fixed point: each physics in turn with Newton's method, the others held, until they agree; settings in `coupling:` |
| `monolithic` | one Newton's method on the block system of all the group's fields, with the full Jacobian (cross terms derived by UFL); settings in the step's `solver:` (`relative_tolerance`, `absolute_tolerance`, `max_iterations`), `coupling:` does not apply; each physics' rows must also converge on their own scale (with a flow in the group, the change of each field too) |

The settings of the segregated loop, `coupling:`:

| Key | Meaning |
| --- | --- |
| `tolerance` | relative change (L2) and relative residual of every member, in (0, 1) |
| `max_iterations` | fixed-point iterations per solve (per instant in a transient step), at least 1 |
| `relaxation` | under-relaxation ω in (0, 1] of each update; with an `acceleration`, Aitken's first factor or Anderson's mixing factor |
| `acceleration` | `none` (default), `aitken` (Δ² dynamic relaxation) or `anderson` (Anderson mixing over the last sweeps) |
| `history` | sweeps Anderson's mixing combines, at least 1 (default 5) |

`coupling:` given in a step solved by `monolithic` (set by the step or by its
study) is not an error, but `omphys validate` and `omphys run` print a warning
at its line, since the settings are ignored:

```text
  warning: model.yaml:31: studies.steady.steps[0].coupling: coupling settings (tolerance, relaxation) are those of the segregated loop; the monolithic strategy (set by the study) ignores them: its Newton's method follows the step's solver settings
```

Monolithic converges quadratically and survives strong coupling (a property that
changes fast with another field) where the fixed point needs relaxation or
fails; it solves a larger linear system. Both give the same answer to the
tolerances. See [Coupled physics](../theory/multiphysics.md) and
[Choose a coupling strategy](../how-to/choose-a-coupling-strategy.md).

Checked by `omphys validate`: the coupling type exists; every role is bound
to exactly one physics (or to one per name, for a role of several; an optional role may be left
out), which solves the role's fields with the right units;
a physics takes at most one role; the regions exist and lie in every bound
physics; the materials there have the properties a role reads; the same
coupling, with the same data file, is not given twice between the same physics; what the coupling
itself checks (`reactions`: every species of its file has a physics); a field read from
another physics is solved by exactly one physics, in the step or in an
earlier one (then held at that result); an adaptive `absolute_tolerance` must
have the unit of at least one field of the step (it bounds the fields of its
unit, the others are measured relative to their size). A warning, not an error: `coupling:` settings in a step solved
by `monolithic`, which ignores them.

A vector field of another physics is read by component, `<field>_<coordinate>`:
`velocity_x`, `displacement_r`. A field, a state variable or a global variable with that very name
comes first. The whole vector where a number is needed is refused. Conditions, sources, parameters
and material properties read the components of the fields of *other* physics; state variables,
events and region integrals also those of the physics they are evaluated with. In material
properties, state variables, events and region integrals `diff(velocity_x, y)` is a derivative of a
component. It is taken inside each cell and jumps from one to the next: with elements of degree 1
it is one number per cell, so what a probe or a point of a state variable reads depends on the cell
it falls in. A mean over a region, or a finer mesh, is a better measure. When a stationary step has a flow and physics that read it, the flow is solved
first, or together with them if it reads their fields too (a coupled group); a
transient step does the same at every instant. Give every component of an
`advection`: one left out is zero, and `omphys validate` warns about it. With a flow of
degree k, use a temperature or concentration of degree up to k - 1 (the defaults do): above
it, the energy balance or a uniform concentration holds only to the discretisation error;
`omphys validate` warns about it and the run says so in a note. A
`monolithic` group with a flow needs the `direct` solver, and no other physics of the group may
read the pressure: `omphys validate` refuses it.

## State variables (ODEs per point)

`state_variables` (ADR 0042) declares fields that obey an ordinary differential
equation at every point, `dy/dt = rate`, integrated after every accepted step of
the transient steps of a physics (the *carrier*):

```yaml
parameters: {a: 1e9 1/(m^2*s), Vep: 0.17 V, d: 5 nm, N_eq: 1.5e9 1/m^2, q: 2.46}
state_variables:
  pores:
    physics: potential          # the carrier: its mesh, its steps, the fields it sees
    regions: [membrane]         # default: the carrier's regions; zero elsewhere
    unit: 1/m^2                 # "1" or "" if dimensionless
    initial: 1.5e9 1/m^2        # or {expression: ...} in the coordinates
    rate: "a*exp((norm(grad(V))*d/Vep)^2)*(1 - pores/N_eq*exp(-q*(norm(grad(V))*d/Vep)^2))"
    scheme: exponential         # exponential | explicit | implicit; see below
    degree: 2                   # discontinuous elements of the values; default: the carrier's
    coupling: explicit          # explicit (default) | implicit; see below
    coupling_tolerance: 1e-8    # implicit on a quasi-static carrier: where a step stops
```

- `rate` is an expression in the unit of the variable per second. It may read
  the variable itself, the fields the carrier sees (its own and the other
  physics') and their gradients (`norm(grad(V))`), the other state variables,
  the coordinates and `t`; parameters by their names.
- Every other expression of the model (conditions, sources, `pde` coefficients,
  `output.region_integrals`, other rates) reads the variable by its name, as a
  field of the carrier: a physics that reads it is solved after the carrier or
  with it. In the carrier's own forms (and those of a physics marched with it)
  it is the explicit predictor over the step (ADR 0042), or with
  `coupling: implicit` the value solved with the field (below); later steps read
  the values at the end of the step. Its gradient is not available.
- `coupling` (ADR 0042, addendum of 12/12/2026 and decision of 23/12/2026): how the carrier's forms see
  the variable within a step.
  - `explicit` (default): a predictor built at the start of the step (exponential
    or forward Euler). One solve per step; the field lags the state by a step,
    which is harmless when the state changes little over a step and costly when
    the field and the state drive each other fast (a relaxation `k·Δt` above 1,
    pores opening within a pulse's rise).
  - `implicit`: the field and the variable are solved together at the end of the step, with
    no lag. How depends on the carrier:
    - **with a time derivative** (decision of 23/12/2026 in ADR 0042): the variable takes the
      `scheme` of the *step* and is solved at every point inside the field's Newton's
      method, for any rate. An exchange with the field is conserved however stiff (see
      below). One solve of the field per step, by Newton's method also when the physics is
      linear. The variable's own `scheme` and `coupling_tolerance` are not used (a `scheme`
      that is given is noted in `engine.notes`): backward Euler is order 1 also for the
      variable; Crank-Nicolson is order 2, and oscillates, conserving, where the rate
      constant times the step is much larger than 1.
    - **quasi-static** (no time derivative): the step is solved again until the variable
      agrees with the field: the field is solved with the line from `yⁿ` to an estimate of
      `yⁿ⁺¹`, the ODE is integrated with that solution by the variable's `scheme`, and the
      field is solved again, relaxed by Aitken's factor, until the end value changes by less
      than `coupling_tolerance` (relative to the variable's largest value; default 1e-8).
      Order 2. Costs 2 to 8 solves of the field per step, recorded in `manifest.json` under
      `engine.notes` (`implicit coupling of the state variables ...: N steps, M solves`); if
      a step does not settle in 50 solves the run stops.

    Both apply in every transient step of the carrier, adaptive steps and coupled groups
    included (an adaptive step that fails is retried smaller).

  :::{warning}
  **With `coupling: explicit` an exchange between a field that stores and a variable is not
  conserved.** When the field's equation gives what the variable takes
  (`source: "kb*y - kf*u"`, `rate: "kf*u - kb*y"`), the field counts the rate by the step's
  scheme and the variable by its own. With backward Euler the difference grows with
  `kb·Δt`: small when it is well below 1, and above it the field stops changing at all (a
  flow of zero where there is one). The run measures the difference and notes
  `WARNING: state variable ... the exchange was not conserved` when it passes 5 % of the
  variable's largest value. Use `coupling: implicit`, on the physics that has the time
  derivative.

  With `coupling: implicit` the exchange is conserved to the solver's tolerance when it is
  written in the sources of `heat_transfer` and `species_transport` or in `source` and
  `absorption` of a `pde`: these terms are integrated at the nodes that keep the variable
  (ADR 0061, item 6). That needs a variable with the field's `degree` or more, defined in all the
  regions of the source that reads it, and an exchange written whole: a part of the rate that
  depends on space or time alone goes in the same source as the rest. It does not hold for degree 2 on tetrahedra nor for a
  `weak` contribution. There the equation reads the variable between its nodes, and what the
  field gives and the variable keeps differ by the interpolation's error in every step, which
  adds up over a long run, also at a steady state, and falls with the mesh and not with the
  step. The run measures it and notes the same warning above 1 % of the variable. For a species
  held in traps or sorption sites the source `immobile_exchange` writes the rate once.
  In version 1.1.0 every exchange with a rate not linear in the field had this error.
  Until version 1.0.1 `implicit` did not conserve an exchange: results of such models change
  (table in ADR 0042).
  :::

  With a degree of 2 or more, a steep variable that is positive at its nodes may be negative between
  them, and an expression such as `exp(-y)` is then wrong. The run notes it as
  `WARNING: state variable ... negative between them`; give the variable `degree: 1` or `0`, or refine
  the mesh ([how-to](../how-to/add-an-ode-at-every-point.md)).
- `scheme`: `exponential` for a rate affine in the variable (`a - b*y`, with `a`
  and `b` free of it; checked on the expression): exact for constant
  coefficients, second order otherwise and stable however stiff; `explicit`
  (Heun, second order) and `implicit` (trapezoid, solved by Newton's method at
  every point, second order) for any rate. Default: `exponential` when the rate
  allows it, `implicit` otherwise.
- `maximum` (ADR 0068), in place of `rate`: the variable keeps the highest value an
  expression has had at every point, in the unit of the variable:

  ```yaml
  state_variables:
    peak_field:
      physics: potential
      unit: V/m
      maximum: "norm(grad(electric_potential))"
  ```

  It reads what a rate may, except state variables. `initial` is 0 by default (in the SI
  unit: 0 K for a temperature); give a lower one for an expression that may stay negative.
  `scheme`, `coupling` and `coupling_tolerance` do not apply and are refused. The variable is
  raised at the start of the transient step and after every accepted time step, so **a peak
  between two computed instants is missed**: choose the steps, or the span's instants, to
  fall on it. In a transient step every equation reads `max(y, expression)` of the field
  being solved, so a conductivity that depends on the highest field has no lag.
- Stationary steps keep the values; a later step starts from the values the
  previous one left. Not available with inertia or on a field broken on contact
  interfaces.
- Output: `<stem>_<name>` at the output instants, its range among the field
  summaries, the probes (`<stem>_<name>_probes.csv`) and, when
  `output.region_aggregates` lists it, its minimum, maximum and mean per region at
  every output instant (`<stem>_<name>_regions.csv`).

A worked example: [Add an ODE at every point](../how-to/add-an-ode-at-every-point.md).

A source may bring a state variable of its own (`immobile_exchange` of `species_transport`,
ADR 0061). It is written, probed and read by name like those of this block, and a stationary
step gives it its steady value instead of keeping the old one.

## Global variables and events

`global_variables` (ADR 0043) declares scalars of the whole model, each with a
`unit` (default `"1"`) and an `initial` value; every expression (coefficients,
rates of the state variables, region integrals, events) reads them by name.
`events` set them at given instants of a physics' transient steps:

```yaml
global_variables:
  peak: {unit: V, initial: 0 V}
events:
  sample:
    physics: electric          # its transient steps land on the instants
    at: {start: 1 us, period: 10 us, end: 1 ms}   # or: at: {times: [1 us, 5 us]}
    set: peak
    value: "V"                 # fields, gradients, state variables, globals, t
    probe: centre              # a point probe ...
    # region: membrane         # ... or a region, with aggregate: max | min | mean
```

The stepper ends a step at every event instant (fixed steps split there, the
adaptive controller lands there); the output instants do not change. At an
instant, after the step is accepted and the state variables advanced, each event
due evaluates `value` with the solution there and sets its variable; forms and
rates read the new value from the next step on. Several events at one instant run
in model order. The changes go to the run manifest under `engine.events`,
with the other engine records. Events are not
yet available for physics solved together with others, with inertia, or with a field broken
on contact interfaces.
A worked example: [Set a value at given instants](../how-to/set-a-value-with-events.md).

## Co-simulation with another program

`co_simulation` solves one transient step together with another program, which exchanges
data with this one at the end of each time window (ADR 0053); see
[how to do it](../how-to/co-simulate-with-precice.md). The type `precice` comes
from the package `omphys-cosim` and uses the [preCICE](https://precice.org) library, which
is not installed with Omphys:

```bash
micromamba install -n omphys -c conda-forge "precice=3.4" "pyprecice=3.4"
```

`omphys validate` reads the block without it.

```yaml
co_simulation:
  type: precice
  study: cooling
  step: 1                         # optional; which step of the study, from 1
  participant: Solid              # this model's name in the preCICE configuration
  configuration: precice-config.xml   # relative to this file
  interfaces:
    wall:                         # any name; without `boundaries`, that of a boundary
      physics: heat
      boundaries: [wall]          # optional; one or more outer boundaries
      mesh: Solid-Mesh            # name of the mesh in the preCICE configuration
      read:                       # by the name of the data in the preCICE configuration
        Fluid-Temperature: {name: T_fluid, unit: K}
      write:
        Heat-Flux: {flux: heat_flow, density: true}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: wall, temperature: {expression: T_fluid}}
```

- **Read.** Each entry declares an *external field*: a name and a unit. An expression of a
  boundary condition on the interface reads it like any other field, and the units are
  checked. For a Robin exchange, with the other side's temperature and flux:
  `external_temperature: {expression: "T_fluid + q_fluid/(500[W/(m^2*K)])"}` in a
  `convection` whose coefficient is 500 W/(m²·K).
- **Write.** `field: <name>` gives the values of the solved field at its nodes;
  `flux: <boundary quantity>` gives a flow the physics reports for its boundaries
  (`heat_flow`), positive outwards, with either `density: true` (per unit of area, for a
  *consistent* mapping) or `nodal: true` (what leaves through each node, for a
  *conservative* one). The flow is the one that closes the balance of the discrete
  equations. With `scheme: crank_nicolson` it is the mean of the step and not that of its end.
- **Vectors.** `vector: true` in an entry of `read` declares one field per coordinate:
  `{name: t, unit: Pa, vector: true}` gives `t_x`, `t_y` (and `t_z`), for the components of
  a `traction` or a `prescribed_displacement`. Writing `field: displacement` gives the whole
  vector, and `flux: reaction_force` the force of a solid's `reaction_force_x`,
  `reaction_force_y`...: what the surroundings do to this body. The force on the other side
  is the opposite, `traction_x: {expression: "-t_x"}`.
- **Interfaces of regions** (ADR 0065). For a program without space, such as a battery cell or
  a circuit, an interface names `regions` in place of `boundaries` and exchanges one number per
  quantity:

  ```yaml
  interfaces:
    cell:
      regions: [jelly_roll]
      physics: heat
      read:
        heat: {name: q_cell, unit: W/m^3}
  ```

  Only there, an entry of `read` may be short, the name for the sources and its unit:
  `read: {q_cell: W/m^3}`. What it reads is the same in all its regions, and only the sources of its physics there may
  read it (`power_density: {expression: q_cell}`). A total is divided by the volume of the
  regions in the mesh; on a plane 2D model it is per metre of depth. A region belongs to one
  interface only, `vector: true` is refused, and `2d_axisymmetric` models are accepted. The
  type `precice` refuses `regions`; [`battery_cell`](#battery-cell) uses them.
- **Data per node.** `nodal: true` in an entry of `read` takes a force in N (or a flow in W)
  per node, from a *conservative* mapping, and gives it to the condition as a density;
  `unit` is that of the density.
- **SI only.** preCICE has no units: values are exchanged in SI.
- **Same time.** `max-time` of the preCICE configuration is the length of the step. The
  steps end at the ends of the windows; shorter steps are allowed. An implicit coupling
  scheme solves each window until the exchanged data converge, and only the accepted
  solution is written to the results. preCICE accepts a window after `max-iterations` even
  if it did not converge: the run then ends with a warning that counts those windows. With
  several steps per window the quasi-Newton acceleration may diverge; a constant or Aitken
  relaxation is safer there.
- **Inside a step** an external field is the line between its values at the two ends, so a load
  read from outside is of second order in the step (Crank-Nicolson, or a solid with
  inertia; backward Euler takes only the end).
- **Meshes.** A 2D or 3D model uses a preCICE mesh of its own dimension, a 1D model one of
  dimension 2 (`y = 0`). The nodes are those of the field, so elements of degree 2 also
  give the middle of the edges. Edges and faces are not given to preCICE yet: a
  `nearest-projection` mapping works as `nearest-neighbor`.
  With several processes, preCICE takes only *read-consistent* and *write-conservative*
  mappings.
- **Solids with inertia** (`dynamics: dynamic`). `reaction_force` is then the force of the end
  of the step, inertia and damping included; with another Omphys on the other side,
  `spectral_radius: 1` in both agrees best with a single model. Start from rest with no
  load on the interface, or from a state in balance: a prescribed displacement starts with
  zero acceleration. An adaptive step that starts from zero displacement needs an
  `absolute_tolerance`, with or without co-simulation: there is no displacement yet to
  measure the relative error by. A displacement read as one line per window changes its
  velocity at every window, and an adaptive step gets short there: prefer fixed steps.
- **Limits.** One physics solved on its own in that step, no contact interfaces, no mixed
  displacement-pressure form, no axisymmetric model with interfaces of boundaries, no events with an implicit scheme, no
  sweep.
- The manifest records the version of preCICE, the SHA-256 of its configuration, the
  meshes, the data and the number of windows and iterations.

### Battery cell

The type `battery_cell` of `co_simulation` heats regions of a `heat_transfer` physics with
lithium-ion cells whose electrochemistry is solved with the temperature of those regions
(ADR 0065). It comes from the package `omphys-battery`, and `omphys run` needs
[PyBaMM](https://pybamm.org), which its extra installs:
`pip install "omphys-battery[pybamm]"`. `omphys validate` works without it.
How-to: [Heat a model with a battery cell](../how-to/heat-a-model-with-a-battery-cell.md); theory:
[Battery cells](../theory/battery-cells.md).

```yaml
physics:
  heat:
    type: heat_transfer
    sources:
      - {type: heat_source, regions: jelly_roll, power_density: {expression: q_cell}}
co_simulation:
  type: battery_cell
  study: discharge
  step: 1                       # optional; which step of the study, from 1
  exchange: implicit            # optional; explicit (the default) or implicit
  at_limit: stop                # optional; error (the default) or stop
  interfaces:                   # one or more cells
    cell:                       # any name
      regions: jelly_roll       # one or more regions, all with the source above
      physics: heat
      read: {q_cell: W/m^3}     # the name the source reads
      model: SPMe               # SPM, SPMe or DFN
      parameters: ORegan2022    # a published parameter set, by its name in PyBaMM
      current: 5 A              # positive on discharge; a constant or a table in time
      initial_soc: 1.0          # optional, from 0 (empty) to 1 (full, the default)
```

- **The exchange.** A window is a step of the study's span. The cell is solved over it at the
  mean temperature of its regions, and the heat equation takes the cell's mean heat over the
  window, in W, divided by the volume of the regions in the mesh. The energy is conserved
  whatever the exchange. With `adaptive`, the shorter steps inside a window read the same heat.
  - `explicit`: the temperature is that of the start of the window. One solution of the cell
    per window.
  - `implicit`: that of its end. The window is solved again until the temperature the cells were
    solved at and the one it ends with differ by less than a tolerance; only the last solution
    is written. The result is that of a model whose equations hold the heat of the cell, solved
    with backward Euler. The long form sets when to stop:
    `exchange: {scheme: implicit, tolerance: 1 mK, max_iterations: 20}` (these are the defaults).
    A window that does not settle ends the run with an error: shorten the step.

  Both are of first order in the step: halve it to see its effect. The implicit exchange solves
  the cells a few times per window and is not the more accurate one by itself: against a lumped
  cell (`Chen2020`, 5 A, windows of 30 s) it was 0.14 K off and the explicit one 0.10 K, in a rise of
  16 K.
- **The current.** A constant, or a table in time as [any other](model-materials.md#tables), with the same
  `interpolation` and `extrapolation`:
  `current: {table: {time: [0 s, 10 min, 20 min], value: [5 A, 0 A, -2 A]}, interpolation: previous}`.
  The time is that of the study. The cell is solved from point to point of the table, so no jump
  or bend is lost inside a window. When the table does not cover the step its end values are
  held, with a note, unless `extrapolation: error`.
- **Several cells.** One interface each, with its own regions, name of the heat, model, parameters,
  current and state of charge. They have no electrical connection: they see each other
  only through the temperature, and all heat the same physics.
- **One source per region.** Every region of a cell must have a source that reads its heat, and
  only one: `omphys validate` refuses a region where no source reads it, whose heat would be lost,
  and one where two do, whose heat would enter twice.
- **What is whose.** Conductivity, heat capacity, contacts and cooling are those of the thermal
  model; the thermal parameters of the set are not used. The heat is that of a whole cell, so
  the whole cell must be in the model: with a symmetric half it would be twice too dense. A note of
  the run gives the volume of the regions and that of the cell of the parameter set.
- **State of charge.** 1 and 0 are the states whose open-circuit voltages are the limits of the
  parameter set, at the initial mean temperature.
- **Models.** `SPM` (single particle), `SPMe` (with the electrolyte) and `DFN`
  (Doyle-Fuller-Newman, the most complete and the slowest). The heat has the ohmic, irreversible,
  reversible and mixing terms.
- **Parameter sets.** With PyBaMM 26.12.1 these run with `SPMe` and `DFN`: `Ai2020`, `Chen2020`,
  `Ecker2015`, `Marquis2019`, `Mohtat2020`, `NCA_Kim2011`, `OKane2022`, `ORegan2022` and
  `Ramadass2004`. Its other sets are for half-cells, composite electrodes or other kinds of
  model, or lack a parameter, and the run refuses them. Each has a paper of its own to cite.
- **The end of a cell.** A voltage limit of the parameter set may be reached before the end of the
  step. With `at_limit: error` (the default) that ends the run with an error that gives the time
  and the voltage. The fields and the tables until the last whole window stay in the output folder;
  there is no `manifest.json`, as in any run that fails.
  With `at_limit: stop` the step ends at the limit and the run finishes as any other: a discharge
  to the cut-off. The window is cut there for every cell and for the heat equation, the last
  fields, series and rows are of that instant, and the manifest gives the cell, the limit, the
  time and the voltage under `stopped`, with a note. It must be the last step of its study. A
  cell beyond its limit at the start of the step is an error in both.
- **Results.** `<study>_<cell>.csv` for each cell, one row at the start and one per window:
  `time [s],current [A],voltage [V],state_of_charge,heat [W],mean_temperature [K]`. The heat is the
  mean of the window that ends at `time`, and the instantaneous value in the first row; the current
  is that just before `time`. The manifest has, under `co_simulation`, the exchange, with its
  windows and iterations, the heat given in J by all the cells (`heat_given_J`) and, under `cells`,
  by name, the settings, the version of the solver, the capacity, the volumes, the heat given and
  the last state (`final`) of each one.
- **One temperature per cell.** `largest_temperature_difference`, for each cell in the manifest, is the
  hottest node of its regions minus the coldest, the largest over the ends of the windows, with
  its instant (`value_K`, `time_s`). From 1 K on the notes of the run give it too: the heat was
  solved at the mean.
- **Usage data.** PyBaMM can send usage data to its developers; Omphys turns that off before
  loading it, whatever the user chose elsewhere.
- **Limits.** No circuit between the cells; `2d_axisymmetric` or `3d`; `scheme: backward_euler` (the
  default), since `crank_nicolson` would mix the heat of two windows; and those of any
  co-simulation, above.
