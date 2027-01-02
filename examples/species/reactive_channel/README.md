# Reactive channel (species transport)

A species enters a channel (1 m long, 10 cm high) at 1 mol/m³ and is carried
by a uniform flow at `u` = 1 mm/s, while it disperses (`D` = 10⁻⁶ m²/s) and
decays at the first-order rate `k` = 10⁻³ 1/s. The walls have no condition, so
they are impermeable; the outlet has `outflow` (no diffusive flux: the species
leaves with the flow).

```bash
omphys run examples/species/reactive_channel/model.yaml
```

The cell Péclet number `u h / (2 D)` is 2.5 on the 1 cm mesh, so the plain
Galerkin method would oscillate; the advection source stabilises it with SUPG,
on by default (`streamline_stabilization: 0` would switch it off).

## What to expect

With a uniform flow and impermeable walls the concentration varies only along
`x` and solves `D c'' - u c' - k c = 0`, `c(0) = 1`, `c'(L) = 0`:

```
c(x) = B e^{λ₂ x} + A e^{λ₁ x},   λ₁,₂ = (u ± sqrt(u² + 4 k D)) / (2 D)
```

with `λ₂` = -0.99900 1/m (the plug-flow value `-k/u` = -1, nudged by
dispersion) and `A` negligible except in a 1 mm layer at the outlet. Hence

| Quantity | Exact | Omphys | Where |
| --- | --- | --- | --- |
| `c` at the outlet | 0.36861 mol/m³ | 0.36862 mol/m³ | `probes`, last point |
| `molar_flow`, outlet | +3.6861e-5 mol/(m·s) | +3.6861e-5 mol/(m·s) | manifest, leaves the channel |
| `molar_flow`, inlet | -1.00100e-4 mol/(m·s) | -1.00100e-4 mol/(m·s) | manifest, enters (`(u − D λ₂) H`) |
| consumed by the reaction | 6.324e-5 mol/(m·s) | 6.324e-5 mol/(m·s) | the difference |

The flows are per metre of depth (a plane 2D model). The consistent flows of the
inlet, outlet and walls add up to minus the consumption exactly; the test
`modules/species/tests/integration/test_species_example.py` checks the
numbers above.
