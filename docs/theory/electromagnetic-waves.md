# Electromagnetic waves

Module `omphys-rf`, physics type `electromagnetic_waves` (ADR 0072): the electric field of a
source at one frequency, in three dimensions. The module is in development: it is in the
repository and in no release yet. This page follows the code:

- declarative interface: `modules/rf/src/omphys_rf/domain/electromagnetic_waves.py`;
- weak form (FEniCSx): `modules/rf/src/omphys_rf/infrastructure/fenicsx/formulation.py`;
- real and imaginary parts as two real fields:
  `core/src/omphys/infrastructure/fenicsx/complex_forms.py` and `symmetric.py`.

## Strong form

Every field varies in time as $e^{+j\omega t}$, $\omega = 2 \pi f$, and is given by its complex
**peak** value: $\mathbf{E}(t) = \mathrm{Re}(\mathbf{E}\, e^{j \omega t})
= \mathbf{E}_r \cos \omega t - \mathbf{E}_i \sin \omega t$. With $k_0 = \omega / c$,

$$
\nabla \times \left( \mu_r^{-1} \nabla \times \mathbf{E} \right)
- k_0^2 \left( \varepsilon' - j \varepsilon'' - \frac{j \sigma}{\omega \varepsilon_0} \right)
  \mathbf{E} = -j \omega \mu_0 \mathbf{J} .
$$

| Symbol | Meaning | SI unit | Model file name |
| --- | --- | --- | --- |
| $\mathbf{E}_r$, $\mathbf{E}_i$ | real and imaginary parts of the electric field | V/m | fields `electric_field_real`, `electric_field_imag` |
| $f$ | frequency | Hz | `frequency` (parameter of the physics, required, $> 0$) |
| $\varepsilon'$ | relative permittivity | 1 | `relative_permittivity` (material, $> 0$) |
| $\varepsilon''$ | dielectric loss | 1 | `dielectric_loss` (material, optional, 0) |
| $\sigma$ | conductivity | S/m | `electrical_conductivity` (material, optional, 0) |
| $\mu_r$ | relative permeability, real | 1 | `relative_permeability` (material, optional, 1) |
| $\mathbf{J}$ | impressed current density, peak value | A/m² | source `current_density` (`current_density_real_x`, ..., `current_density_imag_z`) |

The properties may vary in space, not with the time or a field. If a table of $\varepsilon''$ already
includes the conduction, as most measured ones do, leave $\sigma$ out: the two add up.

The run also writes `electric_field_norm`, $\sqrt{|\mathbf{E}_r|^2 + |\mathbf{E}_i|^2}$ (V/m): $\sqrt 2$
times the effective value of the field. It is the peak in time only where $\mathbf{E}_r$ and
$\mathbf{E}_i$ are parallel; elsewhere the field turns along an ellipse and its peak is lower.

## Boundary conditions

| Type | Condition | Use |
| --- | --- | --- |
| `perfect_electric_conductor` | $\mathbf{n} \times \mathbf{E} = 0$ | metal without losses; symmetry plane that the field crosses at a right angle |
| `perfect_magnetic_conductor` | $\mathbf{n} \times \mathbf{H} = 0$ | symmetry plane that the field is parallel to |

The magnetic conductor is the natural condition of the weak form, so a boundary left without a
condition would be one without the model saying so. **Every outer boundary needs a condition:**
`omphys validate` refuses the model and names the boundaries without one. For a physics on part of
the regions, the interfaces with the other regions are outer boundaries. The run also refuses outer
faces that no boundary or interface of the model names.

## Weak form

Find $\mathbf{E}$, with $\mathbf{n} \times \mathbf{E} = 0$ on the electric conductors, such that for
every $\mathbf{v}$ of the same space

$$
\int_\Omega \mu_r^{-1} \nabla \times \mathbf{E} \cdot \nabla \times \mathbf{v} \, dx
- k_0^2 \int_\Omega \varepsilon' \mathbf{E} \cdot \mathbf{v} \, dx
+ j \int_\Omega \left( k_0^2 \varepsilon'' + \omega \mu_0 \sigma \right)
  \mathbf{E} \cdot \mathbf{v} \, dx
= -j \omega \mu_0 \int_\Omega \mathbf{J} \cdot \mathbf{v} \, dx .
$$

The elements are Nédélec's of the first kind, of degree 2 (the default) or 1. They keep the tangential
field continuous and let the normal one jump, as it does between two permittivities. Continuous
elements would not, and give wrong solutions at sharp edges. The results hold each part as
discontinuous Lagrange elements, for viewers and probes.

No factor is conjugated, so the matrix is symmetric. It is solved in real numbers,

$$
\begin{bmatrix} A_r & -A_i \\ -A_i & -A_r \end{bmatrix}
\begin{bmatrix} \mathbf{E}_r \\ \mathbf{E}_i \end{bmatrix}
= \begin{bmatrix} b_r \\ -b_i \end{bmatrix} ,
$$

by a direct $LDL^T$ factorisation (MUMPS). Without losses the two parts do not depend on each other.

## Limits

- 3D, one frequency, stationary steps, direct solver. A frequency response is a
  [sweep](../how-to/run-a-parameter-sweep.md) of `frequency`.
- **Without losses the problem has no solution at the resonances** of a closed cavity, and near one the
  field is very large and very sensitive to the mesh. Give the materials their losses.
- The mesh must resolve the wavelength **in the material**, $\lambda = c / (f \sqrt{\varepsilon' \mu_r})$.
  In a rectangular guide, five degree-2 cells per wavelength gave an error of 1.5e-3 in the reflection,
  and seven and a half gave 3e-4 (ADR 0072, prototype). Nothing warns of a mesh too coarse yet.
- In a good conductor the field decays in the skin depth $\sqrt{2 / (\omega \mu \sigma)}$, 1.3 µm for
  copper at 2.45 GHz: leave metals out of the regions and use `perfect_electric_conductor`.
- At low frequency, when the model is much smaller than the wavelength, the matrix becomes
  ill-conditioned: use the physics of `omphys-electric`.
- Not yet: ports and S-parameters, absorbing and impedance boundaries, matched layers, losses as a heat
  source, cavity modes, periodic sides, anisotropic materials.

## Verification

Run by the test suite on one and two processes (`modules/rf/tests/integration`), through the
formulation or `omphys run`:

| Case | Result |
| --- | --- |
| Manufactured solution in a cube, every property varying in space, one magnetic conductor; rates of $\mathbf{E}$ and of $\nabla \times \mathbf{E}$ in $L^2$ | degree 1: 1.05 and 1.09; degree 2: 2.17 and 2.23 |
| Closed box with $J_x = J_0 \sin(\pi y / b) \sin(\pi z / d)$, off resonance, with and without losses: $E_x = -j \omega \mu_0 J_x / (k_m^2 - k_0^2 \varepsilon_c)$, $k_m^2 = (\pi/b)^2 + (\pi/d)^2$ | within 1.1 % of the amplitude at two probes, on 394 cells |
| Plane wave between plates, from a current in air into a lossy magnetic block | within 0.5 % of the largest value at nine probes |
