# Battery cells

Module `omphys-battery` (kind `APPLICATION`), type `battery_cell` of `co_simulation`. It adds no weak
form: it gives [heat transfer](heat-transfer.md) a source, the heat of a lithium-ion cell whose
electrochemistry is solved, by [PyBaMM](https://pybamm.org), at the temperature of the region it
heats. Decision record: [ADR 0065](../adr/0065-battery-cells-with-pybamm.md); how to use it:
[Heat a model with a battery cell](../how-to/heat-a-model-with-a-battery-cell.md). Code:

- the exchange: `modules/battery/src/omphys_battery/infrastructure/fenicsx/participant.py`;
- the cell: `modules/battery/src/omphys_battery/infrastructure/electrochemistry.py`.

## Equations

The regions $\Omega_c$ of a cell, of volume $V_c$ in the mesh, are heated uniformly:

$$
\rho c_p \frac{\partial T}{\partial t} - \nabla \cdot (k \nabla T) = \frac{Q(t)}{V_c}
\quad \text{in } \Omega_c,
\qquad
\bar T = \frac{1}{V_c} \int_{\Omega_c} T \, dV .
$$

The state $\mathbf{y}$ of the cell (concentrations in the particles and in the electrolyte, potentials)
and its heat depend on the current $I$ and on that one temperature:

$$
\mathbf{M} \frac{d\mathbf{y}}{dt} = \mathbf{f}(\mathbf{y}, I(t), \bar T),
\qquad
Q = Q_\text{ohm} + Q_\text{irr} + Q_\text{rev} + Q_\text{mix} .
$$

| Symbol | Meaning | SI unit |
| --- | --- | --- |
| $T$, $\bar T$ | temperature; its volume mean over the regions of the cell | K |
| $Q$ | heat of the whole cell, positive when it gives heat | W |
| $V_c$ | volume of the regions in the mesh, with $2 \pi r$ on axisymmetric models | m³ |
| $I$ | current, given, positive on discharge | A |
| $Q_\text{ohm}$ | Joule heat in the electrodes, the electrolyte and the collectors | W |
| $Q_\text{irr}$ | current times the overpotential of the reactions | W |
| $Q_\text{rev}$ | current times $T \, \partial U / \partial T$, the entropy of the reactions; it may cool | W |
| $Q_\text{mix}$ | heat of mixing, of concentration gradients in the particles | W |

$\mathbf{f}$ is one of three published models: `SPM` (one spherical particle per electrode), `SPMe` (the
same with the electrolyte; Marquis et al. 2019) and `DFN` (particles all along the electrodes; Doyle,
Fuller and Newman 1993). For the electrochemistry the cell is isothermal at $\bar T$; the thermal
parameters of its set are not used.

## The exchange

A window $[t_n, t_{n+1}]$, of length $\Delta t$, is a step of the study. The cell is solved over it at a
constant temperature $\bar T^*$, by an adaptive method with a relative tolerance of $10^{-8}$, and the
heat equation, with backward Euler, takes the mean

$$
Q_n = \frac{1}{\Delta t} \int_{t_n}^{t_{n+1}} Q \, dt ,
\qquad
\bar T^* = \begin{cases}
\bar T_n & \text{explicit} \\
\bar T_{n+1} & \text{implicit.}
\end{cases}
$$

The integral is one more equation of the cell, so its solver controls the error. In the implicit
exchange the window is solved again from the same state until $\bar T^*$ and $\bar T_{n+1}$ differ by less
than a tolerance (1 mK by default). When a voltage limit ends a cell inside a window and the model asks
for `at_limit: stop`, the window is cut at that instant, for every cell and for the heat equation.

**Order.** Both are of first order in $\Delta t$, as backward Euler is, with errors of opposite signs for
a heat that grows with the temperature. The implicit one is not the more accurate by itself, nor does it
allow longer steps: its repetitions converge only when a change of $\bar T^*$ moves $\bar T_{n+1}$ by
less than itself.

**What is conserved.** The density is $Q_n / V_c$ with the volume of the mesh, in the measure of the forms.
So the energy that enters the equations is the one the cell gave, $\sum_n Q_n \Delta t$, whatever the
step, the mesh, the exchange and the volume in the parameter set. With a constant $\rho c_p$ it is the
heat stored plus the heat lost, to the tolerance of the solver; with one that depends on $T$ the balance
has the error of the time step. The charge follows the current exactly: a state of charge is
$z_0 - \int I \, dt / C$, where $C$ is the charge between the voltage limits of the set at the initial
temperature.

## Validity

- **One temperature per cell.** With $Q$ nearly linear in $T$ over the difference inside the cell, the
  heat at the mean is the mean of the heat. Beyond that, and for where the heat is released, it is an
  approximation. At rest the axis of a cylinder of radius $R$ is above its side by $q R^2 / (4 k)$. The run
  records the largest difference inside the regions, hottest node minus coldest, at the ends of the
  windows.
- **One electrochemical state per cell**: no tabs, no current that varies along the collectors.
- **The current is given.** Cells in parallel share it by their temperature; there is no circuit here.
- **No ageing, swelling, gas or thermal runaway.** The parameters hold in the range of temperature and
  current they were measured in, and no warning is given outside it.
- Transient steps with backward Euler; `2d_axisymmetric` and `3d`, with the whole cell in the model.

## Verification

In `modules/battery/tests`, on one and two processes. A *stand-in* cell gives
$Q = Q_0 [1 + \beta (\bar T - T_0)]$, so that the exchange has closed solutions.

| Test | Result |
| --- | --- |
| Insulated stand-in, explicit | equal to $\theta_{n+1} = \theta_n + Q_0 (1 + \beta \theta_n) \Delta t / C_c$ (rise $\theta$, heat capacity of the body $C_c$) to a relative $10^{-9}$ |
| The same, implicit | equal to the run with the law written as an expression, to 3e-11 K in 12.4 K (axisymmetric) and 4e-10 K in 22.1 K (3D) |
| Order, windows of 20, 10 and 5 s | explicit 0.96, 0.98; implicit 1.04, 1.02 |
| Manufactured solution (in the core, `test_cosimulation_regions.py`) | the rates of the elements in space, first order in the window |
| Energy with a cooled side | given = stored + lost to a relative $10^{-8}$, with 68 % lost (axisymmetric) and 48 % (3D) |
| Difference inside a cooled cylinder | $q R^2 / (4 k)$ = 5.684 K at rest, to a relative $10^{-6}$ |
| Voltage limit inside a window | `SPMe` with `Chen2020` stops at the instant PyBaMM alone finds, 258.908 s, to 1e-6 s |

**Against a lumped cell.** A body with a very high conductivity, and the heat capacity and cooling of
PyBaMM's own lumped thermal model, must tend to it. `Chen2020`, 5 A for 1200 s, a rise of 15.7 K, windows
of 120, 60 and 30 s:

| Exchange | Models | Order, temperature | Order, voltage | Error at 30 s |
| --- | --- | --- | --- | --- |
| explicit | `SPMe`, `DFN` | 0.96 to 0.99 | 1.02 to 1.05 | 0.10 K, under 0.9 mV |
| implicit | `SPMe` | 0.98 to 0.99 | 0.98 to 0.99 | 0.14 K, 0.25 mV |

## Validation

Discharges of three LG M50 cells at C/2, 1C and 1.5C, measured by Chen et al. (2020), with `DFN` and
`ORegan2022` and no parameter fitted to a discharge; the coefficient of the surface comes from the cooling
after it. Rise of the surface at the end of each discharge:

| Rate | Omphys | Measured, three cells | End, Omphys | End, measured |
| --- | --- | --- | --- | --- |
| C/2 | 9.5 K | 6.8 to 8.8 K | 6834 s | 7090 to 7096 s |
| 1C | 20.7 K | 15.5 to 19.2 K | 3371 s | 3549 to 3553 s |
| 1.5C | 31.9 K | 25.9 to 31.7 K | 2228 s | 2363 to 2367 s |

Over the first three quarters the model is within the three cells or up to 0.5 K above the warmest; at the
end it is too warm and too early. The surface of another LG M50 cell, measured by an optical fibre,
shows one cause, the voltage of the model falls too early, and a possible one: the heat capacity, 52.8 J/K by
mass, is below the 57 to 62 J/K that its discharge asks for, unless the fibre reads less than the surface. The model keeps the one by mass, which no discharge
was used for. The whole comparison, with the data, their
licence and what was varied, is in
[`modules/battery/benchmarks/lgm50_discharge`](https://github.com/janioanselmo/Omphys/blob/main/modules/battery/benchmarks/lgm50_discharge/README.md).

## References

- V. Sulzer, S. G. Marquis, R. Timms, M. Robinson, S. J. Chapman, "Python Battery Mathematical Modelling
  (PyBaMM)", *Journal of Open Research Software* 9 (2021) 14.
  [doi:10.5334/jors.309](https://doi.org/10.5334/jors.309)
- M. Doyle, T. F. Fuller, J. Newman, "Modeling of galvanostatic charge and discharge of the
  lithium/polymer/insertion cell", *J. Electrochem. Soc.* 140 (1993) 1526.
  [doi:10.1149/1.2221597](https://doi.org/10.1149/1.2221597)
- S. G. Marquis, V. Sulzer, R. Timms, C. P. Please, S. J. Chapman, "An asymptotic derivation of a single
  particle model with electrolyte", *J. Electrochem. Soc.* 166 (2019) A3693.
  [doi:10.1149/2.0341915jes](https://doi.org/10.1149/2.0341915jes)
- C.-H. Chen et al., "Development of experimental techniques for parameterization of multi-scale
  lithium-ion battery models", *J. Electrochem. Soc.* 167 (2020) 080534.
  [doi:10.1149/1945-7111/ab9050](https://doi.org/10.1149/1945-7111/ab9050); data:
  [doi:10.5281/zenodo.4032561](https://doi.org/10.5281/zenodo.4032561) (CC BY 4.0)
- K. O'Regan, F. Brosa Planella, W. D. Widanage, E. Kendrick, "Thermal-electrochemical parameters of a
  high energy lithium-ion cylindrical battery", *Electrochimica Acta* 425 (2022) 140700.
  [doi:10.1016/j.electacta.2022.140700](https://doi.org/10.1016/j.electacta.2022.140700)
