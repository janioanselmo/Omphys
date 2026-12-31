# ADR 0054: Open-source reference solvers redo validation cases next to each case, as test-only dependencies, cited by version and DOI, checked weekly

- **Status:** Accepted (pre-approved, 2026-12-13)
- **Date:** 2026-12-13
- **Ticket:** `OPEN_REFERENCE_SOLVERS`
- **Relates to:** ADR 0016 (maintenance), ADR 0047 (benchmarks and `omphys bench`),
  ADR 0050 (third-party open-source tools by licence class)

## Context

The cross-comparisons of `benchmarks/validation/` use an independent reference solution
computed internally with a commercial code. Its results may not be published nor named
(rule 9 of `CLAUDE.md`): the repository shows only relative differences, and a reader
cannot rerun the reference. The author asked for references that can be **named, cited
and published** (2026-12-13, list "Software FEM"), in addition to the internal one, which
continues. Open-source finite-element codes do that: anyone can rerun them, and their
values can be printed next to Omphys's.

The first such code is **scikit-fem** (Gustafsson and McBain, "scikit-fem: A Python
package for finite element assembly", *Journal of Open Source Software* 5(52), 2369,
2020, DOI [10.21105/joss.02369](https://doi.org/10.21105/joss.02369); BSD-3-Clause,
checked on the repository's licence for release 12.0.2 of 2026-06-05). It is pure Python
on NumPy and SciPy, installs from PyPI on Windows and Linux with no compiler, and shares
no code with FEniCSx (its own elements, quadrature, assembly and meshes), so an agreement
is evidence, not an echo. NGSolve (LGPL-2.1, H(curl), mechanics, flow) and MFEM (BSD-3,
high order, AMR) are the next candidates (ticket `OPEN_REFERENCE_SOLVERS`).

## Decision

1. **Where the scripts live.** Next to the case they redo, in
   `benchmarks/validation/<case>/reference_open/`: one `solve_<tool>.py` per tool (it
   builds the tool's own mesh, or reads the case's mesh file when the comparison is about
   the formulation; it writes `results_<tool>.json`), `results_omphys.json` (the Omphys
   numbers, extracted from `omphys run` outputs by `compare.py --from-runs`), and
   `compare.py` (both JSON files to
   `comparison_open.md`, with relative differences and the mesh convergence of each
   code). Shared helpers in `benchmarks/validation/open_reference_tools.py`. Nothing goes
   into `core/` or a module: these are benchmarks, not features.
2. **Test-only dependency.** The tools are a `uv` dependency group, `reference`, in the
   root `pyproject.toml` (`uv run --group reference ...`), never a dependency of a
   published package (ADR 0050, rule 9). The lock (`uv.lock`) pins their versions. A tool
   that needs conda or a compiler (NGSolve, MFEM) gets its own small environment file in
   its `reference_open/` folder.
3. **Citation.** Every `results_<tool>.json` records the versions of the tool and of its
   numeric stack (`open_reference_tools.versions()`). Each case README cites the tool by
   name, version, licence and the DOI of its reference publication, in its "Open
   reference" section; the JOSS paper (`JOSS_PAPER`) cites the same DOI. If the tool also
   has a DOI per release (Zenodo), the release DOI is added next to the paper's.
4. **Only Omphys and the open tool are compared in public.** An open-reference script
   never reads the private tables of the internal reference (`reference/*.local.csv`,
   `*.local.yaml`); when a case's own values are private (the Petri dish), it uses the
   fictitious example parameters already in the repository.
5. **CI: a weekly job, not a required check** (recommended and adopted). Workflow
   `open-reference.yml` runs on Mondays, by hand, and on pull requests that touch the
   open-reference files. It installs only the `reference` group (no FEM stack), reruns the
   coarse configuration of each case whose mesh the tool builds itself, and checks it
   against the committed `results_omphys.json` (relative 5e-4, a few times the measured
   gap between the coarse runs of the two codes) and against the committed
   `results_<tool>.json` (relative 1e-7: a change of the tool's own numbers, after an
   update, shows up). Script: `benchmarks/validation/open_reference_check.py`, about 5 s.
   The fine meshes and the Omphys side are rerun by hand in the FEM environment (the
   case's `run_variants.sh`, or `reference_open/run_omphys.sh`), as the other validation
   cases are.

## Alternatives considered

- **A job in every PR:** the coarse runs take seconds, but a new release of the tool
  would turn every unrelated PR red; the weekly job finds that without blocking work.
- **Run both codes in CI, with the FEM stack:** the integration job already takes most of
  the CI time; the Omphys numbers change only with a release or a change of the physics,
  and `results_omphys.json` is regenerated then.
- **The tools as an optional extra of a package (`omphys[reference]`):** would make them
  part of what Omphys distributes and promises to support; they are only a yardstick.
- **A separate repository for the comparisons:** easier to keep out of the main CI, but
  the comparison would drift away from the cases and the models it checks.

## Consequences

- Each redone case shows Omphys's values next to a citable open code's, with both codes'
  mesh convergence, which the private reference cannot give (ticket `JOSS_PAPER`).
- The first three cases (2026-12-13): `heat_plate_reference` (heat conduction, two
  materials, convection, stationary and transient), `heat_contact_reference` (thermal
  contact resistance on an interface, two temperatures, ADR 0020) and
  `petri_electrodes_reference` (DC electric currents on part of the regions with the
  potential on interior faces, Joule heating, transient heat; example parameters).
- Adding a tool: a group entry, `solve_<tool>.py` and `results_<tool>.json` in the
  cases it can do, its citation in the case READMEs, and a ticket with the licence checked
  on the version adopted (ADR 0050, rule 10).
- `uv.lock` grows by the group's packages (scikit-fem, meshio, pyamg); they are installed
  only when the group is asked for.

## Open questions

1. Should the weekly job also rerun the Petri dish, which needs a Gmsh mesh (the `gmsh`
   wheel on the runner) and takes about half a minute on the coarsest mesh? Proposed: not
   now; the committed JSON files keep the comparison reproducible by hand.
2. NGSolve next (LGPL-2.1, class 2 of ADR 0050, a test-only dependency): which cases
   first, electrostatics and linear elasticity (the ones scikit-fem would also do), or
   the H(curl) cases of `EM_HIGH_FREQUENCY_MODULE`?
3. Should `omphys bench` (ADR 0047) learn to read a `results_<tool>.json` as the expected
   values, so that the open comparison is one more `benchmarks.yaml` entry?
4. The finest scikit-fem P2 runs (222 000 unknowns, 300 transient steps) take about 40 min
   each with pyamg-preconditioned CG on a laptop; a finer yardstick would need a better
   preconditioner for P2 or a direct solver (e.g. MUMPS through petsc4py, which the
   `reference` group does not have). Worth it, or is the yardstick's mesh error (stated
   in each comparison) enough?

## Note (2026-12-23): NGSolve, the second open reference

- **Licence and version**, checked on the version adopted (ADR 0050, rule 10): NGSolve and
  Netgen 6.2.2608 (on PyPI since 2026-10-01), `LGPL-2.1-only` in the metadata of both wheels
  and LGPL-2.1 in both repositories
  ([NGSolve](https://github.com/NGSolve/ngsolve/blob/master/LICENSE),
  [Netgen](https://github.com/NGSolve/netgen/blob/master/LICENSE)): class 2, imported from a
  separately installed package by benchmark scripts only. They bring `netgen-occt` 7.8.1
  (Open CASCADE, LGPL-2.1 with its exception) and `ngsolve-openblas` (BSD-3-Clause).
- **It does not need conda or a compiler**, contrary to what decision 2 supposed: there are wheels for CPython
  3.10 to 3.14 on Linux x86-64, Windows x86-64 and macOS, which cover the project's matrix (3.12
  to 3.14). There are none for ARM Linux or ARM Windows, so it has its own `uv` group,
  `reference-ngsolve`, with platform markers that leave it out there: `uv sync` works everywhere,
  and neither tool's job installs the other's. MFEM is still open.
- **Citation:** no DOI was found for NGSolve, nor citation advice on its site. The paper is J. Schöberl, "C++11
  Implementation of Finite Elements in NGSolve", ASC Report 30/2014, Institute for Analysis and
  Scientific Computing, Vienna University of Technology, 2014; with it, for the mesher, J.
  Schöberl, "NETGEN An advancing front 2D/3D-mesh generator based on abstract rules", *Computing
  and Visualization in Science* 1, 41–52, 1997,
  [DOI 10.1007/s007910050004](https://doi.org/10.1007/s007910050004).
- **Cases** (open question 2: electrostatics and elasticity first, H(curl) with
  `EM_HIGH_FREQUENCY_MODULE`): `capacitor_fringing_reference` (axisymmetric, two dielectrics) and
  `plate_hole_reference` (plane stress and plane strain). They are new cases with no private
  reference, so NGSolve is their only one. High order, geometric refinement at singular corners
  and curved elements put the reference's own error (about 1e-7 in the capacitances, below 1e-9
  in the reaction and displacements) far below Omphys's.
- **Result:** no discrepancy. Extrapolated from three meshes, Omphys's capacitances agree to 3e-6.
  Its reaction of the plate agrees to 1.1e-7 with NGSolve on the same polygonal hole, and to 1.8e-5
  with the circle: the straight cells (`geometric_order: 1`) are what limits it.
- **Weekly check:** a second job of `open-reference.yml` (`open_reference_check.py --tool
  ngsolve`), three solves of order 8, about 15 s. The same version gave the same numbers on
  Windows and Linux to 2e-12, so the tool's own tolerance is scikit-fem's, 1e-7.

## Note (2026-12-23): FESTIM, a reference for hydrogen transport (`HYDROGEN_REFERENCE_FESTIM`)

- **Licence and version**, checked 2026-12-23 (ADR 0050, rule 10): FESTIM is Apache-2.0
  ([repository](https://github.com/festim-dev/FESTIM)); the current release is 2.2 (2026-11-10,
  on dolfinx). The comparison uses **1.4.2**, because the V&V book was made with 1.4, which runs on
  the legacy FEniCS 2019.1 and therefore shares less code with Omphys than 2.2 would. Nothing of
  FESTIM is copied or distributed, so no licence notice is due; copying code later would require one.
- **Citation:** R. Delaporte-Mathurin et al., "FESTIM: An open-source code for hydrogen transport
  simulations", *International Journal of Hydrogen Energy* 63, 786–802, 2024,
  [DOI 10.1016/j.ijhydene.2024.03.184](https://doi.org/10.1016/j.ijhydene.2024.03.184). The cases:
  R. Delaporte-Mathurin, J. Santana, V. Kulagin, *FESTIM V&V book*, MIT, 2024,
  [hdl 1721.1/156690.3](https://hdl.handle.net/1721.1/156690.3) (text CC BY 3.0 US there; its
  repository is MIT).
- **It needs conda**, so it is not a `uv` group and not in the weekly workflow: its environment is
  `hydrogen_permeation_reference/reference_open/environment-festim.yml`, separate from Omphys's.
- **Weaker independence than scikit-fem or NGSolve:** it belongs to the FEniCS family. Both cases
  therefore also have a closed form, which is the independent check of the equations.
- **Published numbers are scarce:** most pages of the book show figures only. One page used here
  prints a number (an L2 error of 8.33e-5); for the other case, FESTIM was run.
- **Result:** no discrepancy. `hydrogen_thermal_diffusivity_reference`: Omphys gives the published
  8.33e-5 (8.325806e-5, as does FESTIM run here). `hydrogen_permeation_reference`: the downstream
  flows agree to 3.3e-6 of the steady flow without a trap and to 2.9e-5 with one (finest mesh), and
  both codes approach the exact series at first order in the time step.

### Should traps be part of `species`, or a module of their own?

**Recommendation (a proposal, for the author to decide): part of `species`**, as a generic source in
which a bound, immobile concentration exchanges with the mobile one,
r = k c (n − c_t) − p c_t. The same equation describes sorption on a solid, binding sites in a
tissue or a membrane, and Langmuir kinetics in chromatography; nothing in it belongs to hydrogen. A
separate `PHYSICS` module could not depend on `species` (rule 3 of `CLAUDE.md`), so it would have to
repeat its diffusion, boundary conditions and stabilisation. What does belong to hydrogen (Sieverts'
and Henry's laws, recombination at surfaces, trap data in eV and atoms) could be an `APPLICATION`
module later, on top of `species`.

What the existing machinery covers, measured in `hydrogen_permeation_reference`:

| Way to write a trap today | Outcome |
| --- | --- |
| A second species with a tiny diffusivity, solved together (`monolithic`) | Right with the linear rate k c n − p c_t (few traps filled). With the full rate, Newton's line search stalls at 0.5 s steps; it converges at 0.02 s. One more global unknown per trap, and a diffusivity that is not zero only because zero is refused |
| A state variable (ADR 0042), `coupling: implicit` | The natural description (an ODE per point). First measured **wrong, without a warning, when p Δt ≫ 1** (1.6e-16 instead of 7.7e-8 mol/(m²·s) at p Δt = 46). Corrected on 23/12/2026 (ADR 0042): the two-species flow to 1.4e-9 of the steady one at p Δt = 4.6e7, no global unknown per trap, and the full rate runs at 0.5 s steps |

So a trap source can stand on the state variables: solved at each point with the species, its
exchange balances exactly and very fast traps tend to local equilibrium. What it would add is
the vocabulary (trap density, trapping and detrapping rates) and a check of the two sides of
the exchange, which today the user writes twice, in the source and in the rate.

Capabilities the FESTIM cases use and Omphys lacks, found on the way:

1. A choice of line search in `solver:` (or an automatic retry without it) for stiff products of
   two unknowns.
2. A warning, or a corrected scheme, for `coupling: implicit` with a stiff exchange. Done
   (ADR 0042, 23/12/2026).
3. Species: a solubility jump at an interface between materials (Sieverts or Henry, continuous
   chemical potential). `species_transport` has no interface condition with a jump, so the book's
   multi-material case cannot be written.
4. Species: boundary values that read a field. `omphys validate` refuses both a `concentration`
   that depends on `temperature` (Sieverts' law under a computed temperature) and a `molar_flux`
   that depends on `concentration` (recombination): "it may vary in: space, time".
5. The flow through a boundary at every output instant (`boundary_quantities` holds the end of each
   step of the study only; the case uses one step per instant). Done on 2026-12-23 with
   `output.boundary_series`, which the case uses since 2026-12-28 (one run, same flows).

## Note (2026-12-28): the Petri dish in the weekly job

Open question 1, decided by the author on 2026-12-24: yes, once the runner has Gmsh. The `gmsh` wheel
is already in the lock (`omphys-gui` needs it), so the job adds only the system libraries it loads.
`open_reference_check.py --tool petri` builds the three meshes of the comparison and solves them with
scikit-fem P2. On Linux the wheel (4.15.2) gives the meshes of the committed runs again, so the check keeps the
agreement on the same mesh (relative 2e-7); if another version changes the mesh, the output says so and the
tolerance is 2e-4, a few times what a changed mesh was measured to move. As in decision 5, the
Omphys side stays the committed JSON.

## Note (2026-12-30): radiofrequency ablation (`STABLE_COMPARISONS`)

`rf_ablation_reference` compares `examples/bio/rf_ablation` with NGSolve: coupled, nonlinear and
transient, with a lesion. NGSolve solves the two fields together at order 3 to 6, so it shares neither
the coupling, nor the time scheme, nor the meshes with Omphys. Parts with an exact answer come first, in both
programs. No discrepancy on meshes refined at the tip. The weekly job solves one small run (order 4,
30 steps) again. On the way it found a defect, corrected in #738: `perfusion_damage: exponential` with degree 2
on a coarse mesh (note of the same day in ADR 0038).

## Note (2026-12-30): solids that buckle, stretch and move (`STABLE_COMPARISONS`)

`solid_open_reference` has fourteen small cases in one folder: linear buckling, natural frequencies, large strains
(compressible and nearly incompressible) and motion in time, each with an exact or published part and a
part with NGSolve alone. NGSolve differentiates an energy, keeps a pressure that jumps between cells, finds the
eigenvalues with a Krylov method of the script and marches with a Runge–Kutta method of order 4, so it shares
neither weak forms, nor elements, nor schemes with Omphys. No discrepancy. The weekly job solves the first run of ten
cases again. On the way it showed that a `pressure` in a linear `buckling` step keeps its direction, which
nothing said: 4 instead of 3 E I / R³ for a pipe pressed from outside (#744). ADR 0081
adds the other kind of pressure, and two pipes under it to these cases.

## Note (2026-12-30): laminar flow in three dimensions (`STABLE_COMPARISONS`)

`flow_3d_open_reference` compares two steady flows with published values and with NGSolve: a cylinder across a square
duct at Re 20 (DFG 3D-1Z) and air in a cube heated on one side, Ra 10³ to 10⁵. NGSolve uses a few hundred
hexahedra of order up to 5, and solves flow and temperature together by GMRES with one factorisation of the equations
without convection, so it shares neither elements, nor meshes, nor solver with Omphys. No discrepancy. It settled an
open question of `heated_cube`: at Ra 10³ the 0.09 % is in the published value. The weekly job solves the first run
of the four cases again. The published values of the duct were read at second hand, and the README says so.
