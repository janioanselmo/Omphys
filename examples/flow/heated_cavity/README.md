# Heated cavity (natural convection)

Air in a square cavity 2 cm wide. One side is warm, the opposite one cold, the floor and the
roof are insulated. The warm air rises, the cold air sinks, and the turning air carries heat
across: the flow reads the temperature (its buoyancy) and the temperature reads the velocity.

```bash
omphys run examples/flow/heated_cavity/model.yaml
```

The buoyancy is a body force, `rho*g*beta*(temperature - T0)` (Boussinesq). The two physics form
one coupled group, solved in turn until they agree. The parameter `Ra` is the Rayleigh number
`g beta delta L^3 / (nu alpha)`, and the temperature difference `delta` follows from it.

## What to expect

Compared with the benchmark of de Vahl Davis (1983, <https://doi.org/10.1002/fld.1650030305>,
table V). Velocities are divided by `alpha / L`; the Nusselt number is the `heat_flow` of the
warm side divided by `k delta`.

| Quantity, Ra = 10⁴ | Benchmark | Omphys |
| --- | --- | --- |
| Largest horizontal velocity at x = L/2 | 16.178 | 16.205 |
| at y / L | 0.823 | 0.822 |
| Largest vertical velocity at y = L/2 | 19.617 | 19.643 |
| at x / L | 0.119 | 0.120 |
| Mean Nusselt number | 2.243 | 2.246 |

The coupling takes 16 sweeps with `acceleration: aitken`; without it, it does not converge in 30.

With `coupling_strategy: monolithic` in place of `coupling:`, one Newton's method takes 7
iterations, 8 at Ra = 10⁵ and 10 at 10⁶ (which needs a finer mesh).

For Ra = 10³, or up to 10⁵ with a smaller relaxation (edit `coupling:` as the comment in the file
says; about 1.5 min):

```bash
omphys run examples/flow/heated_cavity/model.yaml --set Ra=1e3
```

The test `modules/flow/tests/integration/test_flow_coupled.py` runs the three.
