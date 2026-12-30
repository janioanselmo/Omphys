# ADR 0079: The von Mises stress is taken from the components where it is read

- **Status:** Accepted (Jânio, 2026-12-30)
- **Date:** 2026-12-30
- **Relates to:** ADR 0019 (output at full order), 0034 (physics options), 0037 (mixed form),
  0040 (probes and region aggregates)

## Context

`von_mises_stress` is the $L^2$ projection of $\sqrt{\tfrac32 \mathbf{s} : \mathbf{s}}$ onto the element of
`stress_field`: continuous, of the displacement's degree, or discontinuous, of one degree less. The root
has a kink where the stress passes through zero (the neutral axis of a beam), and a polynomial fitted to
a kink goes below zero there. People then see a negative von Mises stress, which cannot exist.

Pure bending with P2 elements proves the cause: the stress inside the elements is exact, and so is its
root at every node; only the projection of the root is wrong. In % of the exact peak, `H/n` being n
elements through the height, P2:

| Problem | `stress_field` | Mesh | Smallest value (exact 0) | Largest value | Worst node |
| --- | --- | --- | --- | --- | --- |
| Pure bending | continuous | H/2, H/4, H/8 | −0.34, −0.18, −0.22 | +3.1, +0.19, +0.003 | 9.9, 4.0, 1.8 |
| Pure bending | discontinuous | H/2, H/4, H/8 | −13.4, −5.1, −2.9 | 0, 0, 0 | 26.8, 22.6, 10.8 |
| Cantilever | continuous | H/2, H/4, H/8 | +0.69, +0.18, +0.04 | −0.29, −0.07, −0.03 | 6.8, 2.1, 1.0 |
| Cantilever | discontinuous | H/2, H/4, H/8 | −8.7, −2.0, +0.02 | −0.04, −0.04, −0.01 | 21.3, 20.2, 7.9 |

The wrong values are in the cells where the stress passes through zero. With four elements or more the
peaks of these two problems are within 0.2 %, and those of a thick cylinder under pressure (no zero in the
wall) within 0.6 % on every mesh tried. With P1 no negative value appeared, and the error of the stress
itself is much larger than that of the projection.

## Decision

Project the **components** of the stress, which have no kink, onto the element of `stress_field`,
and take the root **where a value is read**:

- at the nodes (or the middle of a cell, in XDMF), for the files and the smallest and largest values;
- at the point itself, for the probes;
- at the quadrature points, for the means of the regions.

The root of a sum of squares cannot be negative; nothing is clipped. `stress_field` keeps its two
choices and its elements. The field agrees with the `cauchy_stress_<ij>` that hyperelastic models write.

## Alternatives considered

L2 error over the body in % (P2, H/2, H/4, H/8):

| Way | Bending, continuous | Bending, discontinuous | Cantilever, continuous | Cantilever, discontinuous |
| --- | --- | --- | --- | --- |
| Projection of the root (1.6) | 1.9, 1.5, 0.6 | 2.0, 3.1, 1.3 | 1.8, 0.9, 0.2 | 2.5, 2.4, 0.8 |
| Components, root at the nodes only | 2.6, 2.0, 0.7 | 6.6, 7.9, 3.3 | 3.5, 1.1, 0.3 | 8.9, 6.6, 2.3 |
| Components, root where read (chosen) | 0, 0, 0 | 0, 0, 0 | 0.7, 0.13, 0.04 | 0.8, 0.15, 0.04 |

- **Root at the nodes only:** right at the nodes, but too high between them in the cells the zero
  crosses: up to 16.5 % of the peak at a probe on the neutral axis, and region means up to 8 % too high.
- **Root of the solution's own stress at the nodes of each cell**, with no projection: the same as
  the components for linear elasticity on straight cells, and the cheapest. It is not a number on the
  axis of an axisymmetric model ($u_r / r$ at $r = 0$; seen in the `rubber_pad` example), and it does not
  serve the continuous field.
- **Mean of the cells around each node**, for the continuous field: with P1 it lowers the peaks (bending,
  H/4: −16 % instead of −1.2 %).
- **Clipping at zero:** hides the error. The node that reads −13.4 % should read +13.4 %.
- **Leave it, and say so in the documentation:** no number changes; people keep seeing negative
  stresses, most of all with `discontinuous`.

## Consequences

- **Peaks change**, not only the values near zero. Largest value of the examples, new against version 1.6:

  | Example | continuous | discontinuous |
  | --- | --- | --- |
  | `solid/cantilever` | +0.10 % | +0.90 % |
  | `solid/bracket_with_hole` | −0.003 % | +0.16 % |
  | `multiphysics/thermal_stress_pipe` | 0.000 % | +0.003 % |
  | `solid/rubber_pad` (peak in a corner) | −28 % | +10 % |
  | Cantilever in 3D, 30 mm cells (peak near the support) | −0.26 % | +2.3 % |

  In the last two the peak is at or near a corner where the exact stress has no limit, so neither value is
  right. There the field of 1.6 goes far below zero too (−25 % of the peak in the pad, −11 % in 3D).
- Cost: the components come from one form and share one mass matrix. In a 3D model of a beam with cells of
  12 mm the derived fields took 1.1 s to 4.7 s instead of 0.8 s to 1.9 s, in runs of 53 s to 79 s (measured on a
  busy machine); in the small examples the difference is lost in the noise.
- In the core, `DerivedField.combination` holds the fields and the rule that joins them. The core knows neither
  the stress nor the root; any module may use it for a norm.
- A probe on the neutral axis at the clamp of `solid/cantilever` gives 116 and 119 kPa (continuous, discontinuous)
  instead of 89 and 67 kPa; cells five times smaller give 126 and 125 kPa.
- The largest value is over the nodes. The means of the regions change by less than 0.3 %.
- A picture drawn from the values at the nodes still shows straight lines between them, so it reads high
  in the cells the zero crosses.
- The numbers of the tutorials, the recorded data of the GUI and the comparisons with an open program
  (plate with a hole, thermal stress) were made again.
- `electric_energy_density` is also a projection of something that cannot be negative. It is exact with a
  permittivity constant in each cell, and went to −0.001 % of the largest value with one that varies
  ten times across the body. Only a jump inside a cell (1 to 80) gave −6 %. It stays as it is. The other
  norms (`electric_field_norm`, also of waves, and the SAR) are taken at the nodes already.
- Verified (`test_solid_von_mises.py`): pure bending exact to 1e-8 of the peak at the nodes and at probes, and in the
  mean within 0.2 % (the quadrature of a kink), whole and cut by an elastic interface; flexure of a rubber block
  against Rivlin's solution, where a probe on the neutral line was off by 2.1 % of the peak and is now within
  0.06 %, 8 cells across. One and two processes give the same values within 1e-9 of the peak.
