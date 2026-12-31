# Validation cases (cross-comparison with other codes and experiments)

How to set up a comparison: `docs/how-to/compare-with-another-code.md`. The headline numbers
are checked by `omphys bench --file benchmarks/validation/benchmarks.yaml` (ADR 0047; cases
without their private data are skipped); the full comparisons are the `compare.py` scripts.

Cross-checks against an independent reference solution are run internally; the repository
publishes only relative differences. The reference solutions (tables, model files and the
scripts that produce them) are not distributed: each case reads them from git-ignored
files (`reference/*.local.csv`, `*.local.yaml`), and its integration test and `omphys bench`
check are skipped without them.

| Case | Reference | Question |
| --- | --- | --- |
| [`heat_plate_reference`](heat_plate_reference/README.md) | Independent reference solution (private tables) | Temperatures and boundary heat flows of a steel plate with a heated copper block, stationary and transient |
| [`heat_interface_reference`](heat_interface_reference/README.md) | Independent reference solution (private tables) | The same problem: heat flow through the copper/steel interface (ADR 0020), on both sides |
| [`heat_contact_reference`](heat_contact_reference/README.md) | Independent reference solution (private tables) | The same problem with a contact resistance on the interface (ADR 0020, class 2): contact flow, jump and temperatures, stationary and transient |
| [`petri_electrodes_reference`](petri_electrodes_reference/README.md) | Author's unpublished reference model (values and results kept out of the repository) | Two electrodes in saline in a Petri dish, DC current, Joule heating, electric physics on part of the regions (ADR 0025); with taped edges (2026-12-12) the Joule power converges in both codes and agrees to 0.01 %, the temperature rise at 20 s to 0.1 % |
| [`pef_flow_chamber_reference`](pef_flow_chamber_reference/README.md) | Author's unpublished reference model (values and tables kept out of the repository) | Plane flow chamber between parallel-plate electrodes: uniform field, duty-averaged Joule heating, prescribed Poiseuille convection in the `pde` physics; outlet temperatures and energy balance over a sweep of voltages, flow rates and repetition rates |
| [`radiant_oven_reference`](radiant_oven_reference/README.md) | Independent reference solution (private tables) | Temperatures and heat flows of a closed radiant cavity (surface-to-surface radiation, ADR 0022 test 13), stationary and transient |
| [`capacitor_fringing_reference`](capacitor_fringing_reference/README.md) | NGSolve (open, below) | Capacitance matrix, charges, energies, potential and field of a disc capacitor with fringing field and two dielectrics (`electrostatics`, axisymmetric) |
| [`plate_hole_reference`](plate_hole_reference/README.md) | NGSolve (open, below) | Reaction, displacements and stresses of a finite plate with a hole, plane stress and plane strain |
| [`thermal_stress_reference`](thermal_stress_reference/README.md) | Exact solutions and NGSolve (open, below) | Thermal stress of two steels bonded to each other, with properties that follow the temperature: a strip, a cylinder, a joint in a hot pipe and a pad on a plate (3D) (`heat_transfer`, `solid_mechanics`, `thermal_expansion`) |
| [`solid_open_reference`](solid_open_reference/README.md) | Exact and published answers and NGSolve (open, below) | Linear buckling, natural frequencies, large strains (compressible and nearly incompressible) and motion in time of solids, in fourteen small cases (`solid_mechanics`) |
| [`waveguide_iris_reference`](waveguide_iris_reference/README.md) | Mode matching and NGSolve (open, below) | S11 and S21, modulus and phase, of an inductive iris in a WR-90 guide, 8.5 to 12 GHz (`electromagnetic_waves`, ports) |
| [`waveguide_capacitive_iris_reference`](waveguide_capacitive_iris_reference/README.md) | Mode matching and NGSolve (open, below) | The same guide with a slot across its width, full of air or of a dielectric with losses: a field that varies over the width and the height; power absorbed |
| [`rf_ablation_reference`](rf_ablation_reference/README.md) | Exact solutions and NGSolve (open, below) | Radiofrequency ablation of liver: current, impedance, power, temperatures, damage and lesion in time (`electric_currents`, `bioheat`, `joule_heating`, axisymmetric); a published study with its printed data |
| [`hydrogen_permeation_reference`](hydrogen_permeation_reference/README.md) | Series and FESTIM (open, below) | Downstream flow of hydrogen through a slab, with and without a trap (`species_transport`, trapped hydrogen as a second species) |
| [`hydrogen_thermal_diffusivity_reference`](hydrogen_thermal_diffusivity_reference/README.md) | Manufactured solution and FESTIM's published error (open, below) | Hydrogen diffusion with an Arrhenius diffusivity in a temperature gradient solved by `heat_transfer` |
| [`cylinder_vortex_shedding`](cylinder_vortex_shedding/README.md) | FeatFlow's published values and the DFG intervals (public) | Drag, lift, recirculation length and pressure difference of a cylinder in a channel at Re 20 (DFG 2D-1), and with the Strouhal number at Re 100 (2D-2, BDF2), with a study of the mesh and of the time step (`laminar_flow`) |
| [`heated_cube`](heated_cube/README.md) | Published Nusselt numbers (Lo, Young and Murugesan 2005, public) | Natural convection of air in a cube at Ra 1e3 to 1e5, stationary and from rest: a flow coupled with the temperature in 3D, segregated and monolithic |
| [`flow_3d_open_reference`](flow_3d_open_reference/README.md) | Published values and NGSolve (open, below) | Two flows in 3D: a cylinder across a square duct at Re 20 (DFG 3D-1Z: drag, lift, pressure difference) and air in a cube heated on one side, Ra 1e3 to 1e5 (`laminar_flow`, `heat_transfer`) |
| [`microstructure_conductivity`](microstructure_conductivity/README.md) | Published effective conductivities (DaRUS-5120, CC BY 4.0, public) | Effective conductivity tensor of four segmented images with periodic sides, at four contrasts (`pde`, meshes made from the pixels) |

## Open references (ADR 0054)

Some cases are also redone with an **open-source** finite-element code, whose values can be
published and cited next to Omphys's: the scripts are in `<case>/reference_open/`, the tool
is a test-only dependency group (`uv run --group reference ...` for scikit-fem,
`uv run --only-group reference-ngsolve ...` for NGSolve), and a weekly workflow
(`open-reference.yml`, `open_reference_check.py`) reruns the quick configurations. These
comparisons never read the private tables of the internal reference.

| Case | Open code | What is compared |
| --- | --- | --- |
| [`heat_plate_reference`](heat_plate_reference/README.md#open-reference-scikit-fem-adr-0054) | scikit-fem 12.0.2 ([DOI 10.21105/joss.02369](https://doi.org/10.21105/joss.02369)) | points, cut line, boundary flows; stationary and transient; each code on its own meshes |
| [`heat_contact_reference`](heat_contact_reference/README.md#open-reference-scikit-fem-adr-0054) | scikit-fem 12.0.2 | contact flow and jump, points, diagonal, boundary flows; stationary and transient |
| [`petri_electrodes_reference`](petri_electrodes_reference/README.md#open-reference-scikit-fem-adr-0054) | scikit-fem 12.0.2 | current, potential and temperature rise at the probes, on the same meshes; example (fictitious) parameters |
| [`capacitor_fringing_reference`](capacitor_fringing_reference/README.md#open-reference-ngsolve-adr-0054) | NGSolve 6.2.2608 (ASC Report 30/2014; Netgen: [DOI 10.1007/s007910050004](https://doi.org/10.1007/s007910050004)) | capacitance matrix, charges, energies, potential and field at points; each code on its own meshes |
| [`plate_hole_reference`](plate_hole_reference/README.md#open-reference-ngsolve-adr-0054) | NGSolve 6.2.2608 | reaction, displacements, von Mises stress; circular hole and the polygon of the Omphys mesh |
| [`thermal_stress_reference`](thermal_stress_reference/README.md#open-reference-ngsolve-adr-0054) | NGSolve 6.2.2608 | temperature, displacement, von Mises stress, mean hoop stress, reaction; each code on its own meshes |
| [`solid_open_reference`](solid_open_reference/README.md#open-reference-ngsolve-adr-0054) | NGSolve 6.2.2608 | load factors, frequencies, displacements, stress components, pressure, forces, energies; each code on its own meshes and time steps |
| [`flow_3d_open_reference`](flow_3d_open_reference/README.md#open-reference-ngsolve-adr-0054) | NGSolve 6.2.2608 | drag, lift, pressure difference, velocities; Nusselt number, largest velocities, temperatures; each code on its own meshes |
| [`waveguide_iris_reference`](waveguide_iris_reference/README.md#open-reference-ngsolve-adr-0054) | NGSolve 6.2.2608 | S11 and S21, modulus and phase, at eight frequencies; each code on its own meshes, with ports of its own |
| [`waveguide_capacitive_iris_reference`](waveguide_capacitive_iris_reference/README.md#open-reference-ngsolve-adr-0054) | NGSolve 6.2.2608 | S11 and S21, modulus and phase, at three frequencies, without and with losses; power absorbed |
| [`rf_ablation_reference`](rf_ablation_reference/README.md#open-reference-ngsolve-adr-0054) | NGSolve 6.2.2608 | current, impedance, power, temperatures, damage and lesion at six instants; each code on its own meshes and time steps |
| [`hydrogen_permeation_reference`](hydrogen_permeation_reference/README.md#open-reference-festim-adr-0054) | FESTIM 1.4.2 ([DOI 10.1016/j.ijhydene.2024.03.184](https://doi.org/10.1016/j.ijhydene.2024.03.184)), run by hand in an environment of its own | downstream flow at seven instants, same meshes and steps; the series, over the whole curve |
| [`hydrogen_thermal_diffusivity_reference`](hydrogen_thermal_diffusivity_reference/README.md#open-reference-festim-adr-0054) | FESTIM 1.4.2, and the value printed in its V&V book ([hdl 1721.1/156690.3](https://hdl.handle.net/1721.1/156690.3)) | L2 error against the manufactured solution, same meshes |

Each case is a folder `<name>/` with `model.yaml` (or a model template), a comparison
script, a `README.md` that follows this template and, kept out of git, the reference's
tables in `reference/*.local.csv` or its values in `reference.local.yaml`. A case whose
model is private (`petri_electrodes_reference`, `pef_flow_chamber_reference`) keeps no
values in git either: a model template with every value as a `$parameter`, a parameter
template, and the values in a git-ignored `*.local.yaml` (results in the README as
relative differences only).

```markdown
# <Case name>

- **Reference:** <publication, or "independent reference solution" (private files in
  `reference/`, not distributed)>.
- **Question:** <what the comparison shows>.

## Problem
Geometry (with a picture naming regions and boundaries), materials (values, units,
source), conditions and sources, study (stationary or transient: span, output times).

## Settings in each code
| | Reference | Omphys |
|---|---|---|
| Element degree | | |
| Meshes (elements, min/max size) | | |
| Solver tolerance | | |
| Time scheme and step | | |

## Quantities compared
Point values, cut lines, boundary integrals, extremes (with units).

## Result
Differences (Omphys - reference, absolute and relative) on each mesh, the reference's own
mesh spread, accepted tolerance and why.
```
