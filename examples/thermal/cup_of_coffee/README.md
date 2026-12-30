# A cup of coffee that cools

Coffee at 85 °C is poured into a porcelain cup at 22 °C and left on the table. When can it be drunk?

```bash
omphys run examples/thermal/cup_of_coffee/model.yaml   # results in results/cup_of_coffee/
```

## Data

| Quantity | Symbol | Value |
| --- | --- | --- |
| Cup: inside radius, wall, bottom, height | R, w, b, H | 38, 4, 5 and 95 mm |
| Coffee | | 80 mm deep, 0.36 litre |
| Room | T_room | 22 °C |
| Outside of the cup to the air (illustrative) | h | 12 W/(m²·K) |
| Surface of the coffee, with the steam (illustrative) | h_top | 40 W/(m²·K) |

The model is axisymmetric: half of the section of the cup. The table takes no heat.

**What is simplified.** The coffee turns round by itself as it cools, which spreads the heat in it. The model does not
solve that motion: it gives the coffee a conductivity of 20 W/(m·K), 30 times that of water, which keeps it nearly
even. The steam is inside `h_top`. So the times are those of these figures, not a measurement.

## By hand

Take the coffee and the cup at one temperature T. Mixing them gives T₀ = 75.8 °C, and then

```text
T = T_room + (T₀ − T_room) · exp(−t/τ),     τ = (heat capacity of both) / (Σ h A) = 59 min
```

| | By hand | Omphys (mean of the coffee) |
| --- | --- | --- |
| After 10 minutes | 67.4 °C | 68.6 °C |
| After 20 minutes | 60.3 °C | 61.7 °C |
| After an hour | 41.4 °C | 43.0 °C |
| At 60 °C | after 20 min | after 23 min |

The sum by hand cools faster because it takes the outside of the cup as hot as the coffee. It is cooler, above all
at the rim, so it gives less heat.

## What to look at

- **The first minutes**: the cup takes about 10 °C from the coffee. *Play* the animation and see the wall warm up.
- **A saucer on top**: `--set 'h_top=5 W/(m^2*K)'`. How much longer does it stay warm?
- **A cup warmed beforehand** starts higher: change the `295.15[K]` of the `initial` temperature to `333.15[K]`.

`modules/heat/tests/integration/test_heat_showcase_examples.py` repeats the sum by hand and checks the run.
