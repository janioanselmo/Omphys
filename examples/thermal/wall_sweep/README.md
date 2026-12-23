# Wall swept over conductivity and thickness

The [steel wall](../steel_wall/README.md) as a parametric sweep (ADR 0031): a plane
wall held at 200 °C on one face and cooled by air at 20 °C on the other, solved for
three conductivities and four thicknesses, 12 steady runs. The thickness is a
parameter of the geometry (`size: [$L]`), of the mesh (`max_size: $(L/10)`) and of
the probe on the cooled face (`point: [$L]`), so each point is meshed again.

```bash
omphys validate examples/thermal/wall_sweep/model.yaml   # ... sweep: 12 point(s): k (3 values) x L (4 values), product
omphys sweep examples/thermal/wall_sweep/model.yaml      # results/wall_sweep/point_000 ... point_011, sweep.csv
omphys run examples/thermal/wall_sweep/model.yaml --set 'L=12 cm'   # one point by hand
```

## Data

| Quantity | Symbol | Values |
| --- | --- | --- |
| Thermal conductivity | k | 14.9, 50, 237 W/(m·K) (stainless steel, carbon steel, aluminium) |
| Thickness | L | 5, 10, 15, 20 cm |
| Hot face temperature | T_hot | 200 °C |
| Heat transfer coefficient | h | 50 W/(m²·K) |
| Air temperature | T_air | 20 °C |

## Analytical solution

As in the steel wall, the conduction and convection resistances are in series:

```text
q = (T_hot - T_air) / (L/k + 1/h)
T(L) = T_air + q / h
```

## Results

`sweep.csv` (columns shortened; SI units), measured on 2026-12-09 (12 points in 3.7 s,
one process):

| k [W/(m·K)] | L [m] | T(L) [K] | q [W/m²] | q analytical [W/m²] |
| --- | --- | --- | --- | --- |
| 14.9 | 0.05 | 447.288 | 7706.90 | 7706.90 |
| 14.9 | 0.10 | 427.924 | 6738.69 | 6738.69 |
| 14.9 | 0.15 | 412.882 | 5986.61 | 5986.61 |
| 14.9 | 0.20 | 400.861 | 5385.54 | 5385.54 |
| 50 | 0.05 | 464.579 | 8571.43 | 8571.43 |
| 50 | 0.20 | 443.150 | 7500.00 | 7500.00 |
| 237 | 0.05 | 471.271 | 8906.05 | 8906.05 |
| 237 | 0.20 | 465.863 | 8635.63 | 8635.63 |

(the other four rows likewise). Linear elements reproduce the linear field exactly,
so every point agrees with the closed form to round-off (largest relative difference
4e-12, in the heat flow through the hot face of the aluminium wall);
`modules/heat/tests/integration/test_heat_sweep.py` checks it at every point.
Running `omphys sweep` again solves nothing: every point is already finished.

`uq.yaml` asks which matters most when the conductivity and the film coefficient are uncertain
(256 runs, Sobol indices; needs `pip install "omphys[uq]"`):
`omphys uq examples/thermal/wall_sweep/uq.yaml`. See
[Run a sensitivity study](../../../docs/how-to/run-a-sensitivity-study.md).
