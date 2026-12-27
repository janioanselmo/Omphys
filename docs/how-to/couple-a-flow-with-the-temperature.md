# Couple a flow with the temperature it carries

For natural convection, or a fluid whose viscosity changes as it warms: the flow reads the
temperature and the temperature reads the velocity. Both are solved in one **stationary** step,
in turn, until they agree. A complete model is in `examples/flow/heated_cavity`; the equations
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

`omphys validate` prints the group: `coupled: flow + heat, segregated`. The body force may read
a concentration too (a denser solution), and the group then has three physics.

The density itself stays constant: the flow is incompressible, so a `density` that depends on
the temperature is refused, with the body force to write instead.

## Give the starting temperature

The loop starts from the `initial` temperature, 0 K without one. Give one near the answer, so
that expressions and tables are read where they make sense.

## If the loop does not converge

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

So try `acceleration: aitken` first, then a small `relaxation` with more iterations. If that
fails too, refine the mesh next to the walls, and check that a steady flow exists: above some
Rayleigh number it does not.

`tolerance` compares the change of the temperature with the temperature itself, in kelvin: with
300 K and a difference of 1 K between the walls, 1e-6 is 3e-4 of that difference. Make it
smaller when the differences are small.

## What is not possible yet

- The flow and the temperature together in a **transient** step.
- `coupling_strategy: monolithic` for this group.

`omphys validate` refuses both.
