# Lid-driven cavity (laminar flow)

Water in a square cavity 1 cm wide. The lid slides at 1 cm/s and drags the fluid into a
vortex; the other walls are at rest. With a viscosity of 1 mPa·s the Reynolds number
`rho U L / mu` is 100.

```bash
omphys run examples/flow/lid_driven_cavity/model.yaml
```

The velocity is given on every side, so the pressure is known up to a constant: the run
returns it with zero mean and says so. The two upper corners belong to the walls at rest.

## What to expect

The probes `vertical` and `horizontal` give the velocity on the two centre lines, to
compare with the tables of Ghia, Ghia and Shin (1982,
<https://doi.org/10.1016/0021-9991(82)90058-4>), a finite difference solution on a 129 x 129
grid:

| Velocity / lid velocity, Re = 100 | Ghia et al. | Omphys |
| --- | --- | --- |
| `u` at the centre | -0.20581 | -0.20914 |
| `u` at y = 2.813 mm | -0.15662 | -0.15767 |
| `v` at x = 2.344 mm | 0.17527 | 0.17956 |
| `v` at x = 8.047 mm | -0.24533 | -0.25355 |

`volumetric_flow` is zero on every side to round-off. For Re = 400:

```bash
omphys run examples/flow/lid_driven_cavity/model.yaml --set viscosity="0.25 mPa*s"
```

The test `modules/flow/tests/integration/test_flow_cavity.py` compares the 30 interior
points of the tables at both Reynolds numbers.
