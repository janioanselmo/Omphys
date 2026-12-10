# Consecutive reactions in a catalyst slab (two species)

A species A diffuses from a fluid into a porous catalyst slab (1 mm from the
surface to the plane of symmetry) and reacts to B, `A → B` at the rate
`k₁ c_A`; B reacts on, `B → products` at `k₂ c_B`, and diffuses back out to the
fluid, which sweeps it away (`c_B = 0` at the surface).

```bash
omphys run examples/species/consecutive_reactions/model.yaml
```

Each species is one `species_transport` physics with its own field name
(`field: c_a`, `field: c_b`; ADR 0035). The reaction appears twice, as it
should: a `reaction` of rate constant `k₁` on A (consumption) and a
`species_source` on B whose production rate `k₁ c_A` reads A's concentration.
B has its own diffusivity, given by a `diffusion` source (the material's
`diffusivity` is A's). A reads nothing from B, so the step solves A first and
then B, once (one-way, ADR 0018); a reversible reaction (B also back to A) would
make them a coupled group, iterated to convergence.

| | A | B |
| --- | --- | --- |
| diffusivity `D` | 10⁻⁹ m²/s | 5 × 10⁻¹⁰ m²/s |
| rate constant | `k₁` = 4 × 10⁻³ 1/s | `k₂` = 10⁻³ 1/s |
| at the surface | `c₀` = 2 mol/m³ | 0 |

## What to expect

With `mᵢ = sqrt(kᵢ / Dᵢ)` (`m₁ L` = 2, `m₂ L` = 1.414) and
`α = k₁ c₀ / (cosh(m₁ L) (k₂ − D_B m₁²))`:

```
c_A(x) = c₀ cosh(m₁ (L − x)) / cosh(m₁ L)
c_B(x) = α [cosh(m₁ (L − x)) − cosh(m₁ L) cosh(m₂ (L − x)) / cosh(m₂ L)]
```

| Quantity | Exact | Where |
| --- | --- | --- |
| `c_A` at the centre | 0.531604 mol/m³ | `steady_a_probes.csv`, last point |
| `c_B` at the centre | 1.546367 mol/m³ | `steady_b_probes.csv`, last point |
| `c_B` at mid-depth | 1.348649 mol/m³ | `steady_b_probes.csv`, third point |
| `molar_flow` of A, surface | −3.85611 × 10⁻⁶ mol/(m²·s) | manifest, enters the slab |
| `molar_flow` of B, surface | +2.68675 × 10⁻⁶ mol/(m²·s) | manifest, leaves the slab |

The difference of the two flows, 1.16936 × 10⁻⁶ mol/(m²·s), is the B consumed
by the second reaction. The flows are per square metre of surface (a 1D model).
The test `modules/species/tests/integration/test_species_example.py` checks the
numbers above.
