# Reaction kinetics

Module `omphys-chemistry` (kind `COUPLING`). It solves no equation of its own: it adds the
reactions of a mechanism to [species transport](species-transport.md) and
[heat transfer](heat-transfer.md), in closed form, through the coupling `reactions` or as sources that
its command writes into the model file. Decision record:
[ADR 0064](../adr/0064-reaction-mechanisms-from-cantera.md); how to use it:
[Use a reaction mechanism](../how-to/use-a-reaction-mechanism.md). Code:

- the mechanism and its checks: `modules/chemistry/src/omphys_chemistry/domain/mechanism.py`;
- the rates as expressions: `modules/chemistry/src/omphys_chemistry/domain/rates.py`;
- the coupling and its checks: `modules/chemistry/src/omphys_chemistry/domain/reactions.py`; its
  weak forms: `modules/chemistry/src/omphys_chemistry/infrastructure/fenicsx/reactions.py`.

## Equations

Each species $i$, diluted, with concentration $c_i$, and the temperature $T$ follow

$$
\frac{\partial c_i}{\partial t} + \nabla \cdot (-D_i \nabla c_i + \mathbf{u} c_i) = \omega_i,
\qquad
\rho c_p \frac{\partial T}{\partial t} - \nabla \cdot (k_T \nabla T) = q .
$$

For the reactions $j$, with stoichiometric coefficients $\nu'_{ij}$ (reactants) and $\nu''_{ij}$
(products),

$$
r_j = k_j(T) \Big[ \prod_i (c_i^+)^{\nu'_{ij}} - \frac{1}{K_j(T)} \prod_i (c_i^+)^{\nu''_{ij}} \Big],
\qquad
\omega_i = \sum_j (\nu''_{ij} - \nu'_{ij}) \, r_j ,
\qquad
q = -\sum_j \Delta h_j(T) \, r_j ,
$$

the second term of $r_j$ only in reversible reactions.

| Symbol | Meaning | SI unit |
| --- | --- | --- |
| $c_i$; $c_i^+$ | concentration; the same where it is not negative, 0 elsewhere | mol/m³ |
| $\omega_i$ | net production of species $i$ (`production_rate` of `species_source`) | mol/(m³·s) |
| $q$ | heat released (`power_density` of `heat_source`), positive if exothermic | W/m³ |
| $k_j = A T^b e^{-E/RT}$ | rate constant; $T$ in kelvin | (m³/mol)$^{n-1}$/s for order $n$ |
| $K_j$ | equilibrium constant in concentrations | (mol/m³)$^{\Delta n_j}$ |
| $\Delta h_j = \sum_i (\nu''_{ij} - \nu'_{ij}) h_i$ | enthalpy of reaction | J/mol |

The equilibrium constant follows from the thermodynamic data of the species,

$$
K_j = \exp\!\left(-\frac{\Delta h_j - T \Delta s_j}{R T}\right)
\left(\frac{p^\circ}{R T}\right)^{\Delta n_j}, \qquad
\Delta n_j = \sum_i (\nu''_{ij} - \nu'_{ij}),
$$

with $h_i(T)$ and $s_i(T)$ from NASA polynomials of seven coefficients (a constant heat capacity is
one of them) and $p^\circ$ the standard pressure of the file. This is the constant of ideal gases.
With $\Delta n_j = 0$ the pressure has no part in it.

Two details of the expressions:

- $c^+$ keeps a small negative concentration, an error of the discretisation, from reacting, and its
  derivative at zero is that of a positive concentration. Every order that sets a rate is at least
  1, so that derivative is finite.
- $T$ enters as $\max(T, 100\ \mathrm{K})$. The solver measures the residual of each equation
  against its value for fields that are zero everywhere, where $e^{-E/RT}$ and $1/K_j$ have none.
  Without a finite value the scale would be the residual at the start of each step, which vanishes
  as the system comes to rest: with the default settings a closed box then failed at the time where
  its reactions had almost stopped, and with the limit it runs on.

## Weak form and reported quantities

With a test function $v_i$ for each species and $v$ for the temperature, the coupling adds to the
residuals, over its regions $\Omega_c$,

$$
-\int_{\Omega_c} \sum_j (\nu''_{ij} - \nu'_{ij}) \, r_j \, v_i \, dx
\qquad\text{and}\qquad
+\int_{\Omega_c} \sum_j \Delta h_j(T) \, r_j \, v \, dx ,
$$

the second one with the role `heat`. The $r_j$ are the same in every equation, and the terms are those
of the sources the command writes. After the solve it reports, for each region,

$$
R_j = \int r_j \, dx \quad (\texttt{reaction\_rate\_j}), \qquad
Q = -\int \sum_j \Delta h_j(T) \, r_j \, dx \quad (\texttt{reaction\_heat}),
$$

in mol/s and W; per metre of depth in `2d` and per square metre in `1d`. With backward Euler and
$\Delta t$ the step, the amount of a species in a closed box changes in each step by
$\Delta t \sum_j (\nu''_{ij} - \nu'_{ij}) R_j$, with $R_j$ at its end.

## What is conserved

Each reaction conserves every element, checked when the mechanism is read (relative imbalance of at
most $10^{-4}$, Cantera's own limit). If $a_{ei}$ is the number of atoms of $e$ in $i$, then
$\sum_i a_{ei} \, \omega_i = 0$ at every point. Every $\omega_i$ is integrated with the same rates,
so in a closed box $\sum_i a_{ei} \int c_i$ is constant to the tolerance of the solver, whatever the
mesh and the step. In the same way, with constant $\Delta h_j$ and $\rho c_p$, the heat stored is
minus the enthalpies of reaction times the extents.

At a steady state, with one reaction and constant $D_i$, $k_T$ and $\Delta h$, the fluxes are the
same reaction rate integrated. In a slab with values fixed on one face and the other closed,

$$
D_A (c_{A0} - c_A) = D_B (c_B - c_{B0}) = \frac{k_T (T - T_0)}{-\Delta h}
\qquad (A \rightleftharpoons B),
$$

at every point and for any kinetics. For a catalyst pellet this bound on the temperature is due to
Prater (1958).

## Solution

The sources enter the residuals as they are, and Newton's method takes its Jacobian from UFL: with
`coupling_strategy: monolithic` every $\partial \omega_i / \partial c_j$ and
$\partial \omega_i / \partial T$ is in it, exact. Mechanisms with fast and slow reactions are stiff:
use `monolithic` and backward Euler, which damps the fast ones. Crank-Nicolson has order 2, but only
resolves what the step resolves.

The Jacobian has one block for each pair of species that share a reaction, and each block is a form
to compile in the first run, those of one equation together.

**Cost by number of species.** Measured on 2026-12-25 with `modules/chemistry/benchmarks/cost_by_species.py`
(4-core notebook with other work running, so the times are indicative): a square with 1934 vertices,
P1, three backward Euler steps, constant temperature, direct solver. *Network* is the Arrhenius
reactions without a third body of GRI-Mech 3.0 among its first species; almost every species reads
many others. In *chain*, S₁ ⇌ S₂ ⇌ …, each reads its neighbours only, and equal forms are compiled
once. The first run has an empty cache of compiled forms, the second a full one.

| Mechanism | Species, reactions | Strategy | Compiled objects | First run | Second run | Memory |
| --- | --- | --- | --- | --- | --- | --- |
| Chain | 5, 4 | `monolithic` | 19 | 17 s | 2.4 s | 0.2 GB |
| Chain | 20, 19 | `monolithic` | 36 | 33 s | 8.9 s | 0.5 GB |
| Chain | 20, 19 | `segregated` | 17 | 17 s | 6.2 s | 0.3 GB |
| Network | 10, 18 | `monolithic` | 99 | 85 s | 8.7 s | 0.4 GB |
| Network | 10, 18 | `segregated` | 27 | 30 s | 17 s | 0.2 GB |
| Network | 20, 89 | `monolithic` | 391 | 460 s | 75 s | 0.8 GB |
| Network | 20, 89 | `segregated` | 47 | 123 s | 112 s | 0.3 GB |
| Network | 30, 148 | `monolithic` | over 740 | stopped after 50 min, still compiling | not reached | not measured |
| Network | 30, 148 | `segregated` | 67 | 149 s | 91 s | 0.3 GB |

With `linear_solver: fieldsplit` the second run of 20 species with `monolithic` took 51 s and 0.5 GB.
Up to 20 species the first run costs about 1 s for each compiled object, and about 4 s with 30; and
a monolithic group of $n$ species that all react with each other has up to $n^2$ of them.

**Since 2026-12-26 the forms of one equation are one module.** Most of the time above was starting
the C compiler, once for each form. An equation's residual and its blocks are now compiled together,
up to 16 forms at a time, and the blocks of species it does not read are not compiled. Measured with
the same reactions, `monolithic` and a coarser mesh (0.05 mm), on the same notebook with a load that
changed from run to run (with 30 species, 214 s and 390 s in two runs):

| Mechanism | Species | Forms | Modules | First run | Second run |
| --- | --- | --- | --- | --- | --- |
| Network | 10 | 86 | 25 (99 before) | 79 s (200 s before) | 9 s |
| Network | 20 | 342 | 45 (up to 32 forms each) | 270 s | 65 s |
| Network | 30 | 602 | 82 | 214 s | 50 s |

The solutions compared were equal in every digit.

These runs had the sources. With the coupling, the network of 10 species generates 8 % more code
(`monolithic`) and 16 % (`segregated`), because it computes the rate constants of a constant
temperature at run time; the second run costs the same (measured on 2026-12-26, ADR 0064).

## Validity

- **Diluted species.** One diffusivity each, no density of the mixture, no sum of fractions, no
  pressure. $\rho c_p$ is that of the material. A flame is outside.
- **Mass action with Arrhenius constants.** Falloff, third bodies `M`, rates that depend on the
  pressure, explicit orders and surface reactions are refused when the mechanism is read.
- **Heat carried by the diffusing species** ($\sum_i \mathbf{N}_i \cdot \nabla h_i$) is left out. It
  vanishes at a uniform temperature.
- The rate constants and the polynomials are used at any temperature, without a warning.

## Verification

In `modules/chemistry/tests`; the simulations are in `integration/` and also run with
`mpirun -n 2`, with the same results.

- **Rates, point by point**, against Cantera 3.2.0 (`test_cantera_reader.py`): rates and heat to a
  relative $10^{-12}$, derivatives by the concentrations and the temperature to $10^{-11}$.
- **Closed box against Cantera's reactor** (`test_closed_box.py`): uniform concentrations follow
  $dc/dt = \omega(c)$, the equation of `IdealGasReactor` at constant volume and temperature
  (relative tolerance $10^{-13}$ or $10^{-12}$). Largest difference at the end, relative to the total
  concentration, for N, 2N and 4N steps:

  | Mechanism | Scheme | N | Differences | Last rate |
  | --- | --- | --- | --- | --- |
  | 3 species, 3 reactions, 350 K | backward Euler | 20 | 7.7e-3, 3.9e-3, 2.0e-3 | 0.99 |
  | | Crank-Nicolson | 20 | 2.6e-4, 6.4e-5, 1.6e-5 | 2.01 |
  | H₂/O₂, 10 species, 23 reactions, 1500 K | backward Euler | 40 | 1.7e-4, 8.0e-5, 3.9e-5 | 1.04 |
  | | Crank-Nicolson | 40 | 5.1e-5, 1.4e-5, 3.3e-6 | 2.05 |

- **Manufactured solution** (`test_reaction_mms.py`): 2 A ⇌ B and the temperature, with $K(T)$ and
  $\Delta h(T)$; the forcing is written by hand from van 't Hoff's integrated equation, not from the
  code under test. Both strategies agree to 6 digits or more.

  | | Rates (c_A, c_B, T) | Finest error (c_A, c_B in mol/m³, T in K) |
  | --- | --- | --- |
  | Space, P1, L2 norm, h = 1/32 | 1.99, 1.99, 1.99 | 2.5e-3, 1.2e-3, 2.7e-2 |
  | Space, P2, L2 norm, h = 1/16 | 2.95, 2.95, 2.95 | 1.6e-4, 7.8e-5, 1.6e-3 |
  | Backward Euler, Δt = 0.025 s | 1.03, 1.01, 1.02 | 4.7e-3, 5.3e-3, 6.3e-2 |
  | Crank-Nicolson, Δt = 0.025 s | 2.01, 1.95, 1.99 | 5.9e-5, 3.8e-5, 6.2e-4 |

- **A ⇌ B with diffusion in a slab** (`test_reversible_slab.py`). With $w = k (c_A - c_B / K)$ and
  $m^2 = k / D_A + k / (K D_B)$, $w = w_0 \cosh(m (L - x)) / \cosh(m L)$. With P2 and 100 cells the
  concentrations are within 9e-9 mol/m³ of 100, the temperature within 4e-10 K, and the molar and
  heat flows within a relative 2e-10.
- **Balances in a closed box**, three reactions with diffusion from a non-uniform start and 20 steps:
  carbon to a relative 3e-12 and heat to 1e-11 (`segregated`, tolerance 1e-10), and to round-off with
  `monolithic`.
- **Robertson's problem** (`test_robertson.py`), three reactions with constants from 0.04 to 3e7, up
  to 10¹¹ s, against the reference solution of the Test Set for IVP Solvers, y₁ =
  0.2083340149701255e-7, y₂ = 0.8333360770334713e-13, y₃ = 0.9999999791665050. Adaptive backward
  Euler, whose error at the end should fall as the square root of the tolerance (ADR 0023):

  | `tolerance` | Steps | Relative error of y₁ and y₂ | of y₃ |
  | --- | --- | --- | --- |
  | 1e-2 | 810 | 6.1e-2 | 1.3e-9 |
  | 1e-3 | 2505 | 1.8e-2 | 3.8e-10 |
  | 1e-4 | 7590 | 5.7e-3 | 1.2e-10 |
  | 1e-5 (by hand) | 22887 | 1.8e-3 | 3.8e-11 |

- **The coupling against the sources** (`test_reactions_coupling.py`): the same fields in an
  axisymmetric ball, with the species in part of the regions, and across a contact resistance where
  the temperature jumps; with a catalyst and a species held at an earlier step. The rates per region
  are the integrals of the expressions, and close the balances of the species, the carbon and the
  heat.
- **The example** `examples/multiphysics/exothermic_slab` against a shooting solution: relative
  difference below 1e-8 for the concentrations and 4e-7 K for the temperature.

## References

- *Cantera: An object-oriented software toolkit for chemical kinetics,
  thermodynamics, and transport processes*, version 3.2.0, 2025. <https://cantera.org>
- F. Mazzia, C. Magherini, *Test Set for Initial Value Problem Solvers*, problem ROBER, University
  of Bari. <https://archimede.uniba.it/~testset/report/rober.pdf> and
  <https://archimede.uniba.it/~testset/src/problems/rober.f>, read on 2026-12-25.
- H. H. Robertson, "The solution of a set of reaction rate equations", in *Numerical Analysis: An
  Introduction*, Academic Press, 1966, pp. 178–182.
- C. D. Prater, "The temperature produced by heat of reaction in the interior of porous particles",
  *Chemical Engineering Science* 8 (1958) 284–286.
