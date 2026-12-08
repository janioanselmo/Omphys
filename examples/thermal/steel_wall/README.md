# Steel wall cooled by convection

Steady conduction through a plane wall: one face held at a fixed temperature,
the other cooled by a fluid (Newton cooling), the lateral faces insulated. It
checks `omphys run` against a closed-form solution.

```bash
omphys run examples/thermal/steel_wall/model.yaml        # results in results/steel_wall/
```

## Data

| Quantity | Symbol | Value |
| --- | --- | --- |
| Thickness | L | 10 cm |
| Thermal conductivity (AISI 304, 300 K) | k | 14.9 W/(m·K) |
| Hot face temperature | T₀ | 200 °C |
| Heat transfer coefficient | h | 50 W/(m²·K) |
| Fluid temperature | T∞ | 20 °C |

## Analytical solution

With no heat source, the temperature is linear across the wall. The conduction
and convection resistances (per unit area) are in series:

```text
R = L/k + 1/h = 0.0067114 + 0.02 = 0.0267114 m²·K/W
q = (T₀ - T∞) / R = 6738.69 W/m²
T(x) = T₀ - q x / k
T(L) = T∞ + q / h = 154.774 °C   (427.924 K)
```

Linear (P1) elements reproduce a linear field exactly, so the computed
temperature matches T(x) up to the solver tolerance on any mesh. The
integration tests use this case in 1D, 2D and 3D.

## Probes

The model samples the temperature at the centre of the cooled face
(`cooled_centre`, 427.924 K) and at 11 points across the wall (`across`, from
473.15 K to 427.924 K, linear). The values are in
`results/steel_wall/steady_heat_probes.csv` and summarised in `manifest.json`;
see [probes](../../../docs/how-to/sample-fields-with-probes.md).
