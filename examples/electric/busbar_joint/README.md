# Two copper busbars with a contact resistance at the joint

Stationary electric currents through two copper bars joined end to end. The
joint is an interface between the two solids of a STEP file with an
`electrical_contact` condition: the current density is continuous across it and
the potential jumps by `R_c J_n` (ADR 0020, PR 8). It checks `omphys run`
against resistances in series, through the `current` and `contact_power` in
`manifest.json`.

```bash
python examples/electric/busbar_joint/make_step.py         # writes bars.step (needs Gmsh)
omphys run examples/electric/busbar_joint/model.yaml       # results in results/busbar_joint/
```

## Data

| Quantity | Symbol | Value |
| --- | --- | --- |
| Length of each bar | L1 = L2 | 50 mm |
| Cross-section | A | 10 mm × 5 mm = 5 × 10⁻⁵ m² |
| Electrical conductivity (copper, 293 K) | σ | 5.96 × 10⁷ S/m |
| Contact resistance (illustrative) | R_c | 10⁻⁹ Ω·m² (20 µΩ over A) |
| Voltage | U | 10 mV |

## Analytical solution

The current density is uniform, so each bar has a linear potential and the
resistances add up:

```text
R = L1/(σ A) + R_c/A + L2/(σ A) = 16.78 + 20.00 + 16.78 = 53.56 µΩ
I = U / R = 186.72 A
jump at the joint = I R_c / A = 3.734 mV
power dissipated in the joint = I² R_c / A = 0.6973 W
```

## What to look at

- `omphys run` prints the current through each face: −186.72 A through
  `terminal` (it enters), +186.72 A through `ground_end`, and through `joint`
  +186.72 A from `left_bar` to `right_bar` (and the opposite value the other
  way): the same current on every cut, to round-off.
- `contact_power` on `joint`: 0.6973 W, the Joule heat of the contact.
- The probe line (`steady_electric_probes.csv`) falls linearly from 10 mV to
  6.867 mV at the joint, jumps to 3.133 mV and falls to 0.
- `steady_electric.pvd` (VTK) holds the potential on the whole mesh as a
  discontinuous field: the jump shows in ParaView. With `xdmf` in
  `output.formats`, each bar is written to its own file instead.

To heat the bars with it, add a `heat_transfer` physics and a `joule_heating`
coupling: the Joule heat of the joint enters the heat equation on the same
interface, half on each side.
