# Two laminar flows in three dimensions

- **Reference:** published values, and NGSolve 6.2.2608 with Netgen 6.2.2608, both open source
  (LGPL-2.1-only); citations below. Everything in this case is public.
- **Question:** does `laminar_flow` give the forces on a body in 3D, and with `heat_transfer` the
  heat carried by natural convection, of an independent program? And is the 0.09 % that
  [`heated_cube`](../heated_cube/README.md) could not explain an error of Omphys?

## Problem

[`flows.py`](flows.py) holds the data, read by both programs, and writes the models.

**Cylinder in a square duct, Re 20** ([`duct.yaml`](duct.yaml)): case 3D-1Z of Schäfer and Turek. A
duct of 0.41 m × 0.41 m and 2.5 m, a cylinder of 0.1 m across it, viscosity 10⁻³ Pa s, density
1 kg/m³, inlet $16 U_m y z (H-y)(H-z)/H^4$ with $U_m$ = 0.45 m/s, outlet $(-p + \mu\nabla u)\,n = 0$.
Half of the duct is solved, up to the plane $z = H/2$. Compared: drag and lift coefficients
$2F/(\rho \bar U^2 D H)$, $\bar U$ = 0.2 m/s; the pressure difference between the front and the back of
the cylinder in that plane; the velocity at four points.

**Heated cube, Ra 10³, 10⁴, 10⁵** ([`cube.yaml`](cube.yaml)): air (Prandtl number 0.71, Boussinesq) in
a cube warm on one side and cold on the opposite one, the others insulated, as in
[`heated_cube`](../heated_cube/README.md). Compared: the Nusselt number, the largest velocities on the
two centre lines, the temperature at three points. It was preferred to a flow heated in a duct because
it has published values, it couples both ways, and it had a question open.

## Published values, and where they were read

| | Value | Read in |
| --- | --- | --- |
| Drag, lift | 6.18533, 0.009401 (M. Braack and T. Richter, *Computers & Fluids* 35 (2006) 372–392) | **Second hand:** the [FeatFlow page](https://wwwold.mathematik.tu-dortmund.de/~featflow/en/benchmarks/cfdbenchmarking/flow/dfg_flow3d/dfg_flow3d_results.html) and [arXiv:1609.05423](https://arxiv.org/abs/1609.05423), table 2 |
| Pressure difference | 0.1710 Pa (the same paper) | **Second hand:** [arXiv:1301.3958](https://arxiv.org/abs/1301.3958), table 5 |
| Drag, lift, finest of four meshes | 6.18465, 0.009397 (FeatFlow, 90 million unknowns) | The FeatFlow page, their own |
| Intervals of 1996 | 6.05 to 6.25; 0.008 to 0.010; 0.165 to 0.175 (M. Schäfer and S. Turek, [doi](https://doi.org/10.1007/978-3-322-89849-4_39)) | **Second hand:** arXiv:1609.05423, table 2 |
| Nusselt number: whole side; its middle line | 1.070, 2.054, 4.335; 1.087, 2.251, 4.610 (D. C. Lo, D. L. Young and K. Murugesan, 2005, [doi](https://doi.org/10.1080/10407790591009251)) | The paper, tables 1 to 3 |
| The same | 1.070, 2.0542, 4.3370; 1.0873, 2.2505, 4.6127 (E. Tric, G. Labrosse and M. Betrouni, 2000, [doi](https://doi.org/10.1016/S0017-9310(00)00037-5)) | **Second hand:** the paper of Lo and others |

## Result

Measured on 2026-12-30: difference from the finest NGSolve run, relative (a component of the velocity,
relative to the speed at the point). The largest over the points where there are several.

**Cylinder in a square duct.** The columns of Omphys give the size of the cells at the cylinder.

| | NGSolve | Published | NGSolve, order 4 | Omphys 20 mm | 14 mm | 10 mm | 7 mm |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Unknowns | 115 956 | | 59 598 | 23 665 | 57 111 | 133 904 | 341 440 |
| Drag | 6.18553 | −3.2e-5 | +1.1e-4 | −6.0e-4 | −3.2e-4 | +5.4e-5 | −2.7e-5 |
| Lift | 0.009390 | +1.2e-3 | −1.3e-2 | −1.8 | +1.1e-1 | −2.8e-3 | +2.7e-2 |
| Pressure difference (Pa) | 0.171011 | −6.4e-5 | −7.1e-3 | +7.0e-2 | −9.7e-3 | +1.5e-2 | −8.5e-3 |
| Velocity at four points | | | 6.8e-3 | 4.1e-2 | 1.6e-2 | 3.4e-3 | 8.3e-4 |

- **No discrepancy.** Drag and velocity converge to the same values.
- **The lift is 1/660 of the drag**, so a coarse mesh does not give it, not even its sign at 20 mm. At 7 mm its
  2.7 % is 4e-5 of the drag.
- **The pressure difference does not fall at every step.** It is read at two points of the wall, where P1 follows the
  cell that is there. With 5 mm at the cylinder alone, and the cells of the 14 mm mesh elsewhere, it is −2.6e-3: it
  depends on the cells at the wall and falls with them, about as their square. That mesh is no better in the
  drag (+1.0e-3) nor in the lift (−0.20).
- Meshes of 14 mm and finer use `linear_solver: iterative` (ADR 0077): 43 to 52 iterations for each linear system; the
  finest took 2.0 GB and 36 minutes on a busy machine.

**Heated cube.** The columns give the cells per side inside and at the warm and cold sides.

| Ra 10³ | NGSolve | Published | Omphys 4:6 | 6:8 | 8:12 | 10:16 |
| --- | --- | --- | --- | --- | --- | --- |
| Unknowns | 121 741 | | 3 809 | 7 698 | 16 920 | 32 519 |
| Nusselt number | 1.07109 | −1.0e-3 | −2.4e-3 | −8.9e-4 | −3.0e-4 | −1.2e-4 |
| Largest velocities | 3.5328, 3.5405 | | −1.0e-2 | −1.9e-3 | +4.4e-3 | −2.0e-3 |
| Temperature at three points | | | 2.6e-3 | 7.4e-4 | 2.2e-4 | 1.7e-4 |

| Ra 10⁴ | NGSolve | Published | Omphys 4:6 | 6:8 | 8:12 | 10:16 |
| --- | --- | --- | --- | --- | --- | --- |
| Unknowns | 121 741 | | 3 809 | 7 698 | 16 920 | 32 519 |
| Nusselt number | 2.05511 | −5.4e-4 | −2.8e-2 | −1.0e-2 | −2.5e-3 | −1.0e-3 |
| Largest velocities | 16.695, 18.629 | | +3.5e-2 | −1.3e-3 | +5.3e-3 | +1.3e-3 |
| Temperature at three points | | | 3.7e-2 | 1.5e-2 | 4.4e-3 | 5.3e-4 |

| Ra 10⁵ | NGSolve | Published | Omphys 6:12 | 8:16 | 8:24 | 10:30 |
| --- | --- | --- | --- | --- | --- | --- |
| Unknowns | 121 741 | | 13 023 | 25 655 | 47 351 | 81 667 |
| Nusselt number | 4.33689 | −4.4e-4 | −2.5e-2 | −6.7e-3 | −3.3e-3 | −1.4e-3 |
| Largest velocities | 37.668, 65.403 | | +2.3e-2 | −8.9e-3 | −6.0e-3 | +2.8e-3 |
| Temperature at three points | | | 2.3e-2 | 4.5e-3 | 4.2e-3 | 1.7e-3 |

- **No discrepancy.** The Nusselt number approaches NGSolve's from below at the three Rayleigh numbers.
- **The 0.09 % at Ra 10³ is in the published value, not in Omphys.** Two programs that share neither the elements, nor
  the meshes, nor the way to the heat flow give 1.0711, not 1.070, and NGSolve's last two runs differ by 5e-7. Why the
  published value is lower was not found.
- The values of Tric and others, read at second hand, are 0.10 % and 0.04 % below NGSolve's at Ra 10³ and 10⁴ and
  0.003 % above it at 10⁵.
- The flow is solved together with the temperature, so by the direct solver: `iterative` takes a flow on its own only.
  The finest mesh took 1.6 GB.

## What this does not show

- **Both programs solve the same equations.** Nothing here is measured: not that the flow of a real
  duct is steady, nor that Boussinesq's approximation holds.
- Only low Reynolds numbers, smooth obstacles and steady flows. The unsteady 3D case of the same
  benchmark was not tried.
- Where the cylinder meets the wall each program shares the force between the two in its own way; the part in doubt
  shrinks with the cells.

## Open reference: NGSolve (ADR 0054)

**NGSolve** 6.2.2608: J. Schöberl, "C++11 Implementation of Finite Elements in NGSolve",
ASC Report 30/2014, Institute for Analysis and Scientific Computing, Vienna University of
Technology, 2014 (no DOI). Its mesher **Netgen**: J. Schöberl, "NETGEN An advancing front
2D/3D-mesh generator based on abstract rules", *Computing and Visualization in Science* 1,
41–52, 1997, [DOI 10.1007/s007910050004](https://doi.org/10.1007/s007910050004).

[`solve_ngsolve.py`](reference_open/solve_ngsolve.py) writes the equations again and shares only the
data. It uses 72 to 234 hexahedra graded towards the walls, velocity and temperature of order 3 to 6
and pressure of one order less, the circle to the order of the elements, and solves flow and
temperature together by Newton's method. Omphys uses tetrahedra with velocity P2, pressure P1 and
temperature P2, and stabilises the heat it carries (its default). Checks inside NGSolve, finest runs:
the flow that leaves the duct is that which enters to 1e-9; the drag integrated from the stress over the surface is
within 4e-4 of that from the balance of the equations, the lift within 4e-4; the heat that enters the cube is the
heat that leaves it to 1e-14.

Every value is in [`reference_open/comparison_open.md`](reference_open/comparison_open.md).

## Regenerate

```bash
# NGSolve (any machine with uv; 50 minutes on a busy machine; or name the runs, such as duct/p4_l1)
uv run --only-group reference-ngsolve python \
    benchmarks/validation/flow_3d_open_reference/reference_open/solve_ngsolve.py
# Omphys, in the FEM environment (about 100 minutes on a busy machine, 34 of them duct_h7; or name the runs)
bash benchmarks/validation/flow_3d_open_reference/run_variants.sh
uv run --only-group reference-ngsolve python \
    benchmarks/validation/flow_3d_open_reference/reference_open/compare.py --from-runs
```

`modules/flow/tests/integration/test_flow_3d_open_reference.py` runs the coarsest mesh of the duct
and of the cube at Ra 10⁴ in the continuous integration, on one and two processes. The weekly workflow
`open-reference.yml` solves the first NGSolve run of the four cases again
(`open_reference_check.py --tool ngsolve`). The finer runs are made by hand.
