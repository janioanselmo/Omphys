# Electroporation of a banana disc between two needles

Pulses between two needles open pores in the cells of the tissue, and its conductivity rises up to ten
times where the field is strong. The model has `electric_currents`, the law
`electroporation_sigmoid` of `omphys-bio` and a state variable, `peak_field`, that keeps the highest field
each point has had (ADR 0068). Its currents are compared with those measured by Andrade et al. (2023).
Guide: `docs/how-to/model-electroporation.md`; theory: `docs/theory/electroporation.md`.

```bash
omphys run examples/bio/electroporation_needles/model.yaml    # under a minute
```

## The model

- **Geometry.** A disc 29 mm across and 20 mm tall; two needles of 0.7 mm, 5 mm between their inner
  edges, 10 mm deep from one face. A quarter is solved: `y = 0` is a plane of symmetry, and `x = 0`, half
  way between the needles, is at 0 V with the needle at half of the voltage. The current between
  the needles is **2 times** that of the model, and volumes are **4 times** those of the model.
- **Conductivity.** 0.03 S/m intact and 0.3 S/m electroporated; `center` 801 V/cm and `width` 155.1 V/cm.
- **Voltages.** 200, 350 and 500 V, then 200 V again, one step for each. The time only counts them.
- **Mesh.** 0.15 mm on the needle, 2 mm far from it, elements of degree 2.

| Value | Where it comes from |
| --- | --- |
| Disc, needles, gap, depth | the article, sections 2.2 and 2.3 |
| The four values of the conductivity | the article, equation 4 and Table 1. The authors fitted `center` and `width` to currents between *plates*, took 0.03 S/m from their impedance at 100 Hz and fixed 0.3 S/m |
| Needles with a flat end | **assumption**; the drawing of the article shows a pointed one, with no dimensions |
| Needles centred in the disc, no gel, perfect contact | **assumption**; in the experiment a gel of 0.1 S/m, less than 1 mm thick, was put on the sample |
| Voltages in one run on the same tissue | **assumption**; with a rising voltage it hardly matters, as the field rises almost everywhere |
| Return to 200 V | ours, to show the memory; it was not measured |

The measured currents are of the eighth pulse of 100 µs, at 1 Hz and 25 °C.

## Results (26/12/2026)

Currents in A, with the finest mesh below. The measured ones are the mean of 7 samples and the 95 %
confidence interval (Table 2 of the article).

| Voltage | Omphys | Measured | Omphys − measured | In the interval? | Authors' model, same law | Omphys − authors' model |
| --- | --- | --- | --- | --- | --- | --- |
| 200 V | 0.114 | 0.122 (0.110 to 0.133) | −7 % | yes | 0.130 | −12 % |
| 350 V | 0.334 | 0.424 (0.387 to 0.461) | −21 % | **no** | 0.460 | −27 % |
| 500 V | 0.796 | 0.990 (0.923 to 1.050) | −20 % | **no** | 0.980 | −19 % |

**The model gives too little current at 350 and 500 V**, and less than the authors' own model with the same
law. No value was changed to come closer. What we know of the difference:

- It is not the mesh (below), nor the quadrature.
- It is not the law. With the *plates* of the article (10 mm × 1 mm, 5 mm apart, 10 mm deep) in place of the
  needles, the same model gives 1.06 A at 325 V and 3.84 A at 525 V. The authors' curve in their
  Figure 3a, read by us, is at about 1.05 and 3.6 A.
- So it is in the needles. Their radius taken as 0.7 mm, twice the stated one, gives 0.137, 0.398 and
  0.971 A: closer at 500 V, still low at 350 V. The dimensions of the needles in the authors' model
  beyond those above are not in the article. The cause is open.

**Mesh.**

| On the needle / far | Cells | 200 V | 350 V | 500 V | Above 400 V/cm, after 500 V | Above 600 V/cm |
| --- | --- | --- | --- | --- | --- | --- |
| 0.15 / 2 mm (the example) | 10 952 | 0.1136 A | 0.3337 A | 0.7935 A | 552 mm³ | 264 mm³ |
| 0.10 / 1.4 mm | 30 322 | 0.1138 A | 0.3343 A | 0.7952 A | 553 mm³ | 263 mm³ |
| 0.07 / 1 mm | 78 057 | 0.1138 A | 0.3345 A | 0.7956 A | 553 mm³ | 263 mm³ |

The currents of the example are within 0.3 % of the finest mesh. With a `quadrature_degree` of 8 in place of
4 they do not change in four digits, and the volumes change by less than 0.5 %.

**Memory.** Back at 200 V the current is 0.317 A, 2.8 times that of the first time: the tissue
keeps the conductivity it reached at 500 V.

**Volumes.** The authors saw the banana turn brown from about 400 V/cm, and fully at 600 V/cm. The volume
above 400 V/cm is 46, 308 and 553 mm³ after 200, 350 and 500 V, and above 600 V/cm it is 2, 96 and 263 mm³. These
are thresholds of the browning, not of the death of the cells.

`modules/bio/tests/integration/test_bio_electroporation_needles_example.py` runs the model on a coarser
mesh and checks that the current of the needle crosses the middle plane, that the currents are within 1 % of
the finest mesh, and the memory.

## What to look at

- `pulses_electric_boundaries.csv`: the current at each voltage (times 2).
- `pulses_electric_regions.csv`: the volumes (times 4).
- `pulses_electric_peak_field.xdmf` (ParaView, Xdmf3 reader): the highest field so far.

## Limits

- The conductivity is that of the end of the eighth pulse; nothing is said of the pulses before it.
- The heating is left out. An estimate, with the heat capacity of water: 8 pulses of 100 µs at 500 V and 0.8 A are
  0.3 J, about 0.3 K on average over the volume above 600 V/cm, and more next to the needles.

## Source

D. L. L. S. Andrade, G. B. Pintarelli, J. V. Rosa, I. B. Paro, P. J. T. Pagano, J. C. N. Silva, D. O. H. Suzuki,
"Musa acuminata as electroporation model", *Bioelectrochemistry* 154, 108549, 2023.
<https://doi.org/10.1016/j.bioelechem.2023.108549>
