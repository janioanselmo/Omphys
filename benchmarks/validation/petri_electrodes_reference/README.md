# Two electrodes in a saline-filled Petri dish (case description, private reference)

- **Reference:** the author's reference model (unpublished; not in the repository),
  computed with a commercial finite-element code. **Its values and its results are not in
  the repository** (decision of the author, 2026-12-12: *"tire os valores"*), as in
  `pef_flow_chamber_reference`: this folder holds the description of the case, the Omphys
  model with every value as a parameter, a template of the parameter file with
  fictitious values, and the scripts that build the mesh and the model; no model file, no
  exported fields, nothing binary. Results are given as relative differences.
- **Status:** taped edges (2026-12-12, see "Taped edges"): with the tapes covering the
  edges of the metal and the films (Jânio, 2026-12-11, question 6), the Joule power
  converges with the mesh in both codes and Omphys agrees with the reference to 0.01 % on
  the finer meshes; the temperature rise at the end of the run agrees to 0.1 % (gap centre)
  and 0.2 % (above the gap). The first version (2026-12-09, open edges, mesh-dependent
  power) is kept below as history.
- **Question it will answer:** on a 3D electrothermal problem with many materials, an
  electric physics on all domains and a Joule source on part of them, does Omphys give the
  same current, Joule power and temperature rise as the reference?

How the facts were obtained (2026-12-09): a copy of the author's model file was opened
with the reference code in batch mode by two small scripts (read-only inspection of the
model, and a solve in memory that was never saved). The original file was not modified.
Each item below is marked:

- **[model]** read from the model (settings, selections, parameters);
- **[solved]** computed by the reference code on the model's stored mesh during this
  extraction (the file holds no solution, only the mesh);
- **[assumption]** interpretation or proposal, not in the model.

The values read and computed on 2026-12-09 were reported to the author and are kept with
the private reference data, out of the repository.

## Files

| File | What |
| --- | --- |
| `model.template.yaml` | the Omphys model; every value of the author's model is a `$parameter` |
| `parameters.example.yaml` | names, units and meaning of the parameters, with **fictitious** values (template of the local file) |
| `parameters.local.yaml` | **git-ignored** (`*.local.yaml`): the author's values (`geometry` block for the mesh, `parameters` block for the model) |
| `make_mesh.py` | the geometry rebuilt with Gmsh/OCC from the `geometry` block, and its mesh |
| `build_model.py` | writes `model.local.yaml` (git-ignored): the template with the `parameters` block |
| `reference.local.yaml` | **git-ignored**: the reference values for `omphys bench` |

```bash
cp parameters.example.yaml parameters.local.yaml   # then put in the author's values
python make_mesh.py petri.msh --near 0.25 --far 6   # petri.msh is not in git
python build_model.py                               # writes model.local.yaml
mpirun -n 2 omphys run model.local.yaml -o out
```

With the example file the scripts and the model run, but nothing is comparable with the
reference.

## Answer to ADR 0025, question 8

- **Electrodes [model]:** the two electrodes are **meshed metal domains inside every
  physics** (both electric physics, DC and AC, and the heat transfer are active on all
  domains), with the conductivity of a metal. The voltage is *not* applied on the outer
  faces of the metal: a **voltage terminal on E1** and a **ground on E2** are
  placed on the electrode's **vertical face towards the gap**, which is an *interior*
  boundary between the metal and a thin "interfacial film" domain. All other faces of the
  metal are covered by thin insulating tape domains or sit on the glass slide, so the
  metal carries almost no current: [solved] the potential in E1 differs from the applied
  one by less than 1e-5 of it, and E1 takes about 4e-6 of the Joule power.
- **Lid and air [model]:** **there is no lid and no air above the liquid.** The
  electrolyte is a cylinder filling the dish whose top face is an outer boundary of the
  model, electrically and thermally insulated. The only "air" domains are small
  gas-bubble spheres at the electrode faces (insulating). The glass wall of the dish and
  its bottom are meshed and included in all physics.

Consequence for Omphys [assumption]: the first benchmark geometry does not need a sub-mesh
for the electric physics (it covers everything, as in the reference), but the Joule source is
applied only on the electrolyte and film domains (see "Heat transfer"), which is the
"source on part of the regions" case. A simplified variant with the electric physics only
on electrolyte + films and the potentials on the film faces (ADR 0025 rule 1) should give
the same field, since the metal is an equipotential and glass, tape and bubbles are
insulators; that is a natural second variant to compare.

## Geometry [model]

3D, geometry length unit mm, SI units. Built from primitives and finalised as a
**union** (one conforming mesh, dozens of domains). Origin at the
centre of the dish, z up, z = 0 at the top of the dish bottom (= bottom of the slide).
The dimensions are the `geometry` block of `parameters.local.yaml` (names in
`parameters.example.yaml`).

| Object | Shape and position | Parameters |
| --- | --- | --- |
| Dish bottom (glass) | cylinder below z = 0 | `R_dish`, `t_bottom` |
| Dish wall (glass) | annulus from the inner to the outer radius, up to the wall top | `R_inner`, `R_dish`, `wall_top` |
| Microscope slide (glass) | box centred on the dish, from z = 0 | `slide` (x, y, z sizes) |
| Electrodes E1, E2 (stainless steel) | boxes `W_e × L_e × t_e` on the slide, mirrored about x = 0, the metal faces `gap` apart | `W_e`, `L_e`, `t_e`, `gap` |
| Interfacial films | slabs `t_film × L_e × t_e` on the gap faces of the metal, inside the gap | `t_film` |
| Insulating tape | slabs of thickness `t_tape` on the top, outer and ±y faces of each electrode (8 boxes) | `t_tape` |
| Gas bubbles | 7 spheres per electrode at the film faces, centres slightly inside the gap | (not in Omphys) |
| Electrolyte (0.9 % NaCl) | cylinder of the inner radius from z = 0 to the liquid surface, minus slide, electrodes, films, tapes, bubbles | `h_liq` |

Notes [model]:

- The parameter `h_liq` is described as "electrolyte height above the glass slide", but
  the electrolyte cylinder starts at z = 0 (the bottom of the slide), so the liquid
  surface is `h_liq` above the bottom of the slide, not above its top.
- The bubbles overlap the film, the metal and the slide (centre inside the gap, the
  sphere crossing the film face), so the union cuts pieces of the electrodes, films and
  slide that are then given the bubble material (the material assigned last wins).

## Materials [model]

All constant (no temperature dependence). One unused material exists with no domains.
The values are the `parameters` block of `parameters.local.yaml`.

| Domain group | Electrical | Thermal (k, ρ, c_p) |
| --- | --- | --- |
| Electrolyte, 0.9 % NaCl | conductor (`sigma_saline`) | `k_saline`, `rho_saline`, `cp_saline` |
| Glass (slide, dish bottom, dish wall) | insulator | `k_glass`, `rho_glass`, `cp_glass` |
| Electrodes E1, E2 (effective stainless steel) | metal (equipotential) | `k_steel`, `rho_steel`, `cp_steel` |
| Interfacial films | poor conductor (`sigma_film`, depends on the EIS case) | `k_film`, `rho_film`, `cp_film` |
| Insulating tape | insulator | `k_tape`, `rho_tape`, `cp_tape` |
| Gas bubbles | insulator | (not in Omphys) |

Film properties depend on the EIS case (`case_id`, the default being the last one): the
film conductivity grows linearly with the normalised case number, and the film
permittivity follows from a double-layer capacitance per area times the film thickness.
The electrolyte conductivity is a constant; a temperature-dependent expression is
defined but **not used** ("kept only as reference variable" in the model).

## Physics [model]

Three physics, all on all domains, quadratic Lagrange elements for V and T.

**DC electric currents.** Current conservation with σ and ε_r from the materials.
Electric insulation on all outer boundaries (dish outside, electrolyte top, wall top,
etc.). A voltage terminal, V0 = `Vdc` (a parameter, swept over three values), on the
pieces of the E1 gap face (box selection on the metal | film face); ground on the E2 gap
face. A continuity condition on pairs: present, disabled.

**AC electric currents (EIS).** Same domains, materials and boundary conditions; a small
AC terminal voltage; solved in the frequency domain (σ + iωε₀ε_r). A Debye dispersion
exists and is disabled.

**Heat transfer.** Conduction in solids on all domains (no flow in the liquid);
uniform initial temperature (the measured initial solution temperature, `T_initial`);
thermal insulation on all outer boundaries (**no convection, no radiation, no fixed
temperature**). Three heat sources equal to the DC Joule density: on the electrolyte and
on all film domains (including film pieces taken by bubbles). Not on the electrodes,
glass, tape or bubbles.

**Coupling:** no built-in electromagnetic-heating coupling; the Joule heat enters as
user-defined heat sources, and nothing goes back from T to σ (one-way coupling V → T).

## Studies [model]

| Study | Steps | Physics solved | Sweep |
| --- | --- | --- | --- |
| 1, stationary DC | stationary | DC electric | `Vdc` (three values) |
| 2, time-dependent DC with Joule heating | transient, outputs up to `t_end`; relative tolerance 0.01 | DC electric + heat | `Vdc` (three values) |
| 3, frequency-domain EIS | frequency domain, log-spaced frequencies from tens of Hz to the MHz range | AC electric | `case_id` (nine cases) |

The nine EIS cases are pretreatments (three voltages × three durations); they change only
the film σ and ε and the lumped circuit parameters below.

## Mesh [model]

One unstructured tetrahedral mesh with the reference code's default size (reference
mesh 0 below), with a low minimum element quality (sliver elements at the thin films and
tapes).

## Derived values defined in the model [model]

- `Z_core = Vac / I_AC` (3D finite-element impedance, with the AC terminal current) and
  a check through the integral of J·n on the terminal faces.
- `Z_meas_like = 1 / (1 / (Z_core + Z_fixture + Z_pol) + Y_parasitic)`, a lumped circuit
  on top of the 3D result: `Z_fixture = R_series_eff + iωL_wire`, two polarisation R‖C
  branches (slow and mid) whose values change with the EIS case, no parasitic
  capacitance. These are fitted to the author's measurements and are outside the field
  problem: an Omphys comparison should use `Z_core`, not `Z_meas_like`.

## Results obtained during the extraction [solved]

The reference code, stored mesh, the default `Vdc` and EIS case, sweeps switched off. Not
converged in the mesh (one mesh only); for orientation, not reference values. The values
were reported to the author; here only what they show.

- **Study 1 (stationary DC):** almost all the Joule power goes into the electrolyte (the
  films take about 5 %, E1 about 4e-6). The potential at the gap centre and above it is
  close to half the applied voltage; far from the electrodes (`far` probe) it is about a
  fifth of it. The field is largest at the electrode edges, about 160 times its value at
  the gap centre.
- **Study 2 (transient DC):** the terminal current is constant in time and equals P / U.
  The temperature rise grows steadily; at the end of the run the largest rise (at the
  films) is about 3 times the rise at the gap centre, the rise above the gap about 0.86
  times it, and the mean rise of the electrolyte about 6 % of it. The stored heat
  ∫ρc_pΔT equals P · t at every output time, as expected with insulated outer
  boundaries: a clean energy-balance check.
- **Study 3 (frequency domain):** `Z_core` is nearly real and falls by about 28 % from
  the lowest to the highest frequency, with the largest phase in the kHz range;
  `|Z_meas_like|` is several times `Z_core` at the lowest frequency and about 1.4 times
  it at the highest.

Inconsistency to check: the terminal current differs between studies with the same
field problem. Study 1 gives a current about 6 % lower than study 2 (same physics, steady
after the first step), and P / U agrees with study 2. The lowest-frequency `Z_core` is
about 22 % below the DC resistance U² / P, although at that frequency ωε₀ε_r of the film
is under 7 % of its σ. A likely cause [assumption] is that the terminal sits on an
*interior* face (metal | film), where the reaction current of the constraint is not well
defined. The integral of the normal current density on the terminal faces gave about
1e-13 of the current, which also
points that way. For the benchmark [assumption], compare the Joule power and energy
(consistent), and if a current is needed, compute it as P / U or as a flux through a cut
plane in the electrolyte.

## Proposed Omphys benchmark [assumption]

1. Electric (DC, stationary) on all domains with the reference materials; potentials on the
   interior metal | film faces (needs a Dirichlet condition on an interior boundary, or the
   variant below). Compare Joule power by region, V at the three points, and R = U² / P.
2. Variant per ADR 0025: electric physics only on the electrolyte + films (+ bubbles as
   holes), V = `Vdc` / 0 V on the film faces towards the metal, heat on all domains.
   Should match step 1 to the discretisation error.
3. Transient heat with `joule_heating` restricted to electrolyte + films, insulated outer
   boundaries: compare the temperature rise at the probes and the energy balance.
4. Later: frequency domain (complex σ + iωε₀ε_r) for `Z_core`, once Omphys has a
   time-harmonic electric physics.

The geometry would be rebuilt by a script (Gmsh/OCC: cylinders, boxes, spheres, union),
following the dimensions of the model; the bubbles could be left out in a first version.

## First Omphys version (2026-12-09)

Decisions (Jânio, 2026-12-09, suggestions accepted): no lid, insulated free surface; no
bubbles; one-way Joule heating (σ constant); electric physics only on the electrolyte and
the films, with the potential on the film faces towards the metal (ADR 0025, one-sided
interfaces), heat on every domain, Joule heat on the electrolyte and the films; compare
the Joule power, the transient temperature rise and the energy balance; current as P / U.

Files:

- `make_mesh.py`: the geometry rebuilt with Gmsh/OCC from the model's dimensions (union
  by `fragment`, the material of the last object winning where objects overlap, as in the
  reference) and meshed with a size field around the films (`--near`, mm) growing to
  `--far` (mm). The liquid surface is at `h_liq`, the reference model's value [assumption,
  question 2 below; `--liquid-height` overrides it]. Tape boxes as in the reference blocks
  (`W_e × L_e × t_tape` on top, `t_tape × L_e × t_e` outside, `W_e × t_tape × t_e` on ±y)
  [assumption: their exact corners].
- The model (now `model.template.yaml`): P2 for V and T, as in the reference, transient with
  backward Euler (the default), quasi-static electric currents.

Commands (`petri.msh` is not in git):

```bash
python make_mesh.py petri.msh --near 0.5 --far 6 --open-edges   # since 2026-12-12
python build_model.py && omphys run model.local.yaml -o out     # or: mpirun -n 2 ...
```

Results, the default `Vdc` and EIS case (run with `mpirun -n 2`; `--far 6` in both
meshes). Relative differences `(Omphys − reference) / reference`, against the reference on
its own mesh (with bubbles, V on all domains); potentials as a fraction of the applied voltage:

| Quantity | Omphys `--near 0.5` (52 899 tets) | Omphys `--near 0.25` (158 398 tets) |
| --- | --- | --- |
| Joule power, total | −46.1 % | −48.7 % |
| electrolyte / films | −50.7 % / +42.2 % | −53.8 % / +47.6 % |
| Current P / U (= electrode current; U I = P to 1e-6) | −46.0 % | −48.7 % |
| V at the gap centre, (0, 0, `z_above_probe`), `far` (difference / U) | +0.42 %, +0.30 %, +25.4 % | +0.34 %, +0.23 %, +25.5 % |
| ΔT at the gap centre, at 7 output times from the first step to the end | −7.6, −6.0, −6.0, −3.2, −0.4, −0.0, +0.1 % | −13.7, −13.4, −13.1, −9.5, −6.4, −5.7, −5.4 % |
| ΔT above the gap, same times | −40, −40, −39, −36, −29, −25, −22 % | −46, −46, −45, −42, −35, −30, −27 % |
| Stored heat at the end (insulated: P · t) | −46.1 % (= Omphys's own P · t) | −48.7 % (= Omphys's own P · t to 4e-4) |

### Why the Joule power differs: the electrode edges touch the electrolyte

The film alone limits the current far more than either code finds: through its thickness
one film has the resistance `t_film / (σ_film A)` with `A = L_e t_e` its face, and two
films in series give a resistance about 3 times the one Omphys finds on either mesh and
about 6 times the reference's (a power bound about a third of Omphys's and a sixth of the
reference's).
The current bypasses the film. The potential is fixed on the whole metal | film face,
**including its edges**. Along the top edge of the gap face, the electrolyte above the
film touches that edge, because the top tape covers the metal, not the film. At the ±y
ends, the electrolyte touches the film's edges too. So the electrode touches the
electrolyte along lines, and the discrete solution sends current through the elements
next to those lines. A line electrode in 3D has an infinite spreading resistance in the
limit (it grows like the logarithm of the line's thickness over its length). So this
bypass is an artefact of the mesh, and it shrinks slowly as the mesh is refined. That is
what Omphys shows: the current falls by 4.9 % when the size at the films is halved. The
mesh-converged power of this geometry is the film-limited one, well below both codes'
values. The reference's mesh (its smallest element size is large next to the film thickness) is
likely coarser at the film edges [assumption], hence its larger current.

The temperature rise at the gap centre is fed by the field in the middle of the gap. On the
coarse mesh it is within 8 % of the reference at the first output and within 0.1 % at the end; it
falls by 5 % on the finer mesh, like the current. Until the geometry is changed (question
6), the power is not a mesh-converged quantity in either code, and the comparison cannot be
tighter than this.

## Taped edges (2026-12-12)

Decision (Jânio, 2026-12-11, question 6: *"faça o que sugeriu está correto"*): in the
validation case the tapes cover the edges of the film; the reference is run on a copy of
the model, the original is never changed. Ticket `PETRI_TAPE_EDGES`.

Geometry, the same in both codes. The four tape boxes of each electrode enclose the metal
and the film; the only face of either open to the electrolyte is the film's gap face, so
the current has to cross the film:

- top tape: from the outer tape to the film's gap face in x, over the ±y tapes in y
  (`(W_e + t_tape + t_film) × (L_e + 2 t_tape) × t_tape`);
- outer tape: over the ±y tapes (`t_tape × (L_e + 2 t_tape) × t_e`);
- ±y tapes: from the metal's outer face to the film's gap face
  (`(W_e + t_film) × t_tape × t_e`).

Covering only the film's top and ±y edges is not enough when the electric physics covers
the metal (as in the reference): the metal's outer edges, where the top, outer and ±y tapes of the
author's model meet at a corner, also touch the electrolyte along lines. Hence the
enclosing tapes.

**Reference [solved]** (the reference code, on a copy of the author's model in batch mode
through its scripting interface; the original file untouched; the modified copy and the
values are kept out of the repository): the eight tape blocks resized as above; **no bubbles** (the bubble spheres
disabled and removed from the electrolyte difference), as in Omphys; everything else as in
the author's model (electric physics on all domains, terminal on the metal | film face of
E1 and ground on E2, heat sources on the electrolyte and the films, insulated outside).
One change was needed in the terminal selections: they are boxes that take only the
boundaries entirely inside them, stopping slightly short of the face's edges, so in the
author's model they pick only the pieces of the metal | film face cut out by the bubbles
[model]; without the bubbles the face is one piece that reaches the edges, so the boxes
were set to take every boundary they touch (the whole face, as in Omphys). Two meshes,
reference meshes 0 and 1 (coarsest to finest; mesh 1 has about 3.5 times as many
tetrahedra); time-dependent study with the model's relative tolerance 0.01 and with 1e-4.

**Omphys:** `make_mesh.py` with the taped edges (now the default), `--near 0.5` (53 302
tets) and `--near 0.25` (158 849 tets), `--far 6`; the model unchanged (P2, backward
Euler with the model's steps); `mpirun -n 2`. Nothing in the core or the modules changed.

```bash
python make_mesh.py petri.msh --near 0.25 --far 6
python build_model.py
mpirun -n 2 omphys run model.local.yaml -o out
```

Results, the default `Vdc` and EIS case. Reference: reference mesh 1 with relative
tolerance 1e-4. Relative
differences `(value − reference) / reference`; the reference values are the author's and
stay out of the repository (`reference.local.yaml`):

| Quantity | reference mesh 0 | Omphys `--near 0.5` | Omphys `--near 0.25` |
| --- | --- | --- | --- |
| Joule power, total | +0.24 % | +0.14 % | −0.01 % |
| Joule power, electrolyte | −1.19 % | −0.70 % | +0.07 % |
| Joule power, films | +0.49 % | +0.28 % | −0.03 % |
| V at the gap centre (difference) | −0.9 mV | −0.4 mV | −0.2 mV |
| V at the `far` probe (difference) | −1.7 mV | −0.5 mV | +0.1 mV |
| ΔT at the gap centre, end of the run | +0.20 % | −0.02 % | −0.01 % |
| ΔT above the gap, end of the run | −0.32 % | +0.31 % | +0.14 % |
| ΔT at the gap centre, every output: largest difference / ΔT(end) | 0.34 % | 0.53 % | 0.53 % |
| ΔT above the gap, every output: largest difference / ΔT(end) | 0.69 % | 0.49 % | 0.56 % |

Findings:

- **The power now converges with the mesh in both codes** and they agree: halving the size
  at the films changes the Omphys power by 0.15 %, going from reference mesh 0 to 1 changes
  the reference's by 0.24 %, and the finer meshes agree to 0.01 %. The power is now close to the
  film-limited bound of the section above (about 85 % of the power goes into the two films);
  the current is P / U, as before.
- **Temperature rise:** at the end of the run within 0.01 % (gap centre) and 0.14 % (above
  the gap) on the finer Omphys mesh. At every output time the difference stays below 0.6 %
  of the final rise, about the spread between the reference's own two meshes. Relative to the
  local value, the early times differ more (about 3 % at the gap centre and 5 % above it in
  the first quarter of the run, where ΔT is below a fifth of its final value), and there
  the reference itself is not converged: its mesh 0 differs from mesh 1 by 12 % at the
  first output, and the tolerance 0.01 against 1e-4 changes the reference's values by up to 5 %
  in the first quarter. Omphys with time steps four times shorter or with Crank–Nicolson
  (on the `--near 0.5` mesh) moves the early values by a few per cent too (largest
  difference / final ΔT 0.7 % at the gap centre, 1.3 to 1.5 % above it) and stays within
  0.5 % at the end: the early-time rise, a small fraction of the final one fed by the
  steep source in the films, is sensitive to the time and space discretisation in both
  codes. The late-time rise and the power are the quantities to compare.
- **Energy balance (reference):** stored heat / (P · t) = 1.0003 at the end (insulated
  outside).
- `omphys bench --file benchmarks/validation/benchmarks.yaml` checks the potential at the
  gap centre (±2 mV) and the temperature at the gap centre and above it at the end of the
  run (±2 mK) against `reference.local.yaml`; both Omphys meshes pass. The case needs
  `petri.msh` and `model.local.yaml` (from `make_mesh.py` and `build_model.py` with
  `parameters.local.yaml`) and is skipped without them.

## Open reference: scikit-fem (ADR 0054)

An open-source code redoes the case so that the numbers can be published: **scikit-fem**
12.0.2 (BSD-3-Clause; T. Gustafsson and G. D. McBain, "scikit-fem: A Python package for
finite element assembly", *JOSS* 5(52), 2369, 2020,
[DOI 10.21105/joss.02369](https://doi.org/10.21105/joss.02369)). The author's values stay
private, so both codes use the **fictitious** `parameters.example.yaml`; nothing here says
anything about the author's model.

- **Same meshes in both codes** (`make_mesh.py --near N --far 6`, N = 0.8, 0.4 and 0.25
  mm; 21 946, 53 660 and 118 685 tetrahedra): the comparison checks the formulation and
  the assembly (electric currents on the conducting sub-mesh only, potential on the
  interior film | metal faces, Joule load σ|∇V|² mapped into the heat problem of every
  region, backward Euler), not the mesher. scikit-fem reads the `.msh` through meshio and
  writes its own assembly, quadrature and linear solvers (SuperLU, or pyamg-preconditioned
  CG); P2 for both fields, as in the Omphys model.
- **Result (measured 2026-12-13):** on each mesh Omphys and scikit-fem agree to round-off:
  current 2e-15 relative (Omphys's terminal current; scikit-fem's Joule power over the
  voltage), potential at the probes within 2e-13 V, temperature at the three probes
  within 1.8e-9 K at every output (the iterative solvers' tolerance). Each code's change
  between meshes (finest minus coarser, identical in both): current +1.5e-3 and +3.4e-4
  relative on the 0.8 and 0.4 mm meshes, ΔT at the gap centre +7.0e-3 and +3.1e-5, above
  the gap −2.7e-3 and +2.2e-3; the agreement between codes is therefore far below the
  discretisation error.
- **Weekly check** (`open-reference.yml`, 2026-12-28): the three meshes are built again with the
  `gmsh` package and solved with scikit-fem (`open_reference_check.py --tool petri`), and checked
  against the committed numbers of both codes. Gmsh 4.15.2 on Linux (PyPI's and conda-forge's
  write the same file) gives the meshes of the committed runs again, and then the tolerance is 2e-7. On Windows it gives up to
  21 tetrahedra more or less; the numbers move by up to 4.5e-5 and the tolerance is 2e-4. Omphys
  itself is not run there: a change in Omphys shows up only when `run_omphys.sh` is run again.
- Full tables: [`reference_open/comparison_open.md`](reference_open/comparison_open.md);
  data: `reference_open/results_skfem.json`, `reference_open/results_omphys.json`.

```bash
# FEM environment: meshes, models and Omphys runs into reference_open/results/ (git-ignored)
bash benchmarks/validation/petri_electrodes_reference/reference_open/run_omphys.sh
# any machine with uv (Windows included)
uv run --group reference python \
    benchmarks/validation/petri_electrodes_reference/reference_open/solve_skfem.py \
    benchmarks/validation/petri_electrodes_reference/reference_open/results/petri_near*.msh
uv run --group reference python \
    benchmarks/validation/petri_electrodes_reference/reference_open/compare.py \
    --from-runs benchmarks/validation/petri_electrodes_reference/reference_open/results
```

## Questions for the author

1. Is the missing lid / air above the liquid intended (insulated free surface), or should
   the benchmark add convection on the liquid surface and the dish outside?
2. The liquid surface is `h_liq` above the bottom of the slide, not above the slide's top
   (`h_liq` description). Which one is the experiment?
3. Should σ(T) of the electrolyte (linear in T, defined but unused) be part of the benchmark, so
   the coupling is two-way as in ADR 0018?
4. The bubbles cut into the metal and the slide. Intended, or should they be clipped to the
   electrolyte?
5. The terminal-current inconsistency above: is the reported current of the experiments
   compared with the terminal current of the model? A terminal on the outer metal faces (or a cut-plane flux) would
   avoid it.
6. (2026-12-09, from the first Omphys run.) The electrode edges touch the electrolyte
   (the film covers only the gap face, the top tape only the metal), so the current crowds
   on those lines and the total current depends on the mesh. Is that contact real in the
   experiment? Suggestion: for the benchmark, let the top tape (and the ±y tapes) also
   cover the film's edges (extend them by `t_film` over the gap), so that the current
   must cross the film; then the power converges with the mesh in both codes and can be
   compared closely. Otherwise, compare the temperature rise in the gap and report the
   power with its mesh dependence. **Answered (Jânio, 2026-12-11):** the tapes cover the
   edges in the validation case; done in "Taped edges" (2026-12-12).
