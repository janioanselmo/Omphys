# ADR 0053: Co-simulation with other programs through preCICE, in an optional module `omphys-cosim` with a thin own adapter on `pyprecice`

- **Status:** Accepted (Jânio, 2026-12-13: *"aceito as 7 recomendações"*)
- **Date:** 2026-12-13
- **Ticket:** `COSIM_PRECICE` (after `EIGEN_SLEPC` and `PERIODIC_MPC`, the author's order)

## Context

Omphys couples physics on **one mesh, in one process** (ADR 0018): fields of other
physics are ordinary coefficients, coupling terms come from `COUPLING` modules, and a
group is solved segregated or monolithic. ADR 0018 left out of scope "different meshes
per physics, transfers between meshes, different time steps per physics, co-simulation
with other codes (preCICE)". ADR 0033 (incompressible flow) states that turbulent,
high-Reynolds CFD is not Omphys's job: whoever needs it couples a dedicated CFD code
through preCICE (`docs/explanation/architecture.md`, "CFD turbulento ... via preCICE").
Typical uses: conjugate heat transfer (a solid in Omphys, the fluid in a finite-volume
code), fluid–structure interaction (the structure in Omphys), and an Omphys model coupled
to another Omphys model with a different mesh, time step or physics set.

preCICE is a library for partitioned multi-physics: each solver ("participant") runs as
its own program, defines a coupling mesh (vertices on the coupling surface), writes and
reads data on it, and calls `advance(dt)`; preCICE does the communication, the mapping
between non-matching meshes, the coupling scheme (explicit or implicit, serial or
parallel), the acceleration (Aitken, quasi-Newton) and the time windows. With implicit
coupling the solver must save its state at the start of a window and restore it when
preCICE asks for another iteration of the same window.

ADR 0050 (third-party tools by licence class, accepted 2026-12-13): preCICE and its
Python bindings are LGPL-3.0, **class 2**: imported only from a separately installed
package, never vendored or patched. Partner solvers (often GPL, class 3) run as their own
processes and talk to Omphys only through preCICE. Third-party trademarks never appear in
module, package or command names. Heavy tools are optional extras; the core never
requires one.

### Facts measured on 2026-12-13

**conda-forge (linux-64, read-only `micromamba search`):**

| Package | Version | Build relevant to Omphys | Depends on |
| --- | --- | --- | --- |
| `precice` | 3.5.0 (latest) | `np2py312hc4abf20_0` | mpich ≥5,<6; **petsc ≥3.26.1,<3.27**; libboost 1.90 |
| `precice` | 3.4.0 | `np2py312h2d1261b_3` | mpich ≥5,<6; **petsc ≥3.25.5,<3.26**; libboost 1.90; numpy ≥1.25 |
| `pyprecice` | 3.5.0 | `np2py312h53508e3_0` | precice ≥3.5,<3.6; mpi4py; numpy |
| `pyprecice` | 3.4.0 | `np2py312h53508e3_1` | precice ≥3.4,<3.5; mpi4py; numpy |
| `fenics-dolfinx` | 0.11.0 | `py312h347f9e7_101` (the lock) | mpich ≥5,<6; petsc ≥3.25.2,<3.26; libboost 1.90 |

Both packages are built for MPICH and Open MPI; licence `LGPL-3.0-or-later`. The locked
environment (`conda-lock.yml`) has Python 3.12.16, mpich 5.0.1, petsc 3.25.6
(`conda-lock.yml:3258`). So **preCICE 3.5.0 cannot sit next to dolfinx 0.11 today**
(it needs PETSc 3.26); **preCICE 3.4.0 build `_3` and pyprecice 3.4.0 match** the lock
(MPICH 5, PETSc 3.25, Boost 1.90). *To confirm* with a solver dry run before the first
implementation PR (not done here: no environment was created).

**PyPI:** `pyprecice` 3.5.0 (2026-11-12) ships only an sdist; it compiles against an
installed C++ preCICE (https://pypi.org/project/pyprecice/). Not an install path for
Omphys users.

**FEniCSx adapter:** `fenicsxprecice` (https://github.com/precice/fenicsx-adapter,
https://pypi.org/project/fenicsxprecice/), LGPL-3.0, releases 1.0.0 (2026-03-18), 1.0.1
(2026-06-05, parallel fixes), 1.0.2 (2026-10-08, last push the same day); not on
conda-forge. Its changelog says 1.0.0 supports dolfinx 0.9; its README says "works with
dolfinx v0.10". **dolfinx 0.11 support is not stated** (*to confirm*). It requires
`pyprecice~=3.0`, `scipy`, `mpi4py` and `precice-adapter-schema`, and its API assumes the
user writes the time loop (create a coupling expression, update it, store/retrieve a
checkpoint of one function). The classic `fenicsprecice` targets legacy FEniCS (dolfin)
and does not apply.

**Tutorials with published set-ups** (https://github.com/precice/tutorials):
`partitioned-heat-conduction` (Ω = [0, 2] × [0, 1] split at x = 1, Dirichlet–Neumann,
manufactured analytic solution; participants include FEniCSx) and
`flow-over-heated-plate` (conjugate heat transfer, serial-implicit with Aitken; solid
participants include FEniCSx; set-up after Vynnycky et al., *Int. J. Heat Mass Transfer*
41(1):45–59, 1998; the tutorial compares solver combinations by the dimensionless
interface temperature, no numeric reference data set).

### What the code does (where a participant hooks in)

- **Time loop of one physics:** `integrate` (`core/src/omphys/infrastructure/fenicsx/transient.py:555`)
  marches the span; fixed steps at `transient.py:725-743`, adaptive steps in
  `_march_adaptive` (`transient.py:776`). It already accepts extra **instants the march
  must land on** (`instants`, `transient.py:573`, merged by `_with_instants`,
  `transient.py:905`), used by events (ADR 0043, `backend.py:1043-1051`), and an
  `observe(time, state)` callback after every accepted step (`transient.py:570`,
  `backend.py:1053`).
- **Adaptive steps hit a target exactly:** `StepController.propose(now, target)`
  (`core/src/omphys/domain/study/adaptive.py:232-245`) returns `target` when the rest is
  within a sliver; `max_step` bounds the step (`adaptive.py:108`).
- **A step can be undone:** `snapshot`/`restore` of the field (`nonlinear.py:294-299`)
  are used to retry a rejected adaptive step (`transient.py:848-889`). The stepper copies
  the state into its `previous` at the start of each `advance` (`transient.py:306`), so
  restoring the field restores the old level too. Coupled groups snapshot the fields and
  the inertia (velocity, acceleration, work, dissipated energy) of every member
  (`coupled.py:1816-1835`); their fixed-step and adaptive marches are at
  `coupled.py:1291-1333`.
- **Fields read by another physics:** `FenicsxContext.fields` (`context.py:835-850`) holds
  dolfinx functions by name; `value()` merges them into expressions (`context.py:1137-1179`),
  and the right-hand side `L` is assembled every step, so a Neumann datum that reads a
  function picks up new values each step. An essential condition may depend on time
  (re-interpolated by `update`, `context.py:1259-1308`) but **not on a field**
  (`dirichlet` refuses it). `known_fields` (`backend.py:1681`) builds the map.
- **Boundaries:** named in the model, mapped to facet tags (`context.boundary_tag`,
  `context.py:961`; `ds`, `context.py:1080`; `boundary_dofs`, `context.py:1823`).
- **Boundary flows:** `BoundaryIntegrand` and the consistent `BoundaryReaction`
  (`context.py:255-320`; `reaction.py:92`): the residual tested with the boundary shape
  functions gives exactly conservative nodal flows (W for heat, N for a solid).
- **Modules:** `ModuleKind` PHYSICS, COUPLING, APPLICATION
  (`core/src/omphys/domain/modules/manifest.py:16-32`); allowed dependencies in
  `registry.py:12-13`; entry-point groups `omphys.modules`, `omphys.physics`,
  `omphys.couplings`, `omphys.fenicsx`, `omphys.fenicsx.couplings`
  (`modules/multiphysics/pyproject.toml`). Top-level model blocks in `ModelDoc`
  (`core/src/omphys/application/dto/schema.py:805`).
- **Packaging:** `environment.yml` has no preCICE; the image builds from `conda-lock.yml`
  (`docker/Dockerfile:34-38`); `docker/licence_inventory.py` lists every conda package
  of the prefix from `conda-meta`, so a bundled preCICE would appear in the inventory
  with no change; ADR 0030 §5 requires a licence inventory and a source offer for every
  bundle.

Forces: rule 2 (the core never imports a module and knows no preCICE); rule 3 (module
kinds); class 2 licensing; MPI (same result on any number of processes; preCICE supports
parallel participants); implicit coupling needs a complete, bit-exact checkpoint;
outputs must be written only for converged windows; verification (rule 6) without
depending on a partner program in the PR CI.

## Decision

**Co-simulation is an optional module, `omphys-cosim`, that drives preCICE through
`pyprecice` with a thin adapter of its own. The core gains one generic, preCICE-free
extension point: a *time-window participant* that the transient marches consult. Not
bundled in the first version.**

### 1. Module placement and name

- Package `omphys-cosim` (import `omphys_cosim`, module name `cosim`), kind
  **`COUPLING`** with **no module dependency** (allowed by `registry.py:12`: a subset of
  PHYSICS). It couples Omphys to another program, maps any physics' field and boundary
  flow by name, and knows no concrete physics (open question 1 offers a new kind instead).
- preCICE is named only in the `co_simulation.type` value (`precice`), the docs and the
  manifest, never in a package, module or command name (ADR 0050).
- Optional extra: `pip install omphys-cosim` (pure Python) plus
  `micromamba install -c conda-forge "precice=3.4" "pyprecice=3.4"` in the engine
  environment. `pyprecice` is imported **inside functions** (late import); without it,
  `omphys validate` still checks the block and `omphys run` refuses with the install
  command.

### 2. Core extension point (generic, no preCICE in the core)

1. **Domain:** a new entry-point group `omphys.cosimulation` gives a
   `CoSimulationType` (name, a settings reader that raises `SettingsError` with the key,
   rules returning `Finding`s as in ADR 0027). The core reads the `co_simulation` block,
   resolves `type` through the group and stores the module's settings object opaquely.
   **External fields:** each datum the block *reads* declares a name and a unit; the
   model treats those names as readable fields (as global variables of ADR 0043), so a
   condition can read them and `omphys validate` checks names and dimensions.
2. **Infrastructure:** an entry-point group `omphys.fenicsx.cosimulation` gives a factory
   of a `TimeWindowParticipant` (a `typing.Protocol` in
   `core/.../infrastructure/fenicsx/`, next to `FenicsxFormulation`):

   | Call | When | Contract |
   | --- | --- | --- |
   | `start(contexts, states, t0)` | before the first step | build the coupling meshes, the external-field functions (put into `context.fields`), initialise; return the first window length |
   | `max_step(now)` | before each step | upper bound of the next step (the remaining window) |
   | `before_step(now, dt)` | before each `advance` | fill the external fields for the step's new level |
   | `after_solve(now, dt)` | after each `advance` | look at the solve: a step may take two (note of PR 4) |
   | `after_step(now, dt)` | after each solved step | write data, advance; return `ACCEPT`, `REPEAT_WINDOW` or `FINISHED` |
   | `report()` | at the end | manifest entries |

3. **The marches** (`integrate`, `_march_adaptive`, and their coupled-group counterparts)
   take an optional participant: window ends become landing instants (as event instants),
   steps are bounded by `max_step`, and at a window start the march takes a **checkpoint**
   (decision 5); on `REPEAT_WINDOW` it restores the checkpoint and solves the window again.
   Writing, probes, series, `observe` and events see only steps of **converged** windows
   (buffered within the window, released at `ACCEPT`). Without a participant nothing
   changes (no cost for other models).

### 3. YAML syntax

A top-level `co_simulation` block (optional, `schema_version: 1` unchanged):

```yaml
co_simulation:
  type: precice
  participant: Solid                 # name in the preCICE configuration
  configuration: precice-config.xml  # relative to the model file
  study: transient                   # the study (and step) that is co-simulated
  step: 1
  interfaces:
    plate_top:                       # a coupling mesh: one named boundary (or a list)
      mesh: Solid-Mesh               # name in the preCICE configuration
      physics: heat                  # the physics whose field lives there
      write:
        Temperature: {field: temperature}            # K, values at the boundary nodes
      read:
        Heat-Flux: {name: q_fluid, unit: W/m^2}      # external field, read by a condition
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      top: {type: heat_flux, boundaries: plate_top, heat_flux: "q_fluid"}
```

- **Write** sources: `field: <name>` (values of a solved field, scalar or vector, in SI);
  `flux: <boundary quantity>` with `density: true` (a flux density, e.g.
  `−k∇T·n` in W/m², projected on the boundary) or `nodal: true` (the consistent
  reaction per node, W or N, for preCICE's *conservative* mapping); a vector field
  writes all components (dimension of the preCICE mesh = the model's).
- **Read** targets are external fields with a declared unit; conditions read them by
  name. For conjugate heat transfer: `heat_flux` reading the flux (Neumann side),
  `temperature` (Dirichlet side), or `convection` with
  `heat_transfer_coefficient` and `external_temperature` both read (the Robin variant,
  usually the most stable). For FSI: `traction` reading a traction (Pa) and
  `displacement` written.
- The essential condition gains one permission: its value may read an **external**
  field (not a solved one); `dirichlet` then takes the function directly and refreshes it
  in `update`.
- Units: preCICE has no units; Omphys exchanges SI values only. The declared unit of each
  read datum fixes its dimension, and validation checks it against the condition that
  reads it (ADR 0005).

### 4. Coupling mesh and data placement

The preCICE mesh of an interface is the set of **degrees of freedom of the field's space
on the named boundaries** (`boundary_dofs`, `context.py:1823`, with their coordinates),
each process giving only the dofs it owns. Read data then land directly on the dofs of a
function on the field's space (zero elsewhere): no interpolation in Omphys (preCICE maps
between the non-matching meshes), and the Neumann integral uses only the trace. P2 and P3
include the edge and face nodes. Two-dimensional models use a 2D preCICE mesh;
axisymmetric models are refused in v1 (open question 5). Connectivity (edges, triangles)
is given to preCICE when a mapping needs it (nearest-projection, RBF are fine without).

### 5. Explicit and implicit coupling, checkpoint

Both, as the preCICE configuration says (`requiresWritingCheckpoint` /
`requiresReadingCheckpoint`). The checkpoint holds everything a window changes:

- the solved fields of the co-simulated physics (or of every member of the coupled group),
  owned and ghost values;
- for second-order physics, velocity, acceleration, work and dissipated energy (as
  `coupled.py:1816-1835`);
- state variables (ADR 0038, 0042) and global variables (ADR 0043);
- the time, the adaptive controller's step and statistics, and the Newton statistics
  (so the reported counts are those of the accepted iterations; repeated iterations are
  counted separately);
- the buffered outputs of the window (dropped on restore).

**Events (ADR 0043) inside an implicit window are refused in v1** (an event that fired in
a rejected iteration would have to be undone); allowed with explicit coupling.

### 6. Time windows and the adaptive step

- The window length comes from preCICE (`getMaxTimeStepSize`); Omphys may **sub-cycle**
  (several steps per window, fixed or adaptive) and lands exactly on each window end.
  With preCICE 3 waveform data, reads take the relative time of the step's new level.
- Fixed steps: the span's step must divide the window, or the march splits the rest of
  the window (as `propose` does); a warning is noted when the span's step exceeds the
  window (Omphys then takes the window).
- Adaptive steps (ADR 0023): `max_step` becomes `min(max_step, remaining window)`;
  rejected steps never cross a window end; a failed window (step below `min_step`) stops
  the run with the window and the time in the message (preCICE then ends the partner).
- The span's end must equal preCICE's `max-time` (to the round-off), or the run is
  refused before solving.

### 7. MPI

Each rank creates the participant with its rank and size (preCICE's parallel
participants) and registers its owned boundary dofs; read and write arrays are local.
Decisions (accept, repeat, finish) come from preCICE and are the same on all ranks.
preCICE must use the same MPI as dolfinx (MPICH 5 builds exist on conda-forge, see the
facts). The verification runs each participant with `mpirun -n 2`.

### 8. Outputs and manifest

The manifest gets a `co_simulation` section: type, participant, preCICE and `pyprecice`
versions, configuration path and SHA-256, for each interface the boundaries, mesh name,
global vertex count and data written and read (with units), number of windows,
coupling iterations (total, mean and largest per window), repeated-window solves and time
spent in preCICE. preCICE's own files (`precice-<participant>-iterations.log`,
`-convergence.log`) are kept in the results folder and listed. The run report (ADR 0047)
shows the iteration history per window. Read data are written at the output instants as
ordinary fields (`<stem>_<name>`), so the received flux can be inspected.

### 9. Restrictions (refused with clear messages in v1)

- Stationary, eigenvalue and parametric-sweep studies (`co_simulation` needs one
  transient step; a sweep would need the partner restarted per point).
- More than one co-simulated step per run; a co-simulated quasi-static-only group (no
  time derivative) unless the partner is transient (allowed, warned).
- Coupling on internal interfaces (ADR 0020) and on broken fields (`BlockForms`).
- Axisymmetric models (decision 4).
- Events with implicit coupling (decision 5).
- A read datum whose dimension does not match the condition reading it; a write field
  that no physics solves; a boundary not in the model; a mesh name or data name absent
  from the preCICE configuration (checked at `start`, with the configuration file and
  the name).
- `pyprecice` missing, or a preCICE major version other than 3.

### 10. Own thin adapter, not `fenicsxprecice`

`fenicsxprecice` does not state dolfinx 0.11 support, adds SciPy and a schema package,
and assumes a user-written time loop around one function, whereas Omphys owns its loop,
its groups and its checkpoint. Its code is LGPL and would not be vendored anyway
(class 2). The own adapter uses `pyprecice` directly and only: participant creation,
mesh vertices from boundary dofs, read/write of arrays, checkpoint hooks, window control.
Estimated size: domain and schema ≈ 250 lines, adapter ≈ 500–700, core hooks in the
marches ≈ 300, tests ≈ 600 (about 1.7–1.9 thousand lines with tests). Ideas from the
upstream adapter (caching of write data, parallel vertex handling) are reused as ideas,
with credit in the docs.

### 11. Licensing and bundling

- **Not bundled in the first version.** preCICE, `pyprecice` and any partner solver are
  installed by the user into the engine environment (documented how-to); the image, the
  WSL distribution and the installers stay as they are, and `conda-lock.yml` does not
  change. Omphys's code (`omphys-cosim`) stays BSD-3-Clause and only imports `pyprecice`
  (class 2).
- When users ask for it, a later release may add preCICE to the image: `licence_inventory.py`
  already lists it from `conda-meta`, and ADR 0030 §5's source offer covers it (the
  conda-forge feedstock and the upstream tarball). That needs preCICE built against the
  locked PETSc (today 3.4.0, not 3.5.0).
- Partner solvers are never bundled; the docs point to their own installation.

### 12. Verification (rule 6)

1. **Unit tests** (no FEM): schema, settings reader, external-field names and
   dimensions, every refusal of decision 9.
2. **Loopback participant** (no preCICE, in the core's integration tests): a test double
   of `TimeWindowParticipant` that imposes windows, asks to repeat some, and feeds a known
   flux history: the solution must be **bit-identical** to the same run without repeats
   (checkpoint completeness), outputs only at converged windows, adaptive steps landing on
   window ends; serial and `mpirun -n 2`. This tests the core hook without any external
   program.
3. **Omphys–Omphys through preCICE, the primary test** (marker `cosim`, a CI job that
   installs `precice=3.4`/`pyprecice=3.4`): two Omphys processes as participants.
   (a) The `partitioned-heat-conduction` set-up (Ω = [0, 2] × [0, 1] split at x = 1,
   Dirichlet–Neumann, implicit): the error against the manufactured analytic solution
   must equal, to the coupling tolerance, that of the **monolithic** Omphys run on the
   whole domain with the same mesh and step. (b) Two 1D/2D slabs with different
   conductivities: steady state equal to the piecewise-linear analytic profile, and the
   transient equal to the monolithic two-region Omphys run to the coupling tolerance;
   explicit coupling converging at first order in the window. Serial and each participant
   with `mpirun -n 2`.
4. **Partner program, by hand or weekly:** `flow-over-heated-plate` with an open-source
   finite-volume CFD participant run as a separate process: the dimensionless interface
   temperature against the tutorial's other solid participants (and the set-up's
   literature source). Not in the PR CI.
5. **FSI** (the tutorial "perpendicular flap") when the solid module's dynamics are used
   in a window; later PR.

An example (`examples/cosim/two_slabs`, two Omphys models and a preCICE configuration)
and a how-to (`docs/how-to/co-simulate-with-precice.md`) come with the implementation.

## Alternatives considered

- **Use `fenicsxprecice`:** not stated for dolfinx 0.11, assumes a user-written loop and
  one function, extra dependencies (SciPy, a schema package), not on conda-forge; Omphys
  would still need its own checkpoint of groups, state variables and outputs. Revisit if
  upstream supports dolfinx 0.11 and exposes a loop-agnostic API (open question 3).
- **preCICE inside the core** (an infrastructure adapter in `omphys`): makes a class 2
  library part of the core's dependency surface and breaks "heavy tools are optional
  extras"; the generic participant port gives the same reach.
- **A new module kind** (`INTEGRATION`) for programs outside Omphys: cleaner taxonomy, but
  needs an amendment of ADR 0008 for one module; COUPLING with no dependency fits the
  rules as written (open question 1).
- **Bundle preCICE now:** forces preCICE 3.4 (3.5 needs PETSc 3.26), grows every artefact,
  adds a licence to track for a feature few users need at first.
- **Other coupling libraries** (MPI-based in-house exchanges, FMI/FMU for system-level
  models): preCICE is the open-source standard for surface coupling of PDE solvers with
  the widest set of adapters; FMI targets 0D/1D system models (a different future ADR).
- **Coupling two Omphys models in one process with transfers** (no preCICE): useful,
  but it is ADR 0018's "different meshes per physics" problem, with its own ADR; preCICE
  covers it between processes now.

## Consequences

- Omphys can be the solid, thermal or structural participant of a partitioned simulation
  with any preCICE-enabled code, without carrying a CFD solver.
- The core gains a generic time-window participant and external fields; both are useful
  beyond preCICE (a scripted boundary history, a future in-process transfer).
- The marches must make every per-window state restorable: a refactor of the snapshot code
  in `transient.py` and `coupled.py` into one helper, which also simplifies the adaptive
  retries.
- One more optional CI job (preCICE from conda-forge, pinned to 3.4 while dolfinx 0.11
  uses PETSc 3.25), and an item in the monthly lock refresh: check whether preCICE 3.5+
  matches the locked PETSc.
- Implementation in small PRs: (1) core: external fields, the participant protocol,
  window-aware marches and the loopback tests; (2) `omphys-cosim`: schema, adapter,
  manifest, heat (temperature, flux, Robin) and the Omphys–Omphys tests; (3) vector data
  (displacement, traction, nodal force), the FSI path; (4) how-to, example, heated-plate
  comparison.

## Implementation notes

### PR 1: the extension point in the core (2026-12-23)

The core has the domain of a co-simulated step (`omphys.domain.cosimulation`), the
participant protocol, `WindowMarch` and external fields
(`omphys.infrastructure.fenicsx.cosimulation`), and the loopback tests
(`core/tests/integration/test_cosimulation_loopback.py`). There is no `co_simulation`
block in the model file yet: it comes with the module that gives it a type (PR 2). What
the code settled, within the decisions above:

- **An external field is a node of the expression** (`ExternalDatum`), not a readable
  field: it depends on space and time, so the existing formulations put it in the
  linear right-hand side, `h(t)` goes to Newton's method, and an essential condition takes
  it, with no change in any module. It carries its dimension, so the unit checks of the
  conditions apply as they are.
- **Two time levels.** Between two levels the forms read the line
  `(1 - w) E_old + w E_new`, `w = (t - t_n) / dt`, written with the forms' time constant.
  Crank-Nicolson's old load and the consistent boundary flows then use the old values
  without a change in the time steppers.
- **The protocol** has one attribute more, `implicit` (read after `start`): only then
  are checkpoints taken and outputs buffered. The core creates the external functions
  (the forms need them before `start`), in `context.external`. `before_step` is also
  called for the trial steps and halves of adaptive stepping.
- **Several physics.** One co-simulated physics solved on its own is supported. A coupled
  group, inertia and contact interfaces are refused with a message; the marches of
  `coupled.py` get the hook in a follow-up.
- **State variables** are restored if they have `snapshot()` and `restore(saved)`: those of
  the model file (ADR 0042) do; a module's own (ADR 0038) are refused with an implicit
  participant until they do.
- **A step that is not the co-simulated one** may not solve a physics that reads external
  fields.

Checked again on 2026-12-23: conda-forge's `precice` 3.5.0 still needs PETSc 3.26 and
`precice` 3.4.0 (build `_3`) with `pyprecice` 3.4.0 (build `_1`) matches the locked PETSc
3.25.6, MPICH 5.0.1, Boost 1.90 and dolfinx 0.11.0 (a solver dry run finds them together;
nothing was installed or run); both are LGPL-3.0-or-later. Upstream has a 3.4.1 (2026-04-21) that conda-forge
does not build.

### PR 2, 2026-12-23: the module `omphys-cosim`, scalar data

The package `modules/cosim` gives the type `precice`, and the model file the block
`co_simulation`. What the code settled:

- **Two entry points per type:** `omphys.cosimulation` (domain: reads the settings and
  checks the model, needs no library) and `omphys.fenicsx.cosimulation` (the participant).
- **External fields are read inside `{expression: ...}`**, like every other name; the short
  form of decision 7's example (`heat_flux: "q_fluid"`) stays a quantity.
- **The protocol** has two methods more: `bind(residuals, fixed)`, which gives the
  participant the residual of a step, and `close()`, called once also after an error, so
  the other program is not left waiting. `after_step` runs before the state variables
  advance: the residual still is the one solved.
- **Density of a flow.** The nodal flow `r` is the residual without its integrals over the
  interface; the density solves `M q = r` with the mass matrix of the interface. On meshes
  that match, with backward Euler and an implicit scheme, two halves then solve the
  discrete problem of the whole. Where the interface meets a boundary with a fixed value,
  the shared nodes also hold that boundary's reaction: a note in the run says so.
- **The configuration is looked at first** (names, `max-time`, initial data), because
  preCICE ends the process on a wrong name.
- **A window that does not converge** is accepted by preCICE after `max-iterations`, and
  its API does not say so. The run counts those windows, warns and records them. Found in
  a test with four steps per window, where the quasi-Newton acceleration diverged while a
  constant relaxation gave the solution of the whole to 1.5e-11.
- **Not done:** vector data (PR 3); the how-to, the example and the comparison with a
  fluid solver (PR 4); mesh connectivity for `nearest-projection`; the fields read are not
  written to the results; coupled groups (`coupled.py`).
- **CI:** `.github/workflows/cosimulation.yml` adds preCICE to the locked environment and
  fails if a locked package moves (none did on 2026-12-23: 303 packages kept, `precice`,
  `pyprecice` and `cython` added).
- **PyPI:** the package is marked `Private :: Do Not Upload` and is not in
  `scripts/release.py` until its name is registered.

### PR 3, 2026-12-23: vector data

- **The core's external fields stay scalar.** A vector read is one field per coordinate
  (`t_x`, `t_y`), because the conditions of a solid take components; the adapter splits
  the vectors of preCICE.
- **Flow of a vector field:** `flux: reaction_force` stands for the components a solid
  reports, with their sign (what the surroundings do to the body).
- **Force per node:** read with `nodal: true`, it is divided by the mass matrix of the
  interface, so a `traction` applies exactly that force.
- **Not done:** inertia. `WindowMarch` refuses the generalized-alpha marches, so a fluid and
  a solid with its dynamics cannot be coupled yet: only quasi-static solids. Follow-up.

### PR 4, 2026-12-23: how-to, examples and a partner that is not Omphys

- **Examples:** `examples/cosim/two_slabs` (two Omphys models on meshes that do not match) and
  `examples/cosim/stirred_tank` (a plate and a Python program of one unknown, the water around
  it). The co-simulation job runs both; the second is checked against the exact series of a
  plate in a stirred fluid of finite volume, with one and two processes.
- **Fluid solver:** not run. OpenFOAM and SU2 are on conda-forge, their preCICE adapters are
  not (looked up on 2026-12-23), and neither solver installs next to the locked packages
  (OpenFOAM asks for another hypre, SU2 for Python 3.11 or older). The how-to describes the
  heated-plate tutorial; it stays as a check by hand (validation, item 4).
- **Crank-Nicolson:** the flow written is the mean of the step. A step solved in two halves
  (the first two, and every adaptive one) has a flow for each, and what is written is the
  mean of both: `after_solve` lets the participant see each solve. Writing that of the
  second half alone, as at first, left the water of `stirred_tank` 0.056 K from the exact
  solution instead of 0.019 K.

### PR 5, 2026-12-23: solids with inertia

`WindowMarch` also drives the generalized-alpha marches (ADR 0028), linear and Newton, with
fixed and adaptive steps.

1. **Checkpoint.** A window that is solved again needs $u$, $\dot u$, $\ddot u$ and the running
   totals of the energy balance. Velocity, acceleration and totals become one more state
   variable of the march, so the outputs of a step also see its own.
2. **Data read.** Nothing new: the loads are evaluated at $t_{n+1-\alpha_f}$ and the prescribed
   values at $t_{n+1}$, by the time constant that the external fields already follow. Inside
   a step an external field is the line between its two ends, so a load read from outside is of
   second order in the step.
3. **Force written:** the balance of the interface nodes at the end of the step,
   $r_{n+1} = M \tilde a_{n+1} + C v_{n+1} + K u_{n+1} - F(t_{n+1})$, and not that of
   $t_{n+1-\alpha_f}$: a partner with another time scheme expects the force of the end of the
   window. The acceleration of generalized-alpha follows that of the instant
   $t_{n+1} - (\alpha_f - \alpha_m) \Delta t$, so the force takes
   $\tilde a_{n+1} = a_{n+1} + (\alpha_f - \alpha_m)(a_{n+1} - a_n)$, of second order at
   $t_{n+1}$. For a linear solid with $\rho_\infty = 1$ ($\alpha_m = \alpha_f$) the mean of two
   such balances is the balance the scheme solves, so two halves give the discrete problem of
   the whole. Otherwise they differ by terms of second order in the step, like the scheme's
   own error.
4. **Tests:** the loopback participant against the built-in condition, with repeated windows
   bit for bit; two halves of a bar of two materials, pulled by a varying traction, against
   one run of the whole on the same mesh.
   Results: the loopback agrees with the built-in condition to 3e-12 (fixed and adaptive
   steps, linear and neo-Hookean). Two halves against the whole, relative to the largest
   displacement: 1.4e-11 for the linear bar with $\rho_\infty = 1$, with one and two
   processes each; with $\rho_\infty = 0.8$, 1.5e-4, 4.7e-5 and 1.3e-5 for steps of 5, 2.5
   and 1.25 ms (orders 1.69 and 1.83, tending to 2; without the correction of item 3 it was
   1.2e-3 at 5 ms); for a Saint Venant-Kirchhoff bar with $\rho_\infty = 1$, 1.8e-5,
   4.4e-6 and 1.1e-6 for the three steps (order 2). With 1.25 ms the first window moves the
   interface by some 1e-11 m, close to round-off: Newton's method there needs an absolute
   tolerance, and the coupling an absolute limit beside the relative one (with the relative
   one alone, windows 1 and 3 stopped at relative residuals of 1.4e-7 and 1.02e-9 against
   1e-9 and used all 60 iterations).
5. **Adaptive steps.** A prescribed displacement that is one line per window has a jump of
   velocity where windows meet. The estimate falls with the step there too, and the march
   goes on with short steps: 295 accepted and 65 rejected in the 8 windows of the loopback
   test. A jump of the displacement itself stops it at `min_step`. Adaptive steps were
   tested with the loopback participant only, not through preCICE.
6. **Out of it:** writing the velocity or the acceleration; contact interfaces; events.

### Addendum, 2026-12-27: a type declares its keys

The schema left the keys of each type open, so the forms of the GUI could only learn them from
the messages of the check. `CoSimulationType` takes an optional `keys` (`CoSimulationKeys`): the
keys of the block and of an interface, whether an interface names boundaries or regions, and
whether it writes. A quantity is a `ParameterSpec`, as in a boundary condition; a text, a choice
or a number is a `SettingSpec`. The complete schema (`omphys schema --modules`) lists the
installed types and, for those that declare, closes the block to unknown keys.

`schema_version` and what `omphys validate` accepts do not change: `read` still reads and checks
the settings, now with the names, choices and bounds of the declaration, and tests compare the
schema with the reader. A type without `keys` works as before and its block stays open. What an
entry of `read` or `write` holds is not declared.

### Addendum, 2026-12-27: the files of a type, checked before the run

The callable of `omphys.fenicsx.cosimulation` may have a `check_files(model, folder)`, which
returns findings with paths under `co_simulation`. `omphys validate` calls it, without the
coupling library. The type `precice` reads its XML there: names of the participant, meshes and
data, `max-time` against the length of the step, and events with an implicit scheme. A file that
is not there yet is a warning. Whether a datum is a scalar or a vector is still known only to
preCICE. The method is optional, and it is outside the domain because it reads a file.

### Addendum, 2026-12-27: what is read and written, and the flows of a physics

Two optional declarations complete the first addendum of this date, for forms and editors:

- `CoSimulationKeys` takes `read_flags`, the keys of an entry of `read` beside the core's, and
  `flux_forms`, the ways to give a boundary flow in `write`. The type `precice` declares `nodal`,
  and `density` and `nodal`.
- `PhysicsInterface` and `ConfigurablePhysics` take `boundary_flows`, the names of the consistent
  flows that the formulation reports (`BoundaryReaction`), without the component of a vector. This
  is part of the public contract of a module; the default is empty.

The complete schema carries them as `x-omphys-*` keywords, which restrict nothing, and the GUI
offers the flows of the physics. What `omphys validate` accepts does not change. A physics that
declares nothing, such as one of a third-party module, works as before: the flux is free text and
there is no message. An integration test compares the declaration of every physics of the
repository with what its formulation reports, in both directions. The integrals that a
formulation also reports (`net_radiation`, `volumetric_flow` and others) are not consistent flows,
a co-simulation cannot send them, and they are not declared.

## Open questions (for the author)

Answered by the author on 2026-12-13: all seven recommendations accepted, and they are now
part of the decision.

1. **Module kind:** `omphys-cosim` as a `COUPLING` module with no dependency, or a new
   kind for "integration with other programs"? Recommendation: `COUPLING`, no ADR 0008
   change.
2. **Bundling:** not bundled in the first version (user installs `precice=3.4` and
   `pyprecice=3.4`), or bundle in the image and WSL distribution now? Recommendation: not
   bundled; revisit when a user asks or when preCICE matches the locked PETSc in its
   latest release.
3. **Own adapter vs `fenicsxprecice`:** recommendation: own thin adapter on `pyprecice`
   (decision 10); contribute a bug report upstream if their adapter fails on dolfinx 0.11,
   but do not depend on it.
4. **Events with implicit coupling:** refused in v1 (decision 5), or undo events on
   repeat? Recommendation: refuse until a case needs it.
5. **Axisymmetric models:** preCICE has no axisymmetric meshes; a 2D mesh in (r, z)
   works for consistent data, but conservative (nodal) data must carry the 2πr weight.
   Recommendation: refuse in v1, add with a test when a case asks.
6. **Name of the YAML block:** `co_simulation` (as written) or `cosimulation`?
   Recommendation: `co_simulation`, consistent with the snake_case of other blocks.
7. **CI job:** the Omphys–Omphys preCICE tests in every PR (≈ minutes) or weekly?
   Recommendation: on PRs that touch `modules/cosim` or the marches, weekly otherwise.
