# Two electrodes in a saline-filled Petri dish (case description, COMSOL)

- **Reference:** the author's COMSOL Multiphysics 6.4 model "Petri Electrode EIS Model"
  v17 (not in the repository). This folder holds the description of the case, a script
  that rebuilds the geometry and the Omphys model; no `.mph`, no exported fields, nothing
  binary.
- **Status:** taped edges (2026-12-12, see "Taped edges"): with the tapes covering the
  edges of the metal and the films (Jânio, 2026-12-11, question 6), the Joule power
  converges with the mesh in both codes and Omphys agrees with COMSOL to 0.01 % on the
  finer meshes; the temperature rise at 20 s agrees to 0.1 % (gap centre) and 0.2 %
  (above the gap). The first version (2026-12-09, open edges, mesh-dependent power) is
  kept below as history.
- **Question it will answer:** on a 3D electrothermal problem with many materials, an
  electric physics on all domains and a Joule source on part of them, does Omphys give the
  same current, Joule power and temperature rise as COMSOL?

How the facts were obtained (2026-12-09): a copy of the `.mph` was opened with COMSOL 6.4
in batch mode by two small Java classes (read-only inspection of the model tree, and a
solve in memory that was never saved), and the model's own XML/JSON tree was read. The
original file was not modified. Each item below is marked:

- **[model]** read from the model (settings, selections, parameters);
- **[solved]** computed by COMSOL 6.4 on the model's stored mesh during this extraction
  (the file holds no solution: it was saved "meshed", with no solver sequences, datasets
  or tables);
- **[assumption]** interpretation or proposal, not in the model.

## Answer to ADR 0025, question 8

- **Electrodes [model]:** the two electrodes are **meshed metal domains inside every
  physics** (both Electric Currents interfaces and Heat Transfer are active on all 77
  domains), with σ = 1.4 × 10⁶ S/m. The voltage is *not* applied on the outer faces of
  the metal: a **Boundary Terminal (voltage) on E1** and a **Ground on E2** are placed on
  the electrode's **vertical face towards the gap**, which is an *interior* boundary
  between the metal and a 50 µm "interfacial film" domain. All other faces of the metal
  are covered by 100 µm insulating tape domains or sit on the glass slide, so the metal
  carries almost no current: [solved] V in E1 is 7.99995 to 8.00000 V at Vdc = 8 V, and the
  Joule power in E1 is 4.3 µW of 1.07 W.
- **Lid and air [model]:** **there is no lid and no air above the liquid.** The
  electrolyte is a cylinder of radius 48.5 mm whose top face (z = 5 mm) is an outer
  boundary of the model, electrically and thermally insulated. The only "air" domains are
  14 small gas-bubble spheres at the electrode faces (σ = 10⁻¹² S/m). The glass wall of the
  dish (up to z = 18.5 mm) and its bottom are meshed and included in all physics.

Consequence for Omphys [assumption]: the first benchmark geometry does not need a sub-mesh
for the electric physics (it covers everything, as in COMSOL), but the Joule source is
applied only on the electrolyte and film domains (see "Heat transfer"), which is the
"source on part of the regions" case. A simplified variant with the electric physics only
on electrolyte + films and the potentials on the film faces (ADR 0025 rule 1) should give
the same field, since the metal is an equipotential and glass, tape and bubbles are
≤ 10⁻¹² S/m; that is a natural second variant to compare.

## Geometry [model]

3D, one component, geometry length unit mm, SI unit system. Built from primitives and
finalised with **Form Union** (one conforming mesh). 77 domains, 448 boundaries, 715
edges, 357 vertices after the union. Origin at the centre of the dish, z up, z = 0 at the
top of the dish bottom (= bottom of the slide).

| Object | Shape and position (mm) | Domains |
| --- | --- | --- |
| Dish bottom (glass) | cylinder R 50, z ∈ [−1.5, 0] | 3 (bottom), 1 is the ring shared with the wall |
| Dish wall (glass) | annulus R 48.5 to 50, z ∈ [−1.5, 18.5] | 1, 2 |
| Microscope slide (glass) | box 76 × 26 × 1, x ∈ [−38, 38], y ∈ [−13, 13], z ∈ [0, 1] | 5 (+ pieces cut by bubbles) |
| Electrode E1 (stainless steel) | box W_e × L_e × t_e = 15 × 25 × 1, x ∈ [−17.5, −2.5], y ∈ [−12.5, 12.5], z ∈ [1, 2] | 8 |
| Electrode E2 | mirror of E1, x ∈ [2.5, 17.5] | 64 |
| Gap between metal faces | g = 5 | |
| Interfacial film on E1 / E2 gap face | 0.05 × 25 × 1 slab in the gap, x ∈ [−2.5, −2.45] and [2.45, 2.5] | 23, 28, 31 / 52, 56, 59, 62 (+ bubble pieces) |
| Insulating tape | 0.1 mm slabs on the top, outer and ±y faces of each electrode (8 boxes) | 6, 7, 9, 10, 63, 65, 76, 77 |
| Gas bubbles | 7 spheres per electrode, r = 0.35 to 0.90 mm, centres at z = 1.5, x = ±(2.45 + 0.6 r), y from −10.5 to 10.5 | the other 55 domains (each sphere is split by the slide, film and metal faces) |
| Electrolyte (0.9 % NaCl) | cylinder R 48.5, z ∈ [0, 5], minus slide, electrodes, films, tapes, bubbles | 4 |

Notes [model]:

- The parameter `h_liq = 5 mm` is described as "electrolyte height above the glass
  slide", but the electrolyte cylinder starts at z = 0 (the bottom of the slide), so the
  liquid surface is 4 mm above the slide top and 3 mm above the electrode tops.
- The bubbles overlap the film, the metal and the slide (centre 0.6 r into the gap, radius
  r), so the union cuts pieces of the electrodes, films and slide that are then given the
  bubble material (the material assigned last wins).
- Electrolyte volume [solved]: 3.412 × 10⁻⁵ m³ (34.1 mL). Film material volume: 2.03 ×
  10⁻⁹ m³.

## Materials [model]

All constant (no temperature dependence). One "fallback" material exists with no domains.

| Domain group | σ (S/m) | ε_r | k (W/(m·K)) | ρ (kg/m³) | c_p (J/(kg·K)) |
| --- | --- | --- | --- | --- | --- |
| Electrolyte, 0.9 % NaCl | 1.5 | 78 | 0.6 | 997 | 4180 |
| Glass (slide, dish bottom, dish wall) | 10⁻¹² | 4.6 | 1.0 | 2500 | 750 |
| Electrodes E1, E2 (effective stainless steel) | 1.4 × 10⁶ | 1 | 15 | 8000 | 500 |
| Interfacial films | σ_film_eff (0.0116 for case 9) | ε_film_eff (3.56 × 10⁵ for case 9) | 0.2 | 1200 | 1200 |
| Insulating tape | 10⁻¹³ | 3 | 0.2 | 1200 | 1200 |
| Gas bubbles | 10⁻¹² | 1 | 0.026 | 1.2 | 1005 |

Film properties depend on the EIS case (`case_id` 1 to 9, default 9):
σ_film_eff = 0.008 S/m · (1 + 0.45 · case_norm), with case_norm from 0 (case 1) to 1
(case 9); ε_film_eff = C_dl,side,eff · t_film / ε₀ with C_dl,side = 0.06 F/m² · (1 + 0.05 ·
case_norm). The electrolyte σ is the constant `sigma_el_T = sigma_el`; a reference
expression σ(T) = 1.5 S/m · (1 + 0.02 K⁻¹ (T − T0)) is defined but **not used** ("kept only
as reference variable" in the model).

## Physics [model]

Three interfaces, all on all 77 domains, quadratic Lagrange elements for V and T.

**`ec`, Electric Currents (DC).** Current conservation with σ and ε_r from the materials.
Electric insulation on all outer boundaries (16 faces: dish outside, electrolyte top, wall
top, etc.). Boundary Terminal 1, type Voltage, V0 = `Vdc` (8 V by default; sweeps 2, 4,
8 V), on 5 faces of the E1 gap face (box selection x = −g/2, inside the metal height);
Ground on 4 faces of the E2 gap face. Electric continuity on pairs: present, disabled.

**`ec2`, Electric Currents (AC, EIS).** Same domains, materials and boundary conditions;
terminal V0 = `Vac` = 0.5 V; solved in the frequency domain (σ + iωε₀ε_r). A Debye
dispersion sub-node exists and is disabled.

**`ht`, Heat Transfer in Solids and Fluids.** "Solid" model on all domains (no flow in
the liquid: conduction only); initial T0 = 293.95 K (20.8 °C, measured initial solution
temperature); thermal insulation on all outer boundaries (**no convection, no radiation,
no fixed temperature**). Three Heat Source features with Q = `ec.Qh` (the DC Joule
density): on the electrolyte (domain 4) and on all film domains (including film pieces
taken by bubbles). Not on the electrodes, glass, tape or bubbles.

**Multiphysics coupling:** none. There is no Electromagnetic Heating node; the Joule heat
enters as user-defined heat sources, and nothing goes back from T to σ (one-way coupling
V → T).

## Studies [model]

| Study | Steps | Physics solved | Sweep |
| --- | --- | --- | --- |
| 1, stationary DC | Stationary | `ec` | Vdc = 2, 4, 8 V |
| 2, time-dependent DC with Joule heating | Time Dependent, outputs 0, 0.5, 1, 2, 3, 4, 5, 7.5, 10, 15, 20 s; relative tolerance 0.01 | `ec` + `ht` | Vdc = 2, 4, 8 V |
| 3, frequency-domain EIS | Frequency Domain, 89 frequencies log-spaced from 40 Hz to 1 MHz | `ec2` | `case_id` = 1 … 9 |

The 9 EIS cases are the pretreatments 2, 4, 8 V × 5, 10, 20 s (`Vdc_eis`, `t_eis`); they
change only the film σ and ε and the lumped circuit parameters below.

## Mesh [model]

One mesh: Free Tetrahedral with the physics-controlled default size ("Normal", hauto 4;
hmax 8 mm, hmin 1 mm, growth 1.45, curvature 0.5, narrow regions 0.6), built in COMSOL 6.4:
**164 666 tetrahedra**, 41 856 boundary triangles, 30 335 vertices; minimum element
quality 0.00344, average 0.593.

## Derived values defined in the model [model]

- `Z_core = Vac / ec2.I0_1` (3D finite-element impedance) and a check through
  `intop_E1term(J·n)` on the terminal faces.
- `Z_meas_like = 1 / (1 / (Z_core + Z_fixture + Z_pol) + Y_parasitic)`, a lumped circuit
  on top of the 3D result: `Z_fixture = R_series_eff + iωL_wire` (13 Ω for case 9, 0.85 µH),
  two polarisation R‖C branches (slow: 160 → 95 Ω, 26 → 28 µF; mid: 45 → 42 Ω, 6 µF from case
  1 to case 9), `C_parasitic = 0`. These are fitted to the author's measurements and are
  outside the field problem: an Omphys comparison should use `Z_core`, not `Z_meas_like`.

## Results obtained during the extraction [solved]

COMSOL 6.4, stored mesh, Vdc = 8 V, case 9, sweeps switched off. Not converged in the
mesh (one mesh only); for orientation, not yet reference values.

Study 1 (stationary DC):

| Quantity | Value |
| --- | --- |
| Terminal current `ec.I0_1` | 0.12586 A (R = 63.57 Ω) |
| Joule power, all domains | 1.0715 W |
| Joule power, electrolyte / film domains / E1 | 1.0180 W / 0.05345 W / 4.3 µW |
| V at (0, 0, 1.5) mm, gap centre | 3.971 V; at (0, 0, 4) mm: 3.981 V; at (30, 0, 2.5) mm: 1.711 V |
| \|E\| at the gap centre | 531 V/m (maximum in the electrolyte 8.5 × 10⁴ V/m, at edges) |

Study 2 (transient, Vdc = 8 V):

| t (s) | 0.5 | 1 | 2 | 5 | 10 | 15 | 20 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Terminal current (A) | 0.13393 | 0.13393 | 0.13393 | 0.13393 | 0.13393 | 0.13393 | 0.13393 |
| Max ΔT (K) | 3.095 | 3.427 | 3.790 | 4.332 | 4.811 | 5.161 | 5.464 |
| ΔT at gap centre (0, 0, 1.5) (K) | 0.0498 | 0.0947 | 0.1830 | 0.4587 | 0.9298 | 1.3641 | 1.7489 |
| ΔT at (0, 0, 4) (K) | 0.0317 | 0.0634 | 0.1282 | 0.3341 | 0.7137 | 1.1133 | 1.5032 |
| Mean ΔT in electrolyte (K) | 0.00287 | 0.00561 | 0.01098 | 0.02675 | 0.05269 | 0.07865 | 0.10485 |
| Stored heat ∫ρc_pΔT (J) | 0.536 | 1.072 | 2.143 | 5.357 | 10.715 | 16.072 | 21.429 |

The Joule power is 1.0715 W at every time and the stored heat equals P · t (21.429 J at
20 s), as expected with insulated outer boundaries: a clean energy-balance check.

Study 3 (frequency domain, case 9), `Z_core` (Ω):

| f | 40 Hz | 1 kHz | 10 kHz | 100 kHz | 1 MHz |
| --- | --- | --- | --- | --- | --- |
| Z_core | 46.55 − 0.12i | 45.76 − 2.86i | 36.77 − 4.01i | 34.30 − 1.04i | 33.71 − 0.34i |
| \|Z_meas_like\| | 173.3 | 76.19 | 50.45 | 47.31 | 46.97 |

Inconsistency to check: the terminal current differs between studies with the same
field problem. Study 1 gives 0.12586 A, study 2 (same `ec`, steady after the first step)
0.13393 A, and P / U = 1.0715 W / 8 V = 0.13393 A agrees with study 2. The 40 Hz
`Z_core` (46.6 Ω) does not tend to the DC resistance (59.7 Ω from P / U²), although at
40 Hz ωε₀ε_r of the film (7.9 × 10⁻⁴ S/m) is small next to its σ (0.0116 S/m). A likely
cause [assumption] is that the terminal sits on an *interior* face (metal | film), where
the reaction current of the constraint is not well defined. The integral
`intop_E1term(ec.nJ)` gave 2 × 10⁻¹⁴ A, which also points that way. For the benchmark
[assumption], compare the Joule power and energy (consistent), and if a current is needed,
compute it as P / U or as a flux through a cut plane in the electrolyte.

## Proposed Omphys benchmark [assumption]

1. Electric (DC, stationary) on all domains with the COMSOL materials; potentials on the
   interior metal | film faces (needs a Dirichlet condition on an interior boundary, or the
   variant below). Compare Joule power by region, V at the three points, and R = U² / P.
2. Variant per ADR 0025: electric physics only on the electrolyte + films (+ bubbles as
   holes), V = 8 V / 0 V on the film faces towards the metal, heat on all domains. Should
   match step 1 to the discretisation error.
3. Transient heat 0 to 20 s with `joule_heating` restricted to electrolyte + films, insulated
   outer boundaries: compare the ΔT table above and the energy balance.
4. Later: frequency domain (complex σ + iωε₀ε_r) for `Z_core`, once Omphys has a
   time-harmonic electric physics.

The geometry would be rebuilt by a script (Gmsh/OCC: cylinders, boxes, spheres, union),
following the dimensions above; the bubbles could be left out in a first version.

## First Omphys version (2026-12-09)

Decisions (Jânio, 2026-12-09, suggestions accepted): no lid, insulated free surface; no
bubbles; one-way Joule heating (σ constant); electric physics only on the electrolyte and
the films, with the potential on the film faces towards the metal (ADR 0025, one-sided
interfaces), heat on every domain, Joule heat on the electrolyte and the films; compare
the Joule power, the transient temperature rise and the energy balance; current as P / U.

Files:

- `make_mesh.py`: the geometry rebuilt with Gmsh/OCC from the dimensions above (union by
  `fragment`, the material of the last object winning where objects overlap, as in
  COMSOL) and meshed with a size field around the films (`--near`, mm) growing to
  `--far` (mm). `--liquid-height` is the z of the liquid surface (mm); 5 mm, the
  COMSOL model's value, by default [assumption, question 2 below]. Tape boxes as in the
  COMSOL blocks (`W_e × L_e × t_tape` on top, `t_tape × L_e × t_e` outside,
  `W_e × t_tape × t_e` on ±y) [assumption: their exact corners].
- `model.yaml`: the model (P2 for V and T, as in COMSOL), transient 0 to 20 s with
  steps of 0.5 s (backward Euler, the default), quasi-static electric currents.

Commands (`petri.msh` is not in git):

```bash
python make_mesh.py petri.msh --near 0.5 --far 6 --open-edges   # since 2026-12-12
omphys run model.yaml -o out          # or: mpirun -n 2 omphys run model.yaml -o out
```

Results, Vdc = 8 V, case 9 (run with `mpirun -n 2`; `--far 6` in both meshes):

| Quantity | Omphys, `--near 0.5` (52 899 tets) | Omphys, `--near 0.25` (158 398 tets) | COMSOL, its mesh (164 666 tets, with bubbles, V on all domains) |
| --- | --- | --- | --- |
| Joule power, total | 0.5780 W | 0.5498 W | 1.0715 W |
| electrolyte / films | 0.5021 W / 0.0760 W | 0.4708 W / 0.0789 W | 1.0180 W / 0.0535 W |
| Current P / U (= electrode current; U I = P to 1e-6) | 0.07226 A | 0.06872 A | 0.13393 A |
| V at the gap centre, (0, 0, 4) mm, (30, 0, 2.5) mm | 4.005, 4.005, 3.741 V | 3.998, 3.999, 3.750 V | 3.971, 3.981, 1.711 V |
| ΔT at the gap centre, t = 0.5, 1, 2, 5, 10, 15, 20 s | 0.046, 0.089, 0.172, 0.444, 0.926, 1.364, 1.751 K | 0.043, 0.082, 0.159, 0.415, 0.870, 1.286, 1.655 K | 0.050, 0.095, 0.183, 0.459, 0.930, 1.364, 1.749 K |
| ΔT at (0, 0, 4) mm, same times | 0.019, 0.038, 0.078, 0.215, 0.507, 0.838, 1.177 K | 0.017, 0.034, 0.070, 0.195, 0.466, 0.777, 1.096 K | 0.032, 0.063, 0.128, 0.334, 0.714, 1.113, 1.503 K |
| Stored heat at 20 s (insulated: P · t) | 11.56 J | 11.00 J | 21.43 J |

### Why the Joule power differs: the electrode edges touch the electrolyte

The film alone limits the current far more than either code finds: through its thickness
one film has `t / (σ A) = 5e-5 m / (0.0116 S/m · 2.5e-5 m²) = 172 Ω`, so two films in series
give at least 345 Ω (P ≤ 0.19 W at 8 V), against 111 and 116 Ω (Omphys, the two meshes) and
59.7 Ω (COMSOL). The current bypasses the film. The potential is fixed on the whole metal |
film face, **including its edges**. Along the top edge (x = ∓2.5 mm, z = 2 mm), the
electrolyte above the film touches that edge, because the top tape covers the metal, not
the film. At the ±y ends, the electrolyte touches the film's edges too. So the electrode
touches the electrolyte along lines, and the discrete solution sends current through the
elements next to those lines. A line electrode in 3D has an infinite spreading resistance
in the limit (it grows like the logarithm of the line's thickness over its length). So this
bypass is an artefact of the mesh, and it shrinks slowly as the mesh is refined. That is what
Omphys shows: the current falls by 4.9 % when the size at the films is halved. The
mesh-converged power of this geometry is the film-limited one, well below both codes'
values. COMSOL's mesh (hmin 1 mm) is likely coarser at the film edges [assumption], hence
its larger current.

The temperature rise at the gap centre is fed by the field in the middle of the gap. On the
coarse mesh it is within 8 % of COMSOL at 0.5 s and within 0.1 % at 20 s; it falls by 5 %
on the finer mesh, like the current. Until the geometry is changed (question 6), the power
is not a mesh-converged quantity in either code, and the comparison cannot be tighter than
this.

## Taped edges (2026-12-12)

Decision (Jânio, 2026-12-11, question 6: *"faça o que sugeriu está correto"*): in the
validation case the tapes cover the edges of the film; COMSOL is run on a copy of the
model, the original is never changed. Ticket `PETRI_TAPE_EDGES`.

Geometry, the same in both codes. The four tape boxes of each electrode enclose the metal
and the film; the only face of either open to the electrolyte is the film's gap face, so
the current has to cross the film:

- top tape: from the outer tape to the film's gap face in x, over the ±y tapes in y
  (`(W_e + t_tape + t_film) × (L_e + 2 t_tape) × t_tape`);
- outer tape: over the ±y tapes (`t_tape × (L_e + 2 t_tape) × t_e`);
- ±y tapes: from the metal's outer face to the film's gap face
  (`(W_e + t_film) × t_tape × t_e`).

Covering only the film's top and ±y edges is not enough when the electric physics covers
the metal (as in COMSOL): the metal's outer edges, where the top, outer and ±y tapes of the
author's model meet at a corner, also touch the electrolyte along lines. Hence the
enclosing tapes.

**COMSOL [solved]** (COMSOL 6.4, on a copy of the `.mph` in batch mode through the `mph`
package; the original file untouched; the modified copy and the values are kept out of the
repository): the eight tape blocks resized as above; **no bubbles** (the 14 spheres
disabled and removed from the electrolyte difference), as in Omphys; everything else as in
the author's model (electric physics on all domains, terminal on the metal | film face of
E1 and ground on E2, heat sources on the electrolyte and the films, insulated outside).
One change was needed in the terminal selections: they are boxes with the condition
"inside" that stops 10 µm short of the face's edges, so in the author's model they pick only
the pieces of the metal | film face cut out by the bubbles [model]; without the bubbles the
face is one piece that reaches the edges, so the condition was set to "intersects" (the
whole face, as in Omphys). Two meshes, the physics-controlled "Normal" (98 105 tets) and
"Fine" (345 374 tets); time-dependent study with the model's relative tolerance 0.01 and
with 1e-4.

**Omphys:** `make_mesh.py` with the taped edges (now the default), `--near 0.5` (53 302
tets) and `--near 0.25` (158 849 tets), `--far 6`; `model.yaml` unchanged (P2, backward
Euler with 0.5 s steps); `mpirun -n 2`. Nothing in the core or the modules changed.

```bash
python make_mesh.py petri.msh --near 0.25 --far 6
mpirun -n 2 omphys run model.yaml -o out
```

Results, Vdc = 8 V, case 9. Reference: COMSOL "Fine" with relative tolerance 1e-4. Relative
differences `(value − reference) / reference`; the reference values are the author's and
stay out of the repository (`reference.local.yaml`):

| Quantity | COMSOL Normal | Omphys `--near 0.5` | Omphys `--near 0.25` |
| --- | --- | --- | --- |
| Joule power, total | +0.24 % | +0.14 % | −0.01 % |
| Joule power, electrolyte | −1.19 % | −0.70 % | +0.07 % |
| Joule power, films | +0.49 % | +0.28 % | −0.03 % |
| V at the gap centre (difference) | −0.9 mV | −0.4 mV | −0.2 mV |
| V at (30, 0, 2.5) mm (difference) | −1.7 mV | −0.5 mV | +0.1 mV |
| ΔT at the gap centre, 20 s | +0.20 % | −0.02 % | −0.01 % |
| ΔT at (0, 0, 4) mm, 20 s | −0.32 % | +0.31 % | +0.14 % |
| ΔT at the gap centre, 0.5 to 20 s: largest difference / ΔT(20 s) | 0.34 % | 0.53 % | 0.53 % |
| ΔT at (0, 0, 4) mm, 0.5 to 20 s: largest difference / ΔT(20 s) | 0.69 % | 0.49 % | 0.56 % |

Findings:

- **The power now converges with the mesh in both codes** and they agree: halving the size
  at the films changes the Omphys power by 0.15 %, going from "Normal" to "Fine" changes
  COMSOL's by 0.24 %, and the finer meshes agree to 0.01 %. The power is now close to the
  film-limited bound of the section above (about 85 % of the power goes into the two films);
  the current is P / U, as before.
- **Temperature rise:** at 20 s within 0.01 % (gap centre) and 0.14 % (above the gap) on the
  finer Omphys mesh. At every output time from 0.5 s to 20 s the difference stays below
  0.6 % of the rise at 20 s, about the spread between COMSOL's own two meshes. Relative to the
  local value, the early times differ more (about 3 % at the gap centre and 5 % above it at
  0.5 to 5 s, where ΔT is below 0.08 K), and there the reference itself is not converged:
  COMSOL "Normal" differs from "Fine" by 12 % at 0.5 s, and the tolerance 0.01 against 1e-4
  changes COMSOL's values by up to 5 % at 2 to 5 s. Omphys with 0.125 s steps or with
  Crank–Nicolson (on the `--near 0.5` mesh) moves the early values by a few per cent too
  (largest difference / ΔT(20 s) 0.7 % at the gap centre, 1.3 to 1.5 % above it) and
  stays within 0.5 % at 20 s: the early-time rise, a few hundredths of a kelvin fed by the
  steep source in the films, is sensitive to the time and space discretisation in both
  codes. The late-time rise and the power are the quantities to compare.
- **Energy balance (COMSOL):** stored heat / (P · t) = 1.0003 at 20 s (insulated outside).
- `omphys bench --file benchmarks/validation/benchmarks.yaml` checks the potential at the
  gap centre (±2 mV) and the temperature at the gap centre and above it at 20 s (±2 mK,
  0.5 % of the gap rise) against `reference.local.yaml`; both Omphys meshes pass.

## Questions for the author

1. Is the missing lid / air above the liquid intended (insulated free surface), or should
   the benchmark add convection on the liquid surface and the dish outside?
2. The liquid surface is at z = 5 mm from the bottom of the slide, not 5 mm above the slide
   (`h_liq` description). Which one is the experiment?
3. Should σ(T) of the electrolyte (2 %/K, defined but unused) be part of the benchmark, so
   the coupling is two-way as in ADR 0018?
4. The bubbles cut into the metal and the slide. Intended, or should they be clipped to the
   electrolyte?
5. The terminal-current inconsistency above: is the reported current of the experiments
   compared with `ec.I0_1`? A terminal on the outer metal faces (or a cut-plane flux) would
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
