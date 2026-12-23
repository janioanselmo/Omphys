# A ±45° laminate

A carbon/epoxy strip whose layers alternate between +45° and −45° from its
length, between a hot and a cold end. Every layer is the same material: only its
`orientation` changes (ADR 0048). Each layer alone would push heat sideways; in
the balanced stack those cross flows cancel, except near the free edges, where
they turn from one layer into the other. The example checks the effective
conductivity and the temperature at the edges against a closed form.

```bash
omphys run examples/thermal/angle_ply_laminate/model.yaml   # results in results/angle_ply_laminate/
```

The model is the upper half of a [+45/−45]s laminate (+45 outside, −45 inside).
Its mid-plane is a principal plane of every layer, so the half may be cut there
and insulated. The width may not be halved: y = 0 is no principal plane of a
layer at ±45° (see [the theory page](../../../docs/theory/anisotropy.md#boundary-conditions-and-interfaces)).

## Data

| Quantity | Symbol | Value |
| --- | --- | --- |
| Conductivity along the fibres | k₁ | 3.50 W/(m·K) |
| Conductivity across the fibres | k₂ | 0.79 W/(m·K) |
| Length, width | L, w | 20 mm, 4 mm |
| Thickness of each oriented layer (several prepreg plies) | t | 0.5 mm |
| Ends | | 40 °C, 20 °C |

The conductivities are λ = ρ c_p a from the measured density, heat capacity and
diffusivities of a unidirectional HTS40/epoxy laminate with 60.3 % of fibres by
volume at 20 °C (S. Bard et al., *Materials* 12(7), 1084, 2019, Table 1,
[doi:10.3390/ma12071084](https://doi.org/10.3390/ma12071084)): 1500 × 1023 ×
2.28e-6 along and 1500 × 1023 × 0.516e-6 across. The transverse value is used in
both transverse directions. The dimensions and temperatures are illustrative.

## Closed form

In the axes of the strip a layer at ±45° has

```text
K_xx = K_yy = (k₁ + k₂)/2 = 2.145 W/(m·K)      K_xy = ±(k₁ − k₂)/2 = ±1.355 W/(m·K)
```

Away from the ends, T = T₀ + G x + θ(y, z), with z measured from the interface.
K_yy is the same in both layers, so θ solves one Laplace equation,
K_yy θ_yy + k₂ θ_zz = 0, with no flux at z = ±t and, at the free edges
y = ±w/2, K_yy θ_y = −K_xy G, which changes sign with the layer. A sine series
in z satisfies all of it:

```text
λ_n = (2n + 1) π / (2t)    μ_n = λ_n √(k₂/K_yy)    b_n = 2/(λ_n t)    n = 0, 1, 2, ...

θ(y, z) = −(K_xy/K_yy) G Σ (b_n/μ_n) sin(λ_n z) sinh(μ_n y) / cosh(μ_n w/2)      (K_xy of the +45° layer)
k_eff   = K_xx − (K_xy²/K_yy) Σ (b_n²/2) tanh(μ_n w/2) / (μ_n w/2)
```

The edge effect fades over 1/μ₀ ≈ 0.5 mm, about one layer thickness. A very wide
strip conducts as K_xx, the layers in parallel. A very narrow one conducts as a
single ply at 45° with insulated edges, 2 k₁k₂/(k₁ + k₂) = 1.289 W/(m·K).

## Results

The conductivity is measured as on a test bench: the heat flow over the mean
gradient between two points away from the ends (`gauge_a`, `gauge_b`).

| | Omphys | Closed form |
| --- | --- | --- |
| k_eff of the laminate | 1.956 W/(m·K) | 1.954 W/(m·K) |
| k_eff with both layers at +45° | 1.289 W/(m·K) | 1.289 W/(m·K) |
| Temperature at the edge y = w/2, less that on the axis: outer face | +0.387 K | +0.387 K |
| The same on the mid-plane | −0.388 K | −0.387 K |

Turning the strip half a turn about its length, (y, z) → (−y, −z), swaps the two
layers, so the profile on the mid-plane (`inner_line`) is the one on the outer
face (`outer_line`) read backwards.

`modules/heat/tests/integration/test_heat_anisotropic_examples.py` checks the
conductivities, both profiles and this symmetry.
