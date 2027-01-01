# Co-simulate with another program

Solve a transient step of a model together with another program, a fluid solver or your
own code for example: the two exchange temperatures and heat flows, or displacements and
forces, on a shared boundary, and [preCICE](https://precice.org) carries the data between
them (ADR 0053). Every key of the block is in the
[model file reference](../reference/model-couplings.md#co-simulation-with-another-program).

Two examples run as they are:

- [`examples/cosim/two_slabs`](https://github.com/janioanselmo/Omphys/tree/main/examples/cosim/two_slabs):
  two Omphys models, the two halves of a wall;
- [`examples/cosim/stirred_tank`](https://github.com/janioanselmo/Omphys/tree/main/examples/cosim/stirred_tank):
  an Omphys model and a Python program of about 70 lines, the starting point to couple your own.

## Install preCICE

preCICE is optional and does not come with Omphys. In the engine's environment (called
`omphys` here), with `--freeze-installed` so that nothing else changes version:

```bash
micromamba install -n omphys -c conda-forge --freeze-installed "precice=3.4" "pyprecice=3.4"
```

The module must be installed too, `pip install omphys-cosim` (on PyPI from 1.3.0;
before that, `pip install -e core -e modules/cosim` in a checkout); `omphys modules` lists it. `omphys validate`
does not need preCICE.

## Choose which side takes what

On the shared boundary one side takes the **value** (temperature, displacement) and gives the
**flow** (heat flow, force); the other takes the flow and gives the value. The choice decides
whether the iterations converge:

- **Mechanics:** the *softer* side takes the displacement and gives the force; the stiffer
  side takes the force. The other way round the iterations grow. With a fluid, the fluid
  takes the displacement.
- **Solids with inertia** (`dynamics: dynamic`): the *lighter* side takes the displacement as
  well. With short windows it is the masses at the interface that decide, more than the
  stiffnesses.
  Give an adaptive step an `absolute_tolerance` when the solid starts from zero
  displacement, or its first step is refused down to `min_step`. A hyperelastic solid that
  has hardly moved yet (some 1e-11 of its size) may need a `solver: {absolute_tolerance: ...}`
  too, because its residual is then all round-off.
- **Heat:** the side that *conducts worse* takes the temperature and gives the heat flow. In
  `two_slabs`, steel takes the temperature and aluminium the flow.
- **Between the two**, both sides can exchange both, with a Robin condition (see `Read` in the
  reference).

## Write the block in the model

```yaml
co_simulation:
  type: precice
  study: quench
  participant: Plate                    # this program's name in the preCICE file
  configuration: precice-config.xml     # relative to the model file
  interfaces:
    wet:                                # a boundary of the model
      physics: heat
      mesh: Plate-Mesh                  # its mesh in the preCICE file
      read:
        Water-Temperature: {name: T_water, unit: K}
      write:
        Heat-Flow: {flux: heat_flow, nodal: true}
```

What is read is a name for the expressions of the boundary conditions:

```yaml
external_temperature: {expression: T_water}
```

Write `{expression: T_water}` even for the name alone; `external_temperature: T_water` is
taken as a quantity and refused. For a solid, `vector: true` gives one name per coordinate,
and the force that one body gives is the opposite of the one the other needs:
`traction_x: {expression: "-t_x"}`.

## Write the preCICE configuration

Both programs read the same XML file. Start from the one of an example; the
[preCICE documentation](https://precice.org/configuration-overview.html) explains each
element. What matters with Omphys:

- **Units.** preCICE has none. Omphys gives and expects SI: K, W/m², m, N.
- **`max-time`** is the length of the co-simulated step.
- **`dimensions`** of the mesh is that of the model (2 for a 1D model).
- **The mapping goes with the data.** A density (`density: true`, W/m² or Pa) or a value takes
  a `consistent` mapping; what leaves through each node (`nodal: true`, W or N) takes a
  `conservative` one, which keeps the total.
- **Meshes that do not match** take a radial basis function mapping, exact for linear data:

  ```xml
  <mapping:rbf-global-direct
    direction="read" constraint="consistent"
    from="Aluminium-Mesh" to="Steel-Mesh" x-dead="true">
    <basis-function:thin-plate-splines />
  </mapping:rbf-global-direct>
  ```

  `x-dead="true"` is for an interface with a single `x`; use `y-dead` or `z-dead` for the
  others. `nearest-projection` works as `nearest-neighbor`, since Omphys does not give the
  edges and faces of its mesh yet.
- **Initial value.** Add `initialize="true"` to the `exchange` of a temperature. Without it the
  first window starts from zero, 0 K.
- **`exchange-directory`** of `m2n:sockets` is where the programs find each other. A relative
  path counts from the folder each program *runs in*, and must lead both to the same folder:
  `"."` when they run in the same one, `".."` when each runs in its own subfolder.

- **Time scheme of the model.** With `backward_euler` the flow written is that of the end of the
  step. With `crank_nicolson` it is the mean of the step, right for a partner that adds it up
  over the window, as `tank.py` does. Use `backward_euler` in both when the partner is another
  Omphys.
- **Inside a step** Omphys reads a field as the line between its values at the two ends: second
  order in the step. Shorten the window if what the partner gives varies fast.

Use an implicit scheme (`coupling-scheme:serial-implicit`) with a convergence measure for
each data. An explicit scheme solves each window once; it costs less, but the two sides
agree only to the first order in the window, and it may diverge.

Starting from rest, the first windows exchange values close to zero, and a relative measure
then asks for differences below round-off: the residual stops falling and the window uses all
its iterations. Give an absolute limit too, small beside the largest value you expect
(in the unit of the data, and more than 1e-14, which preCICE takes for zero):

```xml
<absolute-or-relative-convergence-measure abs-limit="1e-10" rel-limit="1e-6"
    data="Displacement" mesh="Solid-Mesh" />
```

## Start the two programs

Each program is started on its own, in any order, and waits for the other:

```bash
cd examples/cosim/stirred_tank
omphys run model.yaml &
python tank.py
wait
```

or in two terminals. Each may use its own number of processes
(`mpirun -n 2 omphys run model.yaml`). With more than one process, preCICE accepts only two
kinds of mapping, `direction="read" constraint="consistent"` and
`direction="write" constraint="conservative"`; ask for the others on the other side, by
giving the mapping to the other participant.

If both wait for ever, `exchange-directory` leads them to different folders, or one of them
stopped: look at its output. A folder `precice-run` left by a run that was interrupted can
be deleted.

## Check that it converged

preCICE goes on to the next window after `max-iterations`, converged or not. Omphys counts
those windows and warns at the end of the run:

```text
WARNING: co-simulation: 3 time window(s) used all the 30 iterations that the preCICE
configuration allows, so the two sides may not agree there and the results may be wrong
```

The results folder then has `precice-<participant>-convergence.log`, with the residual of each
iteration (written by the second participant of the scheme), and
`precice-<participant>-iterations.log`, with their number in each window. What to change, in
this order:

1. which side takes the value (see above);
2. the acceleration: `acceleration:aitken` or `acceleration:constant` with a relaxation of 0.5
   or less. `acceleration:IQN-ILS` needs fewer iterations, but may diverge when the model takes
   several steps in a window;
3. the length of the window;
4. `max-iterations`, if the residual was still falling;
5. an absolute limit in the measure, if the residual stopped falling in the first windows (see
   above).

## Read the manifest

`manifest.json` has, under `engine`, the entry `co_simulation`:

| Key | What it says |
| --- | --- |
| `participant`, `coupling_library` | The name in the coupling and the version of preCICE. |
| `configuration`, `configuration_sha256` | The XML file and its hash, to know later which one was used. |
| `interfaces` | The boundaries, the number of vertices, and what was read and written. |
| `windows`, `iterations`, `iterations_mean`, `iterations_max` | How many windows, and how many times they were solved. |
| `windows_at_max_iterations` | Windows that may not have converged: 0 in a good run. |
| `coupling_library_time_s` | Time inside preCICE, most of it waiting for the other program. |

preCICE also leaves a folder `precice-profiling` where each program ran, with the times of
its steps; the [tools of preCICE](https://precice.org/docs/tooling/performance-analysis/) read
it. Omphys does not use it, and it can be deleted.

## Couple your own program

`examples/cosim/stirred_tank/tank.py` is a complete partner. The loop of any other is the
same:

```python
participant = precice.Participant("Water", "precice-config.xml", 0, 1)
vertices = participant.set_mesh_vertices("Water-Mesh", points)
if participant.requires_initial_data():
    participant.write_data("Water-Mesh", "Water-Temperature", vertices, temperature)
participant.initialize()
while participant.is_coupling_ongoing():
    if participant.requires_writing_checkpoint():
        ...  # save the state
    dt = participant.get_max_time_step_size()
    flow = participant.read_data("Water-Mesh", "Heat-Flow", vertices, dt)
    ...  # solve one step of dt
    participant.write_data("Water-Mesh", "Water-Temperature", vertices, temperature)
    participant.advance(dt)
    if participant.requires_reading_checkpoint():
        ...  # not converged: go back to the saved state
participant.finalize()
```

A program in another language does the same with the C++, C, Fortran, Julia or MATLAB
interface of preCICE.

## Couple a fluid solver

*Not tested by this project yet.* conda-forge has OpenFOAM and SU2 but not their preCICE
adapters, which are compiled against the solver; and neither solver fits in the engine's
environment (OpenFOAM wants another hypre, SU2 another Python). Install the solver and its adapter
apart, following the [preCICE documentation](https://precice.org/docs/adapters/overview/): the two programs only
share the configuration and the exchange folder, so each may live in its own environment.

A good first case is the preCICE tutorial
[flow over a heated plate](https://precice.org/tutorials-flow-over-heated-plate.html). Its
solid is a heat problem, and its `precice-config.xml` asks for this block, with the model in a
folder next to that of the fluid:

```yaml
co_simulation:
  type: precice
  study: main
  participant: Solid
  configuration: ../precice-config.xml
  interfaces:
    top:
      physics: heat
      mesh: Solid-Mesh
      read:
        Temperature: {name: T_fluid, unit: K}
      write:
        Heat-Flux: {flux: heat_flow, density: true}
```

with `{type: temperature, boundaries: top, temperature: {expression: T_fluid}}` on that
boundary. Check the sign of the flow in the other program: Omphys gives it positive *outwards*,
which is the flow that enters the other side, and the OpenFOAM adapter reads and writes it in
the same way. Run the
fluid alone with a fixed temperature first, and compare its heat flow with a known result:
an error of the fluid is hard to see once the two are coupled.

## Limits

One physics, solved on its own in that step; no contact interfaces, no mixed
displacement-pressure form, no axisymmetric model, no events with an implicit scheme, no
sweep. The velocity and the acceleration of a solid are not written.
