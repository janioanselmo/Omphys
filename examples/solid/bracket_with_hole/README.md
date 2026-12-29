# A metal bracket with a hole

A flat steel bracket is held at one end and pulled at the other with 5 kN. It has a hole of 12 mm for
a bolt. How much higher is the stress beside the hole?

```bash
omphys run examples/solid/bracket_with_hole/model.yaml   # results in results/bracket_with_hole/
```

## Data

| Quantity | Symbol | Value |
| --- | --- | --- |
| Length, width, thickness | L, W, t | 120, 40 and 5 mm |
| Hole, in the middle | d | 12 mm |
| Force | F | 5 kN |
| Steel (structural, typical values) | E, ν | 200 GPa, 0.3 |

The size and the force are illustrative. The stress beside the hole does not depend on E.

## By hand

Away from the hole the stress is F/(W t) = 25 MPa. Beside it, at the ends of the diameter across the
pull, it is K times that. For a plate of finite width, Heywood's fit
([PolyU, *Stress concentration*](https://www.polyu.edu.hk/aae/AAEVirtualLab/modules/fatigue-crack-growth/stress-concentration.html),
which finds it within about 2 % of Howland's values):

```text
K = (2 + (1 - d/W)³) / (1 - d/W) = 3.347       for d/W = 0.3
```

| | By hand | Omphys |
| --- | --- | --- |
| Stress beside the hole | 83.7 MPa | 83.9 MPa |

The difference, 0.3 %, is within the 2 % of the fit. At that point the stress has one direction only,
so the von Mises stress that Omphys reports is the stress itself.

Look at the colours, not at the largest value of the whole piece: at the two corners of the held end the
exact stress has no limit, and what the model gives there depends on the mesh. A smaller hole does not help
much: for d = 4 mm K is still 3.03. In a real bracket the bolt also presses on the hole, which is not here.

`modules/solid/tests/integration/test_solid_bracket_example.py` checks the stress against the fit, and
the pull at the held end.
