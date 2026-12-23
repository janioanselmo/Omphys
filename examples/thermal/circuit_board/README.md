# A component on a printed circuit board

A 2 W component on a 100 mm board cooled by air on both faces. Two thin copper
planes carry the heat along the board, while the glass/epoxy between them blocks
it across: as one homogeneous material, the board conducts 67 times better in its
plane than through it. The conductivity is given by its three `principal` values
(ADR 0048), and the temperatures are checked against a double cosine series.

```bash
omphys run examples/thermal/circuit_board/model.yaml   # results in results/circuit_board/
```

The model is a quarter of the board. The cuts x = 0 and y = 0 are planes of
symmetry of the board, of the component and of the material (its principal axes
are x, y, z). The last one is needed too: see
[the theory page](../../../docs/theory/anisotropy.md#boundary-conditions-and-interfaces).

## Data

| Quantity | Symbol | Value |
| --- | --- | --- |
| Board | 2a × 2a × H | 100 × 100 × 1.59 mm |
| Component footprint | 2c × 2c | 15 × 15 mm |
| Power | P | 2 W |
| Copper planes, total thickness | t | 2 × 35 µm = 70 µm |
| Conductivity of copper, of FR-4 | k_Cu, k_FR4 | 390, 0.25 W/(m·K) |
| Heat transfer coefficient on both faces | h | 10 W/(m²·K) |
| Air temperature | T_air | 25 °C |

The board thickness, copper and conductivities are those of
["Conduction heat transfer in a printed circuit board"](https://www.electronics-cooling.com/1998/05/conduction-heat-transfer-in-a-printed-circuit-board/),
*Electronics Cooling*, May 1998. They are representative, not a measurement of one
board: published values for FR-4 differ, and the article, on the evidence of
measurements, counts only the continuous planes and leaves out the signal traces.
The size of the board, the power and the air are illustrative.

## Conductivity of the board

Copper and FR-4 conduct in parallel in the plane, and in series through it:

```text
k_in      = (k_Cu t + k_FR4 (H − t)) / H     = 17.41 W/(m·K)
k_through = H / (t/k_Cu + (H − t)/k_FR4)     = 0.2615 W/(m·K)
```

The article gives 17.4 and 0.26 W/(m·K). The model computes both in `parameters`.
Treating the stack as one material does not say where the copper lies, so the
temperature within a fraction of the thickness of the component is only
approximate.

## Closed form

For the quarter board, with the flux q = P/(4c²) on the footprint at z = H:

```text
T − T_air = q Σ_m Σ_n X_m X_n φ_mn(z) cos(mπx/a) cos(nπy/a)
X_0 = c/a,  X_n = 2 sin(nπc/a) / (nπ)
γ = (π/a) √((m² + n²) k_in/k_through),  r = h/(k_through γ)
φ_mn(z) = (cosh γz + r sinh γz) / (k_through γ (sinh γH + r cosh γH) + h (cosh γH + r sinh γH))
φ_00(z) = (1 + h z/k_through) / (h (2 + h H/k_through))
```

## Results

| Probe | Omphys | Closed form | Isotropic, 17.41 | Isotropic, 0.2615 |
| --- | --- | --- | --- | --- |
| `component`, centre of the footprint | 66.61 °C | 66.58 °C | 52.68 °C | 340.7 °C |
| `below`, on the other face | 46.08 °C | 46.06 °C | 52.27 °C | 314.4 °C |
| `edge`, middle of an edge of the board | 33.22 °C | 33.22 °C | 33.29 °C | 25.02 °C |

The last two columns are the same series with a single conductivity. With the
in-plane value the component comes out 14 K too cold, and with the
through-plane one the heat cannot spread and it is far too hot: neither scalar
stands in for the tensor.

With so much anisotropy the mesh matters more than usual. Near the component:

| Mesh | `component` | `below` | `edge` |
| --- | --- | --- | --- |
| 1.5 mm, P2 | 66.46 °C | 45.90 °C | 33.22 °C |
| 1.0 mm, P2 | 66.42 °C | 46.08 °C | 33.22 °C |
| 0.75 mm, P2 (the model) | 66.61 °C | 46.08 °C | 33.22 °C |
| 1.5 mm, P3 | 66.63 °C | 46.10 °C | 33.22 °C |
| Closed form | 66.58 °C | 46.06 °C | 33.22 °C |

`modules/heat/tests/integration/test_heat_anisotropic_examples.py` checks the
three temperatures and the heat balance.
