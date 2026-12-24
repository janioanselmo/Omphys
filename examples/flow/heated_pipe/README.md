# Heated pipe (laminar flow that carries heat)

Water at 20 °C is driven through a pipe of 5 mm radius and 100 mm length by a pressure drop of
0.016 Pa; the wall gives it 100 W/m². The flow is solved first, then the temperature reads its
velocity, one component each:

```yaml
sources:
  - type: advection
    velocity_r: {expression: velocity_r}
    velocity_z: {expression: velocity_z}
```

```bash
omphys run examples/flow/heated_pipe/model.yaml
```

The coupling is one way: the flow does not feel the temperature.

## What to expect

Reynolds number 5, Péclet number `U 2R / alpha` 35: the temperature profile is developed after
the first few centimetres.

| Quantity | Theory | Omphys |
| --- | --- | --- |
| Flow rate, `pi R^4 dp / (8 mu L)` | 3.92699e-8 m³/s | 3.92699e-8 m³/s |
| `T_wall - T_axis` at 80 mm, `3 q R / (4 k)` | 0.625 K | 0.632 K |
| `heat_flow` + `enthalpy_flow` over all boundaries / heat given | 0 | 2e-12 |

The second row is that of the developed profile (Nusselt number 48/11) and gets closer on a
finer mesh; the test `modules/flow/tests/integration/test_flow_transport.py` checks the Nusselt
number. Part of the heat given, 0.8 %, leaves by conduction through the inlet, whose
temperature is fixed.

The temperature uses P1 elements and the velocity P2, so the energy balance closes to round-off;
see [the theory page](../../../docs/theory/laminar-flow.md) for other degrees.
