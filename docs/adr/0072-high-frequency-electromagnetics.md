# ADR 0072: High-frequency electromagnetics (`omphys-rf`): time-harmonic Maxwell with Nédélec elements, the complex field as two real blocks, single-mode ports, and cavity modes in a mixed form

- **Status:** Accepted (Jânio, 2026-12-27)
- **Date:** 2026-12-27
- **Ticket:** `EM_HIGH_FREQUENCY_MODULE`
- **Relates to:** ADR 0017 (degrees), ADR 0018 (couplings), ADR 0033 (several fields in one
  physics), ADR 0037 (mixed element), ADR 0050 and 0054 (open tools and references), ADR 0051
  (eigenvalue study), ADR 0063 (a later step reads a vector field)

## Context

The ticket asks for guides, filters, antennas and cavities: Maxwell's equations at one
frequency, where the wavelength is comparable with the geometry. The electric physics of Omphys
(currents, electrostatics) have a scalar potential and do not cover it.

With fields $\mathrm{Re}(\mathbf E e^{+j\omega t})$ and $k_0 = \omega/c$ (1/m), $\mathbf E$ in V/m
satisfies

$$
\nabla\times(\mu_r^{-1}\nabla\times\mathbf E) - k_0^2\,\varepsilon_c\,\mathbf E
= -j\omega\mu_0\mathbf J,
\qquad
\varepsilon_c = \varepsilon' - j\varepsilon'' - j\frac{\sigma}{\omega\varepsilon_0}.
$$

### What the core has and what is missing

Read in the code of `main` and, where marked, tried on 2026-12-27.

| Need | Today | Missing |
| --- | --- | --- |
| Nédélec space | `FenicsxContext.function_space` takes any element; `FieldRank.VECTOR` exists | the degree is documented as that of Lagrange elements only |
| Complex field | everything is real; harmonic studies were left out by ADR 0026, 0028 and 0051 | the subject of decision 2 |
| Two fields in one physics | `FieldForms`, blocks, direct solver (ADR 0033) | eigenvalue steps, a coupling that writes into it and iterative solvers are refused; only the last matters here, later |
| Files | the XDMF and VTK writers refuse `N1curl` of degree 1 (tried: *"Only Lagrange functions are supported"*); degree 2 is written, silently, as **continuous** P1, which smears the jump of the normal component between materials | write an H(curl) field through a discontinuous Lagrange copy of its degree, which is exact (tried: 4e-15) |
| Probes | `Function.eval` has no restriction on the element and the columns are the components | a test on a Nédélec field (not tried) |
| `n × E = 0` | conditions act on nodal values and components | dolfinx's facet degrees of freedom of the Nédélec space, homogeneous; no component exists |
| Port, absorber, impedance | boundary integrals in the formulation; `boundary_quantities` reports scalars | forms in the module, S-parameters as real and imaginary parts |
| PML | regions and tensors (ADR 0048), real | complex diagonal tensors, in the module |
| Cavity modes | `eigenfrequency` steps, SLEPc (ADR 0051) | the null space of the curl (decision 5) |
| Heat | couplings read fields of an earlier step | a coupling `electromagnetic_heating` |

### Real or complex PETSc

The PETSc of the `omphys` environment is **real** (3.25.6, `float64`, 32-bit indices). conda-forge
has complex builds, and a dry run of the solver finds dolfinx 0.11, petsc4py, slepc4py and
dolfinx_mpc with them; but real and complex are builds of the same package, so an environment has
one or the other. The official dolfinx demo with a PML
([demo_pml](https://docs.fenicsproject.org/dolfinx/v0.11.0/python/demos/demo_pml.html)) exits if
the build is not complex.

dolfinx itself assembles complex forms in a real environment
([demo_types](https://docs.fenicsproject.org/dolfinx/v0.11.0/python/demos/demo_types.html)); what
is missing there is a complex solver in petsc4py.

### Measured

Prototype outside the repository, on 2026-12-27: dolfinx 0.11, MUMPS 5.8.2, one process, one thread, on a PC shared
with other runs, so **times are indicative**; errors, sizes and memory are not affected.
"Unknowns" are real ones, twice the complex.

**Manufactured solution in H(curl)**, unit cube, $\varepsilon_c = 2 - 0.5j$, $k_0^2 = 5$, complex
field with non-zero tangential trace. Relative errors, real and imaginary parts together:

| Degree | Cells per side | L2 | rate | curl | rate | Unknowns | MUMPS memory |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 4, 8, 16 | 2.70e-1, 1.35e-1, 6.78e-2 | 0.99, 1.00 | 2.43e-1, 1.21e-1, 6.01e-2 | 1.01, 1.01 | 62 048 | 302 MB |
| 2 | 3, 6, 12 | 5.00e-2, 1.28e-2, 3.23e-3 | 1.96, 1.99 | 5.12e-2, 1.31e-2, 3.29e-3 | 1.97, 1.99 | 140 112 | 1033 MB |

Unknowns and memory are those of the finest mesh. The rates are the expected ones: $p$ for both
norms (first kind).

**WR-90 guide** (22.86 × 10.16 × 36 mm), TE10 at 10 GHz, two single-mode ports, against
transmission-line theory. The slab is 6 mm thick and fills the section. Cells of 6, 3 and 1.5 mm for
degree 1, and of 6, 3 and 2 mm for degree 2; the table has the finest:

| Case | Degree | Error of S11 | Error of S21 | last rates | Unknowns |
| --- | --- | --- | --- | --- | --- |
| empty | 1 | 2.4e-3 | 3.2e-3 | 1.99, 2.00 | 47 328 |
| slab, 4 | 1 | 1.7e-2 | 1.1e-2 | 2.13, 2.17 | 47 328 |
| slab, 4 | 2 | 2.8e-4 | 3.2e-4 | 4.04, 4.01 | 106 560 |
| slab, 4 − 0.4j | 1 | 1.6e-2 | 8.7e-3 | 2.12, 2.16 | 47 328 |
| slab, 4 − 0.4j | 2 | 2.4e-4 | 2.9e-4 | 4.06, 4.02 | 106 560 |

At nearly the same number of unknowns (47 328 and 32 800) degree 2 has about a tenth of the error
of degree 1 (1.5e-3 against 1.7e-2 for S11 of the lossless slab). The dissipated power,
integrated over the volume, is 0.189845 of the incident one with degree 2 (exact 0.189981). One and two
MPI processes agree to 2e-13 in S11 and S21.

**Absorbers**, same guide, degree 2, 3 mm cells. The first-order condition with $k_0$ reflects
0.139601 (theory for TE10, $(k_0-\beta)/(k_0+\beta)$: 0.139595). PML with a quadratic profile:

| Thickness | Reflection designed 1e-2 | 1e-4 | 1e-6 |
| --- | --- | --- | --- |
| 6 mm (2 cells) | 1.1e-2 | 3.1e-3 | 2.4e-3 |
| 12 mm (4 cells) | 1.0e-2 | 3.1e-4 | 4.2e-4 |

Beyond a point the mesh, not the design value, sets the reflection.

**Cavity**, 1 × 0.6 × 0.8 m, first ten eigenvalues $k^2$, two of them double:

| Degree | Unknowns (field + multiplier) | Error, first | rate | Largest of ten | rate |
| --- | --- | --- | --- | --- | --- |
| 1 | 29 184 + 4 641 | 4.2e-4 | 1.99 | 3.2e-3 | 2.00 |
| 2 | 34 718 + 7 875 | 1.2e-5 | 4.31 | 2.1e-4 | 3.58 |

A dense solve of a small mesh gives the whole spectrum. Nédélec, degree 1: 24 zero eigenvalues,
exactly the number of interior vertices (gradients), and nothing between zero and the first mode.
Continuous vector Lagrange with the same form: no zeros, and 3 (P1) and 15 (P2) spurious values
below the first mode.

**Real blocks against complex arithmetic.** The matrix of the lossy guide, given to the same MUMPS
as complex symmetric (`zmumps`) and as its real equivalent (`dmumps`), both as $LDL^T$:

| Complex unknowns | | Numbers in the factors (real) | MUMPS memory | Factorisation |
| --- | --- | --- | --- | --- |
| 23 664 (degree 1) | complex | 7.0e6 | 77 MB | 1.5 s |
| | real 2×2 | 1.12e7 | 121 MB | 4.1 s |
| 53 280 (degree 2) | complex | 2.66e7 | 273 MB | 9.0 s |
| | real 2×2 | 4.20e7 | 448 MB | 14.3 s |

The real form costs 1.6 times the memory. As dolfinx assembles the blocks today it is 607 MB,
because the zeros of the imaginary part (which is non-zero only where there is loss or a port) are
stored; dropping them is worth 1.35 times. $LU$ in place of $LDL^T$ takes 1.7 times the memory. The
two forms are the same system: the solution of the blocks has a residual of 4e-12 in the matrix that
dolfinx assembles with complex kernels.

## Decision

**A new module, `omphys-rf`, of kind `PHYSICS`, solves for the electric field in Nédélec elements of the
first kind, degree 1 or 2 (default 2), in the real environment of today. The complex field is two real
fields of one physics, through the block system of ADR 0033.**

1. **Physics `electromagnetic_waves`** (driven), 3D, in a `stationary` step. Fields
   `electric_field_real` and `electric_field_imag` (V/m, peak values, $e^{+j\omega t}$, stated in the
   documentation and in the output). The frequency is a parameter of the physics; a frequency
   response is a sweep (ADR 0031). A step type with a list of frequencies comes only if sweeps prove
   too slow: each frequency needs its own factorisation anyway.
2. **Two real blocks**, the second row changed of sign so that the matrix stays symmetric:

   $$
   \begin{bmatrix} A_r & -A_i \\ -A_i & -A_r \end{bmatrix}
   \begin{bmatrix} \mathbf E_r \\ \mathbf E_i \end{bmatrix}
   = \begin{bmatrix} b_r \\ -b_i \end{bmatrix}
   $$

   A small helper of the core keeps a form as its real and imaginary parts, with the product of
   complex coefficients, so a formulation writes $\varepsilon_c$, PML tensors and ports as complex
   numbers. It knows no physics, and a harmonic study of another module can use it. MUMPS factorises
   as $LDL^T$, and the stored zeros of the blocks are dropped.
3. **Materials:** `relative_permittivity`, `dielectric_loss` ($\varepsilon''$, default 0),
   `electrical_conductivity` (default 0), `relative_permeability` (real, default 1). Isotropic at
   first.
4. **Conditions:**
   - `perfect_electric_conductor` ($\mathbf n\times\mathbf E = 0$), essential; and
     `perfect_magnetic_conductor`, the natural one. A boundary left without a condition would
     silently be a magnetic conductor, so the validation refuses it and names it;
   - `port`: rectangular guide, mode TE$_{mn}$ given analytically, with the incident power in W on one
     port. It adds $j\beta(\mathbf n\times\mathbf E)\cdot(\mathbf n\times\mathbf v)$ and is exact for
     its own mode only. A frequency below cut-off is refused, and a second propagating mode gives a
     warning. It reports `s_<i><j>` as real part, imaginary part, modulus and dB;
   - `absorbing`, first order, with the caveat measured above: it is exact at normal incidence only;
   - `surface_impedance` of a good conductor, $Z_s = (1+j)\sqrt{\omega\mu/2\sigma}$;
   - PML as a **region** with its direction and thickness, quadratic profile, designed reflection 1e-4;
     the validation asks for at least four cells across it.
5. **Cavity modes** are a second physics, `cavity_modes`, with an `eigenfrequency` step: one real
   vector field, lossless. The curl has as many zero eigenvalues as interior nodes. With the
   standard form and a target near the first mode, the adapter of ADR 0051 returned mostly those
   zeros, since they are nearer to the target than the higher modes, and its search for repeated
   eigenvalues collects more of them. The **mixed form** of Kikuchi adds a Lagrange multiplier that
   makes $\varepsilon\mathbf E$ free of divergence and moves the gradients to infinity. The adapter
   then finds the right modes **unchanged**, with its default shift (table above). The multiplier
   is an auxiliary unknown of a mixed element (ADR 0037).
6. **Heat:** a coupling `electromagnetic_heating` in `omphys-multiphysics` writes
   $Q = \tfrac12(\omega\varepsilon_0\varepsilon'' + \sigma)|\mathbf E|^2$ (W/m³) into a temperature
   solved in a later step. A permittivity that depends on the temperature is a later extension.
7. **Output:** both parts, $|\mathbf E|$ and $Q$, as discontinuous Lagrange fields, for viewers and
   probes. The core copies any H(curl) field this way instead of refusing it or smearing it.

## Alternatives considered

- **A complex environment (a second `omphys-complex`).** It saves about 40 % of the memory and is the
  natural way of writing the forms. But it cannot share a process with the real one, so heating
  would go through files; the core has 81 lines that name a scalar type or `float64`, untested there;
  CI, lock file, installer and Docker image would double. Worth revisiting if the memory of large models
  becomes the limit: the forms would not change, only the helper of decision 2.
- **Complex assembly in the real environment, solved outside PETSc.** Assembly works (measured). The
  solver would have to be SciPy (serial, not in the environment) or a direct binding to `zmumps`: one
  more thing to maintain for a factor of 1.6.
- **Vector Lagrange elements** with a penalty on the divergence: spurious modes (measured), and wrong
  solutions at re-entrant corners.
- **Second-kind Nédélec elements:** better L2 rate, more unknowns, the same rate in the curl that
  decides S-parameters. Not needed now.
- **Potential formulations (A–V):** stable down to low frequency, more unknowns; for an eddy-current
  module, which is another subject.
- **Shifting past the zeros, or filtering them:** the user would have to know where the spectrum starts,
  and the number of zeros grows with the mesh.
- **Adopting another solver (NGSolve, EMerge):** against ADR 0002; they are references.

## Limits and what is left out

- **Size.** The direct solver sets it: 607 MB for 53 280 complex unknowns. Between 16 400 and 53 280
  the memory grew with the power 1.3 of the unknowns. *Extrapolated, not measured:* about 300 000
  complex unknowns in 6 GB. An iterative solver for the indefinite problem is its own decision.
- Mesh: about five degree-2 cells per wavelength **in the material** gave 1.5e-3 in S, and seven
  and a half gave 3e-4. The validation can estimate this and warn.
- Left out, each for its own ADR or PR: ports of arbitrary section (a 2D eigenproblem on the face),
  several modes per port, coaxial and lumped ports, far field and antenna gain, plane-wave
  excitation, 2D and axisymmetric models, periodic cells with a phase (ADR 0052), lossy or dispersive
  cavity modes, anisotropic and magnetic losses, transient waves, eddy currents.
- At low frequency the formulation breaks down ($k_0^2$ vanishes against the curl): the validation
  warns when the model is much smaller than the wavelength and points to `omphys-electric`.

## Verification (rule 6)

1. MMS in H(curl), complex coefficients, degrees 1 and 2: rates 1 and 2 in both norms.
2. Empty WR-90 and a slab, lossless and lossy, against transmission-line theory: rates 2 and 4 in S.
3. Power balance: $1-\sum|S|^2$ against the volume integral of $Q$.
4. Rectangular cavity: ten modes with their multiplicity, rates 2 and 4, none missing and none extra;
   a cavity partly filled with a dielectric against its transcendental equation.
5. First-order absorber against $(k_0-\beta)/(k_0+\beta)$; PML below 1e-3 with four cells.
6. `surface_impedance`: attenuation of TE10 with copper walls against the closed formula.
7. Heating: the temperature of a slab with the exact $Q$; energy balance.
8. Serial and two processes agree to 1e-8.

**Open reference (ADR 0054).** NGSolve 6.2.2608 is already in the `reference-ngsolve` group and runs
without touching the `omphys` environment. Its own mesh and complex `HCurl` space of order 4 (11 200
unknowns) give the slab with errors of 5.6e-5 (S11) and 5.4e-5 (S21), and 4.5e-5 and 5.1e-5 with loss.
The first public case will be a **capacitive or inductive iris**, which has no elementary solution:
there the two codes compare with each other, each with its own mesh convergence.

## Pull requests

Sizes are estimates, tests included.

| PR | Content | Lines |
| --- | --- | --- |
| 1 | Core: output and probes of H(curl) fields | 250 |
| 2 | Core: forms with real and imaginary parts, symmetric blocks, $LDL^T$, zeros dropped | 350 |
| 3 | `omphys-rf`: manifest, `electromagnetic_waves`, PEC, volume source, MMS | 700 |
| 4 | Rectangular ports and S-parameters; guide and slab benchmarks | 600 |
| 5 | Losses, $Q$, `electromagnetic_heating` | 450 |
| 6 | Absorber and surface impedance | 350 |
| 7 | PML regions | 450 |
| 8 | `cavity_modes` with the mixed form | 500 |
| 9 | Iris against NGSolve, weekly job | 350 |
| 10 | How-to, tutorial, warnings on mesh and frequency | 300 |

PRs 1 and 2 are independent of each other; 8 depends on 3 only.

## Not tested in the prototype

The mixed cavity form through a model file and `FieldView`; the block system through
`solve_fields` (the prototype used dolfinx's `LinearProblem`, which it calls); curved cells;
`surface_impedance`; a PML at oblique incidence or in several directions; sub-domains; more than two
processes; the core in a complex environment; an iterative solver.

## Consequences

- Guides, filters and cavities enter with no new dependency, in the environment users already have.
- The core learns H(curl) fields and complex forms, which harmonic mechanics or electroquasistatics
  may reuse.
- Large 3D models pay 1.6 times the memory of a complex solver, more if the stored zeros stay.
- `omphys-rf` becomes one more package to release, document and verify.

## Decisions of the author

Jânio, 2026-12-27, accepted the four suggestions:

1. The module is called `omphys-rf`.
2. Real blocks now; a complex environment only if memory requires it.
3. Degree 2 by default, unlike the P1 of the other physics (ADR 0017).
4. Guides and heating first (PRs 1 to 5), then cavities, then open structures. Antennas need the
   far field, which is not here.

## Note (2026-12-28): matched layers

Item 4 asks for a PML as a region with its direction and thickness, a quadratic profile and a designed reflection of 1e-4. The
measure below decides whether it is worth having beside the first-order boundary, and changes the default.

**Stretch.** $s = 1 - j \kappa (d / L)^2$ at the depth $d$ of a layer of thickness $L$, with
$\kappa = 3 \ln(1/R) / (2 k L)$, so that $R$ is the amplitude sent back at a right angle and $R^{\cos \theta}$ at another one.
$k$ is the smallest of the layer. No real stretch: it would only help fields that decay, and can be added later.

**Measured** in a WR-90 guide, whose TE10 mode is plane waves at one angle; degree 2, cells of 3 mm in a regular mesh, a prototype
outside the repository. Amplitude sent back; the unknowns are 16 744 with the first-order boundary, and with a layer of 2, 4 and 6
cells 22 096, 27 448 and 32 800:

| Angle | First order | 2 cells (6 mm), $R$ = 1e-4, 1e-6, 1e-8 | 4 cells (12 mm) | 6 cells (18 mm) |
| --- | --- | --- | --- | --- |
| 69.5° | 0.481 | 4.0e-2, 9.8e-3, 6.2e-3 | 4.0e-2, 8.0e-3, 1.7e-3 | 4.0e-2, 8.0e-3, 1.6e-3 |
| 55.0° | 0.272 | 7.0e-3, 4.5e-3, 6.1e-3 | 5.3e-3, 6.9e-4, 4.7e-4 | 5.2e-3, 4.5e-4, 1.4e-4 |
| 41.0° | 0.140 | 3.3e-3, 3.1e-3, 2.4e-3 | 1.1e-3, 2.9e-4, 4.3e-4 | 9.3e-4, 4.4e-5, 8.1e-5 |

The layer is worth having: with four cells it sends back 60 to 480 times less than the first-order boundary, for 1.6 times
the unknowns of this short guide, and two cells are already 40 times better or more. Moving the first-order boundary away does not
help a wave that comes at an angle.
Through the model file, on Gmsh meshes, with 12 mm and $R$ = 1e-6, the four angles give 8.1e-3, 1.0e-3,
1.1e-3 and (30.3°, first order 0.073) 1.6e-3. TM11 at 45°, the other polarisation: 7.8e-4, first order 0.172. A small current in
open space, with layers of 7.5 mm on three sides and in their corners at a third of a wavelength from it, radiates within 0.15 % of the closed value.

**Choices**

1. **`reflection` is 1e-6 by default**, not 1e-4: at 69.5° the latter sends back 4 % on any mesh, and with four cells the former is
   never worse.
2. **Declaration:** `{type: matched_layer, regions: around}` under `sources` of the physics, the list of what a physics does in some of
   its regions (`advection` is there too). A new section of the schema for one feature was not worth it.
3. **Direction and thickness are read from the mesh**, and not given: a layer is beyond a face of the box, along the axes, of the other
   regions, and beyond two or three faces it is an edge or a corner. One line covers a layer all around, and the file cannot contradict
   the geometry. The user draws the regions; adding them by itself around a geometry is a later convenience.
4. **Refused:** a layer not all beyond that box (so no guide that leaves at an angle to the axes, for now); layers of different thickness
   beyond one face; a medium that changes along the direction of the layer; a port, a `surface_impedance` or a current on a layer.
   Fewer than two cells across, counted by their longest edge, is a note and not a refusal, because two are already better than the first-order boundary.
5. **Results:** the power each layer takes is `outgoing_power`, integrated as the weak form is, so the powers add up; a layer has no
   `dissipated_power` and gives no heat. The run says that its fields are not physical.

## Note (2026-12-28): cavity modes

Decision 5 stands: a second physics, `cavity_modes`, in a mixed form, through the `eigenfrequency` step and the SLEPc adapter of
ADR 0051, both unchanged. This note adds the measure with a dielectric and the choices that the decision left open.

**Form.** Find $(\mathbf E, p)$ and $\omega^2$ with $\mathbf n \times \mathbf E = 0$ and $p = 0$ on the electric conductors, such that

$$
\int \frac{1}{\mu_0 \mu_r} \nabla \times \mathbf E \cdot \nabla \times \mathbf v
+ \frac{1}{\mu_0} \int \varepsilon_r \left( \nabla p \cdot \mathbf v + \mathbf E \cdot \nabla q \right)
= \omega^2 \int \varepsilon_0 \varepsilon_r \mathbf E \cdot \mathbf v .
$$

$p$ is zero in every mode: with $\mathbf v = \nabla p$ the curls vanish and the right side is zero by the second equation, so
$\int \varepsilon_r |\nabla p|^2 = 0$. It changes no mode and only takes the gradients away. Lagrange elements of the degree of the Nédélec ones, which hold exactly their gradients.

**Measured** by a prototype outside the repository, in a box of 1 × 0.6 × 0.8 m, empty and with $\varepsilon_r$ = 4 in half of its height;
relative errors of $k^2$ over the first ten modes, against closed solutions (a transcendental equation per pair $m, n$ with the
dielectric). Zeros are the gradients among the ten values returned:

| Form | Degree, cells along 1 m | Unknowns | Empty: first, largest | Half filled: first, largest | Zeros |
| --- | --- | --- | --- | --- | --- |
| Standard, default shift | 2, 5 | 2 774 | none found | none found | 10 of 10 |
| Standard, target at 0.9 of the first mode | 2, 5 | 2 774 | not compared | not compared | 7 of 10 |
| Mixed, default shift | 1, 10 | 3 948 + 693 | 1.7e-3, 1.3e-2 | 1.3e-3, 1.7e-2 | 0 |
| Mixed, default shift | 1, 20 | 29 184 + 4 641 | 4.2e-4, 3.2e-3 | 3.1e-4, 4.6e-3 | 0 |
| Mixed, default shift | 2, 5 | 2 774 + 693 | 4.9e-4, 5.5e-3 | 6.7e-4, 9.2e-3 | 0 |
| Mixed, default shift | 2, 10 | 20 168 + 4 641 | 3.1e-5, 4.2e-4 | 4.3e-5, 7.3e-4 | 0 |

The rates between the last two meshes are 2.0 and 1.9 to 2.0 for degree 1, 4.0 and 3.7 for degree 2, with and without the dielectric. The
mixed form costs 16 to 25 % more unknowns and needs neither a guess of the first mode nor a filter; the standard one is of no use
with the adapter as it is.

**Choices**

1. **Conditions:** `perfect_electric_conductor` and `perfect_magnetic_conductor` only, and one on every outer boundary, as in
   `electromagnetic_waves`. Ports, absorbing boundaries, layers and metals with losses make $\omega$ complex and the matrices depend on
   it: a later part, if asked for.
2. **Lossless.** `dielectric_loss` and `electrical_conductivity` of a material are left out, and the validation **warns** instead of refusing, so
   the same materials serve both physics. The quality factor comes later: it needs quantities per mode, which the core does not have.
3. **`normalization: mass`** (the default) means $\int \varepsilon |\mathbf E|^2 = 1$ J, half a joule of energy in the mode. `max` is refused: the unknowns
   of a Nédélec element are not values of the field.
4. **A zero frequency is kept when it is a field.** With $n$ separate conductors in one cavity there are $n - 1$ electrostatic fields, and
   the run returns them first, at 0 Hz. They are not the gradients removed above. Two metal faces held apart by symmetry planes count
   as two conductors; an inner conductor joined to the outer one does not.
5. **Periodic sides** and properties that vary with anything but the coordinates are refused, as for the waves.

## Note (2026-12-28): quality factor of the cavity modes

It replaces choice 2 above, and one part of choice 1: a wall may be a `surface_impedance`. The core now takes quantities per mode
(ADR 0051, note of this date). The modes stay those of the cavity without losses, and the losses are found from them, to first order:

$$
Q = \frac{\omega W}{P}, \qquad W = \frac{1}{2} \int \varepsilon |\mathbf E|^2, \qquad
P = \frac{1}{2} \int (\omega \varepsilon_0 \varepsilon'' + \sigma) |\mathbf E|^2 + \sum_{walls} \frac{R_s}{2} \int |\mathbf H_t|^2, \qquad
\mathbf H = \frac{\nabla \times \mathbf E}{\omega \mu}, \quad R_s = \sqrt{\frac{\omega \mu_w}{2 \sigma_w}} .
$$

1. **A wall with losses** is a `surface_impedance`, as in the waves. In the search for the modes it is a perfect conductor.
2. **Three names:** `quality_factor`; `wall_quality_factor` and `dielectric_quality_factor`, each with one kind of loss, present when that loss
   is. Their inverses add up. Without losses, and at 0 Hz, there is none: it is left out, never infinite.
3. **No more warning for a material with losses**, since they now count.
4. **Validity:** small losses. The wall also stores energy, so the real frequency is lower by about $1 / (2 Q_{wall})$ of itself, which is not in the
   result. The run leaves a note where $Q$ < 100, where that is 0.5 %. It also says when a wall is not a good conductor or has less than three skin
   depths at the frequency of a mode: the validation cannot, as the frequency is not known before.
5. **Modes at the same frequency:** any combination of them is a mode and each has its own $Q$; only the mean of $1 / Q$ over the set is that of the
   cavity. The run leaves a note where two frequencies are within 1e-3 of each other, more than the split that a usable mesh makes.
6. **Not here:** modes with large losses, for which $\omega$ is complex and the matrices depend on it.

**What decides:** the closed $Q$ of TE101 in a copper box within 1 % on a mesh that the run does not call too coarse, in both degrees, and
falling with the mesh; a filled box with $\varepsilon''$ and with $\sigma$, for which $Q = \varepsilon_r / \varepsilon''$ and $\omega \varepsilon / \sigma$ whatever the mode, to rounding.

**Measured, and changed by it.** Box of 1 × 0.6 × 0.8 m, copper at 5.8e7 S/m, exact Q of TE101 59 020. With $\mathbf H_t$ from the curl of the mode
on the wall, degree 2 was 3.3 % off with cells of 0.2 m, which the run does not call too coarse, and 0.99 % with 0.1 m: the curl there loses an
order. It now comes from what the weak form of the mode leaves on the conductors, $\int_\Gamma \mathbf g \cdot \mathbf v = \int \mu^{-1} \nabla \times \mathbf E \cdot
\nabla \times \mathbf v - \omega^2 \int \varepsilon \mathbf E \cdot \mathbf v$, with $|\mathbf g_t| = \omega |\mathbf H_t|$, at the cost of one small solve on the walls per mode:

| Degree, `max_size` | TE101 | Largest of the first three modes |
| --- | --- | --- |
| 1, 0.1 m | 1.9e-2 | 1.9e-2 |
| 1, 0.05 m | 4.7e-3 | 4.7e-3 |
| 2, 0.2 m | 2.4e-3 | 7.4e-3 |
| 2, 0.1 m | 2.4e-4 | 7.0e-4 |

Measured afterwards, both against closed solutions:

- **A curved wall:** copper cylinder of 1 m by 1 m, TM010, degree 2, cells of 0.25 m: 7.5e-3 off with straight cells and 3.2e-4 with
  `geometric_order: 2`.
- **A magnetic material at the wall:** the box with $\varepsilon_r$ = 2 and $\mu_r$ = 3 in one half is 2.7e-3 off with cells of 0.14 m and 1.5e-3
  with 0.05 m. The current jumps on the line where the two materials meet on the wall and the elements keep it continuous there, so the
  error falls only with $h$. With $\mu_r$ = 1 in both halves it is 5.6e-4 and 2.0e-5.

## Note (2026-12-28): properties that depend on the temperature

It replaces the last sentence of choice 6. In microwave heating the losses warm the material and the warm material takes the wave
differently: $\varepsilon'(T)$, $\varepsilon''(T)$, $\sigma(T)$.

1. **No new key and no new loop.** A table or an expression of `relative_permittivity`, `dielectric_loss` or `electrical_conductivity` in a
   field that another physics solves makes the wave read it, as $\sigma(T)$ does for `electric_currents`. With
   `electromagnetic_heating` in the same step the two physics are one coupled group, and the segregated loop of ADR 0018 forms
   the wave again at each sweep, with the last temperature. The heat equation keeps the derivative of its own source, $\partial Q / \partial T$.
2. **Transient steps.** The wave has no time derivative (`quasi_static`): it is solved at every instant, the start included. A microwave
   period is about 1e-10 s, so the wave is always at rest against the temperature. A transient step where no property of the wave reads a
   field solved in that step stays refused: the wave would be the same at every instant, and it belongs in a stationary step before.
3. **What does not change:** a model with constant properties runs the same path as before, bit for bit.
4. **Refused, by the validation:** a property that reads the time, the electric field, a state variable or a global variable;
   a `relative_permeability` that varies with more than the coordinates; a varying property in a matched layer; `cavity_modes` with any of
   them; `coupling_strategy: monolithic` and the Crank–Nicolson scheme, as the core already does for this kind of group.
5. **Refused, by the solver:** a varying property beside a `port`, whose mode is computed once from the material: leave a length of
   guide with a constant one. Which regions a port touches is known only on the mesh.
6. **The cells per wavelength** are told after the solve, at the last temperature, since the wavelength changes with it.
7. **Not here:** thermal runaway past the turning point. The segregated loop finds a stable state, or says that it did not converge.

**What decides:** a slab that absorbs, with the wave and the heat integrated on their own in one dimension; the power absorbed equal to the
heat that leaves; in a transient step, a uniform field whose temperature follows a scalar equation; one and two processes.

Measured afterwards:

- **The slab.** With 1.5 mm cells in a guide 3 mm wide the temperature was wrong by 3.5e-3 at one point. It is the mesh: constant
  properties gave the same 3.4e-3 there on the same mesh, and 3.8e-4, 9e-5 and 6e-6 with 1, 0.7 and 0.5 mm. In a guide 1.5 mm wide the
  errors are 6.4e-4 with 1.5 mm and 2.9e-4 with 1 mm.
- **The sweeps.** That slab takes 35 to a tolerance of 1e-9, against 12 when both the wave and the source of the heat take the last
  temperature. The derivative of the source is the reason: with it, the same loop in one dimension takes 30. Here the source grows
  with the temperature and the field falls, and the heat sees only the first. The solution is the same, and
  `acceleration: anderson` takes 17. The derivative stays: it is what the heat equation has for every other source.
- **Constant properties:** ten models, two of them with a wave, gave the same bits as before in every field, probe and quantity.

## Note (2026-12-28): a model much smaller than the wavelength

"Limits" says that the validation warns. **It is the run that does**, in a note: the validation does not know
the size of a geometry before it is meshed (a CAD file, a formula), nor the longest wavelength in a
material that varies in space.

The limit is measured. With closed fields and the frequency falling, the error of the mesh stays the same and
rounding errors grow as $(\lambda / L)^2$, $L$ being the diagonal of the model: over 19 cases, at most 4e-5 of the
field at $L / \lambda$ = 1e-4, 5e-3 at 1e-5, 4e-2 at 3e-6 and 2 at 1e-6. Until this note the run returned such a
field without a word. It warns under **1e-4**, with the longest wavelength among the regions, in its material, and points
to `omphys-electric`. A model that is all conductor is right far below, and its own wavelength, $2 \pi$ skin depths, tells it apart.
A waveguide does not get there: a port below its cut-off is refused, so the guide is at least half a wavelength wide.

## References

- J.-C. Nédélec, "Mixed finite elements in R³", *Numerische Mathematik* 35, 315–341, 1980.
- F. Kikuchi, "Mixed and penalty formulations for finite element analysis of an eigenvalue problem
  in electromagnetism", *Computer Methods in Applied Mechanics and Engineering* 64, 509–521, 1987.
- J.-P. Bérenger, "A perfectly matched layer for the absorption of electromagnetic waves", *Journal
  of Computational Physics* 114, 185–200, 1994.
- P. Monk, *Finite Element Methods for Maxwell's Equations*, Oxford University Press, 2003.
- J.-M. Jin, *The Finite Element Method in Electromagnetics*, 3rd ed., Wiley, 2014.
- D. M. Pozar, *Microwave Engineering*, 4th ed., Wiley, 2011.
- dolfinx 0.11 demos: [PML](https://docs.fenicsproject.org/dolfinx/v0.11.0/python/demos/demo_pml.html),
  [waveguide modes](https://docs.fenicsproject.org/dolfinx/v0.11.0/python/demos/demo_half-loaded-waveguide.html),
  [interpolation and output](https://docs.fenicsproject.org/dolfinx/v0.11.0/python/demos/demo_interpolation-io.html).
