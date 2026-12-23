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
([doi](https://doi.org/10.1007/978-3-322-89849-4_39)), not consulted.

Coefficients: $C = 2 F / (\rho U^2 L)$ with the force per metre on the cylinder;
Strouhal number $L f / U$ with the frequency $f$ of the lift.

```bash
omphys run model.yaml --output results
python compare.py results/shedding_step2_flow_boundaries.csv
```

The flow starts from rest with the whole inlet at once: steps of 0.01 s to 4 s, then of
0.005 s to 8 s. The numbers are averages over the last 2 s.

RESULTS
