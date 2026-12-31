# A boiled egg

An egg goes from the fridge into boiling water. How long until the middle of the yolk sets?

```bash
omphys run examples/thermal/boiled_egg/model.yaml   # results in results/boiled_egg/
```

## Data

| Quantity | Symbol | Value |
| --- | --- | --- |
| The egg, as a ball | R | 22.5 mm |
| It starts at | T_egg | 5 °C |
| Water | T_water | 100 °C |
| White and yolk, as one material (illustrative, close to water) | k, ρ, c | 0.45 W/(m·K), 1040 kg/m³, 3500 J/(kg·K) |

The model is axisymmetric: half of the section through the middle. The shell is taken at the temperature of the water
from the start, and the heat that the white takes to set is left out.

## By hand

The middle of a ball whose surface goes from T_egg to T_water has the exact solution

```text
T = T_water + 2 (T_egg − T_water) · Σ (−1)ⁿ⁺¹ exp(−n² π² α t / R²),     α = k/(ρ c),   n = 1, 2, 3...
```

| Time | By hand, middle | Omphys, middle | Omphys, 16 mm from the middle |
| --- | --- | --- | --- |
| 5 min | 18.05 °C | 18.05 °C | 65.2 °C |
| 10 min | 55.84 °C | 55.84 °C | 84.1 °C |
| 12 min | 66.68 °C | 66.68 °C | 88.1 °C |
| 15 min | 78.32 °C | 78.32 °C | 92.3 °C |

The yolk sets at about 70 °C. So the middle is still runny after 10 minutes and set after 13, while the outside of the
yolk, 16 mm from the middle, sets in 6.

## What to look at

- *Play* the animation: the heat takes three minutes to reach the middle at all.
- **An egg from the kitchen, not from the fridge**: `--set 'T_egg=20 degC'`. How much time does it save?
- **A larger egg** takes longer with the square of its size: with `--set 'R=25 mm'`, 23 % longer.

`modules/heat/tests/integration/test_heat_showcase_examples.py` checks the run against the exact solution.
