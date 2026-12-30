# RF ablation of liver with a needle electrode

Three physics on one mesh: quasi-static electric currents (`electric_currents`),
Pennes bioheat (`bioheat`, module `omphys-bio`) with Arrhenius thermal damage,
tied by Joule heating (`joule_heating`). The tissue conductivity rises with the
temperature, σ(T), so the electric and heat physics form one coupled group,
solved to a fixed point at every time step. Theory: `docs/theory/bioheat.md`
(sections *Thermal damage* and *Specific absorption rate*).

```bash
python examples/bio/rf_ablation/make_step.py      # liver.step (needs Gmsh)
omphys run examples/bio/rf_ablation/model.yaml    # about 40 s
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
- **Study:** 120 s, backward Euler, steps of 5 s; fields and probes every
  20 s (`output_every: 4`). Mesh 1 mm: coarse next to a 0.75 mm needle, so that
  the example runs in CI; see *How far from the converged answer*.

## Results (11/12/2026, serial and `mpirun -n 2`)

| Quantity | Value | Check |
| --- | --- | --- |
| current through the tip | 0.13510 A | equal to the current into the grounded faces, to 1e-6 |
| Joule power | 2.9722 W | equal to U I = 22 V × 0.13510 A, to 1e-6 |
| impedance U / I | 162.8 Ω | |
| peak temperature | 87.2 °C, at the needle's end | below 100 °C: σ(T) stays on its line, no boiling |
| peak damage Ω | 8.4e3 | |
| lesion volume (Ω ≥ 1) | 0.738 cm³ | `region_quantities` of the manifest |

`modules/bio/tests/integration/test_bio_rf_ablation_example.py` runs this
model and checks the first two lines, the temperature range and the lesion.
No closed form exists for the coupled ablation; the pieces are verified
separately (the Joule coupling with σ(T) by its energy balance, the damage
integral and the lesion volume against closed forms, see the theory page).

## How far from the converged answer

An independent program, NGSolve, solved the same problem with its mesh and time step converged
([`rf_ablation_reference`](../../../benchmarks/validation/rf_ablation_reference/README.md)):

| Quantity at 120 s | This example | Converged | Difference |
| --- | --- | --- | --- |
| current | 0.13510 A | 0.13045 A | +3.6 % |
| impedance | 162.8 Ω | 168.6 Ω | −3.4 % |
| peak temperature | 87.2 °C | 89.4 °C | −2.2 K |
| lesion volume | 0.738 cm³ | 0.676 cm³ | **+9.2 %** |

So **do not quote the numbers of this example**: they are for learning the model. On finer meshes
Omphys gives the converged ones (lesion within 0.01 %). Here the mesh is the main error
(times of one PC, one process):

| Change of `model.yaml` | Peak temperature | Lesion | Time |
| --- | --- | --- | --- |
| none | 87.2 °C | +9.2 % | 7 s |
| `max_size: 0.5 mm` | 87.5 °C | +1.2 % | 26 s |
| `max_size: 0.25 mm` | 88.5 °C | −1.4 % | 78 s |
| `degree: 2` in both physics, `scheme: crank_nicolson` | 89.0 °C | +0.5 % | @t2@ s |
| the same, with cells of 0.2 mm on `active_tip` | 89.3 °C | +0.02 % | @t3@ s |

The lesion of the second line is right by chance: its temperature is still 1.9 K low. Degree 2 needs a version after
1.5.0: before, the damage between the nodes was wrong on this mesh
([bioheat theory](../../../docs/theory/bioheat.md)).

## What to look at

- `ablation_tissue.xdmf` (ParaView, Xdmf3 reader): the temperature, hottest at
  the end of the needle (r = 0, z = 15 mm), where the current crowds.
- `ablation_tissue_thermal_damage.xdmf`: Ω; the lesion, Ω ≥ 1, is elongated
  along the active tip: on the nodes of this mesh it reaches r = 4.0 mm and runs
  from z = 12 mm to 27 mm.
- `ablation_tissue_specific_absorption_rate.xdmf`: SAR = σ|∇V|²/ρ in W/kg.
- `ablation_tissue_probes.csv`: the temperature 2 mm beside the tip
  (`beside_tip`), 47.4, 53.7, 59.4 and 71.5 °C at 20, 40, 60 and 120 s, and the
  radial profile at mid-tip (`across`).

## Limits

The liver's thermal values are those of the library at 37 °C (the run warns
that the tissue leaves their range); no vaporization above 100 °C; RF power
held at a constant voltage, not regulated by impedance or temperature as a
generator would. The solution was compared with another program, not with an ablation in tissue.
This is a model, not a treatment plan.
