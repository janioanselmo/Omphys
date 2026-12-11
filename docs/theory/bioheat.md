# Bioheat transfer (Pennes)

Module `omphys-bio`, physics type `bioheat` (ADR 0032). This page states the
equation the module solves, how it reuses the heat transfer formulation, what has
been done to verify it, and where the tissue values come from. Everything here
follows the code:

- declarative interface: `modules/bio/src/omphys_bio/domain/bioheat.py`;
- weak form (FEniCSx): `modules/bio/src/omphys_bio/infrastructure/fenicsx/formulation.py`,
  a subclass of the heat formulation (`omphys_heat.infrastructure.fenicsx`);
- tissues: `data/materials/bio/` (liver, muscle, fat, skin, blood).

## Strong form

Pennes' bioheat equation (Pennes 1948) is the heat equation with a volumetric
exchange with arterial blood and a metabolic source:

$$
\rho c_p \frac{\partial T}{\partial t} - \nabla \cdot (k \nabla T)
= \omega_b \rho_b c_b (T_a - T) + Q_{met} + Q
\quad \text{in } \Omega .
$$

| Symbol | Meaning | SI unit | Model file name |
| --- | --- | --- | --- |
| $T$ | tissue temperature (the unknown) | K | `temperature` (field variable) |
| $k$, $\rho$, $c_p$ | conductivity, density, heat capacity of the tissue | W/(m·K), kg/m³, J/(kg·K) | material properties, as in `heat_transfer` |
| $\omega_b$ | blood perfusion rate: volume of blood per volume of tissue per second | 1/s | `blood_perfusion_rate` (material property, required, $\ge 0$) |
| $Q_{met}$ | metabolic heat per unit volume | W/m³ | `metabolic_heat` (material property, optional, 0 if absent) |
| $\rho_b$, $c_b$ | density and heat capacity of blood | kg/m³, J/(kg·K) | `blood_density`, `blood_heat_capacity` (physics parameters, required) |
| $T_a$ | arterial blood temperature | K | `arterial_temperature` (physics parameter, required; may vary in space and time) |
| $Q$ | any other source (heater, Joule, SAR) | W/m³ | source `heat_source`, or a coupling |

Everything else (boundary conditions, sources, element degrees, plane and
axisymmetric spaces, transient schemes, contact resistances, radiation) is
`heat_transfer`'s: see [Heat transfer](heat-transfer.md). Perfusion and
metabolism differ from tissue to tissue, so they are material properties (a
tissue file carries them); the blood properties are the same everywhere, so
they are written once under the physics' `parameters` block (ADR 0027 section
2). No default blood value is built in: the model gives them, with their source
(`bio/blood`, for example).

```yaml
physics:
  tissue:
    type: bioheat
    parameters:
      blood_density: 1060 kg/m^3        # bio/blood
      blood_heat_capacity: 3617 J/(kg*K)
      arterial_temperature: 37 degC
```

The perfusion term is linear in $T$: a volumetric exchange $h_v (T - T_a)$ with
$h_v = \omega_b \rho_b c_b$ (W/(m³·K)). It makes the steady operator coercive
even without a fixed temperature, and introduces the length $1/m$,
$m = \sqrt{h_v / k}$: 16.5 mm for resting muscle, about 5 mm for liver. The mesh
must resolve it next to heated or cooled surfaces.

## Weak form

For every test function $v$ vanishing where the temperature is fixed, the heat
transfer forms (conduction, convection, flux, sources; see the heat page) gain

$$
a(T, v) \mathrel{+}= \int_\Omega h_v \, T v \, dx, \qquad
L(v) \mathrel{+}= \int_\Omega (h_v T_a + Q_{met}) \, v \, dx,
$$

with $\omega_b$ and $Q_{met}$ cell-wise constants of each region's material and
$\rho_b$, $c_b$, $T_a$ from the physics parameters. A transient step adds the
heat formulation's storage $\rho c_p \partial_t T$ and its θ scheme. Because the
perfusion term is part of $a$, the consistent heat flow through each boundary
(`heat_flow`, from the residual) accounts for it: boundary flows, storage,
perfusion and sources balance to round-off.

In this first piece the perfusion is constant per material; a perfusion that
depends on temperature, thermal damage (Arrhenius) and the SAR/Joule source are
the next steps of ADR 0032.

## Closed forms

With $T_{eq} = T_a + Q_{met}/h_v$ and constant coefficients, $\theta = T - T_{eq}$
satisfies, in steady 1D, $\theta'' = m^2 \theta$, so
$\theta = A \cosh(m x) + B \sinh(m x)$. For a slab $0 \le x \le L$ insulated at
$x = L$:

- surface held at $T_s$: $\theta = \theta_0 \cosh(m(L - x)) / \cosh(mL)$, and the
  heat flow out through the surface $-k \theta_0 m \tanh(mL)$ (W/m²);
- deep tissue ($mL \gg 1$): $\theta = \theta_0 e^{-m x}$;
- convection ($h$, $T_\infty$) at the surface:
  $\theta = A \cosh(m(L - x))$, $A = h\,\theta_\infty / (h \cosh(mL) + k m \sinh(mL))$.

In time, $T - T_{eq} = e^{-\beta t} w$ with $\beta = h_v / (\rho c_p)$ turns Pennes
into the plain heat equation in $w$: with no gradient,
$T = T_{eq} + (T_0 - T_{eq}) e^{-\beta t}$; with the faces held at $T_{eq}$, a sine
profile decays as $e^{-(\beta + \alpha \pi^2 / L^2) t}$, $\alpha = k / (\rho c_p)$.

## Verification

Integration tests in `modules/bio/tests/integration/`, each run serially and with
`mpirun -n 2` (numbers measured on 10/12/2026):

| Test | Case | Result |
| --- | --- | --- |
| `test_bioheat_mms.py` | MMS, 2D square, perfusion, metabolism, Dirichlet and convection | L2 rate P1 2.10, P2 3.10 (expected 2 and 3) |
| `test_bioheat_analytic.py` | slab 20 mm, surface at 34 °C (P2, 0.5 mm) | max error 1e-9 K; surface heat flow equal to $-k\theta_0 m \tanh(mL)$ to 1e-6 |
| | deep tissue, $mL = 12$ | within 1e-6 K of $\theta_0 e^{-mx}$ over the half next to the surface |
| | convection at the surface | max error 6e-9 K; heat flow $h(T_s - T_\infty)$ to 1e-6 |
| | lumped decay, 1000 s, steps 100/50/25 s | backward Euler order 0.99, Crank-Nicolson 2.00 |
| | long transient | reaches $T_{eq}$ to 1e-9 K |
| | sine decay, Crank-Nicolson, 2 s steps | max error 1.5e-5 K on an amplitude of 2 K |
| `test_bio_muscle_slab_example.py` | `examples/bio/muscle_slab` with library values | closed form to 1e-6 K at 31 points; surface flow 92.63 W/m² |
| `test_bioheat_damage.py` | Arrhenius damage at constant 50 °C, 600 s (P1, P2 nodal; P1 cellwise; two steps; coupled with `joule_heating`) | $\Omega = A e^{-E_a/RT} t$ = 0.5758 to 1e-11 (relative) |
| | linear ramp 37 → 57 °C over 600 s, steps 60/30/15 s | relative errors 0.157, 0.040, 0.010: order 1.97, 1.99 |
| `test_bioheat_sar.py` | uniform SAR 4 W/kg, slab 20 mm, surface at 34 °C (P2) | max error 1.8e-9 K against the closed form with $T_{eq} = T_a + (Q_{met} + \rho\,SAR)/h_v$ |
| | SAR in $x$ and in $T$ against `heat_source` with $\rho\,SAR$ | identical temperatures (difference 0 K) |
| | Joule heating, 10 V over 20 mm, $\sigma$ = 0.2 S/m | derived SAR = $\sigma (V_0/L)^2/\rho$ = 45.8716 W/kg to 1e-9; $\int \rho\,SAR$ = `joule_power` |

## Thermal damage (Arrhenius)

With `options: {thermal_damage: arrhenius}` a transient step also accumulates
the damage integral of Henriques and Moritz (1947), reviewed by Pearce (2013),

$$
\Omega(\mathbf{x}, t) = \Omega(\mathbf{x}, t_0)
  + \int_{t_0}^{t} A \, e^{-E_a / (R \, T(\mathbf{x}, \tau))} \, d\tau ,
$$

with the material properties `damage_frequency_factor` $A$ (1/s) and
`damage_activation_energy` $E_a$ (J/mol) of each tissue and $R$ = 8.314462618
J/(mol·K). $\Omega = 1$ (63 % of the cells damaged) is the usual lesion boundary.
$\Omega$ is a state variable (ADR 0038): after every accepted time step,

$$
\Omega^{n+1} = \Omega^n + \tfrac{\Delta t}{2}\,\bigl(k(T^n) + k(T^{n+1})\bigr),
\qquad k(T) = A e^{-E_a/(RT)},
$$

exact for a constant temperature and of order 2 in $\Delta t$ otherwise (the
temperature's own time error adds to it). It is written as the field
`thermal_damage` (dimensionless) at the output instants, its range is in the
run manifest, and a later transient step continues from it.

- `damage_field: nodal` (default): $\Omega$ at the nodes of the temperature's
  Lagrange space, from the nodal temperatures (the ODE is pointwise, so no
  projection). A node shared by tissues with different $A$, $E_a$ takes the
  larger rate.
- `damage_field: cellwise`: one value per cell (DG0), from the temperature at the
  cell's midpoint.

A region whose material gives neither property (an electrode) accumulates no
damage, with a note; giving only one of them is an error. The damage does not
feed back into the perfusion yet (ADR 0038, point 4), and the tissue library
does not carry $A$ and $E_a$ yet: give them in the model, with their source.

## Specific absorption rate (SAR)

- **Source** `specific_absorption_rate` (W/kg): a heat source given per unit
  mass, as dosimetry gives it; the formulation adds $Q = \rho\,SAR$ with the
  `density` of each region's material (constant). The SAR may vary in space,
  time and fields; one that reads the temperature goes to Newton's residual.
- **Output** `specific_absorption_rate` (W/kg): with a `joule_heating` coupling
  into the `bioheat` physics (radiofrequency ablation in the quasi-static
  approximation, the usual model reviewed by Berjano 2006),
  $SAR = \sigma |\nabla V|^2 / \rho$ over the coupling's regions (zero
  elsewhere), written next to the temperature in discontinuous Lagrange
  elements of degree $2(p_V - 1)$, exact cell by cell for a conductivity
  constant in each cell. Not written when the potential lives on another mesh
  (ADR 0025). Microwave heating, where the quasi-static approximation fails,
  needs an electromagnetic-waves module (out of scope, ADR 0032).

**Closed forms used in the damage tests.** At constant $T$: $\Omega = A e^{-c/T} t$,
$c = E_a/R$. For a ramp $T = T_0 + b t$:
$\Omega = (A/b)\,[F(T_1) - F(T_0)]$, $F(T) = T e^{-c/T} - c\,E_1(c/T)$, and for
$x = c/T$ of a few hundred (tissue damage) the asymptotic series of the
exponential integral gives $F(T) = T e^{-x} \sum_{n \ge 1} (-1)^{n+1} n!/x^n$.

## Tissue values

`data/materials/bio/` holds liver, muscle, fat, skin and blood, one file each,
every value with its unit, validity range and source (ADR 0032, answers 3 and 4):

- each value cites the **primary source** when it could be read online
  (ICRU Report 44 densities through NIST's table, Holmes' compilation of thermal
  conductivity and perfusion with the original study it names, Gabriel 1996 for
  the conductivity below 100 Hz); otherwise the **IT'IS database V5.0** is cited
  as the compilation, and the file says which primary sources it lists could not
  be read;
- perfusion is stored in 1/s, converted from the per-mass value of the source
  with the density of the same file; the conversion is written at the top of the
  file. Metabolic heat is stored in W/m³ in the same way;
- the values hold at body temperature (37 °C), the validity range the core
  warns outside of. Skin perfusion varies with thermoregulation by an order of
  magnitude: give your own value for such studies.

See [Material library](../reference/materials.md) for the values.

## References

- H. H. Pennes, "Analysis of tissue and arterial blood temperatures in the
  resting human forearm", *J. Appl. Physiol.* 1(2):93–122, 1948.
  <https://doi.org/10.1152/jappl.1948.1.2.93>
- K. R. Holmes, "Thermal Properties", appendices A and B (thermal conductivity,
  blood perfusion). <https://users.ece.utexas.edu/~valvano/research/Thermal.pdf>
- C. Gabriel, *Compilation of the Dielectric Properties of Body Tissues at RF
  and Microwave Frequencies*, report AL/OE-TR-1996-0037, 1996.
- P. A. Hasgall et al., IT'IS Database for thermal and electromagnetic
  parameters of biological tissues, V5.0, 2025. <https://doi.org/10.13099/VIP21000-05-0>
- COMSOL Multiphysics 6.4, *Heat Transfer Module User's Guide*, "Theory for
  Bioheat Transfer".
- F. C. Henriques, A. R. Moritz, "Studies of thermal injury. I. The conduction
  of heat to and through skin and the temperatures attained therein", *Am. J.
  Pathol.* 23(4):531–549, 1947.
- J. A. Pearce, "Comparative analysis of mathematical models of cell death and
  thermal damage processes", *Int. J. Hyperthermia* 29(4):262–280, 2013.
  <https://doi.org/10.3109/02656736.2013.786140>
- E. J. Berjano, "Theoretical modeling for radiofrequency ablation:
  state-of-the-art and challenges for the future", *BioMed. Eng. OnLine* 5:24,
  2006. <https://doi.org/10.1186/1475-925X-5-24>
