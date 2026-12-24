# Sorption in a slab

A porous slab 1 mm deep, empty at first, is exposed on one face to a fluid that holds
`c = 1 mol/m³` there. The species diffuses in, and the walls of the pores hold it as it passes: a
reversible exchange with a finite number of sites, the source `immobile_exchange` (ADR 0061). After
1000 s of uptake a second, stationary step gives the state it tends to.

```bash
omphys run examples/species/sorption_in_a_slab/model.yaml
```

At every point `sorbed` follows `d(sorbed)/dt = k c (n − sorbed) − p sorbed`, and what it gains `c`
loses.

| | |
| --- | --- |
| diffusivity `D` | 10⁻⁹ m²/s |
| capacity `n` | 1000 mol/m³ |
| capture constant `k` | 4 × 10⁻³ m³/(mol·s) |
| release constant `p` | 1 1/s |

## What to expect

The exchange takes about a second and the diffusion about an hour, so `sorbed` follows `c`, and with
`k c ≪ p` few sites are taken: the slab behaves as one with `K = k n / p = 4` times more room, and
the uptake is diffusion with `D_eff = D / (1 + K)` = 2 × 10⁻¹⁰ m²/s,

```
M(t) = (1 + K) c₀ L [1 − Σ 8 / ((2m+1)² π²) exp(−D_eff (2m+1)² π² t / 4L²)]
```

At equilibrium `sorbed = k c n / (k c + p)` = 3.98406 mol/m³ exactly.

| | Expected | Computed |
| --- | --- | --- |
| total amount after 1000 s, `c_total_amount` | 2.5204 × 10⁻³ mol/m² | 2.5152 × 10⁻³ mol/m² |
| at equilibrium, `sorbed_amount` | 3.984064 × 10⁻³ mol/m² | 3.984064 × 10⁻³ mol/m² |

The first formula is the limit of `k c ≪ p`; here `k c / p` reaches 4 × 10⁻³, and the sites hold
slightly less.

Without the exchange the slab would be 93 % full after 1000 s. The amounts are per m² of the exposed
face (a 1D model). The field `sorbed` is in `soak_step1_uptake_sorbed.xdmf`, the total in time in
`soak_step1_uptake_regions.csv` (`held`). The test
`modules/species/tests/integration/test_species_example.py` checks the numbers above.
