# Electroporation of a tumor under the skin

Two plates squeeze the skin over a tumor of 4 mm, and pulses of 50, 100, 150... 700 V go from one
to the other. Where the electric field is strong enough it opens the membranes of the cells
(electroporation), and above a second threshold they do not close again. **Which part of the tumor
does each voltage reach?**

```bash
omphys run examples/bio/electroporation_tumor/model.yaml   # 3 to 5 minutes
```

The skin makes the answer hard. Intact, it conducts 30 to 40 times less than the fat and the tumor,
and keeps most of the voltage to itself. When its cells open it conducts up to 100 times more, and
only then does the field reach the tumor. So the field and the conductivities are solved together.
Geometry, conductivities and thresholds are those of Corovic et al. (2013), who computed the same
case with another program; their curve is next to ours below.

## Results (31/12/2026)

| Pulse | Tumor above 400 V/cm (opened) | Tumor above 800 V/cm (not reversible) | Mean conductivity of the tumor | Current |
| --- | --- | --- | --- | --- |
| 100 V | 0 % | 0 % | 0.300 S/m | 0.10 A |
| 200 V | 3 % | 0 % | 0.300 S/m | 0.33 A |
| 250 V | 55 % | 0 % | 0.317 S/m | 0.50 A |
| 300 V | 98 % | 0 % | 0.400 S/m | 0.71 A |
| 400 V | 100 % | 0 % | 0.586 S/m | 1.22 A |
| 500 V | 100 % | 39 % | 0.715 S/m | 1.76 A |
| 600 V | 100 % | 93 % | 0.748 S/m | 2.28 A |
| 700 V | 100 % | 100 % | 0.750 S/m | 2.79 A |

- **Between 200 and 300 V the tumor goes from closed to open.** From 350 to 400 V all of it is open
  and none of it is above the second threshold: in this model, that is the window for cells that
  should open and live.
- **If the conductivities did not change** (`--set opens=0`), no part of the tumor would pass 400
  V/cm, not even at 700 V, and the current would be 0.08 A. A model without this effect says that
  the treatment does nothing.

### Next to the published curve

Part of the tumor above each threshold. The published numbers are ours, read from Figure 9A of the
article (the curves of a tumor of 0.3 S/m), within about 1 %.

| Pulse | Above 400 V/cm: published | this example | with their curve | Above 800 V/cm: published | this example | with their curve |
| --- | --- | --- | --- | --- | --- | --- |
| 200 V | 8 % | 3 % | 2 % | 0 % | 0 % | 0 % |
| 300 V | 95 % | 98 % | 96 % | 0 % | 0 % | 0 % |
| 400 V | 100 % | 100 % | 100 % | 5 % | 0 % | 1 % |
| 500 V | 100 % | 100 % | 100 % | 40 % | 39 % | 46 % |
| 600 V | 100 % | 100 % | 100 % | 87 % | 93 % | 95 % |

Between two thresholds the example raises the conductivity in a straight line
(`electroporation_linear`); the article uses a smooth step between the same two ends. "With their
curve" is our model with a smooth step (written as an expression, without the memory, 0.2 mm mesh).
The article also gives the voltages at which all of the tumor is above 400 V/cm, 340 V, and above
800 V/cm, 720 V; here it is 350 V and 700 V, the first pulses of 50 V in 50 V at which it happens.

With a tumor that conducts three times more (`--set 'tumor_0=0.9 S/m'`) the field in it is weaker:
61 % opened at 300 V in place of 98 %, and 27 % above 800 V/cm at 700 V in place of 100 %. The
trend is that of the article: all of the tumor is open at 440 V in place of 340 V; here, at 400 V
in place of 350 V.

**The current is 20 to 30 % above the published one** (1.22 A at 400 V, against 1.02 A; 1.76 A at
500 V, against 1.46 A). It follows the size of the contact, which the article draws but does not
give. With plates of 5 mm in place of 7 mm it is 1.04 and 1.51 A, and the opened part of the tumor
changes by less than 2 points. We kept the 7 mm that we read from the drawing before the first run.
The currents measured in mice, in Figure 8 of the article, spread too much to tell the two apart:
at 500 V, from about 1 to 2 A in one of its two kinds of tumor.

**Mesh.** With 0.3 mm in the bump the parts of the tumor change by less than 1.5 points and the
current by less than 0.5 %. With their curve, from 0.3 to 0.2 mm, less than 0.3 points and 0.5 %.

## The model

- **Half of the body**, 15 mm × 7.5 mm × 8 mm: `y = 0` is a plane of symmetry, and the current is
  **2 times** that of the model.
- **Plates**: only where they touch the skin, one at 0 V and the other at the voltage of the pulse.
- **Memory**: the pores outlast the pulse, so the conductivities follow `peak_field`, the highest
  field each point has had (ADR 0068).
- **Time** only counts the pulses: 50 V at 1 s, 100 V at 2 s, and so on.

| Tissue | Intact | Times, when open | From | To |
| --- | --- | --- | --- | --- |
| Skin (horny layer and epidermis) | 0.008 S/m | 100 | 400 V/cm | 1200 V/cm |
| Dermis and fat | 0.25 S/m | 4 | 300 V/cm | 1200 V/cm |
| Tumor | 0.3 S/m | 2.5 | 400 V/cm | 800 V/cm |
| Muscle, across the fibres | 0.135 S/m | 2.5 | 200 V/cm | 800 V/cm |
| Muscle, along them (from plate to plate) | 0.75 S/m | 2.5 | 80 V/cm | 800 V/cm |

| Value | Where it comes from |
| --- | --- |
| The table above | Table 1 of the article |
| Tumor 4 mm wide and 3 mm high; skin 0.4 mm, fat 0.4 mm, muscle 7.2 mm; 15 mm across; 5.2 mm between the plates | Figure 2 of the article |
| Round shape of the bump, plates 0.45 mm thick and 7 mm wide, pressed 0.1 mm into the skin, contact 2 mm wide on the bump | **read from its drawings**, which have no dimension for them |
| Tumor round when seen from above; block 15 mm deep; 0.1 mm of fat above and below the tumor | **assumption** |

The pulses behind the values are eight of 100 µs, at 1 Hz; the conductivity is that of the end of
the last one.

## What to look at

- **`peak_field`**, pulse by pulse: the field first fills the skin at the plates, then enters the
  tumor from both sides. Its largest value is at the edge of the plates; put the end of the colours
  at 80 000 or 100 000 V/m to see the tumor.
- **`tumor_conductivity`**: the same story, in the conductivity.
- `pulses_electric_regions.csv` has the parts of the tumor and `pulses_electric_boundaries.csv` the
  current (times 2).
- The probe `across`: at 50 V the two layers of skin hold more than two thirds of the voltage.

## What this does not show

- **It is not a treatment plan.** The example follows a published calculation, not a patient; the
  thresholds are those the article chose for tumors of mice, and depend on the tissue and on the
  pulses.
- Agreement with another program says that the equations are solved alike, not that the tissue
  behaves so. For measured currents, see
  [`electroporation_needles`](../electroporation_needles/README.md), where the model gives 20 % too
  little.
- Left out: heating, the difference between the pulses of a train, pores that close, the drug
  itself.

`modules/bio/tests/integration/test_bio_electroporation_tumor_example.py` runs the model on a
coarser mesh against the published parts of the tumor, and with intact conductivities. Guide:
`docs/how-to/model-electroporation.md`; theory: `docs/theory/electroporation.md`.

## Source

S. Corovic, I. Lackovic, P. Sustaric, T. Sustar, T. Rodic, D. Miklavcic, "Modeling of electric
field distribution in tissues during electroporation", *BioMedical Engineering OnLine* 12:16, 2013
(open access). <https://doi.org/10.1186/1475-925X-12-16>
