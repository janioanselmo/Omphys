# ADR 0065: Battery cells heat a region through PyBaMM, stepped with the temperature of the region

- **Status:** Accepted (Jânio, 2026-12-24), with the suggestion of every open question
- **Date:** 2026-12-24
- **Ticket:** `BATTERY_PYBAMM`
- **Relates to:** ADR 0050 (third-party tools), ADR 0053 (co-simulation), ADR 0059 (a tool evaluated
  once), ADR 0042 and 0043 (state and global variables), ADR 0005 (units)

## Context

The heat of a lithium-ion cell depends on its current, state of charge, temperature and history.
A thermal model of a cell or a pack needs that heat and gives back the temperature. PyBaMM solves
the electrochemistry of a cell (single particle models, Doyle-Fuller-Newman) with published
parameter sets. Omphys has the conduction in the real geometry, with contacts, radiation and
convection. PyBaMM itself has lumped, pouch and some 3D thermal models: this module is worth having
where the geometry, the materials around the cell or the other physics matter.

### Confirmed at the source (2026-12-24)

| Item | Found |
| --- | --- |
| Licence | BSD-3-Clause ([LICENSE](https://github.com/pybamm-team/PyBaMM/blob/pybamm-v26.12.1.0/LICENSE.txt)): class 1 |
| Version | 26.12.1.0, 2026-12-18 ([PyPI](https://pypi.org/project/pybamm/)). Six releases since 2026-10-14 |
| Python | `>=3.11,<3.16`; wheels for Linux x86-64 and aarch64 and Windows x86-64 |
| Its solver | `pybammsolvers` 0.14.1, BSD-3-Clause, same platforms, needs `casadi==3.8.1` |
| CasADi | LGPL-3.0-or-later ([PyPI](https://pypi.org/project/casadi/)): **class 2** |
| KLU | built into `pybammsolvers` with SUNDIALS; LGPL-2.1-or-later ([licence](https://github.com/DrTimothyAldenDavis/SuiteSparse/blob/stable/KLU/Doc/License.txt)): **class 2** |
| conda-forge | behind: PyBaMM 26.8.0.0, pybammsolvers 0.9.1 (Linux and Windows), CasADi 3.7.2 |
| NumPy, SciPy | `numpy>=2.0`, `scipy>=1.11.4,!=1.18.0`; the lock has 2.5.5 and 1.18.1 |
| Usage data | it depends on `posthog` and **can send usage data**; `PYBAMM_DISABLE_TELEMETRY` turns it off ([config.py](https://github.com/pybamm-team/PyBaMM/blob/pybamm-v26.12.1.0/packages/pybamm/src/pybamm/config.py)) |

What its API gives (source of 26.12.1.0):

- `Simulation.step(dt, starting_solution=..., inputs=...)`
  ([base_simulation.py](https://github.com/pybamm-team/PyBaMM/blob/pybamm-v26.12.1.0/packages/pybamm/src/pybamm/simulation/base_simulation.py)):
  one step from a given solution, so a step can be repeated.
- The thermal option `isothermal` sets the cell's temperature to the parameter
  `Ambient temperature [K]`; with `"calculate heat source for isothermal models": "true"` it still
  gives the heat (the default gives zero).
- `Total heating [W]`, for the whole cell, and `Volume-averaged total heating [W.m-3]`, the same
  divided by the parameter `Cell volume [m3]`
  ([base_thermal.py](https://github.com/pybamm-team/PyBaMM/blob/pybamm-v26.12.1.0/packages/pybamm/src/pybamm/models/submodels/thermal/base_thermal.py)).
  The sum has ohmic, irreversible and reversible heat, and optional terms.

### What exists in Omphys

- The time-window participant of ADR 0053 (`infrastructure/fenicsx/cosimulation.py`): called before
  and after each step, it may ask to repeat a window, and the march restores fields and state
  variables. It is a protocol of the core, with no preCICE in it, and a module adds a type by entry
  point.
- Its interfaces are **outer boundaries only**: `CoSimulationInterface` needs a boundary, and only a
  boundary condition may read an external field (`domain/cosimulation/checks.py`). Axisymmetric
  models and, today, coupled groups are refused.
- `heat_source.power_density` accepts an expression or a table in time. So a heat history computed
  elsewhere can already be used, with no feedback.
- Global variables (ADR 0043) are scalars set by events, not by a program.

## Decision

**A new module, `omphys-battery`, of kind `APPLICATION`, depending on `omphys-heat`. PyBaMM is stepped
with the heat equation, in the same process, as a time-window participant of ADR 0053 that exchanges
two numbers per cell: the mean temperature of its region and its total heat.**

1. **What is exchanged**, per cell and window:

   | Direction | Quantity | Unit | |
   | --- | --- | --- | --- |
   | Omphys to cell | volume mean of the temperature over the cell's region | K | given as the ambient temperature of an isothermal cell |
   | cell to Omphys | total heat, mean over the window | W | divided by the **region's volume in the mesh**, uniform in the region |

   Taking watts and dividing by the mesh's own volume conserves energy even if the parameter
   `Cell volume [m3]` differs from the geometry; the run notes the ratio of the two volumes. The
   conduction, the heat capacity and the cooling are Omphys's, never PyBaMM's.
2. **Per time step, not tabulated.** The heat depends on the history: a cell warmed early has other
   concentrations than one warmed late, so `q(t, T)` from isothermal runs is not the heat of a run
   whose temperature changes. Per step there is no table to size, any current profile works, and
   voltage and state of charge are results.
3. **Order of the exchange.** Explicit first: the cell advances over the window with the temperature
   at its start, then the heat equation with the mean heat of the window. First order in the window.
   Then implicit, by repeating the window until the temperature settles, with the checkpoint
   that ADR 0053 has and PyBaMM's `starting_solution`.
4. **Core extension.** An interface of `co_simulation` may name `regions` instead of `boundaries`; what
   it reads is a scalar with a unit, and a volume source of that physics may read it. It is generic:
   any 0D program could use it. Axisymmetric models must be allowed for interfaces of regions, since
   a cylindrical cell is one; the reasons to refuse them hold for surface meshes only.
5. **In the file:**

   ```yaml
   physics:
     heat:
       type: heat_transfer
       sources:
         - {type: heat_source, regions: jelly_roll, power_density: {expression: "q_cell"}}
   co_simulation:
     type: battery_cell
     study: discharge
     interfaces:
       cell:
         regions: jelly_roll
         physics: heat
         read: {q_cell: W/m^3}
         model: SPMe                # SPM, SPMe or DFN
         parameters: ORegan2022     # a set of PyBaMM, by name
         current: 5 A               # positive on discharge; constant or a table in time
         initial_soc: 1.0
   ```

   The exact keys are settled in PR 2. PyBaMM's name is not a module, type or option name.
6. **Processes.** Cells are solved on process 0 and the heat is sent to the others, so the result
   does not depend on their number.
7. **Installing and licences.** An extra, `pip install omphys-battery[pybamm]`, imported inside
   functions. The version is pinned to a tested range, because releases are frequent. CasADi and
   KLU are class 2: separate packages, never copied. Not in the image or the installers at first;
   if they enter, the inventory lists PyBaMM, CasADi and SuiteSparse, with the source offer.
8. **No usage data is sent.** The adapter sets `PYBAMM_DISABLE_TELEMETRY` before importing PyBaMM.
   A test checks it.
9. **The end of a cell.** A voltage limit reached inside a window ends the run with the time and
   the voltage in the message; the results until then are kept.

### Smallest useful slice

One cell, one region, constant current, explicit exchange, `SPMe` and `DFN`, transient heat alone, in
2D axisymmetric and 3D. Results: voltage, state of charge, heat and mean temperature in a CSV file and
the manifest. This is PRs 1 and 2.

Before any of it, a how-to can already show the one-way case: run PyBaMM at one temperature and
give its heat as a table in time to `heat_source`. It costs no code and is right when the
temperature changes little.

### Verification

1. **The exchange, without PyBaMM.** A stand-in cell with `Q = Q0 [1 + β (T − T0)]`, in an insulated
   region: the uniform temperature has a closed exponential solution. Explicit order 1 in the window,
   and, with backward Euler, the implicit exchange equal to the run where the same law is
   written as an expression, to the exchange's tolerance. Repeated windows leave no trace. Serial and 2 processes.
2. **MMS** (rule 6): a manufactured temperature with a source that contains the law above, in space
   and time.
3. **Energy:** heat given by the cells equals heat stored plus heat lost, to the solver's tolerance.
4. **Against PyBaMM's lumped model:** a region with a very high conductivity and the same heat
   capacity, area and coefficient is a lumped cell. Temperature and voltage must tend to those of
   PyBaMM with `"thermal": "lumped"` as the window shrinks.
5. **Published case:** O'Regan, Brosa Planella, Widanage and Kendrick, *Electrochimica Acta* 425, 140700
   (2022), [doi:10.1016/j.electacta.2022.140700](https://doi.org/10.1016/j.electacta.2022.140700):
   the LG M50 21700 cell, whose abstract says that a Doyle-Fuller-Newman and 0D thermal model with
   the measured parameters was tested against the commercial cell. PyBaMM ships the set as
   `ORegan2022`, with an
   [example](https://docs.pybamm.org/en/stable/source/examples/notebooks/models/simulating-ORegan-2022-parameter-set.html)
   at 1C with the lumped model.
   - If its curves cannot be had, there are open measurements of the surface temperature of the same
     cell type (Zeng, Guo, Ireland and Marco, CC BY 4.0,
     [doi:10.17632/k86rymk5kn.2](https://doi.org/10.17632/k86rymk5kn.2)).
   - Second choice: Tranter et al., *J. Electrochem. Soc.* 167, 110538 (2020),
     [doi:10.1149/1945-7111/aba44b](https://doi.org/10.1149/1945-7111/aba44b), open access (CC BY 4.0).
     It couples PyBaMM to a thermal network and compares surface temperatures of an MJ1 18650 cell at
     25 °C (its figure 9). Weaker: the parameters are mostly those of the other cell, and the authors
     report a discrepancy after the first third of the discharge.

### Effort

| PR | Content |
| --- | --- |
| 1 | Core: interfaces of regions, scalars read by sources, axisymmetric allowed there, stand-in cell, tests 1 to 3 |
| 2 | Module, PyBaMM adapter, one cell, explicit exchange, results, test 4. **End of the first slice** |
| 3 | Implicit exchange, current as a table, several independent cells |
| 4 | Published case, example, how-to, theory page |

### Out of scope

- **Packs with an electrical circuit.** Cells in parallel share the current according to their
  temperature; each cell here has its current given.
- Several electrochemical models inside one cell, heat that varies in the cell, tabs and current
  collectors.
- Ageing, swelling and stress, thermal runaway (a set of reactions, nearer to ADR 0064).
- Stationary steps, and coupled groups until ADR 0053's follow-up allows them.

## Alternatives considered

- **Tabulated heat `q(t, T)`**, as ADR 0059 does for fluids: no PyBaMM in the run, a file to review.
  It drops the history (decision 2), is valid for one current profile, and needs a table of two
  variables, which Omphys does not have. With one temperature it already works, as said above.
- **Tabulated heat in state of charge and temperature, with the charge as a state variable**: no
  current profile fixed, but the concentration gradients, which set the heat at high current, are
  lost.
- **Exchange through preCICE.** One more program and a process per cell to pass two numbers.
- **PyBaMM in its own process**, with files or pipes: isolates its libraries from MPI and PETSc.
  Kept as the way out if the two do not work in one process (see "Not confirmed").
- **PyBaMM's 3D thermal models** (`Basic3DThermalSPM`): a box or a cylinder, no surroundings. Good
  for a cross-check.
- **The cell's equations written in Omphys** (`pde` and state variables): a particle radius at each
  point is one more dimension, and the validated models already exist.
- **A module of kind `COUPLING`**, as `omphys-cosim`: it works, but this module knows that its field is
  a temperature and serves one application, which is what `APPLICATION` means (rule 3).

## Consequences

- Thermal models of cells get a heat source that follows current, charge and temperature, with
  published parameters.
- The co-simulation block learns to exchange with a region, which other 0D programs can use.
- A dependency with frequent releases: the range is widened by hand after the tests pass, and a
  weekly job runs them with the newest version.
- One temperature per cell: a cell with a large internal gradient has a heat that is only right on
  average. The run can note the largest difference inside the region.
- The parameter sets have their own papers; the manifest cites the set used.

## Implementation notes

### PR 1: interfaces of regions in the core (2026-12-24)

What decision 4 asked, with a stand-in cell in the tests and no PyBaMM. Where the decision left
something open the smallest consistent option was taken; each is **for the author to confirm**.

- **In the domain.** `CoSimulationInterface` has `regions` besides `boundaries`: one of the two, never
  both. Checked with the model, each at its own key: the regions exist, the physics is solved in
  them, a region is in one interface only, and what the interface reads is read by **sources** of that
  physics whose regions are all in the interface (a source without regions takes all those of the
  physics). A boundary condition may not read it, nor a source the field of an interface of
  boundaries. A `vector` entry is refused on regions.
- **Axisymmetric models** are refused per interface of boundaries, no longer for the whole block.
- **In the solver.** What is read is an `ExternalScalar`: a constant of the forms, so nothing is owned
  by a process. `RegionExchange` gives the volume of the regions in the mesh, the mean of a field
  over them, the uniform density of a total, and `from_root`, which runs a function on process 0
  and hands its result to all (decision 6). Volume and mean use the measure of the forms, with the
  weight `2 pi r`: the integral of the density is the total given, exactly on straight cells and to
  the error of the quadrature on curved ones (geometric order 2).
- **Choice: `read` keeps the form of ADR 0053**, `read: {<name in the other program>: {name: q_cell,
  unit: W/m^3}}`, and not the short `read: {q_cell: W/m^3}` of decision 5, whose keys PR 2 settles.
- **Choice: the unit of a total follows the model.** In W on 3D and axisymmetric models; on a plane 2D
  model the measure is an area, so a total is per metre of depth (W/m), as every total there.
  PR 2 may refuse plane models for a cell, whose heat is in W.
- **Choice: in time the scalar is read as the fields of ADR 0053 are**, linear between the two levels
  of a step. With backward Euler only the new level counts, and the mean heat of a window is what
  the equations receive. With Crank-Nicolson the old level, the heat of the window before, enters
  the first step of a window: PR 2 gives the participant the way to set both levels, or keeps
  backward Euler.
- **Choice: the type `precice` refuses `regions`**, at that key: it exchanges fields on surfaces.
- **Still refused, as before:** interfaces of several physics, coupled groups, steps that are not
  transient.
- **Verification done** (`core/tests/integration/test_cosimulation_regions.py`, on one and two
  processes): of item 1, the insulated body with the explicit exchange, equal to its recursion to
  round-off on axisymmetric, 3D and plane models, first order against the exponential, and the
  implicit exchange equal to the recursion with the law at the end of the window (in place of the
  run with the law as an expression); item 2, a manufactured temperature on an axisymmetric model
  whose source holds the law, with the rates of the elements in space (implicit exchange) and
  first order in the window (explicit); item 3, the heat given equal to the heat stored, with a
  heated core inside a conducting shell. **Missing:** the loss through a cooled boundary in item 3.

### PR 2: the module and one cell (2026-12-25)

**PETSc, MPI and PyBaMM work in one process**, so the separate process is not needed. Checked with
PyBaMM 26.12.1.0 on top of `conda-lock.yml` (pip adds it and 13 more packages and moves
none: NumPy stays 2.5.5 and SciPy 1.18.1): 60 steps of the heat equation
(MUMPS) alternated with 60 of SPMe and of DFN, with either imported first, on one process and on
two with the cell on process 0. On one process the import order changes no digit; two processes
differ from one by less than 1e-12. Both copies of OpenBLAS, KLU and OpenMP are loaded, each under its own name. A step of
10 s took 60 to 120 ms with SPMe and 0.28 to 0.55 s with DFN, against 7 to 19 ms for the heat on a mesh
of 21 thousand cells, on a shared 4-core laptop.

Choices, each **for the author to confirm**:

- **The heat of a window** is integrated by PyBaMM's own solver, as one more equation, and not
  sampled: at a tolerance of 1e-8 the mean over a window is right to about 1e-7 (1e-6 at worst),
  while 11 equal samples per window gave 1e-2 in the first one, where the current starts, and the
  solver's own steps up to 5e-4.
- **A window is a step of the span**, with no key of its own. With `adaptive` the cell is solved once
  per step of the span.
- **A limit of the cell ends the run as an error**, with the time and the voltage. The fields and the
  table until the last whole window are kept, but there is no manifest, as in any failed run. A
  normal end before the span would touch every output that reads the end of the span.
- **Keys.** `model`, `parameters` and `current` are required; `initial_soc` is 1 when left out. The
  state of charge is between the voltage limits of the set, at the initial mean temperature.
- **The heat of mixing** is on, the default of the tested version, set by name so that it stays.
- **A source must read the heat in every region of the interface**, or `validate` refuses the model.
- **The range of versions** is the one tested, `>=26.12.1,<26.13`. The job `battery.yml` runs it on
  pull requests that touch the module, and each week also the newest release.
- **PyBaMM is not in the development group**: a unit run does not install it, and its tests are in
  that job. The exchange is tested everywhere with a stand-in.

Verification (`modules/battery/tests/integration`, on one and two processes):

| Item | Result |
| --- | --- |
| 1, module path | a stand-in cell in an insulated body follows the closed recursion to 1e-9, axisymmetric and 3D |
| 2, MMS | that of PR 1, `core/tests/integration/test_cosimulation_regions.py`: the module adds no weak form |
| 3, energy | heat given = stored + lost through a cooled side to 1e-8 (68 % lost, axisymmetric; 48 %, 3D); the same without PyBaMM in the core, to 1e-9 |
| 4, lumped cell | Chen2020 at 5 A for 1200 s, windows of 120, 60 and 30 s: order 0.96 to 0.99 in temperature and 1.02 to 1.05 in voltage; at 30 s, 0.10 K in a rise of 15.7 K and under 0.9 mV, SPMe and DFN |

Of the 19 parameter sets of this version, 9 run with SPMe and DFN; they are listed in the model file
reference. As a check of the size of the heat, its irreversible, ohmic and mixing terms after 300 s at
C/2 (SPMe) were compared with the current times the distance of the voltage from the open circuit of
the mean state: 0 to 6 % below it in eight sets and 18 % below in `Ecker2015`. Gradients that still
grow would leave it below, but that was not measured apart.

Usage data: a test runs a cell in a process with a stored consent and the network cut, and nothing
tries to connect; without the two lines that turn the data off, the same script does.

Not done here: the note of the largest temperature difference inside the region.

### PR 3: implicit exchange, current in a table, several cells (2026-12-25)

Choices, each **for the author to confirm**:

- **`exchange` is a key of the block**, `explicit` (still the default) or `implicit`, since the
  windows are common to all the cells. The implicit one passes the temperature the window ended with
  to the cells and solves it again, with no relaxation, until the two differ by `tolerance` (1 mK by
  default) in every cell. Over the window a cell is at the temperature of its end, the same choice as
  backward Euler.
- **A window that does not settle in `max_iterations` (20) ends the run as an error**, and is not
  accepted with a warning: the passes diverge only when a change in the temperature of the cells
  causes a larger one at the end of the window, and then a shorter step is the cure.
- **The implicit exchange is not more accurate by itself**, nor does it allow longer steps: a
  repetition without relaxation needs the same short windows. Against the lumped cell its error in
  temperature was larger than the explicit one (table below). It gives the solution of the model
  whose equations hold the heat of the cell, and a state that agrees at the end of each window.
- **The cell keeps its state apart.** `advance` always starts from the last state kept and `keep`
  moves it, once per accepted window, so a repetition leaves nothing in the cell.
- **The current is constant or a table in time**, with the keys and defaults of every other table.
  The cell takes one step of PyBaMM per piece between two points of the table, with the line as
  inputs, so its solver starts again at every jump or bend. A table shorter than the step holds its
  end values, with a note of `validate`, or is an error with `extrapolation: error`. An
  expression is not accepted.
- **One interface per cell**, each with its table `<study>_<cell>.csv`. In the manifest the cells are
  under `cells`, by name, also when there is one: PR 2 had the entries of its cell one level above.
  All cells heat the same physics.
- **Two sources that read the heat of a cell in the same region are an error** of `validate`, not a
  warning. The heat would enter twice and the energy given would not be that of the cell, after a
  long run. Nothing legitimate is lost: what two sources share (`0.5*q_cell` each) one can say. A
  factor inside one expression (`2*q_cell`) is not detected.
- **In an implicit window a limit counts only in the settled pass**; until then the mean heat to the
  limit stands for that of the window.

Verification (`modules/battery/tests/integration`, on one and two processes):

| Item | Result |
| --- | --- |
| 1, implicit | with a tolerance of 1e-9 K, equal to the run with the law written as an expression to 3e-11 K in 12.4 K (axisymmetric) and 4e-10 K in 22.1 K (3D); one row, one step and one kept state per window after 48 and 54 passes in 5 windows |
| 1, order in the window | stand-in cell, windows of 20, 10 and 5 s: explicit 0.96, 0.98; implicit 1.04, 1.02, from the other side |
| 3, energy | two cells in regions that touch: the heat given by both is the heat stored to 1e-9, with each exchange; that of each cell is the sum of its table |
| 4, lumped cell, implicit | `Chen2020`, `SPMe`, 5 A for 1200 s: order 0.98 to 0.99 in temperature and 0.98 to 0.99 in voltage; at 30 s, 0.14 K in 15.7 K (explicit 0.10 K) and 0.25 mV (explicit 0.84 mV) |
| Repetition | a window of `SPMe` solved after three others, at other temperatures and to another end, has every digit of the one solved once |
| Current in a table | 7 points in 4 windows of 100 s, linear and stepwise, discharge, rest and charge, against PyBaMM with the same profile: 1.2e-8 V and 8e-6 J in 240 J |
| Two cells | in bodies apart, equal to two separate runs: stand-in cells to 1e-10, `SPMe` with `Chen2020` and `SPM` with `Marquis2019` to 1e-9 |

### PR 3, second part: a limit may end the run normally (2026-12-25)

PR 2 kept a limit of a cell as an error because a normal end touches what reads the end of the
span. That turned out to be few places, all of them in a co-simulated step: the loops of the march, the
last output, the boundary series, the time in the summaries and the number of steps in the manifest.

- **`at_limit: stop`**, a key of the block; `error` stays the default. **For the author to confirm.**
- **In the core**, a participant may have `may_stop` and `stop`, the instant at which it ends the step
  (`StoppingParticipant`): the window is cut there, or the step ends with what was accepted when it
  is the start of a window. One without them, such as `precice`, is held to the end of the span as
  before.
- **The window is cut at the limit** for the heat equation and for every cell: the others are solved
  again to that instant. With the implicit exchange the instant is found again in each pass, so it
  settles with the temperature. If the cell could be solved at the temperature the window starts with
  and is beyond its limit at once at the one it ends with, no temperature settles, and that last
  window is solved once, as in the explicit exchange.
- **The end is a normal one:** the last fields, series and rows are of that instant whatever
  `output_every`, and the manifest has the cell, the limit, the time and the voltage (`stopped`), with a
  note.
- **Only in the last step of a study**, or `validate` refuses it: a later step has its own start in the
  file, which would not be the end of this one.

Verification, on one and two processes: the stand-in cell stopped inside a window follows the recursion
with the shorter last step to 1e-9, explicit and implicit, with fixed and adaptive steps; with a
cooled side the heat given is that stored plus that lost to 1e-8, the cut window included; `SPMe` with
`Chen2020` from a charge of 0.1 stops at the instant PyBaMM alone finds (258.908 s), to 1e-6 s.

### PR 4: difference inside a cell, example, published case and pages (2026-12-25)

- **The largest difference of temperature inside a cell** is in the manifest, for each cell
  (`largest_temperature_difference`, with its instant): hottest node minus coldest of its regions, at the
  ends of the windows. **Choice, for the author to confirm:** the notes of the run give it from 1 K on.
- **The published case is not the one proposed.** The curves of O'Regan et al. were not found with a
  licence that allows a copy. The measurements of Chen et al. (2020), on the same type of cell, are open
  ([doi:10.5281/zenodo.4032561](https://doi.org/10.5281/zenodo.4032561), CC BY 4.0): three cells at C/2, 1C
  and 1.5C, with the temperature of the surface and of the chamber and two hours of rest. An
  extract is in `modules/battery/benchmarks/lgm50_discharge`, with the comparison.
- **No parameter is fitted to a discharge.** The coefficient of the surface comes from the cooling after
  the one at 1C (11.4 W/(m²·K), mean of three cells). The heat capacity is that of the layers of
  `ORegan2022` by mass, which gives 56.4 g for a roll weighed at 57 g, plus the can, taken as steel.
- **Result**, `DFN` with `ORegan2022`: over three quarters of the discharge the rise of the surface is
  within the three cells, or above the warmest by up to 0.2 K at 1C and 0.5 K at C/2. At the end it is 9.5,
  20.7 and 31.9 K (C/2, 1C, 1.5C) against 6.8 to 8.8, 15.5 to 19.2 and 25.9 to 31.7 K, and the end comes
  4 to 6 % too soon. **It is a comparison and not a test that passes**; the cause was not isolated. A
  heat capacity 15 % higher gives 18.3 K at 1C instead of 20.4 K (`SPMe`).
- **Cause (2026-12-26)**, from the surface of an LG M50 cell measured by Zeng et al. at 3.15 A: the voltage of
  `ORegan2022` falls too early, and with the measured voltage the discharge asks for 57 to 62 J/K, against
  52.8 J/K by mass. **Decision (Jânio, 2026-12-26):** the example keeps 52.8 J/K, which is not fitted
  to a discharge, and the comparison gives the range.
- **Along and around the cell (2026-12-26)**, same data: 0.35 to 0.44 K between bands of height, against 0.03 to
  0.10 K in the model; and one side warmer, by the same 7 to 8 % of the rise with and without heat, which
  neither the heat nor an uneven cooling explains. The fibre may read less than the surface, and
  then the range above is too high.
- **The example** is the discharge at 1C of that case, with `at_limit: stop`.

Verification: the difference inside a cooled cylinder with a stand-in cell is `q R^2 / (4 k)` = 5.684 K to a
relative 1e-6, on one and two processes; two insulated cells at different temperatures have none.

## Open questions (for the author)

**Decision (Jânio, 2026-12-24):** all the suggestions below are accepted.

1. **CasADi and KLU are LGPL**, while the ticket and ADR 0050 list PyBaMM as class 1 alone. Suggestion:
   accept them as class 2 in an optional extra, not bundled.
2. **Extending `co_simulation` to regions, or a block of its own (`cells`)?** Suggestion: extend it. The
   march, the checkpoint and the manifest already exist.
3. **PyPI or conda-forge?** conda-forge is four months behind. Suggestion: PyPI, as CoolProp.
4. **Is the published case enough with the measured curves read from the figures?** Suggestion: ask
   the authors for the data or use the open data set, and say in the case which one was used.
5. **Which cell matters first?** Suggestion: one cylindrical cell, since the validation data are for it;
   then a few cells with a cooling plate.

## Not confirmed

- That PETSc, MPI and the solvers of PyBaMM work in one process: both bring sparse and OpenMP
  libraries. **First thing to try in PR 2**; the separate process is the way out.
- The full text of O'Regan et al. was not accessible here: the C-rates, the temperatures and the error
  of its validation were not seen, only its abstract through a search result. The licence of its
  data is unknown.
- Whether the C-rates of the open data set match a case PyBaMM runs well; the page does not list them.
- The time of a PyBaMM step against that of a heat step: not measured.
- Whether a heat averaged over the window is better taken from PyBaMM's own integration or from
  sampled values: PR 2 decides.

## Answers for PR 2 (Jânio, 2026-12-24)

- The short `read: {q_cell: W/m^3}` is accepted too, for interfaces of regions only.
- The battery module refuses plane 2D models: the heat of a cell is in W, and theirs is per metre
  of depth.
- It requires backward Euler: Crank-Nicolson would mix the heat of two windows.

## Answers on PR 2 (Jânio, 2026-12-25)

"aceito as oito escolhas das baterias": the eight choices of the note of PR 2 above stay as made.

## Answers on PR 3 (Jânio, 2026-12-25)

"aceito as oito escolhas da geometria e as sete das baterias": the choices of the two notes of PR 3
above stay as made, `at_limit: stop` as an option among them.

## Answers on PR 4 (Jânio, 2026-12-25)

"aceito as quatro escolhas do PR 4 das baterias": the four choices of the note of PR 4 above stay as
made: the warning from 1 K with the difference always in the manifest, the data of Chen et al. (2020)
in place of O'Regan et al., the extract of the data (CC BY 4.0) in the repository, and the comparison
published as it came out.
