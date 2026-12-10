# Heat flow from a copper block into a steel plate (cross-comparison with COMSOL)

- **Reference:** COMSOL Multiphysics 6.4 (build 293), Heat Transfer in Solids, built and
  solved by the script `reference/comsol/HeatInterface.java` (Java API, batch mode); its
  tables are in `reference/comsol/results/`. Run on 2026-12-08 by the maintainers.
- **Question:** does the heat flow through an interface between two regions (ADR 0020:
  `geometry.interfaces`, two manifest entries with `from` and `to`) agree with an
  established commercial code, to within the discretisation error of both, stationary and
  transient?

## Problem

The problem of [`heat_plate_comsol`](../heat_plate_comsol/README.md), unchanged (same
`plate.step`, materials, source, conditions and studies); the faces shared by the copper
and the steel are declared as the interface `joint`, `between: [copper, steel]`, with no
condition (perfect contact):

| | |
| --- | --- |
| Plate | steel, [0, 100] × [0, 50] × [0, 10] mm, minus the copper block |
| Block | copper, [0, 20] × [0, 20] × [0, 10] mm, in the corner at the origin |
| `joint` | the two faces x = 20 mm and y = 20 mm of the block (0.0004 m²); the steel has a re-entrant edge along (20, 20, z) mm |
| Steel | k = 44.5 W/(m·K), ρ = 7850 kg/m³, c_p = 475 J/(kg·K) |
| Copper | k = 400 W/(m·K), ρ = 8960 kg/m³, c_p = 385 J/(kg·K) |
| Source | 5 × 10⁶ W/m³ in the copper (20 W in total) |
| `cold` (x = 100 mm) | T = 20 °C |
| `top` (z = 10 mm, both materials) | convection, h = 25 W/(m²·K), T∞ = 20 °C |
| Other faces | insulated |
| Studies | stationary; transient 0 to 300 s from 20 °C |

## Settings in each code

| | COMSOL 6.4 | Omphys |
| --- | --- | --- |
| Element | Lagrange P2 | Lagrange P2 (`model.yaml`); variants in P1 |
| Meshes | automatic sizes Normal, Fine, Finer, Extra fine, Extremely fine: 862, 1483, 4093, 17463, 101425 tetrahedra | Gmsh, `max_size` 4 mm: 4158 tetrahedra; variants 2 mm (30740) and 1 mm (231905) |
| Linear solver | direct (MUMPS), forced on every mesh | direct (MUMPS) |
| Time scheme | BDF, relative tolerance 1e-6, steps forced to the output times; outputs every 30 s and at 299.5 s and 299.75 s | Crank-Nicolson, Δt = 1 s (variant 0.5 s) |
| Interface flow | copper energy balance (below); also the surface integral of the conductive flux on each side | consistent (residual) flow, one entry per side (`from`, `to`) in `manifest.json` |

**COMSOL's interface flow.** Two ways, both in `stationary.csv` and `transient.csv`:

- `joint_balance_W`, the reference: the copper's energy balance, source minus the heat
  leaving through the copper's top face (convective, h (T − T∞), so it depends on T and
  not on its gradient) minus, in the transient, the heat stored in the copper
  (∫ ρ c_p ∂T/∂t dV). The other faces of the copper are insulated, so this is all the
  heat that crosses `joint`.
- `joint_copper_side_W`, `joint_steel_side_W`: the surface integral over the two faces of
  the conductive flux (`ht.dflux`) of the copper side and of the steel side (`up()` /
  `down()`, picked point by point by the side's conductivity), along +x and +y. These are
  computed from the gradient, singular at the re-entrant edge, and converge slowly (below).

**Direct solver.** COMSOL's automatic solver sequence uses an iterative linear solver on
large 3D models; on the Extremely fine mesh of a first run (same day) its error showed in
the boundary flows (`cold` + `top` = 20.0104 W for a 20 W source). The script makes MUMPS
the linear solver of both studies; with it every mesh closes the balance to 1e-11 W.

The Omphys transient flows are the mean over the last Crank-Nicolson step, reported at its
middle (299.5 s, or 299.75 s with Δt 0.5 s); COMSOL outputs those instants, so nothing is
interpolated.

## Quantities compared

- heat flow through `joint`, both entries: from copper into steel (against
  `joint_balance_W`) and from steel into copper (against minus it); stationary and at the
  end of the transient;
- heat flow through `cold` and `top`, and the largest stationary temperature;
- temperature at four points (x, y, z in mm), stationary and every 30 s:

  | Name | Point | Where |
  | --- | --- | --- |
  | `copper_centre` | (10, 10, 5) | centre of the copper |
  | `copper_corner` | (19, 19, 5) | copper, 1 mm from the interface corner |
  | `steel_corner` | (21, 21, 5) | steel, 1 mm from the re-entrant edge |
  | `plate_middle` | (60, 25, 5) | middle of the steel |

- stationary temperature along the diagonal (0, 0, 5) to (40, 40, 5) mm, across the
  interface corner (81 points, 0.5 mm apart in x and y).

## Reference values (COMSOL)

Stationary, every mesh (W):

| Mesh | Tetrahedra | Top of the copper | `joint` (balance) | Copper side (gradient) | Steel side (gradient) | `cold` | `top` |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Normal | 862 | 0.666306 | 19.333694 | 20.9999 | 18.4417 | 15.581372 | 4.418628 |
| Fine | 1483 | 0.666515 | 19.333485 | 20.8157 | 18.4964 | 15.581206 | 4.418794 |
| Finer | 4093 | 0.666702 | 19.333298 | 20.3511 | 19.0277 | 15.581017 | 4.418983 |
| Extra fine | 17463 | 0.666793 | 19.333207 | 19.8153 | 18.8963 | 15.580925 | 4.419075 |
| Extremely fine | 101425 | 0.666860 | 19.333140 | 19.8146 | 19.1171 | 15.580855 | 4.419145 |

- **The balance flow converges monotonically** (steps 2.1e-4, 1.9e-4, 9.1e-5, 6.7e-5 W);
  the spread used below is Extra fine − Extremely fine, +6.7e-5 W.
- **COMSOL's surface integrals of the gradient flux do not converge to it**: on the
  Extremely fine mesh the copper side is 2.5 % high and the steel side 1.1 % low, and the
  two sides still differ by 0.7 W. This is the error ADR 0020 measured for Omphys' own
  gradient flow (4–12 %), from the singular gradient along the re-entrant edge; it is why
  Omphys publishes the consistent flow and why the balance is the reference here.

Transient at 299.5 s (Extremely fine): stored in the copper 0.932139 W, top of the copper
0.483033 W, `joint` 18.584829 W (spread from Extra fine +1.0e-4 W), `cold` 8.867308 W,
`top` 2.905871 W.

## Result

Measured on 2026-12-08 (Omphys with the interface flows of PR #61; WSL2, dolfinx 0.11.0, one
process, `OMP_NUM_THREADS=1`; COMSOL ran on the same machine at the same time, so the
run times are only indicative). `run_variants.sh` runs `model.yaml` and five variants;
`compare.py` writes [`comparison.md`](comparison.md), `comparison.csv` and
`comparison_line.csv`. Reference: COMSOL Extremely fine; "COMSOL spread" is Extra fine
minus Extremely fine.

| Run | Element | Mesh (`max_size`) | Tetrahedra | Unknowns | Δt | Run time |
| --- | --- | --- | --- | --- | --- | --- |
| `heat_interface_comsol` (`model.yaml`) | P2 | 4 mm | 4158 | 15302 | 1 s | 12 s |
| `p2_h4_dt05` | P2 | 4 mm | 4158 | 15302 | 0.5 s | 13 s |
| `p2_h2` | P2 | 2 mm | 30740 | 96874 | 1 s | 59 s |
| `p1_h4` | P1 | 4 mm | 4158 | 2476 | 1 s | 7 s |
| `p1_h2` | P1 | 2 mm | 30740 | 13846 | 1 s | 10 s |
| `p1_h1` | P1 | 1 mm | 231905 | 89746 | 1 s | 82 s |

### Confirmed (measured): interface flow

Heat flow from copper into steel through `joint`, Omphys − COMSOL (W). The entry from steel
into copper is minus it in every run (their sum is below 1e-11 W: perfect contact), and
`cold` + `top` = 20 W to 5e-11 W:

| Run | Stationary | Relative | At 299.5 s | Relative |
| --- | --- | --- | --- | --- |
| COMSOL Extremely fine (value) | 19.333140 | | 18.584829 | |
| COMSOL spread | +0.000067 | | +0.00010 | |
| Omphys P2, 4 mm | +0.000132 | 6.8e-6 | +0.000099 | 5.3e-6 |
| Omphys P2, 2 mm | +0.000034 | 1.8e-6 | −0.000039 | −2.1e-6 |
| Omphys P1, 4 mm | +0.00157 | 8.1e-5 | +0.00187 | 1.0e-4 |
| Omphys P1, 2 mm | +0.00072 | 3.7e-5 | +0.00085 | 4.5e-5 |
| Omphys P1, 1 mm | +0.00024 | 1.2e-5 | +0.00022 | 1.2e-5 |

With Δt 0.5 s (P2, 4 mm) at 299.75 s: 18.585621 W against COMSOL 18.585516 W (+1.0e-4 W).

- **The interface flow agrees with COMSOL within COMSOL's own mesh spread on the P2 2 mm
  mesh** (3.4e-5 W stationary, −3.9e-5 W transient, against 6.7e-5 and 1.0e-4 W), and
  within twice it on the P2 4 mm mesh. Both codes approach the limit from above; P1
  converges to the same value (1.57e-3 → 7.2e-4 → 2.4e-4 W). The relative agreement,
  1e-5 to 1e-6, is three to four orders better than the gradient surface integral of
  either code.
- **MPI:** `model.yaml` under `mpirun -n 2` gives the same flows as one process to
  1.1e-11 W (stationary and transient, every entry).
- The outer flows match as in `heat_plate_comsol`: `cold` and `top` within 1.5e-4 W (P2,
  4 mm) and 4.3e-5 W (P2, 2 mm) stationary, within 2.2e-4 W at 299.5 s.

### Confirmed (measured): points and line

Stationary temperature, Omphys − COMSOL Extremely fine (K):

| Run | `copper_centre` | `copper_corner` | `steel_corner` | `plate_middle` | T max |
| --- | --- | --- | --- | --- | --- |
| COMSOL Extremely fine (value) | 360.06083 | 357.99611 | 354.66784 | 321.58989 | 360.69785 |
| COMSOL spread | −0.0066 | −0.0015 | −0.0088 | +0.00019 | −0.0065 |
| Omphys P2, 4 mm | −0.013 | −0.0009 | +0.204 | −0.00016 | −0.013 |
| Omphys P2, 2 mm | −0.0034 | −0.0085 | +0.021 | +0.00009 | −0.0034 |
| Omphys P1, 4 mm | −0.141 | −0.202 | +0.643 | +0.0033 | −0.135 |
| Omphys P1, 2 mm | −0.072 | −0.084 | +0.369 | +0.0031 | −0.067 |
| Omphys P1, 1 mm | −0.023 | −0.037 | +0.061 | +0.00073 | −0.022 |

Diagonal (81 points), Omphys − COMSOL Extremely fine; COMSOL's own spread along it is
0.139 K at most, 0.017 K RMS, both at x = y = 20.5 mm, next to the edge:

| Run | Largest \|difference\| (K) | at x = y (mm) | RMS (K) |
| --- | --- | --- | --- |
| Omphys P2, 4 mm | 0.305 | 20.5 | 0.045 |
| Omphys P2, 2 mm | 0.162 | 20.5 | 0.019 |
| Omphys P1, 4 mm | 0.659 | 21.5 | 0.190 |
| Omphys P1, 2 mm | 0.408 | 20.5 | 0.097 |
| Omphys P1, 1 mm | 0.225 | 20.5 | 0.033 |

- **Away from the re-entrant edge the temperatures agree as in `heat_plate_comsol`**
  (`plate_middle` within 2e-4 K, `copper_centre` and the largest temperature within 0.013 K
  on P2 4 mm and 0.0034 K on P2 2 mm, about half of COMSOL's spread).
- **Next to the edge both codes are far from converged.** At `steel_corner`, 1 mm from it,
  COMSOL moves by 0.05 K and back between meshes (354.891, 354.918, 354.716, 354.659,
  354.668 K) and Omphys converges towards it (P2 +0.204 → +0.021 K; P1 +0.643 → +0.369 →
  +0.061 K); on the diagonal the largest difference is always at 20.5 to 21.5 mm, where
  COMSOL's own spread is also largest (0.139 K). The P2 2 mm diagonal is within COMSOL's
  spread in RMS (0.019 against 0.017 K) and close to it at the worst point (0.16 against
  0.14 K). Supposition: the residual is the error of both codes at the singular edge;
  measuring it would need graded meshes along the edge in both.

Transient points at 300 s, P2 2 mm: −0.0048, −0.0096, +0.018, −0.0008 K (in the order of
the table above; COMSOL spread −0.0058, −0.0010, −0.0080, +0.00042 K); every 30 s in
`comparison.md`.

### Pending

- A graded mesh along the re-entrant edge, in both codes, to bound the temperature error
  next to it.
- A contact resistance on `joint` (ADR 0020, class 2; COMSOL "Thermal Contact"): done in
  [`heat_contact_comsol`](../heat_contact_comsol/README.md) (2026-12-09).

## Test

`modules/heat/tests/integration/test_heat_interface_comsol.py` (integration marker, also
under `mpirun -n 2` in CI) runs `model.yaml` and checks against the stored COMSOL tables:
the interface flows (stationary and at 299.5 s) and the outer flows within 3e-4 W, the two
sides opposite to 1e-9 W, the outer balance to 1e-8 W, and the four points (0.3 K at
`steel_corner`, 0.03 K or tighter elsewhere).

## Regenerate

COMSOL (Windows, licence with the Heat Transfer Module, about 12 minutes; most of it is
the Extremely fine transient):

```bat
cd benchmarks\validation\heat_interface_comsol\reference\comsol
"C:\Program Files\COMSOL\COMSOL64\Multiphysics\bin\win64\comsolcompile.exe" HeatInterface.java
"C:\Program Files\COMSOL\COMSOL64\Multiphysics\bin\win64\comsolbatch.exe" -inputfile HeatInterface.class -outputfile heat_interface.mph
```

As in `heat_plate_comsol`, the script writes its numbers to COMSOL tables and saves them
with COMSOL's table export to `results/` (the folder must exist); the `.mph` file is not
kept in the repository.

Omphys (FEM environment; `../heat_plate_comsol/plate.step` must exist, see that case's
`make_step.py`):

```bash
omphys run benchmarks/validation/heat_interface_comsol/model.yaml   # the main run only
bash benchmarks/validation/heat_interface_comsol/run_variants.sh    # all runs, then compare.py
```

`compare.py` needs only Python: `python compare.py [RUN_DIR ...]`.
