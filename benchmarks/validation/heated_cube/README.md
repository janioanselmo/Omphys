# Heated cube: a flow coupled with the temperature in three dimensions

- **Reference:** D. C. Lo, D. L. Young and K. Murugesan, "GDQ method for natural convection in a
  cubic cavity using velocity-vorticity formulation", *Numerical Heat Transfer, Part B* 48 (2005)
  363-386 ([doi](https://doi.org/10.1080/10407790591009251)), tables 2 and 3, their own column
  (25³ points). The paper was read in the
  [repository of the National Taiwan University](https://scholars.lib.ntu.edu.tw/bitstream/123456789/168854/1/2.pdf)
  on 27/12/2026.
- **Question:** does the coupled group of ADR 0033 give the published heat flow in 3D, and what do
  the two coupling strategies cost there?

## Problem

Air (Prandtl number 0.71, Boussinesq) in a cube of side $L$: one vertical side at $T_h$, the
opposite one at $T_c$, the other four insulated, every wall at rest. Lengths by $L$, velocities by
$\alpha/L$, times by $L^2/\alpha$. The Nusselt number is the heat flow through an isothermal side
over that of conduction, $k L (T_h - T_c)$. `model.yaml` solves half of the cube, up to the
symmetry plane between the insulated vertical sides; velocity P2, pressure P1, temperature P2.

```bash
python run_study.py                                                          # Ra 1e3 and 1e4
python run_study.py --rayleigh 1e5 --meshes 8:16 8:24 10:30
python run_study.py --transient --rayleigh 1e4 --meshes 6:8                  # from rest
python run_study.py --strategies iterative --rayleigh 1e5 --meshes 14:36     # ADR 0080
```

It runs by hand, not in the CI. A mesh `10:16` has cells of $L/10$ inside and $L/16$ at the
isothermal sides.

## Result

Measured on 27/12/2026 in one process, on a machine shared with other work (the times are
indicative; the memory is the largest of the process). Both strategies give the same digits
wherever both ran.

| Ra | Mesh | Unknowns | Nusselt number | Reference | Difference | Segregated | Monolithic |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 10³ | 6:8 | 7 698 | 1.0701 | 1.070 | +0.01 % | 8 sweeps, 24 s, 0.3 GB | 5 iterations, 17 s, 0.3 GB |
| 10³ | 8:12 | 17 064 | 1.0708 | 1.070 | +0.07 % | 8 sweeps, 50 s, 0.3 GB | 5 iterations, 23 s, 0.4 GB |
| 10³ | 10:16 | 32 519 | 1.0710 | 1.070 | +0.09 % | 8 sweeps, 85 s, 0.5 GB | 5 iterations, 50 s, 0.7 GB |
| 10⁴ | 6:8 | 7 698 | 2.0343 | 2.054 | -0.96 % | 14 sweeps, 37 s, 0.3 GB | 8 iterations, 33 s, 0.3 GB |
| 10⁴ | 8:12 | 17 064 | 2.0503 | 2.054 | -0.18 % | 14 sweeps, 91 s, 0.3 GB | 9 iterations, 56 s, 0.4 GB |
| 10⁴ | 10:16 | 32 519 | 2.0530 | 2.054 | -0.05 % | 14 sweeps, 232 s, 0.5 GB | 9 iterations, 97 s, 0.7 GB |
| 10⁵ | 8:16 | 25 655 | 4.3078 | 4.335 | -0.63 % | 53 sweeps, 484 s, 0.4 GB | 9 iterations, 119 s, 0.5 GB |
| 10⁵ | 8:24 | 48 143 | 4.3251 | 4.335 | -0.23 % | not run | 11 iterations, 156 s, 0.9 GB |
| 10⁵ | 10:30 | 82 392 | 4.3305 | 4.335 | -0.10 % | not run | 12 iterations, 351 s, 1.5 GB |

**At 10³ the difference does not vanish with the mesh.** Velocity and temperature of third degree
give 1.0710 as well, on the half (cells of $L/6$) and on the whole cube ($L/5$), so 1.071 is the
solution of these equations here, and the reference is 0.1 % below it. NGSolve gives 1.07109
on meshes and elements of its own ([`flow_3d_open_reference`](../flow_3d_open_reference/README.md),
2026-12-30), so the difference is in the published value; why was not found. The
other published values that the paper lists for this case go from 1.070 to 1.085.

The heat that enters and the heat that leaves differ by 0.09 % (6:8) and by 0.003 % (10:16) at 10⁴:
with a temperature of the degree of the velocity the balance closes only to the discretisation
error, as the run notes.

**Largest velocities** on the two centre lines of the symmetry plane, finest mesh, against F.
Hajabdollahi and K. N. Premnath, table 1 of [arXiv:1710.04751](https://arxiv.org/abs/1710.04751)
(their lattice Boltzmann column, 91³ points), times $\sqrt{Ra\,Pr}$ for the units of this page. That
method gives velocities up to 2.4 % from the finite differences it compares with.

| Ra | Horizontal | Paper | Difference | Vertical | Paper | Difference |
| --- | --- | --- | --- | --- | --- | --- |
| 10³ | 3.530 | 3.485 | +1.3 % | 3.533 | 3.485 | +1.4 % |
| 10⁴ | 16.72 | 16.56 | +1.0 % | 18.61 | 18.81 | -1.0 % |
| 10⁵ | 37.88 | 38.40 | -1.4 % | 65.59 | 65.20 | +0.6 % |

## Without a factorisation

`coupling_strategy: monolithic` with `solver: {linear_solver: iterative}` (ADR 0080), 30/12/2026, one
process, on a machine shared with other work. Both solvers give the same ten digits wherever both ran.

| Ra | Mesh | Unknowns | Nusselt number | Reference | Direct | Iterative | Iterations per system (most) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 10⁴ | 10:16 | 32 519 | 2.0530 | 2.054 (-0.05 %) | 113 s, 0.67 GB | 160 s, 0.38 GB | 34 (40) |
| 10⁴ | 14:22 | 75 189 | 2.0545 | 2.054 (+0.02 %) | 466 s, 1.56 GB | 223 s, 0.59 GB | 34 (40) |
| 10⁵ | 8:16 | 25 655 | 4.3078 | 4.335 (-0.63 %) | 66 s, 0.53 GB | 150 s, 0.36 GB | 61 (82) |
| 10⁵ | 10:30 | 82 392 | 4.3305 | 4.335 (-0.10 %) | 400 s, 1.51 GB | 541 s, 0.66 GB | 56 (71) |
| 10⁵ | 14:36 | 152 247 | 4.3345 | 4.335 (-0.01 %) | does not fit in 6 GB | 909 s, 1.04 GB | 57 (72) |
| 10⁵ | 18:44 | 273 666 | 4.3359 | 4.335 (+0.02 %) | not run | 2696 s, 1.71 GB | 57 (72) |

At 10⁶ on the mesh 10:30 the iterative solver gives up in the steady step, with a message and no
result; the direct one gives 8.581, 1.0 % below the reference (620 s, 1.51 GB).

## From rest

The same cube at 10⁴ on the mesh 6:8, from rest at the mean temperature: BDF2, 15 steps of 0.02 to
0.3 $L^2/\alpha$. There is no published value; the two strategies are compared with each other and the
end with the stationary solution of the same mesh.

| Time ($L^2/\alpha$) | Nusselt number of the cold side, both strategies |
| --- | --- |
| 0.1 | 1.972786 |
| 0.2 | 2.031960 |
| 0.3 | 2.036684 |
| stationary | 2.0361 |

149 sweeps in 356 s for the segregated loop, 53 Newton iterations in 147 s for the monolithic
group; 0.3 GB each. With the iterative solver (30/12/2026) the group gives the same digits: 59
iterations of Newton's method in 168 s, with 19 linear iterations each on average.
