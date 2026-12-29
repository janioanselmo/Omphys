# Flow past a cylinder in a channel (DFG cases 2D-1 and 2D-2)

Laminar flow in a channel past a cylinder slightly off its axis. At Re 20 (case 2D-1) it is
steady, with a small bubble of recirculation behind the cylinder. At Re 100 (case 2D-2) the wake
sheds vortices, and the drag and the lift oscillate. The two check `omphys-flow`
([theory](../../../docs/theory/laminar-flow.md#transient-steps)): the forces from the residual,
curved cells, and BDF2 in time.

**Definition:** channel of 2.2 m x 0.41 m, cylinder of diameter $L$ = 0.1 m centred at
(0.2 m, 0.2 m), density 1 kg/m³, viscosity 10⁻³ Pa·s, parabolic inlet of mean velocity
$U$ = 0.2 m/s (2D-1) or 1 m/s (2D-2), no slip on the walls, free outflow.
Coefficients: $C = 2 F / (\rho U^2 L)$ with the force per metre on the cylinder; Strouhal number
$L f / U$ with the frequency $f$ of the lift; the pressure difference is between the front
(0.15 m, 0.2 m) and the back (0.25 m, 0.2 m), in 2D-2 half a period after the largest lift.

## Sources

All opened on 29/12/2026.

- **Intervals:** M. Schäfer and S. Turek, *Benchmark computations of laminar flow around a
  cylinder*, 1996 ([doi](https://doi.org/10.1007/978-3-322-89849-4_39)), tables 3 (2D-1) and 4
  (2D-2), read in the [authors' preprint](https://www2.karlin.mff.cuni.cz/~hron/NMMO403/dfg_benchmark_results.pdf).
- **Converged values:** FeatFlow, TU Dortmund, pages
  [2D-1](https://wwwold.mathematik.tu-dortmund.de/~featflow/en/benchmarks/cfdbenchmarking/flow/dfg_benchmark1_re20.html)
  and
  [2D-2](https://wwwold.mathematik.tu-dortmund.de/~featflow/en/benchmarks/cfdbenchmarking/flow/dfg_benchmark2_re100.html).
  For 2D-2 they are measured, with the `measure` of [`compare.py`](compare.py), in the series of
  24/11/2014 that the page calls of higher quality than its older table (level 6, steps of
  1/1600 s). Level 5 gives the same to 0.04 %.

**The interval of the largest lift, 0.99 to 1.01, leaves out the converged value, 0.9866.** The
paper drew its intervals from the results of its participants, and one of its finest
(240 000 unknowns, table 4) has 0.9862. So a solver that converges ends just below that interval:
here the agreement to look for is with the converged value.

## Steady flow, Re 20

```bash
omphys run steady.yaml --output results
python run_study.py steady --near 12 6 4 3
python run_study.py steady --near 6 4 --degree 3
```

`near` is the cell size at the cylinder; the cells of the wake are 3 times as large, the others
6.7 times. P2 and P3 are the degrees of the velocity.

| Elements | `near` (mm) | Unknowns | Drag | Lift | Recirculation length (m) | Pressure difference (Pa) |
| --- | --- | --- | --- | --- | --- | --- |
| P2 | 12 | 4 158 | 5.57728 | **0.01499** | 0.08438 | **0.11528** |
| P2 | 6 | 15 326 | 5.57943 | **0.01024** | 0.08457 | **0.11687** |
| P2 | 4 | 33 845 | 5.57948 | 0.01065 | 0.08458 | 0.11721 |
| P2 | 3 | 59 143 | 5.57951 | 0.01062 | 0.08457 | 0.11735 |
| P3 | 6 | 37 016 | 5.57954 | 0.01062 | 0.08458 | 0.11751 |
| P3 | 4 | 82 063 | 5.57954 | 0.01062 | 0.08458 | 0.11752 |
| FeatFlow | | | 5.57954 | 0.01062 | | 0.11752 |
| Interval of 1996 | | | 5.57 to 5.59 | 0.0104 to 0.0110 | 0.0842 to 0.0852 | 0.1172 to 0.1176 |

In bold, outside the interval: the lift and the pressure difference on the two coarser meshes. The
lift is 500 times smaller than the drag, and the pressure is read at two points where it varies
fast. Both go inside as the mesh is refined. The finest P3 mesh has all the digits shown of the
converged values. `modules/flow/tests/integration/test_flow_cylinder.py` runs the P2 mesh of 3 mm
in the continuous integration.

## Vortex shedding, Re 100

```bash
omphys run model.yaml --output results
python compare.py results/shedding_step2_flow_boundaries.csv
python run_study.py shedding --march 0.01:5 0.005:7 0.005:9 --near 6
```

The flow starts from rest with the whole inlet at once, takes BDF2 steps of 10 ms to 5 s and then
those of the table. **It settles slowly:** the largest lift gets about 44 % closer to its final
value at each period, and at 7 s the mean of the last three periods is still 0.003 too low. The runs of the table go to
9 s (10.5 s with 1.25 ms); by then the last largest lift differs from the one before it by less
than 0.0001. The numbers are means over the last three periods.

| Elements | `near` (mm) | Step (ms) | Largest drag | Smallest drag | Largest lift | Smallest lift | Strouhal number | Pressure difference (Pa) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| P2 | 12 | 5 | **3.0995** | 3.0625 | **0.7571** | -0.8211 | **0.2938** | **2.372** |
| P2 | 6 | 5 | **3.2196** | 3.1582 | **0.9748** | -1.0069 | 0.3004 | 2.466 |
| P2 | 6 | 2.5 | 3.2202 | 3.1589 | **0.9776** | -1.0096 | 0.3012 | 2.466 |
| P2 | 4 | 5 | 3.2256 | 3.1631 | **0.9821** | -1.0167 | 0.3008 | 2.477 |
| P3 | 6 | 10 | 3.2200 | 3.1591 | **0.9603** | -0.9949 | 0.2979 | 2.479 |
| P3 | 6 | 5 | 3.2267 | 3.1640 | **0.9836** | -1.0182 | 0.3008 | 2.483 |
| P3 | 6 | 2.5 | 3.2273 | 3.1647 | **0.9861** | -1.0207 | 0.3016 | 2.484 |
| P3 | 6 | 1.25 | 3.2274 | 3.1649 | **0.9866** | -1.0212 | 0.3018 | 2.484 |
| FeatFlow | | 0.625 | 3.2273 | 3.1647 | **0.9866** | -1.0213 | 0.3018 | 2.485 |
| Interval of 1996 | | | 3.22 to 3.24 | | 0.99 to 1.01 | | 0.295 to 0.305 | 2.46 to 2.50 |

In bold, outside the interval; the largest lift of the converged reference is too ([Sources](#sources)).

- **Time step** (P3): from 10 to 5, 2.5 and 1.25 ms the largest lift changes by 0.0233, 0.0025 and
  0.0005, the Strouhal number by 0.0029, 0.0008 and 0.0002. BDF2 damps an oscillation with an error of third
  order in the step and slows it with one of second order, and the first two halvings follow
  that. At 1.25 ms the largest lift is 0.98655, 0.003 % below the reference, the Strouhal number
  0.03 % below, the drag 0.005 % above and the pressure difference 0.05 % below.
- **Mesh** (steps of 5 ms): 12, 6 and 4 mm with P2 give a largest lift of 0.757, 0.975 and 0.982;
  6 mm with P3, 0.984.
- **What was wrong before.** Up to 1.5.0 this page had 0.975, 1.1 % below the reference, with an
  unknown cause. Most of it is the mesh of `model.yaml` (P2, 6 mm): smaller steps bring it to 0.978
  only.

`model.yaml` keeps that mesh and its steps of 5 ms, for a run that ends soon. For the converged
values, use P3 or cells of 4 mm and steps of 2.5 ms. No test runs this case: it is too long for the
continuous integration. `run_study.py` puts the fields back between two runs, which the program
itself cannot do; `run_study.py check` compares a run in two pieces with a whole one (the same to
2e-9).
