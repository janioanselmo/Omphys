# Vortex shedding behind a cylinder (DFG case 2D-2, Re 100)

Laminar flow in a channel past a cylinder slightly off its axis: at Re 100 the wake sheds
vortices, and the drag and the lift oscillate. It checks the transient flow of
`omphys-flow` ([theory](../../../docs/theory/laminar-flow.md#transient-steps)): BDF2, the
forces from the residual, and curved cells.

**Definition** (channel of 2.2 m x 0.41 m, cylinder of diameter $L$ = 0.1 m centred at
(0.2 m, 0.2 m), density 1 kg/m³, viscosity 10⁻³ Pa·s, parabolic inlet of mean velocity
$U$ = 1 m/s, no slip on the walls, free outflow) and **reference values**:
FeatFlow, TU Dortmund,
[DFG benchmark 2D-2](https://wwwold.mathematik.tu-dortmund.de/~featflow/en/benchmarks/cfdbenchmarking/flow/dfg_benchmark2_re100.html),
consulted on 23/12/2026, finest level (6) with steps of 1/200 s. The case comes from
M. Schäfer and S. Turek, *Benchmark computations of laminar flow around a cylinder*, 1996
([doi](https://doi.org/10.1007/978-3-322-89849-4_39)). The paper itself was not consulted:
its intervals are those that M. Balmus *et al.* quote from it in Table 3 of
[arXiv:1902.06168](https://arxiv.org/abs/1902.06168).

Coefficients: $C = 2 F / (\rho U^2 L)$ with the force per metre on the cylinder;
Strouhal number $L f / U$ with the frequency $f$ of the lift.

```bash
omphys run model.yaml --output results
python compare.py results/shedding_step2_flow_boundaries.csv
```

The flow starts from rest with the whole inlet at once: steps of 0.01 s to 4 s, then of
0.005 s to 8 s. The numbers are averages over the last 2 s.

Measured on 23/12/2026, in one process: 3282 cells with curved sides (6 mm at the
cylinder), 30 598 unknowns, 1200 steps in 45 min on a shared machine.

| Quantity | Omphys | FeatFlow | Difference | Interval of the 1996 paper | Inside |
| --- | --- | --- | --- | --- | --- |
| Largest drag coefficient | 3.2196 | 3.2200 | -0.01 % | 3.22 to 3.24 | **no**, 0.0004 below |
| Smallest drag coefficient | 3.1583 | 3.1569 | +0.04 % | | |
| Largest lift coefficient | 0.975 | 0.986 | -1.1 % | 0.99 to 1.01 | **no**, 1.5 % below |
| Smallest lift coefficient | -1.007 | -1.021 | -1.3 % | | |
| Strouhal number | 0.3004 | 0.3019 | -0.5 % | 0.295 to 0.305 | yes |
| Pressure difference, front to back (Pa) | 2.466 | | | 2.46 to 2.50 | yes |

The pressure difference is taken half a period after the largest lift. The largest lift of
FeatFlow's finest level is below the interval too. The flow is periodic by then: the last
five minima of the lift agree to 0.0003. Whether the mesh or the time step causes the lower
lift was not studied. No test runs this case: it is too long for the CI.
