# Heat module benchmarks (phase 1)

| Case | Type | Expected |
| --- | --- | --- |
| `mms_2d_p1`, `mms_3d_p1` | Manufactured solution | L2 error rate ≈ 2, H1 ≈ 1 |
| `mms_2d_p2` | Manufactured solution | L2 error rate ≈ 3, H1 ≈ 2 |
| `slab_steady` | 1D steady conduction, Dirichlet and Robin ends | Analytical linear profile |
| `semi_infinite_transient` | 1D transient, step surface temperature | Error-function solution |
