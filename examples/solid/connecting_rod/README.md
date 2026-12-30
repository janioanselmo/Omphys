# A connecting rod

The steel rod between a piston and a crankshaft, 140 mm from hole to hole, is held at the large hole and pulled with
20 kN at the small one. How much does it stretch, and where does it work hardest?

```bash
omphys run examples/solid/connecting_rod/model.yaml   # results in results/connecting_rod/
```

## Data

| Quantity | Symbol | Value |
| --- | --- | --- |
| Distance between the centres | D | 140 mm |
| Shank: width, thickness | w, t | 18 and 20 mm |
| Holes, radius | | 24 and 11 mm |
| Force | F | 20 kN |
| Steel (typical values) | E, ν | 200 GPa, 0.3 |

The shape and the force are illustrative.

## By hand

Halfway along the shank the pull is spread over its section, w × t = 360 mm²:

| | By hand | Omphys |
| --- | --- | --- |
| Stress halfway along the shank, F/(w t) | 55.56 MPa | 55.55 MPa |
| Force at the held hole | 20 000 N | 19 999.5 N |

The largest displacement, 0.050 mm, is in the small end.

## What to look at

- **The stress around the small hole and where the shank meets the ends** is higher than in the shank. These
  corners are sharp here; in a real rod they are rounded, because at a sharp corner the exact stress has no limit and
  what a model gives there depends on the mesh.
- **The pull is spread over the whole surface of the small hole.** A real pin presses on one half of it only, which
  bends the end more.
- **Try a lighter rod**: `--set 'w=12 mm'`.

`modules/solid/tests/integration/test_solid_showcase_examples.py` checks the stress of the shank and the force.
