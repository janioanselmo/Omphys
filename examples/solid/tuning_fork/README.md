# A tuning fork

A steel fork held by the ball at the end of its stem. Struck, it sounds the A of 440 Hz that orchestras tune to.
The length of its prongs sets the note, and the model finds it from the shape and the steel.

```bash
omphys run examples/solid/tuning_fork/model.yaml   # results in results/tuning_fork/
```

## Data

| Quantity | Symbol | Value |
| --- | --- | --- |
| Straight part of a prong | L | 85.7 mm |
| Prong: thickness in the direction it swings, depth | h, b | 5 and 7 mm |
| Radius of the bow, at the centre of the prong | r | 7 mm |
| Stem: diameter, length to the centre of the ball | | 5.4 and 50.5 mm |
| Steel (typical values) | E, ν, ρ | 200 GPa, 0.3, 7850 kg/m³ |

The size is illustrative: L was chosen for this note.

## By hand

The prongs move against each other, so the bottom of the bow stays still. Take each prong as a bar held there, as
long as its centre line, l = L + π r/2 = 96.7 mm:

```text
f = 1.8751² / (2π l²) · sqrt(E h² / (12 ρ)) = 436 Hz
```

| | By hand | Omphys |
| --- | --- | --- |
| The note | 436 Hz | 440.7 Hz |

The sum by hand is 1 % low: a curved bar is not quite a straight one. With cells of 1.5 mm in place of 2.5 mm the
model gives 0.13 % less, 440.1 Hz.

## What to look at

- **Four frequencies come out: 137, 140, 441 and 533 Hz.** In the first two the fork swings as a whole on its
  stem. They die at once in the hand
  that holds it, because they move the stem. The third is the note: the prongs open and
  close, and the stem hardly moves.
- *Play* the third mode with *Deform* on. The displacement of a mode has no size of its own: the largest is 1.
- **Change the note**: longer prongs sound lower. `--set 'L=91.5 mm'` lowers it by two semitones, to a G (392 Hz).

`modules/solid/tests/integration/test_solid_showcase_examples.py` checks the note and that the prongs move against
each other.
