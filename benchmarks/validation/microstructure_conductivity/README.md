# Effective conductivity of segmented microstructures

Four images of 400 x 400 pixels, with two phases and periodic, become meshes with a region per phase;
the effective conductivity tensor of each is compared with the published one. It checks the way from a
segmented image to a result: the mesh of another program (ADR 0060), sides named by place and periodic
conditions (ADR 0052). The [guide](../../../docs/how-to/solve-on-a-segmented-image.md) uses it as its example.

## Reference data

| | |
| --- | --- |
| Values and images | S. Keshav, J. Herb and F. Fritzen, *Supplemental data for "Spectral Normalization and Voigt–Reuss net: A universal approach to microstructure-property forecasting with physical guarantees"*, DaRUS, 2025, V1, [doi:10.18419/DARUS-5120](https://doi.org/10.18419/DARUS-5120) |
| Article | the same authors, GAMM-Mitteilungen (2025) e70005, [doi:10.1002/gamm.70005](https://doi.org/10.1002/gamm.70005) |
| Origin of the images | J. Lißner, *2d microstructure data*, DaRUS, 2020, V2, [doi:10.18419/DARUS-1151](https://doi.org/10.18419/DARUS-1151), with J. Lißner and F. Fritzen, Math. Comput. Appl. 24 (2019) 57, [doi:10.3390/mca24020057](https://doi.org/10.3390/mca24020057) |
| Licence of the data | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), both sets. `reference/` has four images, saved as PNG, and their values, unchanged |

The authors solved the same problem on the grid of pixels with their own finite-element solver (FANS), for
periodic fluctuations. So this compares two numerical solutions, not a measurement.
`extract_reference.py` takes the extract out of `feature_engineering_thermal_2D.h5` (60 MB, MD5 checked).

| Image | Row of `train_set` | Inclusions | Why |
| --- | --- | --- | --- |
| `rectangles` | 0 | 22 % | first of its class |
| `circles` | 1 | 34 % | first of its class |
| `oblique` | 21310 | 22 % | largest off-diagonal term (`contrast_R_100`) |
| `layered` | 8027 | 47 % | largest difference between the axes (`contrast_R_100`) |

### What the data holds

Three things differ from the README of DaRUS-5120, or are not in it. The solves here show them, and the first two
also follow from the first image of each class in DaRUS-1151 (inclusions of 0.2), which are the same pixels:

- `contrast_R_5` is the table for inclusions that conduct 5 times **less** than the matrix, and
  `contrast_invR_5` for 5 times more. The README defines R as the inclusions over the matrix.
- The first value is the conductivity along the **rows** of the array (down the picture), the second along its columns.
  The third is **√2 times** the off-diagonal term, not the term itself.
- DaRUS-1151 gives the off-diagonal term with the opposite sign, which is that of a `y` axis pointing up.

`reference/reference.csv` keeps the values as published; `compare.py` converts them.

## Problem and settings

Conductivity 1 W/(m K) in the matrix and 0.2, 5, 0.01 or 100 W/(m K) in the inclusions. For a mean gradient
$G$ of 1 K/m along each axis, $T = G \cdot x + w$ with $w$ periodic on both pairs of sides and
$\nabla \cdot (-k (G + \nabla w)) = 0$: a `pde` physics with `conservative_source` $-kG$. The mean flux
is the column of the tensor. Periodic sides leave the constant of $w$ free; a very small `absorption`
fixes it, and moves the straight laminate below by 9e-8 %.

Each pixel is split into two linear triangles, with alternate diagonals: 160 801 nodes, 320 000 triangles.

```bash
python image_to_mesh.py reference/rectangles.png microstructure.vtk && omphys run model.yaml   # one image
python laminates.py results                       # exact solutions
python compare.py results                         # every image and ratio
python bounds.py results/comparison.csv
```

## Exact solutions: laminates

Two layers of equal shares, contrast 5 (`laminates.py`).

| Laminate | Pixels per period | Squares per pixel, degree | Error of xx and yy | Error of xy |
| --- | --- | --- | --- | --- |
| along the pixels | 16 | 1, P1 | 9e-8 % and 5e-13 % | 0 |
| at 45 degrees | 16 | 1, P1 | 2.10 % | 2.10 % |
| | 32 | 1, P1 | 1.02 % | 1.02 % |
| | 64 | 1, P1 | 0.50 % | 0.50 % |
| | 128 | 1, P1 | 0.25 % | 0.25 % |
| | 16 | 4, P1 | −0.26 % | 2.31 % |
| | 32 | 4, P1 | −0.14 % | 1.15 % |
| | 16 | 4, P2 | −0.61 % | 2.37 % |

The first is exact, as it should be. In the second the pixels make steps: the error halves with the size of
the pixel, and refining inside the pixels does not remove it. It belongs to the image, not to the solver.
(xy in % of the diagonal.)

## Result

Measured on 26/12/2026. Differences in %, xy relative to the mean of the diagonal.

| Image | Inclusions / matrix | xx | yy | xy | Difference (xx, yy, xy) |
| --- | --- | --- | --- | --- | --- |
| `rectangles` | 0.2 | 0.741674 | 0.707959 | 0.00431 | +0.030, +0.027, +0.003 |
| `rectangles` | 5 | 1.41436 | 1.35043 | 0.00804 | +0.036, +0.045, −0.003 |
| `rectangles` | 0.01 | 0.620518 | 0.547447 | 0.0145 | +0.057, +0.045, +0.006 |
| `rectangles` | 100 | 1.83305 | 1.61893 | 0.0422 | +0.096, +0.135, −0.012 |
| `circles` | 0.2 | 0.627416 | 0.632632 | 0.00209 | +0.017, +0.015, −0.001 |
| `circles` | 5 | 1.58242 | 1.59578 | 0.00533 | +0.037, +0.041, +0.002 |
| `circles` | 0.01 | 0.49333 | 0.502977 | 0.00382 | +0.029, +0.025, −0.001 |
| `circles` | 100 | 1.99322 | 2.03316 | 0.0158 | +0.092, +0.110, +0.007 |
| `oblique` | 0.2 | 0.686541 | 0.733814 | 0.0781 | +0.053, +0.039, −0.020 |
| `oblique` | 5 | 1.38269 | 1.47785 | 0.158 | +0.068, +0.053, +0.017 |
| `oblique` | 0.01 | 0.457137 | 0.570353 | 0.198 | +0.077, +0.071, −0.023 |
| `oblique` | 100 | 2.08325 | 2.59819 | 0.911 | +0.309, +0.287, +0.228 |
| `layered` | 0.2 | 0.357044 | 0.609026 | −0.000345 | +0.043, +0.011, +0.000 |
| `layered` | 5 | 1.6433 | 2.80491 | −0.00157 | +0.029, +0.026, +0.001 |
| `layered` | 0.01 | 0.0228176 | 0.509565 | −6.86e−05 | +0.126, +0.021, +0.000 |
| `layered` | 100 | 1.96565 | 43.9879 | −0.00588 | +0.057, +0.048, +0.000 |

Largest difference: 0.31 %. Both codes solve on the same pixels, so what separates them is the discretization, and
`bounds.py` shows its size without the reference. Finite elements give a tensor above the exact one,
and the cell with the inverse conductivities gives one below (Keller 1964). On this mesh the two are
0.08 % to 0.90 % apart, the widest for `oblique` at 0.01 and 100, and **all 32 diagonal terms of the
reference are between them**.

With each pixel split into 2 x 2 squares (`--refine 2`, `rectangles` and `circles` at 0.2 and 5), the bounds are 0.04 %
to 0.06 % apart and the values are within 0.016 % of the reference. At 0.2 the reference is then 0.01 % to 0.02 % above
the upper bound, and at 5 it is on it: it is itself a finite-element solution on the grid of pixels, a little above
the exact one.

Fewer pixels (one of each 2, 4 and 8; differences of xx and yy to the reference of the full image):

| Image, ratio | 400 pixels a side | 200 | 100 | 50 |
| --- | --- | --- | --- | --- |
| `rectangles`, 0.2 | +0.030, +0.027 | +0.056, −0.041 | +0.119, +0.419 | +0.216, +0.070 |
| `rectangles`, 5 | +0.036, +0.045 | +0.230, +0.165 | +0.036, +0.428 | +0.861, +0.825 |
| `circles`, 0.2 | +0.017, +0.015 | −0.042, −0.017 | +0.089, +0.045 | +0.108, +0.233 |
| `circles`, 5 | +0.037, +0.041 | +0.173, +0.221 | +0.337, +0.320 | +0.546, +0.836 |

**Accepted tolerance:** 0.5 % on the full images, about the width of the bounds. The CI runs `oblique` with one pixel of
each four and the laminates (`modules/pde/tests/integration/test_image_effective_conductivity.py`), in
series and with two processes. A full image takes about a minute.
