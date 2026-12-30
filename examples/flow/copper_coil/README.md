# Water in a copper coil

Water at 20 °C flows slowly through a small copper coil whose outside is kept at 40 °C. How warm does it leave?

```bash
omphys run examples/flow/copper_coil/model.yaml   # some minutes; results in results/copper_coil/
```

## Data

| Quantity | Symbol | Value |
| --- | --- | --- |
| Tube, inside and outside diameter | D | 3 and 3.9 mm |
| Four straight passes; bends, radius at the centre | | 20 mm; 4.2 mm |
| Length along the centre | l | 119.6 mm |
| Mean speed of the water | U | 3.3 cm/s, 0.23 mL/s |
| Water near 30 °C | ρ, μ, k, c | 996 kg/m³, 0.80 mPa·s, 0.615 W/(m·K), 4180 J/(kg·K) |
| Reynolds number | Re | 123: laminar |

Only half of the coil is modelled, cut along its plane of symmetry. The whole shape is made of Omphys's own shapes:
half a disc extruded for the passes and turned for the bends. The warm water is taken not to rise.

## By hand

In a straight tube of the same length with its wall at 40 °C, Hausen's correlation gives

```text
Gz = Re Pr D/l = 16.8,     Nu = 3.66 + 0.0668 Gz / (1 + 0.04 Gz^(2/3)) = 4.55
T_out = 40 − 20 · exp(−4 Nu / Gz) = 33.2 °C
```

| | A straight tube, by hand | The coil, Omphys |
| --- | --- | --- |
| The water leaves at (mean over the flow) | 33.2 °C | 37.0 °C |

**The bends do that.** In a bend the fast water of the middle is thrown outwards and the water at the wall comes back
along the sides: two eddies that stir it. A straight tube would have to be about twice as long.

## What to look at

- The temperature on the plane of symmetry: a cold core that moves to the outside of each bend.
- The heat the water takes is 16.3 W for the whole coil: twice the difference of the `enthalpy_flow` of `outlet` and
  `inlet`.
- **Faster water** leaves colder but takes more heat: `--set 'U=5 cm/s'`.
- **The mesh is coarse for this flow.** Near the inlet, where cold water meets the hot wall, a few points are up to
  1.6 °C below the 20 °C that the water can have. The parameter `cell` sets the size of the cells.

`modules/flow/tests/integration/test_flow_coil_example.py` checks, on a coarser mesh, that what enters leaves, and
the temperature of the water that leaves.
