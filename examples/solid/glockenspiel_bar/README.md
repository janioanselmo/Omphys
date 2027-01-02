# A bar of a glockenspiel

A steel bar, 171.5 mm long, 25 mm wide and 5 mm thick, with nothing holding it. Which note does it sound?

```bash
omphys run examples/solid/glockenspiel_bar/model.yaml   # results in results/glockenspiel_bar/
```

## Data

| Quantity | Symbol | Value |
| --- | --- | --- |
| Length, width, thickness | L, b, h | 171.5, 25 and 5 mm |
| Steel (typical values) | E, ν, ρ | 200 GPa, 0.3, 7850 kg/m³ |

The size is illustrative, chosen for the A of 880 Hz.

## By hand

A thin bar free at both ends (Euler and Bernoulli's beam) has the frequencies

```text
f_n = (β_n L)² / (2π L²) · sqrt(E h² / (12 ρ)),     β_1 L = 4.7300,  β_2 L = 7.8532
```

| Bending mode | By hand | Omphys |
| --- | --- | --- |
| First | 882.0 Hz | 880.3 Hz |
| Second | 2431 Hz | 2419 Hz |

The beam formula leaves out the shear and the rotation of the sections, which lower the frequencies, more so for
the higher modes.

## What to look at

- **The first six frequencies are zero.** Nothing holds the bar, so it can move and turn as a whole in six ways
  without bending. The note is the seventh.
- **Two places stand still** in the first bending mode, at 22 % of the length from each end. That is where the
  bars of an instrument rest on their supports: held there, they still sound.
- **Make the bar shorter**: `omphys run examples/solid/glockenspiel_bar/model.yaml --set 'L=121.3 mm'` is the
  bar for the A of the next octave. By the formula the frequency goes with 1/L²: 1760 Hz, from the 880.3 Hz above.
  Omphys gives 1756 Hz, 0.2 % less: the shorter bar is thicker for its length, and the shear and the rotation count more.

`modules/solid/tests/integration/test_solid_showcase_examples.py` checks the first two bending modes against the
formula.
