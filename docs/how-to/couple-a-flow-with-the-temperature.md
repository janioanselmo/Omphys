# Couple a flow with the temperature it carries

For natural convection, or a fluid whose viscosity changes as it warms: the flow reads the
temperature and the temperature reads the velocity. Both are solved in one step: in turn, until
they agree, or all together. A dissolved species that makes the fluid lighter or heavier is coupled in
the same way, [alone or with the temperature](#add-the-buoyancy-of-a-dissolved-species). Complete
models are in `examples/flow/heated_cavity` and `examples/flow/thermosolutal_cavity`; the equations
are in [Laminar flow](../theory/laminar-flow.md#a-flow-that-reads-what-it-carries).

## Write the coupling

Heat carried by the flow, one component each:

```yaml
physics:
  heat:
    type: heat_transfer
    initial: {temperature: 300 K}
    sources:
      - type: advection
        velocity_x: {expression: velocity_x}
        velocity_y: {expression: velocity_y}
```

Buoyancy (Boussinesq): the change of the weight with the temperature, as a body force. The
weight at the mean temperature is left out, since it only adds a hydrostatic pressure:

```yaml
  flow:
    type: laminar_flow
    sources:
      - type: body_force
        force_density_y: {expression: "rho*g*beta*(temperature - T0)"}   # parameters of the model
```

Viscosity, as a table or an expression of the material:

```yaml
materials:
  oil:
    regions: fluid
    properties:
      density: 880 kg/m^3
      dynamic_viscosity: {table: {temperature: [300 K, 350 K], value: [0.2 Pa*s, 0.03 Pa*s]}}
```

`omphys validate` prints the group: `coupled: flow + heat, segregated`.

The density itself stays constant: the flow is incompressible, so a `density` that depends on
the temperature is refused, with the body force to write instead.

## Add the buoyancy of a dissolved species

The species is carried as the heat is, and the body force reads its concentration. One source for
each buoyancy; without the first, and without the heat, the species drives the flow alone:

```yaml
parameters:
  rho: 1.177 kg/m^3
  g: 9.81 m/s^2
  beta_T: 0.0033333333333333335 1/K   # -(d rho / d T) / rho
  beta_c: 0.0093 m^3/mol              # -(d rho / d c) / rho
  T0: 300 K
  c0: 0.8 mol/m^3
physics:
  flow:
    type: laminar_flow
    sources:
      - {type: body_force, force_density_y: {expression: "rho*g*beta_T*(temperature - T0)"}}
      - {type: body_force, force_density_y: {expression: "rho*g*beta_c*(concentration - c0)"}}
  vapour:
    type: species_transport
    initial: {concentration: $c0}
    sources:
      - type: advection
        velocity_x: {expression: velocity_x}
        velocity_y: {expression: velocity_y}
```

`beta_c` is in m³/mol, as the concentration is in mol/m³. A coefficient per kg/m³ of solute, in
m³/kg, is multiplied by the molar mass in kg/mol. It is
positive for a species that makes the fluid lighter (vapour in air) and negative for one that makes
it heavier (salt in water). A species with a name of its own (`field: c_salt`) is read by that name,
and each one more is one more source.

Write the two buoyancies as two sources, not as one expression. Where they cancel, one expression
makes the monolithic solve take hundreds of iterations or stop with an error (the result, when there
is one, is right): the solver judges its residual by the size of each source.

The diffusivity of a species is often much smaller than that of heat, in water by a hundred times:
its layers at the walls are thinner than those of the temperature by about the cube root of that
ratio, and the mesh must resolve them.

## Give the starting temperature

The loop starts from the `initial` temperature, 0 K without one. Give one near the answer, so
that expressions and tables are read where they make sense.

## Choose the strategy

| | `coupling_strategy: segregated` (the default) | `coupling_strategy: monolithic` |
| --- | --- | --- |
| How | flow and temperature in turn, until they agree | one Newton's method for all the fields |
| Weak buoyancy or a mild μ(T) | a few sweeps | a few iterations |
| Strong buoyancy | many sweeps, a small `relaxation`, or no convergence | about 10 iterations |
| Memory | that of the largest physics | that of all the fields in one matrix |
| Settings | `coupling:` | `solver:` (`relative_tolerance`, `max_iterations`) |

Use `monolithic` when the loop needs more than about 10 sweeps, and in two dimensions in general.
Stay with `segregated` when the feedback is weak, when the model is too large for one matrix (in
three dimensions the factors of the direct solver grow fast), or when another physics of the group
reads the pressure, which `monolithic` refuses. In a cube of 32 519 unknowns the monolithic group
took 0.7 GB instead of 0.5 GB, and about half the time
(`benchmarks/validation/heated_cube`).

```yaml
studies:
  main:
    steps:
      - type: stationary
        coupling_strategy: monolithic
        solver: {relative_tolerance: 1e-8, max_iterations: 25}   # the defaults
```

The cavity of the example (Rayleigh number Ra, 40 cells per side, 18 964 unknowns), measured on one
process:

| Ra | Segregated, best settings found | Monolithic |
| --- | --- | --- |
| 10³ | 9 sweeps | 5 iterations |
| 10⁴ | 16 sweeps | 7 iterations |
| 10⁵ | 95 sweeps, 1.5 min | 8 iterations, 7 s |
| 10⁶ | not found | 10 iterations, 5 s |
| 10⁷ | not found | by the continuation, more than a thousand iterations, 7 min |

Newton's method starts from the `initial` temperature and the Stokes flow it drives. If it fails, a
continuation follows, which may take minutes. Instead of waiting for it, march close to the steady
state first, with a transient step before the stationary one in the same study.

## If the segregated loop does not converge

The stronger the buoyancy, the more the loop needs help. In the cavity of the example (Rayleigh
number Ra, 40 cells per side):

| Ra | `coupling:` | Sweeps |
| --- | --- | --- |
| 10³ | the defaults | 10 |
| 10⁴ | the defaults | not in 30 |
| 10⁴ | `{acceleration: aitken}` | 16 |
| 10⁴ | `{relaxation: 0.5}` | 25 |
| 10⁴ | `{acceleration: anderson}` | not in 30 |
| 10⁵ | `{relaxation: 0.2, max_iterations: 200}` | 95 |
| 10⁵ | `{acceleration: anderson, max_iterations: 60}` | not in 60 |
| 10⁵ | `{acceleration: aitken, max_iterations: 60}` | the flow itself fails |

So try `acceleration: aitken` first, then `coupling_strategy: monolithic`, or a small `relaxation`
with more iterations. If that fails too, refine the mesh next to the walls, and check that a steady flow exists: above some
Rayleigh number it does not.

`tolerance` compares the change of the temperature with the temperature itself, in kelvin: with
300 K and a difference of 1 K between the walls, 1e-6 is 3e-4 of that difference. Make it
smaller when the differences are small.

## March it in time

A transient step solves the group at every instant. It needs an `initial` velocity too, or an
earlier step to start from:

```yaml
physics:
  flow:
    type: laminar_flow
    initial: {velocity: 0 m/s}
    # ...
studies:
  main:
    steps:
      - type: transient
        scheme: bdf2                 # second order; or backward_euler, the default
        span: {end: 40 s, step: 0.1 s}
        coupling: {acceleration: aitken}
```

Every physics of the group takes the step's scheme, so all have its order. `crank_nicolson` is
refused, because it averages the pressure. `adaptive` steps need `backward_euler`.

The same step does the simpler case, a flow that does not feel the temperature and a temperature
that follows the flow at every instant: then nothing is iterated.

`coupling_strategy: monolithic` works here too: two or three iterations an instant.

The smaller the step, the fewer the sweeps of an instant, because the fields of the last ones
are a better start. In the cavity of the example with 20 cells per side, starting from rest
($L^2 / \alpha$ = 18 s is the time that heat takes to cross it by conduction):

| Ra | Step | `coupling:` | Sweeps, most | Sweeps, mean |
| --- | --- | --- | --- | --- |
| 10³ | 1 s | the defaults | 6 | 2.4 |
| 10⁴ | 0.1 s | the defaults | 5 | 3.1 |
| 10⁴ | 1 s | the defaults | 21 | 5.5 |
| 10⁴ | 1 s | `{acceleration: aitken}` | 12 | 3.4 |
| 10⁵ | 0.5 s | the defaults | not in 30 | |
| 10⁵ | 0.5 s | `{acceleration: aitken}` | 23 | 4.9 |

The first instants, when the fluid is set in motion, need the most; near the steady state one is
enough. So if the loop fails at the start, use a smaller step or `acceleration: aitken`. Where
the stationary loop does not converge, marching to the steady state is another way to it.

## What is not possible yet

`omphys validate` refuses, with what to do instead:

- `coupling_strategy: monolithic` where another physics of the group reads the pressure, and
  `linear_solver: fieldsplit` with a flow, or `iterative` where another physics is solved with it
  in the segregated loop (it takes a monolithic group; a flow that reads none of the others may
  have a step of its own, before theirs, and use it);
- in a transient step, a solid with inertia in the group; state variables that keep a `maximum`; and
  state variables with `coupling: implicit` whose rate reads the pressure, or that belong to a
  physics without a time derivative (an electric potential). On the heat or on a species they are
  taken, and so is `immobile_exchange`;
- with `bdf2`, also `adaptive` steps, state variables and a `thermal_contact` (or another
  condition that breaks a field on an interface) in the group.
