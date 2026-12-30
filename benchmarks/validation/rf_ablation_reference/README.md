# Radiofrequency ablation of liver

- **Reference:** NGSolve 6.2.2608 with Netgen 6.2.2608, both open source (LGPL-2.1-only);
  citation below. Everything in this case is public.
- **Question:** does an independent program, given the equations and the data of
  [`examples/bio/rf_ablation`](../../../examples/bio/rf_ablation/README.md), find the same current,
  temperatures and lesion as Omphys?

This compares programs, not a treatment: it shows that the equations are solved right, not that
they describe a patient.

## Problem

The one of the example: liver (radius 20 mm, height 40 mm, `2d_axisymmetric`) around a needle of
radius 0.75 mm with 10 mm of bare tip at 22 V for 120 s. Electric conduction with σ(T), Joule
heat, bioheat with a perfusion that the damage stops, e^(−Ω), and Arrhenius damage. The voltage is
constant, so the power and the impedance are results. The potential is singular at the edge of the
needle's end and where the insulation starts.

## Settings in each code

| | NGSolve | Omphys |
| --- | --- | --- |
| Equations | written from the physics; potential and temperature solved together | the modules `electric`, `bio` and `multiphysics`, coupled by iterations (1e-8) |
| Elements | order 3 to 6 | P2 |
| Mesh | Netgen, refined geometrically at the two singular points; 152 to 858 elements | Gmsh, from 0.04, 0.01, 0.0025 mm there to 2, 1, 0.5 mm; 1711, 7703, 34 974 triangles |
| Time | SDIRK of order 2, steps of 4 to 0.5 s, the damage implicit | Crank–Nicolson, 2, 1, 0.5 s; backward Euler, 5, 2.5, 1.25 s; the damage by trapezoids |
| Damage | at the integration points | at the nodes |
| Lesion | follows the line Ω = 1 | integral over the points where Ω ≥ 1 |

NGSolve was chosen over scikit-fem for its high order and its refinement at the singular points,
which make its own error small with few unknowns.

## Open reference: NGSolve (ADR 0054)

**NGSolve**: J. Schöberl, "C++11 Implementation of Finite Elements in NGSolve", ASC Report
30/2014, Institute for Analysis and Scientific Computing, Vienna University of Technology, 2014 (no
DOI). Its mesher **Netgen**: J. Schöberl, "NETGEN An advancing front 2D/3D-mesh generator based on
abstract rules", *Computing and Visualization in Science* 1, 41–52, 1997,
[DOI 10.1007/s007910050004](https://doi.org/10.1007/s007910050004).

Measured on 2026-12-29 and 30. All the tables are in
[`reference_open/comparison_open.md`](reference_open/comparison_open.md).

### Parts with an exact answer

| Part | Exact | NGSolve | Omphys |
| --- | --- | --- | --- |
| Infinite needle in perfused tissue, stationary ([López Molina and others 2016](https://doi.org/10.3934/mbe.2015003), their data): current | 0.17907078 A | 5e-13 | 2.1e-6 |
| the same, temperature at the needle | 95.3088 °C | 2e-7 K | 7 mK |
| The needle of the example with σ(T), both electrodes at 37 °C, no blood, stationary: highest temperature | 57.6499 °C | 3e-4 K | 2.1 mK |
| Even heating, 120 s, with the damage and the perfusion it stops: temperature, steps of 0.5 s | 93.1275 °C | 4e-4 K | 2.2 mK |
| the same, damage | 10 622 | 1.4e-4 | 2.1e-4 |
| 50 °C for 600 s: damage | 9.82751 | 7e-16 | 3e-15 |

The first joins the electric field, the Joule heat and the perfusion. In the third, the temperature
depends on the potential alone in any geometry (Kohlrausch's relation), so it tests the coupling on
the real needle. In the even heating the errors of Omphys fall with the square of the step (33, 8.6 and
2.2 mK with 2, 1 and 0.5 s).

### The ablation, at 120 s

Yardstick: NGSolve order 6, 240 steps (33 254 unknowns). Differences from it:

| Quantity | Yardstick | NGSolve order 5, 120 steps | Omphys coarse, 1 s | Omphys middle, 1 s | Omphys fine, 1 s |
| --- | --- | --- | --- | --- | --- |
| Current | 0.130448 A | +5.8e-6 | +2.6e-4 | +4.3e-5 | −6.5e-6 |
| Impedance | 168.650 Ω | −5.8e-6 | −2.6e-4 | −4.3e-5 | +6.5e-6 |
| Power | 2.86985 W | +5.8e-6 | +2.6e-4 | +4.3e-5 | −6.5e-6 |
| Highest temperature | 89.434 °C | −0.3 mK | −10 mK | −3.4 mK | −2.3 mK |
| Temperature 2 mm beside the tip | 72.543 °C | +6.7 mK | −9.1 mK | −4.9 mK | −3.2 mK |
| Damage 4 mm from the axis | 1.8812 | +8e-5 | +2.9e-2 | +7.1e-3 | +1.9e-3 |
| Lesion, volume printed by `omphys run` | 675.71 mm³ | +2.5e-5 | +1.9e-3 | −1.1e-3 | −2.0e-4 |

In time, on the fine mesh: current and impedance within 5.8e-5 at the six instants from 20 to 120 s,
the highest temperature within 16 mK (at 20 s; 3.5 mK from 60 s on), the lesion within 3.7e-3 at 20 s,
when it is 13 mm³, and 4e-4 at the end. The lesion's lowest and highest points agree to 2 µm.

Time steps, on the middle mesh:

| Scheme and step | Highest temperature | Lesion |
| --- | --- | --- |
| Crank–Nicolson, 2 s, 1 s, 0.5 s | −9.6, −3.4, −1.9 mK | −1.4e-3, −1.1e-3, −1.1e-3 |
| backward Euler, 5 s, 2.5 s, 1.25 s | −0.40, −0.19, −0.09 K | −2.7e-2, −1.3e-2, −6.1e-3 |

- **No discrepancy on these meshes:** each difference is the error of the mesh and of the step, and falls
  with them.
- **The example as it was up to 1.6** (P1, 1 mm, Euler with 5 s), coarse to run in seconds: current
  +3.6 %, highest temperature −2.2 K, lesion **+9.2 %** (738 mm³). It ships finer now (P2, 0.2 mm on the tip,
  Crank–Nicolson with 5 s): +0.13 %, −0.11 K and +0.02 %. See its README.

### A defect found on the way, and corrected

With degree 2, the damage between the nodes could be negative on a coarse mesh, so that e^(−Ω) passed 1 and
the perfusion cooled the tissue falsely, with no warning (versions 1.0.0 to 1.5.0; #738; ADR 0038, note of
2026-12-30). The meshes of the tables above, refined at the tip, did not show it; the example with degree 2 on
its own 1 mm mesh did (Crank–Nicolson, 5 s):

| | Highest temperature | Lesion |
| --- | --- | --- |
| Yardstick | 89.43 °C | 675.7 mm³ |
| Omphys 1.5.0 | 84.43 °C | 591.5 mm³ (−12 %) |
| Omphys now | 88.96 °C | 679.4 mm³ (+0.5 %) |

All the numbers of Omphys on this page are with the correction.

### Published ablations

I. A. Chang and U. D. Nguyen, "Thermal modeling of lesion growth with radiofrequency ablation
devices", *BioMedical Engineering OnLine* 3:27, 2004
([DOI 10.1186/1475-925X-3-27](https://doi.org/10.1186/1475-925X-3-27)) prints the data of a needle with
20 mm of bare tip at a constant voltage for 15 minutes, computed temperatures and lesions, and
lesions measured in excised porcine liver at 22 °C. `published.yaml` and
`reference_open/published_ngsolve.py` run it with the printed data and no adjustment.

| Case | Paper, highest temperature and lesion | NGSolve | Omphys |
| --- | --- | --- | --- |
| 10 V, no blood | 44.3 °C, 0 mm³ | 49.14 °C, 2508 mm³ | 49.14 °C, 2494 mm³ |
| 20 V, no blood | 71.1 °C, 121 mm³ | 95.40 °C, 25 965 mm³ | 95.41 °C, 25 996 mm³ |
| 10 V, blood | 42.3 °C, 0 mm³ | 45.60 °C, 514 mm³ | 45.60 °C, 514 mm³ |
| 20 V, blood | 60.7 °C, 4 mm³ | 85.80 °C, 10 788 mm³ | 85.80 °C, 10 769 mm³ |
| 25 V, blood | 79.7 °C, 131 mm³ | 125.99 °C, 21 952 mm³ | 125.99 °C, 21 915 mm³ |

| Excised liver, from 22 °C | Measured, width × depth | Paper, calculated | NGSolve | Omphys |
| --- | --- | --- | --- | --- |
| 20 V | none | none | 11.1 × 24.8 mm | 11.1 × 24.8 mm |
| 25 V | 5 × 6 mm | 4 × 5 mm | 19.3 × 30.4 mm | 19.3 × 30.4 mm |
| 30 V | 10 × 22 mm | 10 × 21 mm | 26.6 × 36.4 mm | 26.7 × 36.5 mm |

With the printed data the two programs agree with each other and not with the printed results: they
give higher temperatures and larger lesions than the paper's calculation and than the
measurements. **The cause was not found.** What the paper does not state, and was assumed here: the
shape of the needle's end (flat), its height in the cylinder, the size of the pieces of liver (that of
the calculation), and whether the voltage is an effective value (assumed so). So this is neither a
validation of the model nor a proof against it. Cases that pass 100 °C are outside the model, which
has no boiling.

Other sources read: [Haemmerich 2010](https://pmc.ncbi.nlm.nih.gov/articles/PMC3108073/) gives a
measured zone (29 ± 3 mm, 33 mm computed) with a cooled needle and a generator that switches the power by the
impedance; its measured temperatures are in figures only, and Omphys has neither boiling nor that control.

## Regenerate

```bash
# NGSolve and the tables (any machine with uv; about 20 minutes)
cd benchmarks/validation/rf_ablation_reference/reference_open
uv run --only-group reference-ngsolve python solve_ngsolve.py
uv run --only-group reference-ngsolve python exact_ngsolve.py
uv run --only-group reference-ngsolve python published_ngsolve.py
# Omphys, in the FEM environment (about an hour); then the tables, with plain Python
bash ../run_variants.sh && bash ../run_exact.sh && bash ../run_published.sh
uv run --only-group reference-ngsolve python compare.py --from-runs
```

The weekly workflow `open-reference.yml` solves one NGSolve run again (order 4, 30 steps, under a minute)
and checks it against both committed result files (`open_reference_check.py --tool ngsolve`).
