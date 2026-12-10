# Fin swept over the heat transfer coefficient

A straight aluminium fin, 100 mm long and 2 mm thick, with its base at 100 °C
in air at 20 °C, solved for five heat transfer coefficients with
`omphys sweep` (ADR 0031). The model is a 2D section of a long fin, per metre
of depth; the convection acts on both faces and on the tip.

```bash
omphys validate examples/thermal/fin_sweep/model.yaml   # ... sweep: 5 point(s): h (5 values), product
omphys sweep examples/thermal/fin_sweep/model.yaml      # results/fin_sweep/point_000 ... point_004, sweep.csv
omphys run examples/thermal/fin_sweep/model.yaml --set 'h=30 W/(m^2*K)'   # one point by hand
```

The tutorial [A parametric sweep](../../../docs/tutorials/parametric-sweep.md)
builds this model and reads `sweep.csv`.

## Data

| Quantity | Symbol | Values |
| --- | --- | --- |
| Thermal conductivity | k | 200 W/(m·K) |
| Length, thickness | L, d | 100 mm, 2 mm |
| Base temperature | T_base | 100 °C |
| Air temperature | T_air | 20 °C |
| Heat transfer coefficient | h | 5, 10, 25, 50, 100 W/(m²·K) |

## Fin formula

With θ = T − T_air, m = sqrt(h P / (k A)) = sqrt(2h / (k d)) (perimeter 2 and
section d per metre of depth) and a convective tip (Incropera, *Fundamentals of
Heat and Mass Transfer*, table 3.4, case A):

```text
θ(L) / θ_b = 1 / (cosh(mL) + h/(m k) sinh(mL))
q_base     = k d m θ_b (sinh(mL) + h/(m k) cosh(mL)) / (cosh(mL) + h/(m k) sinh(mL))
```

## Results

`sweep.csv`, measured on 2026-12-09 (5 points, one process); the heat flow
through the base is negative in the file (it enters the fin):

| h [W/(m²·K)] | mL | T(L) [K] | formula [K] | q_base [W/m] | formula [W/m] |
| --- | --- | --- | --- | --- | --- |
| 5 | 0.500 | 363.9323 | 363.9320 | 74.566 | 74.566 |
| 10 | 0.707 | 356.3410 | 356.3402 | 138.770 | 138.772 |
| 25 | 1.118 | 339.9861 | 339.9843 | 290.055 | 290.063 |
| 50 | 1.581 | 324.2825 | 324.2795 | 466.077 | 466.099 |
| 100 | 2.236 | 309.6999 | 309.6957 | 700.023 | 700.079 |

The formula is one-dimensional: it ignores the temperature drop across the
thickness, small here (Biot number h d / (2k) from 2.5e-5 to 5e-4). The two
agree within 4.2 mK at the tip and 8e-5 in the heat flow;
`modules/heat/tests/integration/test_heat_fin_example.py` checks every point.
