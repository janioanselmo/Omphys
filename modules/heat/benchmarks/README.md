# Heat module benchmarks

The cases `omphys bench heat` runs are declared in the package,
[`src/omphys_heat/benchmarks/benchmarks.yaml`](../src/omphys_heat/benchmarks/benchmarks.yaml)
(ADR 0047), with their model files next to it:

| Case | Type | Expected | Quick |
| --- | --- | --- | --- |
| `steel_wall` | 3D steady conduction, fixed temperature and convection, P1 | 1D linear solution, exact for P1: face temperature, both face flows, line maximum (round-off tolerances) | yes |
| `heated_slab` | 2D steady conduction with a uniform source, P2 | 1D parabola, exact for P2: two points, both end flows (round-off tolerances) | yes |

The convergence studies of the weak forms (MMS: P1 L2 rate 2, P2 rate 3, Euler and
Crank-Nicolson in time, radiation) are integration tests in
[`tests/integration/test_heat_mms.py`](../tests/integration/test_heat_mms.py) and the files
beside it; they become `convergence` cases once the heat formulation offers a manufactured
right-hand side (ADR 0026, item 5). Cross-comparisons with an independent reference solution are in the repository's
`benchmarks/validation/` (`omphys bench --file benchmarks/validation/benchmarks.yaml`).
