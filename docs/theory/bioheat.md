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

With an `advection` source (tissue or fluid that moves) the perfusion, the metabolic heat
and the SAR sources are part of the residual that the streamline stabilisation tests
([Heat transfer](heat-transfer.md)), so the convergence orders are kept.

### Perfusion that depends on temperature

Perfusion rises with heating (vasodilation) and falls once the vessels
coagulate. A material may give `blood_perfusion_rate` as a table in
`temperature` (ADR 0015), linear between its points and held at the end values
outside them:

```yaml
materials:
  muscle:
    properties:
      blood_perfusion_rate:
        table:
          temperature: [37 degC, 45 degC, 60 degC]
          value: [4.7e-4 1/s, 1.4e-3 1/s, 1.4e-3 1/s]
```

The exchange is then nonlinear in $T$: it leaves $a$ and $L$ for Newton's
residual,

$$
N(T; v) \mathrel{+}= \int_\Omega \omega_b(T) \rho_b c_b \, (T - T_a) \, v \, dx ,
$$

in stationary and transient steps (the path of a conductivity $k(T)$; regions
with a constant perfusion are in the same term with their value). The
temperature's range against the table is reported in the manifest's warnings
like any other material table. A table in another physics' field is linear in
$T$ and stays in $a$. The damage does not switch the perfusion off yet (ADR 0038,
point 4).

With $\omega_b$ linear in $T$ and no metabolic heat, $h(\theta) = h_0 + h_1\theta$
with $\theta = T - T_a$, and the steady 1D equation
$k\theta'' = h_0\theta + h_1\theta^2$ has, for deep tissue below a surface held at
$\theta_s$, the decaying solution

$$
\theta = \frac{A}{\sinh^2(\kappa (x + x_0))}, \qquad
\kappa = \tfrac{1}{2}\sqrt{h_0/k}, \quad A = \frac{3 h_0}{2 h_1}, \quad
\sinh^2(\kappa x_0) = A / \theta_s ,
$$

and the heat flow out through the surface is
$-\sqrt{k\,(h_0\theta_s^2 + \tfrac{2}{3} h_1 \theta_s^3)}$ (first integral). With no
gradient, $\dot\theta = -(a + b\theta)\theta$ ($a = h_0/(\rho c_p)$,
$b = h_1/(\rho c_p)$) gives
$\theta = a\theta_0 e^{-at} / (a + b\theta_0 (1 - e^{-at}))$.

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
| | the same with an `advection` source | L2 rate P1 2.04, P2 3.11 |
| | the same in a cube, still and moving (31/12/2026) | L2 rate P1 2.09 and 1.94, P2 2.95 and 2.98 |
| | the same in a cylinder, `2d_axisymmetric`, still and moving (31/12/2026) | L2 rate P1 2.10 and 2.07, P2 3.11 and 3.13 |
| `test_bioheat_analytic.py` | decay rates of a perfused bar moving at $v L/\alpha = 8$, 40 P2 cells ([ADR 0051](../adr/0051-eigenvalue-study.md)) | $\lambda_n = h_v/(\rho c_p) + \alpha (n\pi/L)^2 + v^2/(4\alpha)$ to 1e-6 |
| `test_bioheat_analytic.py` | slab 20 mm, surface at 34 °C (P2, 0.5 mm) | max error 1e-9 K; surface heat flow equal to $-k\theta_0 m \tanh(mL)$ to 1e-6 |
| | deep tissue, $mL = 12$ | within 1e-6 K of $\theta_0 e^{-mx}$ over the half next to the surface |
| | convection at the surface | max error 6e-9 K; heat flow $h(T_s - T_\infty)$ to 1e-6 |
| | lumped decay, 1000 s, steps 100/50/25 s | backward Euler order 0.99, Crank-Nicolson 2.00 |
| | long transient | reaches $T_{eq}$ to 1e-9 K |
| | sine decay, Crank-Nicolson, 2 s steps | max error 1.5e-5 K on an amplitude of 2 K |
| `test_bio_muscle_slab_example.py` | `examples/bio/muscle_slab` with library values | closed form to 1e-6 K at 31 points; surface flow 92.63 W/m² |
| `test_bioheat_analytic.py`, `test_bioheat_damage.py` (31/12/2026) | tissue that only the blood cools or warms, adaptive steps, three tolerances | the error of $T$ and that of $\Omega$ follow the tolerance to the power 0.49 and 0.50 (backward Euler; expected 1/2), 0.63 and 0.67 (Crank-Nicolson; expected 2/3) |
| `test_bioheat_damage.py` | Arrhenius damage at constant 50 °C, 600 s (P1, P2 nodal; P1 cellwise; two steps; coupled with `joule_heating`) | $\Omega = A e^{-E_a/RT} t$ = 0.5758 to 1e-11 (relative) |
| | linear ramp 37 → 57 °C over 600 s, steps 60/30/15 s | relative errors 0.157, 0.040, 0.010: order 1.97, 1.99 |
| `test_bioheat_lesion_volume.py` | uniform 52 °C, 600 s, two layers of 10 mm with $A$ and $A/100$ | lesion = the first layer (0.01 m) to 1e-12; second layer 0 cellwise, under one cell nodal; 0 before $\Omega$ reaches 1; also coupled |
| | linear $T$ 40 → 70 °C over 20 mm, held 60 s; $V = L - x^*$ with $T(x^*) = E_a/(R\ln(At))$ | errors at 20/40/80/160 cells: P1 nodal 2.1e-4, 9.2e-6, 9.2e-6, 1.2e-8 m; P2 2.7e-5, then as P1; cellwise 3.3e-4, 1.7e-4, 8.0e-5, 4.5e-5 m (all under half a cell) |
| `test_bioheat_perfusion_table.py` | MMS, 2D, $\omega_b(T)$ a five-point table, Newton | L2 rate P1 2.11, P2 3.09 |
| | deep tissue, $\omega_b$ linear in $T$, surface at 45 °C (P2, 0.25 mm) | max error 1.2e-7 K against the $\sinh^{-2}$ solution; surface flow to 1e-6 (−354.376 W/m²) |
| | lumped cooling from 330 K, $\omega_b$ linear in $T$, 1000 s, steps 100/50/25 s | backward Euler order 0.98, Crank-Nicolson 1.93 |
| `test_bioheat_perfusion_damage.py` (11/12/2026) | insulated slab, uniform source $Q = 10 h_{v,0}$ from the undamaged equilibrium $T_a + 10$ K, `exponential`, 300 s, steps 20/10/5/2.5 s, against the coupled ODE $\rho c_p \dot T = Q - h_{v,0} e^{-\Omega}(T - T_a)$, $\dot\Omega = k(T)$ (RK4, 30 000 steps) | $T$ = 327.4649 K, $\Omega$ = 2.8899; backward Euler order 0.93, 0.97, 0.98 in $T$ and 1.00 in $\Omega$; Crank-Nicolson 1.83, 1.91, 1.95 in $T$ and 1.88, 1.93, 1.96 in $\Omega$ (errors at 2.5 s: 6.4e-4 K, 5.3e-4) |
| | one backward Euler step of 300 s from the equilibrium, $\Omega^* = \Delta t\,k(T_{eq})$ = 1.4042 | perfusion fraction from the step's balance 0.245559177459738 vs $e^{-\Omega^*}$ = 0.245559177459734 |
| | `stasis`, $\Omega_c$ = 1 and `stasis_damage: 2`, steps of 10 s | perfusion stops in the step ending at 220 s and 430 s; then $T$ rises at $Q/(\rho c_p)$, to 1e-8 K; below $\Omega_c$ the equilibrium holds to 1e-9 K |
| `test_bioheat_damage_degree_two.py` (30/12/2026) | slab of 10 mm on four cells of degree 2, damage from 1e-4 to 1e4 | lesion within 0.08 mm of the exact one (before, up to 1.4 mm); temperature with `exponential` feedback within 0.02 K rms of a mesh of 160 cells, 0.03 K with a layer without damage; order 2.95 to 3.11 where the damage is smooth |
| `test_bio_rf_ablation_example.py` (30/12/2026) | `examples/bio/rf_ablation`: liver around a needle, 22 V for 120 s, $\sigma(T)$, damage with `exponential` perfusion | current out of the tip = current into the grounded faces, and `joule_power` = $U I$ = 2.8735 W, both to 1e-6; peak 89.3 °C; lesion 0.676 cm³ |
| [`rf_ablation_reference`](https://github.com/janioanselmo/Omphys/blob/main/benchmarks/validation/rf_ablation_reference/README.md) (30/12/2026, by hand) | the same ablation against NGSolve, P2 refined at the tip, three meshes, Crank-Nicolson and backward Euler | finest mesh: current 7e-6, peak 2.3 mK, lesion 2e-4; the example as it was up to 1.6 (degree 1): +3.6 %, −2.2 K, +9.2 % |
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

**Lesion volume.** At the end of each transient step the manifest records, under
`region_quantities`, the `lesion_volume`

$$
V_{les} = \int_{R} [\Omega \ge 1] \, dx
$$

over each damaged region $R$ and their total (`region: null`), in m³ (m²
per metre of depth on plane 2D models, m in 1D; with $2\pi r$ on axisymmetric
ones), summed over the MPI processes; `omphys run` prints it. The indicator is
integrated with a quadrature rule of degree 8: cellwise it is constant per cell
and the volume is that of the cells reached; nodal, it is the interpolant's, so
the volume converges at order 1 in the mesh size, within half a cell of the
exact one along the lesion boundary (see Verification). At a node between two
tissues with different parameters the larger rate is taken, so the lesion of
the faster tissue may enter the other by less than one cell.

- `damage_field: nodal` (default): $\Omega$ at the nodes of the temperature's
  Lagrange space, from the nodal temperatures (the ODE is pointwise, so no
  projection). A node shared by tissues with different $A$, $E_a$ takes the
  larger rate.
- `damage_field: cellwise`: one value per cell (DG0), from the temperature at the
  cell's midpoint.

A region whose material gives neither property (an electrode) accumulates no
damage, with a note; giving only one of them is an error.

**Damage feeding back into the perfusion (vascular stasis).** Heated vessels
coagulate and blood flow stops inside the lesion, which then loses its
perfusion cooling. The option `perfusion_damage` (it needs
`thermal_damage: arrhenius`; default `none`, the perfusion ignores the damage)
scales the perfusion of every tissue by a factor of the damage,

$$
\omega_b = \omega_{b,0}(T) \, f(\Omega),
$$

with $\omega_{b,0}$ the material's `blood_perfusion_rate` (constant or tabulated
in $T$):

- `exponential`: $f = e^{-\Omega} = 1 - F_d$, the fraction of vessels still
  undamaged when the vascular damage follows the same first-order Arrhenius
  process, $F_d = 1 - e^{-\Omega}$ being the damaged fraction (Pearce 2013). The
  perfusion fades smoothly: 37 % is left at the lesion boundary $\Omega = 1$,
  1 % at $\Omega = 4.6$. **The model to use by default** when feedback is wanted
  (decision note of 11/12/2026 in ADR 0038).
- `stasis`: $f = 1$ while $\Omega < \Omega_c$ and $0$ from it on, $\Omega_c$
  the physics parameter `stasis_damage` (dimensionless, 1 by default): the
  threshold model in which perfusion is assumed absent past the damage
  threshold, used by earlier radiofrequency ablation models and compared with
  other perfusion models by Schutt and Haemmerich (2008), who found that the
  choice of perfusion model changes the computed ablation zone considerably.

```yaml
physics:
  tissue:
    type: bioheat
    options: {thermal_damage: arrhenius, perfusion_damage: exponential}
    # with perfusion_damage: stasis, optionally: parameters: {stasis_damage: 1, ...}
```

Both use the tissue's own damage $\Omega$ (its $A$, $E_a$); a separate
vascular-stasis damage with its own Arrhenius pair (as in the models with
hyperaemia reviewed by Schutt and Haemmerich) is not offered. Regions without
damage parameters keep $f = 1$.

*Time discretisation.* The linear stepper factorises its matrix once, so the
perfusion term moves to Newton's residual (as for $\omega_b(T)$), which is
reassembled at every iteration (ADR 0038, point 4, closed by the note of
11/12/2026). The damage enters explicitly, through the predictor

$$
\Omega^*(t) = \Omega^n + (t - t_n) \, k(T^n),
$$

with $\Omega^n$, $k(T^n)$ and $t_n$ those of the last accepted step. The time
scheme evaluates the residual at both of its levels: at $t_n$ the predictor is
the stored $\Omega^n$, at $t_{n+1}$ the forward Euler value of $\Omega^{n+1}$,
wrong by $O(\Delta t^2)$ per step. Hence the coupling keeps the order of the
scheme: backward Euler 1, Crank-Nicolson 2 (measured, see Verification).
Simply lagging, $f(\Omega^n)$ at both levels, would make an $O(\Delta t)$ error
in the perfusion and drop Crank-Nicolson to order 1. $\Omega$ itself is still
advanced after the step by the trapezoid above; the Jacobian has no damage
term (so the jump of `stasis` does not trouble Newton), and a rejected adaptive
attempt leaves $\Omega^n$, $k(T^n)$ and $t_n$ untouched. With `stasis`, the
perfusion stops in the step at whose end the predicted damage reaches
$\Omega_c$. A stationary step has no damage history: there $f = f(0) = 1$.

*Between the nodes.* $\Omega$ is integrated at the nodes, and it changes by many orders of magnitude
within a few cells: $\ln k$ follows $-E_a/(RT)$, hundreds of units. A quadratic interpolant of
such nodal values is negative in a coarse cell, and $e^{-\Omega}$ is then above 1, without a limit: a false,
strong cooling. So with elements of degree 2 or more the forms and the lesion volume interpolate
the logarithm of the nodal values, of the damage and of its rate:

$$
\Omega(x) = \exp\Bigl(\sum_i \varphi_i(x) \ln \Omega_i\Bigr) > 0 .
$$

It has the same nodal values, is positive everywhere, and is accurate where $\Omega$ is steep, because
$\ln \Omega$ is about as smooth as $T$; where $\Omega$ is smooth it keeps the order of the elements. Regions
without damage parameters take nothing from the nodes they share. Degree 1 stays between its nodal values and
is interpolated as it is. **Versions 1.0.0 to 1.5.0** interpolated $\Omega$ itself in every degree: their
results with `perfusion_damage` and degree 2 or more can be wrong on a coarse mesh, with no warning
(measured with 1.0.0 and 1.5.0 in the example `rf_ablation` with degree 2 on its 1 mm mesh: peak 5 K too low, lesion 12 %
too small), and so is their lesion volume. Degree 1, the default, is not affected.

With `mesh.adaptive` the estimated error is that of the temperature; the one carried by the
accumulated damage is not in it (ADR 0071). The rate of the damage is so steep in the temperature
that the lesion needs a smaller target than the temperature does: in the case measured, a relative
error of 0.04 in the energy norm left 3 to 5 % in the area of the lesion.

**Damage parameters in the tissue library.** Four tissues carry $A$ and $E_a$,
each with its source and the paper it was read in (`docs/reference/materials.md`).
The critical temperature $T_{crit} = E_a / (R \ln A)$, where the rate is 1/s,
is the one Pearce's survey (2015, Table 2) prints next to each pair; a unit
test recomputes it from the library, which guards both numbers against a slip:

| Material | $A$ (1/s) | $E_a$ (J/mol) | $T_{crit}$ | Source and end point |
| --- | --- | --- | --- | --- |
| `bio/skin` | 3.1 × 10⁹⁸ | 6.27 × 10⁵ | 59.4 °C | Henriques (1947), pig skin, transepidermal necrosis; read in Ye and De (2017), Table 8 |
| `bio/liver` | 7.39 × 10³⁹ | 2.577 × 10⁵ | 64.5 °C | Kim, Jacques et al. (1996); read in Chang and Nguyen (2004), who used it for RF ablation |
| `bio/muscle` | 2.9 × 10³⁷ | 2.4 × 10⁵ | 61.5 °C | Gaylor (1989), skeletal muscle, cell membrane rupture; read in Pearce (2015) |
| `bio/blood` | 6.8 × 10³⁶ | 2.49 × 10⁵ | 80.0 °C | Moussa, Tell and Cravalho (1979), human erythrocytes, 44–60 °C; read in Pearce (2015) |

No pair measured on adipose tissue was found, so `bio/fat` has none: give it in
the model, with its source. The primary sources of skin, muscle and blood are
not online; the files say what each reading rests on. Two open points wait for
the author: Pearce lists Henriques' $E_a$ as 6.28 × 10⁵ J/mol (the 10³ J/mol
changes the rate by about 1.4 near 60 °C), and recommends the refit of Diller
and Klutke (1993), $A$ = 1.3 × 10⁹⁵ 1/s, $E_a$ = 6.04 × 10⁵ J/mol, which matches
Henriques' own data better. With a library tissue nothing else is needed:

```yaml
materials:
  liver: {library: bio/liver, regions: liver}   # perfusion, metabolic heat, A, E_a
physics:
  tissue:
    type: bioheat
    regions: [liver]
    options: {thermal_damage: arrhenius}
```

The pairs are empirical fits to a limited temperature range that the sources
mostly do not state; the library writes 37–100 °C as an assumption, except for
blood, whose experiment covered 44–60 °C. Liver's pair already
accumulates $\Omega = 1$ in about an hour at 37 °C (about 60 s at 50 °C), so
start the damage only where tissue is heated, or compare lesions at the same
time; skin's needs about five months at 37 °C and 12 minutes at 50 °C.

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
  (ADR 0025), nor when a heated region has no constant `density`: the equation does not
  need one, so the run goes on, with a note that names the region. Microwave heating, where the quasi-static approximation fails,
  needs an electromagnetic-waves module (out of scope, ADR 0032).

**Conductivity that depends on temperature, $\sigma(T)$.** The tissue
conducts better as it heats, and most RF ablation models take it as a line,
$\sigma(T) = \sigma_0 [1 + \alpha (T - T_0)]$ with $\alpha$ = 2 %/°C (Berjano
2006, measured below 42 °C), until water boils near 100 °C. A material property
that depends on the temperature is a table, linearly interpolated, so the line
is a two-point table, exact between its points and constant outside them; the
`joule_heating` coupling reads it at every iteration of the fixed point
(verified by the energy balance of `test_joule_energy.py` in
`omphys-multiphysics`). `omphys_bio.domain.conductivity.linear_in_temperature`
builds the same table from $\sigma_0$, $\alpha$, $T_0$ and the last
temperature, in any units, for any property linear in the temperature:

```yaml
electrical_conductivity:      # 0.134 S/m at 37 degC, +2 %/K, up to 100 degC
  table:
    temperature: [37 degC, 100 degC]
    value: [0.134 S/m, 0.30284 S/m]
```

The library's conductivities are Gabriel's values below 100 Hz; at the RF of
ablation (about 500 kHz) the tissue conducts differently, so an ablation model
gives its own $\sigma(T)$, with its source, as the example
`examples/bio/rf_ablation` does. The drop of $\sigma$ when the tissue dries
and vaporizes above 100 °C (Haemmerich, reviewed by Berjano 2006) is not
modelled: keep the tissue below 100 °C, or extend the table with its source.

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
- F. C. Henriques, A. R. Moritz, "Studies of thermal injury. I. The conduction
  of heat to and through skin and the temperatures attained therein", *Am. J.
  Pathol.* 23(4):531–549, 1947.
- J. A. Pearce, "Comparative analysis of mathematical models of cell death and
  thermal damage processes", *Int. J. Hyperthermia* 29(4):262–280, 2013.
  <https://doi.org/10.3109/02656736.2013.786140>
- D. J. Schutt, D. Haemmerich, "Effects of variation in perfusion rates and of
  perfusion models in computational models of radio frequency tumor ablation",
  *Med. Phys.* 35(8):3462–3470, 2008. <https://doi.org/10.1118/1.2948388>
- J. A. Pearce, "Including Prediction of Irreversible Thermal Alterations in
  Numerical Model Work", workshop notes, 37th IEEE EMBS Conference, Milan, 2015,
  Table 2. <https://www.embs.org/wp-content/uploads/2016/08/ws2015_5_Pearce_notes.pdf>
- I. A. Chang, U. D. Nguyen, "Thermal modeling of lesion growth with
  radiofrequency ablation devices", *BioMed. Eng. OnLine* 3:27, 2004.
  <https://doi.org/10.1186/1475-925X-3-27>
- E. J. Berjano, "Theoretical modeling for radiofrequency ablation:
  state-of-the-art and challenges for the future", *BioMed. Eng. OnLine* 5:24,
  2006. <https://doi.org/10.1186/1475-925X-5-24>
