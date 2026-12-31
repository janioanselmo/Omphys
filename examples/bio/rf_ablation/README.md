# RF ablation of liver with a needle electrode

Three physics on one mesh: quasi-static electric currents (`electric_currents`),
Pennes bioheat (`bioheat`, module `omphys-bio`) with Arrhenius thermal damage,
tied by Joule heating (`joule_heating`). The tissue conductivity rises with the
temperature, σ(T), so the electric and heat physics form one coupled group,
solved to a fixed point at every time step. Theory: `docs/theory/bioheat.md`
(sections *Thermal damage* and *Specific absorption rate*).

```bash
python examples/bio/rf_ablation/make_step.py      # liver.step (needs Gmsh)
omphys run examples/bio/rf_ablation/model.yaml    # about 25 s
```

`liver.step` is in the repository, so the first line is needed only to change
the geometry.

## The model

- **Geometry** (`make_step.py`), axisymmetric (r, z): a cylinder of liver,
  20 mm in radius and 40 mm tall, around a needle 1.5 mm across (17 gauge) that
  enters from the top face down to z = 15 mm. The lowest 10 mm of the needle are
  bare (`active_tip`: the side up to z = 25 mm and the end face); above it the
  shaft is insulated.
- **Electric:** 22 V (RMS) on the active tip; the far faces (`side`, `bottom`,
  `top`) are the ground of the dispersive pad. The shaft and the axis carry no
  current.
- **Heat:** the far faces stay at 37 °C; no heat enters the needle (Chang and
  Nguyen 2004 neglect it). Blood at 37 °C perfuses the liver, and the perfusion
  dies with the damage, ω_b = ω_b0 e^(−Ω) (`perfusion_damage: exponential`).
- **Tissue:** `bio/liver` from the library (thermal values, perfusion,
  metabolic heat, and the Arrhenius pair A = 7.39e39 1/s, E_a = 2.577e5 J/mol
  of Kim, Jacques et al. 1996 as used by Chang and Nguyen 2004), with the
  electrical conductivity replaced by σ(T) at RF.
- **σ(T):** σ_0 (1 + α (T − 37 °C)), σ_0 = 0.134 S/m (Chang and Nguyen 2004,
  liver at 37 °C), α = 2 %/°C (the value most RF ablation models use, Berjano
  2006), written as the two-point table 0.134 S/m at 37 °C, 0.30284 S/m at
  100 °C: exact between the points, constant above 100 °C. The library's
  conductivity (Gabriel 1996, below 100 Hz) does not apply at 500 kHz.
- **Study:** 120 s, Crank–Nicolson, steps of 5 s; fields and probes every
  20 s (`output_every: 4`). Elements of degree 2; mesh 1 mm, 0.2 mm on the bare tip, at
  whose ends the current crowds; see *How far from the converged answer*.

## Results (30/12/2026, serial; the same with `mpirun -n 2`)

| Quantity | Value | Check |
| --- | --- | --- |
| current through the tip | 0.13061 A | equal to the current into the grounded faces, to 1e-6 |
| Joule power | 2.8735 W | equal to U I = 22 V × 0.13061 A, to 1e-6 |
| impedance U / I | 168.4 Ω | |
| peak temperature | 89.3 °C, at the needle's end | below 100 °C: σ(T) stays on its line, no boiling |
| peak damage Ω | 1.44e4 | |
| lesion volume (Ω ≥ 1) | 0.676 cm³ | `region_quantities` of the manifest |

`modules/bio/tests/integration/test_bio_rf_ablation_example.py` runs this
model and checks the first two lines, and the peak temperature and the lesion against those below.
No closed form exists for the coupled ablation; the pieces are verified
separately (the Joule coupling with σ(T) by its energy balance, the damage
integral and the lesion volume against closed forms, see the theory page).

## How far from the converged answer

An independent program, NGSolve, solved the same problem with its mesh and time step converged
([`rf_ablation_reference`](../../../benchmarks/validation/rf_ablation_reference/README.md)):

| Quantity at 120 s | This example | Converged | Difference |
| --- | --- | --- | --- |
| current | 0.13061 A | 0.13045 A | +0.13 % |
| impedance | 168.4 Ω | 168.6 Ω | −0.13 % |
| peak temperature | 89.32 °C | 89.43 °C | −0.11 K |
| lesion volume | 0.6758 cm³ | 0.6757 cm³ | +0.02 % |

That the lesion agrees so well is partly luck: with the small cells spread over 5 mm around the tip it is
0.5 % too small. Count on about 0.5 %.

What the mesh and the time step do (times of one PC, one process):

| `model.yaml` | Peak temperature | Lesion | Time |
| --- | --- | --- | --- |
| as it is | 89.3 °C | +0.02 % | 25 s |
| without the `refinements` | 89.0 °C | +0.5 % | 25 s |
| degree 1, no `refinements`, backward Euler (this example up to 1.6) | 87.2 °C | **+9.2 %** | 7 s |
| the same with `max_size: 0.5 mm` | 87.5 °C | +1.2 % | 26 s |
| the same with `max_size: 0.25 mm` | 88.5 °C | −1.4 % | 78 s |

The lesion of the fourth line is right by chance: its temperature is still 1.9 K low. Use degree 2 with
1.6.0 or later: before, the damage between the nodes was wrong on a coarse mesh
([bioheat theory](../../../docs/theory/bioheat.md)).

## What to look at

- `ablation_tissue.xdmf` (ParaView, Xdmf3 reader): the temperature, hottest at
  the end of the needle (r = 0, z = 15 mm), where the current crowds.
- `ablation_tissue_thermal_damage.xdmf`: Ω; the lesion, Ω ≥ 1, is elongated
  along the active tip: on the nodes of this mesh it reaches r = 4.0 mm and runs
  from z = 12 mm to 27 mm.
- `ablation_tissue_specific_absorption_rate.xdmf`: SAR = σ|∇V|²/ρ in W/kg.
- `ablation_tissue_probes.csv`: the temperature 2 mm beside the tip
  (`beside_tip`), 47.9, 54.6, 60.4 and 72.4 °C at 20, 40, 60 and 120 s, and the
  radial profile at mid-tip (`across`).

## Limits

The liver's thermal values are those of the library at 37 °C (the run warns
that the tissue leaves their range); no vaporization above 100 °C; RF power
held at a constant voltage, not regulated by impedance or temperature as a
generator would. The solution was compared with another program, not with an ablation in tissue.
This is a model, not a treatment plan.
