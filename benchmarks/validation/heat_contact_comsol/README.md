# Contact resistance between a copper block and a steel plate (cross-comparison with COMSOL)

- **Reference:** COMSOL Multiphysics 6.4 (build 293), Heat Transfer in Solids with the
  "Thermal Contact" boundary condition, built and solved by the script
  `reference/comsol/ContactComsol.java` (Java API, batch mode); its tables are in
  `reference/comsol/results/`. Run on 2026-12-09 by the maintainers.
- **Question:** does a thermal contact resistance on an interface between two regions
  (ADR 0020, class 2: `thermal_contact` with `contact_resistance`, the temperature jumps
  across the interface) give the same heat flow, jump and temperatures as an established
  commercial code, to within the discretisation error of both, stationary and transient?

## Problem

The problem of [`heat_interface_comsol`](../heat_interface_comsol/README.md) (same
`plate.step`, materials, source, conditions and studies), with a contact resistance on the
interface `joint`:

| | |
| --- | --- |
| Plate | steel, [0, 100] × [0, 50] × [0, 10] mm, minus the copper block |
| Block | copper, [0, 20] × [0, 20] × [0, 10] mm, in the corner at the origin |
| `joint` | the two faces x = 20 mm and y = 20 mm of the block (0.0004 m²), `between: [copper, steel]`; the steel has a re-entrant edge along (20, 20, z) mm |
| Contact | `R_c = 2e-4 m²·K/W` on `joint`: `−k ∇T · n = (T_copper − T_steel)/R_c` on both sides |
| Steel | k = 44.5 W/(m·K), ρ = 7850 kg/m³, c_p = 475 J/(kg·K) |
| Copper | k = 400 W/(m·K), ρ = 8960 kg/m³, c_p = 385 J/(kg·K) |
| Source | 5 × 10⁶ W/m³ in the copper (20 W in total) |
| `cold` (x = 100 mm) | T = 20 °C |
| `top` (z = 10 mm, both materials) | convection, h = 25 W/(m²·K), T∞ = 20 °C |
| Other faces | insulated |
| Studies | stationary; transient 0 to 300 s from 20 °C |

About 19.24 W of the 20 W cross the contact, so the jump is about 10 K (mean 9.618 K).

## Settings in each code

| | COMSOL 6.4 | Omphys |
| --- | --- | --- |
| Contact | "Thermal Contact" (`ThermalContact`) on `joint`: constriction conductance, user defined, h_c = 1/R_c = 5000 W/(m²·K); gap and radiative conductances 0 | `thermal_contact`, `contact_resistance: 2e-4 m^2*K/W` (one temperature per region, block system, ADR 0020 J2) |
| Element | Lagrange P2 | Lagrange P2 (`model.yaml`); variants in P1 |
| Meshes | automatic sizes Normal, Fine, Finer, Extra fine, Extremely fine: 862, 1483, 4093, 17463, 101425 tetrahedra | Gmsh, `max_size` 4 mm: 4158 tetrahedra; variants 2 mm (30740) and 1 mm (231905) |
| Linear solver | direct (MUMPS), forced on every mesh | direct (MUMPS) |
| Time scheme | BDF, relative tolerance 1e-6, steps forced to the output times; outputs every 30 s and at 299.5 s and 299.75 s | Crank-Nicolson, Δt = 1 s (variant 0.5 s) |
| Contact flow | copper energy balance; `∫ h_c (T_cu − T_st) dS`; gradient surface integrals on each side (below) | `∫ (T_copper − T_steel)/R_c dS`, one entry per side (`from`, `to`) in `manifest.json` |

**COMSOL's contact flow**, three ways, all in `stationary.csv` and `transient.csv`:

- `joint_balance_W`, the reference: the copper's energy balance, source minus the
  convective flow through the copper's top face minus, in the transient, the heat stored
  in the copper (∫ ρ c_p ∂T/∂t dV), as in `heat_interface_comsol`;
- `joint_contact_W`: `∫ h_c (T_cu − T_st) dS` over `joint`, the two sides picked point
  by point by the conductivity (`up()` / `down()`); `joint_jump_mean_K` is the mean jump
  (the same integral without h_c, over the area). This is the definition Omphys reports;
- `joint_copper_side_W`, `joint_steel_side_W`: the surface integral of the conductive
  flux (`ht.dflux`) of each side, from the gradient.

The Omphys transient flows are the mean over the last Crank-Nicolson step, reported at its
middle (299.5 s, or 299.75 s with Δt 0.5 s); COMSOL outputs those instants.

## Quantities compared

- heat flow through `joint`, both entries (from copper into steel against
  `joint_balance_W` and against `joint_contact_W`; from steel into copper against minus
  it), stationary and at the end of the transient;
- heat flow through `cold` and `top`, and the largest stationary temperature;
- temperature at six points (x, y, z in mm), stationary and every 30 s:

  | Name | Point | Where |
  | --- | --- | --- |
  | `copper_centre` | (10, 10, 5) | centre of the copper |
  | `copper_corner` | (19, 19, 5) | copper, 1 mm from the interface corner |
  | `steel_corner` | (21, 21, 5) | steel, 1 mm from the re-entrant edge |
  | `plate_middle` | (60, 25, 5) | middle of the steel |
  | `copper_face` | (19.5, 10, 5) | copper, 0.5 mm from the middle of the face x = 20 mm |
  | `steel_face` | (20.5, 10, 5) | steel, 0.5 mm from the same point |

  and `copper_face − steel_face`, the jump there plus the drop over 0.5 mm of each metal;
- stationary temperature along the diagonal (0, 0, 5) to (40, 40, 5) mm (81 points, 0.5 mm
  apart in x and y); the point x = y = 20 mm lies on the contact edge, where the
  temperature has two values, and is left out.

## Reference values (COMSOL)

Stationary, every mesh (W; jump in K):

| Mesh | Tetrahedra | `joint` (balance) | `joint` (h_c × jump) | Mean jump | Copper side (gradient) | Steel side (gradient) | `cold` | `top` |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Normal | 862 | 19.236160 | 19.236160 | 9.618080 | 19.4187 | 18.8898 | 15.490966 | 4.509034 |
| Fine | 1483 | 19.236110 | 19.236110 | 9.618055 | 19.3652 | 18.8619 | 15.490930 | 4.509070 |
| Finer | 4093 | 19.236072 | 19.236072 | 9.618036 | 19.2964 | 19.0113 | 15.490870 | 4.509130 |
| Extra fine | 17463 | 19.236055 | 19.236055 | 9.618027 | 19.2615 | 19.1058 | 15.490841 | 4.509159 |
| Extremely fine | 101425 | 19.236047 | 19.236047 | 9.618023 | 19.2475 | 19.1812 | 15.490823 | 4.509177 |

- **COMSOL's contact flow from the jump equals its copper balance on every mesh** (to
  1e-11 W stationary, 5e-6 W in the transient, where the stored heat is a d(T,t)
  integral): its "Thermal Contact" is the same condition as Omphys' `thermal_contact`,
  and the balance is a fair reference for both.
- The balance flow converges monotonically (steps 5.1e-5, 3.8e-5, 1.7e-5, 8.2e-6 W); the
  spread used below is Extra fine − Extremely fine, +8.2e-6 W.
- The gradient surface integrals still miss it on the finest mesh (copper side +0.06 %,
  steel side −0.28 %), though much less than with perfect contact (+2.5 %, −1.1 % in
  `heat_interface_comsol`): with a contact the normal flux on the faces is
  h_c (T_cu − T_st), bounded, and only the tangential gradient of the steel is singular
  at the edge.

Transient at 299.5 s (Extremely fine): stored in the copper 0.975137 W, top of the copper
0.570595 W, `joint` 18.454267 W (spread from Extra fine −1.5e-5 W), `cold` 8.624896 W,
`top` 2.950238 W, mean jump 9.227131 K.

## Result

Measured on 2026-12-09 (WSL2, dolfinx 0.11.0, one process, `OMP_NUM_THREADS=1`; other jobs
shared the machine, so run times are only indicative). `run_variants.sh` runs `model.yaml`
and five variants; `compare.py` writes [`comparison.md`](comparison.md), `comparison.csv`
and `comparison_line.csv`. Reference: COMSOL Extremely fine; "COMSOL spread" is Extra fine
minus Extremely fine.

| Run | Element | Mesh (`max_size`) | Tetrahedra | Unknowns | Δt | Run time |
| --- | --- | --- | --- | --- | --- | --- |
| `heat_contact_comsol` (`model.yaml`) | P2 | 4 mm | 4158 | 15660 | 1 s | 8 s |
| `p2_h4_dt05` | P2 | 4 mm | 4158 | 15660 | 0.5 s | 16 s |
| `p2_h2` | P2 | 2 mm | 30740 | 97992 | 1 s | 48 s |
| `p1_h4` | P1 | 4 mm | 4158 | 2580 | 1 s | 4 s |
| `p1_h2` | P1 | 2 mm | 30740 | 14152 | 1 s | 12 s |
| `p1_h1` | P1 | 1 mm | 231905 | 90820 | 1 s | 74 s |

(The unknowns are a few hundred more than with perfect contact: the nodes of `joint` are
doubled.)

### Confirmed (measured): contact flow and jump

Heat flow from copper into steel through `joint`, Omphys − COMSOL (W). The entry from
steel into copper is minus it in every run, and `cold` + `top` = 20 W to 4e-11 W. The
mean jump is the flow divided by h_c × 0.0004 m² (2 W/K), so its difference is half this
one in kelvin:

| Run | Stationary | Relative | At 299.5 s | Relative |
| --- | --- | --- | --- | --- |
| COMSOL Extremely fine (value) | 19.236047 | | 18.454267 | |
| COMSOL spread | +0.0000082 | | −0.000015 | |
| Omphys P2, 4 mm | +0.000018 | 9.5e-7 | −0.000080 | −4.3e-6 |
| Omphys P2, 2 mm | +0.0000038 | 2.0e-7 | −0.00010 | −5.5e-6 |
| Omphys P1, 4 mm | +0.00090 | 4.7e-5 | +0.00086 | 4.6e-5 |
| Omphys P1, 2 mm | +0.00035 | 1.8e-5 | +0.00028 | 1.5e-5 |
| Omphys P1, 1 mm | +0.000099 | 5.1e-6 | +0.0000041 | 2.2e-7 |

With Δt 0.5 s (P2, 4 mm) at 299.75 s: 18.454909 W against COMSOL 18.454981 W (−7.2e-5 W).

- **The stationary contact flow agrees with COMSOL within COMSOL's own mesh spread on the
  P2 2 mm mesh** (3.8e-6 W against 8.2e-6 W) and within about twice it on P2 4 mm; P1
  converges to the same value (9.0e-4 → 3.5e-4 → 9.9e-5 W, order 1.4–1.8 in h).
- **Transient:** within 1e-4 W (5e-6 relative) on P2, at 299.5 and 299.75 s; this is
  five to seven times COMSOL's mesh spread, but does not change with the Omphys mesh (4 →
  2 mm) or step (1 → 0.5 s) and P1 1 mm is at 4e-6 W. Supposition: the residual is in the
  reference (COMSOL's BDF error, or its stored-heat term), not measured further.
- **Jump next to the face**, `copper_face − steel_face` (11.2036 K in COMSOL): P2 4 mm
  −0.0023 K, P2 2 mm −0.0007 K (COMSOL spread −0.0010 K); P1 −0.070, −0.028, −0.011 K.
- **MPI:** `test_heat_contact_comsol.py` (`model.yaml`) passes under `mpirun -n 2`.
- Outer flows: `cold` and `top` within 3.4e-5 W (P2 4 mm) and 9.3e-6 W (P2 2 mm)
  stationary. At 299.5 s `cold` is 5.0e-4 to 5.5e-4 W low and `top` 1.5e-4 W low on both
  P2 meshes (COMSOL spread 1.0e-4 and 4.1e-5 W); with perfect contact
  (`heat_interface_comsol`) the same flows agreed within 2.2e-4 W. Not resolved here; the
  supposition is the same as for the transient contact flow.

### Confirmed (measured): points and line

Stationary temperature, Omphys − COMSOL Extremely fine (K):

| Run | `copper_centre` | `copper_corner` | `steel_corner` | `plate_middle` | `copper_face` | `steel_face` | T max |
| --- | --- | --- | --- | --- | --- | --- | --- |
| COMSOL Extremely fine (value) | 369.76562 | 368.02399 | 353.74777 | 321.42461 | 368.80451 | 357.60088 | 370.38521 |
| COMSOL spread | −0.00085 | −0.00089 | −0.013 | +0.00005 | −0.00076 | +0.00022 | −0.00081 |
| Omphys P2, 4 mm | −0.0018 | −0.0020 | +0.036 | −0.00040 | −0.0014 | +0.00088 | −0.0018 |
| Omphys P2, 2 mm | −0.00039 | −0.00059 | −0.0017 | +0.00001 | −0.00034 | +0.00038 | −0.00038 |
| Omphys P1, 4 mm | −0.077 | −0.081 | +0.235 | +0.0015 | −0.088 | −0.018 | −0.071 |
| Omphys P1, 2 mm | −0.036 | −0.034 | +0.104 | +0.0020 | −0.034 | −0.0061 | −0.031 |
| Omphys P1, 1 mm | −0.0092 | −0.011 | +0.0005 | +0.00034 | −0.0098 | +0.00083 | −0.0086 |

Diagonal (80 points), Omphys − COMSOL Extremely fine; COMSOL's own spread along it is
0.023 K at most and 0.0032 K RMS:

| Run | Largest \|difference\| (K) | at x = y (mm) | RMS (K) |
| --- | --- | --- | --- |
| Omphys P2, 4 mm | 0.054 | 20.5 | 0.0087 |
| Omphys P2, 2 mm | 0.028 | 20.5 | 0.0032 |
| Omphys P1, 4 mm | 0.26 | 21.5 | 0.085 |
| Omphys P1, 2 mm | 0.105 | 20.5 | 0.033 |
| Omphys P1, 1 mm | 0.039 | 20.5 | 0.0083 |

- **On P2 2 mm every point is within COMSOL's own spread or about it** (the largest,
  `steel_corner`, −0.0017 K against a spread of −0.013 K), and the diagonal RMS equals
  COMSOL's (0.0032 K); its worst point, 0.5 mm from the re-entrant edge, is 0.028 against
  0.023 K.
- **The re-entrant edge is much milder than with perfect contact** (`steel_corner` P2 4 mm
  +0.036 K here, +0.204 K in `heat_interface_comsol`; diagonal 0.054 against 0.305 K): the
  contact decouples the steel from the copper's temperature at the edge. The convergence
  with and without a graded mesh at such a corner is measured in 2D by
  `modules/heat/tests/integration/test_heat_contact_graded.py` (theory, contact section of
  `docs/theory/heat-transfer.md`).

Transient points at 300 s, P2 2 mm: −0.0022, −0.0024, −0.0035, −0.0010, −0.0021, −0.0014 K
(in the order of the table above; COMSOL spread −0.0011, −0.0012, −0.012, −0.00017,
−0.0011, −0.00032 K); every 30 s in `comparison.md`.

### Pending

- The transient residual of the outer flows (5e-4 W in `cold` at 299.5 s, five times
  COMSOL's mesh spread): a tighter COMSOL time tolerance (rtol 1e-7) would tell whether it
  is in the reference.
- A graded mesh along the re-entrant edge in 3D, in both codes.

## Test

`modules/heat/tests/integration/test_heat_contact_comsol.py` (integration marker, also
under `mpirun -n 2`) runs `model.yaml` (8 s) and checks against the stored COMSOL tables:
COMSOL's two contact flows equal (1e-9 W); the contact flow (stationary and at 299.5 s)
and the stationary outer flows within 3e-4 W, the outer flows at 299.5 s within 1e-3 W;
the two sides opposite to 1e-9 W; the outer balance to 1e-8 W; the mean jump; the six
points (0.1 K at `steel_corner`, 0.01 K or tighter elsewhere) and the jump next to the
face (0.01 K).

## Regenerate

COMSOL (Windows, licence with the Heat Transfer Module, about 20 minutes; most of it is the
Extremely fine transient):

```bat
cd benchmarks\validation\heat_contact_comsol\reference\comsol
"C:\Program Files\COMSOL\COMSOL64\Multiphysics\bin\win64\comsolcompile.exe" ContactComsol.java
"C:\Program Files\COMSOL\COMSOL64\Multiphysics\bin\win64\comsolbatch.exe" -inputfile ContactComsol.class -outputfile heat_contact.mph
```

The script writes its numbers to COMSOL tables and saves them with COMSOL's table export
to `results/` (the folder must exist; COMSOL's default security forbids file writes from
Java); the `.mph` file (`heat_contact_ContactComsol.mph`, 60 MB) and the `.class` are not
kept in the repository.

Omphys (FEM environment; `../heat_plate_comsol/plate.step` must exist, see that case's
`make_step.py`):

```bash
omphys run benchmarks/validation/heat_contact_comsol/model.yaml   # the main run only
bash benchmarks/validation/heat_contact_comsol/run_variants.sh    # all runs, then compare.py
```

`compare.py` needs only Python: `python compare.py [RUN_DIR ...]`.
