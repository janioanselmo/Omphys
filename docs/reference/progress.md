# Progress events (`--progress jsonl`)

`omphys run --progress jsonl` and `omphys sweep --progress jsonl` write, besides the usual
report, one JSON object per line to **standard error** at each event of the run: the model
validated, the mesh ready, each step of a study, each time step with its time, each
iteration of Newton's method with its residual, each point of a sweep, the warnings and
problems, and the end with the manifest written (ADR 0036 §5). A graphical interface, the
FreeCAD add-on or a script reads them while the run goes on instead of parsing the text.

```console
$ omphys run examples/thermal/copper_slab/model.yaml --progress jsonl 2> progress.jsonl
```

From Python, pass any object with an `emit(event, data)` method (a
`omphys.application.ports.progress.ProgressReporter`) as `progress=` to `api.run` or
`api.sweep`, or `api.progress_stream(stream)` for the same JSON lines. To start the engine
as a separate process and read the events as typed objects, use the engine runner:
[Run the engine from Python](../how-to/run-the-engine-from-python.md).

## Rules of the stream

- **One line, one event.** Each line is a complete JSON object, written and flushed at
  once. Lines that do not parse as JSON, or have no `progress` field, are not events:
  standard error also carries the human `ERR` lines, Python warnings and messages of
  PETSc or MPI. Skip them.
- **Every line** has `progress` (the version of the format, now `1`), `event` (its name)
  and `elapsed_s` (seconds since the stream started, monotonic).
- **Units are SI**: times in s, parameter values as `{"value": ..., "unit": ...}`.
  A number JSON cannot hold (a residual that blew up) is `null`.
- **The last line is `done`** (without `point`), also when the run fails or an unexpected
  error stops it; then `ok` is `false`, and `error` events come just before it. A process
  that dies (killed, a crash inside PETSc) ends without `done`: rely on its exit code.
- **MPI:** under `mpirun -n N` only the process of rank 0 writes, so there is one stream.
  Residuals and sizes are global, the same on every process.
- **Sweeps:** the events of each point's run carry `point` (its index, from 0) and sit
  between that point's `point_start` and `point_end`. With `--jobs` above 1 the points run
  in other processes, whose output goes to `run.log` in each point's folder: the stream
  then has only `point_end` for them.
- **Versions:** new events and new optional fields may come without a new version;
  readers ignore what they do not know. Removing or renaming a field, or changing its
  meaning, raises `progress`.

The JSON Schema of a line is {download}`progress.schema.json <progress.schema.json>`, printed also
by `omphys schema --progress`; it is generated from `omphys.application.ports.progress`.

## A transient run

Shortened (`...` stands for more time steps):

```text
{"progress":1,"event":"start","elapsed_s":0.0,"file":"slab.yaml"}
{"progress":1,"event":"validated","elapsed_s":0.21,"model":"slab","physics":["heat"],"studies":[{"name":"cooling","steps":1}],"output_dir":"results/slab"}
{"progress":1,"event":"mesh_start","elapsed_s":0.21}
{"progress":1,"event":"mesh_end","elapsed_s":0.35,"cells":40,"vertices":41}
{"progress":1,"event":"step_start","elapsed_s":0.9,"study":"cooling","step":1,"steps":1,"kind":"transient","physics":["heat"],"t_start":0.0,"t_end":10.0,"time_steps":10}
{"progress":1,"event":"time_step","elapsed_s":0.95,"study":"cooling","step":1,"physics":["heat"],"index":1,"count":10,"t":1.0,"dt":1.0,"t_end":10.0}
...
{"progress":1,"event":"step_end","elapsed_s":1.4,"study":"cooling","step":1,"files":["results/slab/cooling_heat.xdmf"]}
{"progress":1,"event":"done","elapsed_s":1.41,"ok":true,"output_dir":"results/slab","manifest":"results/slab/manifest.json","elapsed":1.2}
```

A nonlinear physics adds `newton_iteration` events (iteration 0 is the starting residual)
before each `time_step`; coupled physics solved segregated add `coupling_iteration`.

## Events

In the order they usually come. *Always* tells whether a field is in every event of that
name.

### `start`

First event of a run or a sweep, before the model is read.

| Field | Type | Always | Meaning |
| --- | --- | --- | --- |
| `file` | string | yes | The model file. |

### `validated`

The model is valid: what will be solved.

| Field | Type | Always | Meaning |
| --- | --- | --- | --- |
| `model` | string | yes | Model name. |
| `physics` | array | yes | Labels of the physics setups. |
| `studies` | array | yes | One object per study: name and number of steps. |
| `output_dir` | string | yes | Folder of the results. |

### `mesh_start`

Building and meshing the geometry starts.

### `mesh_end`

The mesh is ready.

| Field | Type | Always | Meaning |
| --- | --- | --- | --- |
| `cells` | integer | yes | Number of cells (all processes). |
| `vertices` | integer | yes | Number of vertices (all processes). |

### `step_start`

A step of a study starts.

| Field | Type | Always | Meaning |
| --- | --- | --- | --- |
| `study` | string | yes | Study name. |
| `step` | integer | yes | Step number in the study, from 1. |
| `steps` | integer | yes | Number of steps of the study. |
| `kind` | string | yes | ``stationary``, ``transient`` or ``eigen``. |
| `physics` | array | yes | Labels of the physics solved in the step. |
| `t_start` | number | no | Transient: first instant, in s. |
| `t_end` | number | no | Transient: last instant, in s. |
| `time_steps` | integer or null | no | Transient: number of time steps; ``null`` with adaptive steps. |

### `time_step`

A time step was accepted (one per step of the span with a fixed step).

| Field | Type | Always | Meaning |
| --- | --- | --- | --- |
| `study` | string | yes | Study name. |
| `step` | integer | yes | Step number in the study, from 1. |
| `index` | integer | yes | Number of the time step in the step, from 1. |
| `count` | integer or null | yes | Number of time steps of the step; ``null`` with adaptive steps. |
| `t` | number | yes | Time reached, in s. |
| `dt` | number | yes | Size of the time step, in s. |
| `t_end` | number | yes | Last instant of the step, in s. |
| `physics` | array | no | Labels of the physics solved together. |

### `newton_iteration`

An iteration of Newton's method (iteration 0: the starting residual).

| Field | Type | Always | Meaning |
| --- | --- | --- | --- |
| `iteration` | integer | yes | Iteration number, from 0. |
| `residual` | number or null | yes | Norm of the residual (l2, absolute). |
| `study` | string | no | Study name. |
| `step` | integer | no | Step number in the study, from 1. |
| `physics` | array | no | Labels of the physics solved together. |

### `coupling_iteration`

A sweep of the segregated loop of coupled physics (ADR 0018).

| Field | Type | Always | Meaning |
| --- | --- | --- | --- |
| `iteration` | integer | yes | Sweep number, from 1. |
| `residual` | number or null | yes | Largest relative residual of the members. |
| `change` | number or null | yes | Largest relative change of the members' fields. |
| `study` | string | no | Study name. |
| `step` | integer | no | Step number in the study, from 1. |
| `physics` | array | no | Labels of the physics solved together. |

### `step_end`

A step of a study is solved and its files written.

| Field | Type | Always | Meaning |
| --- | --- | --- | --- |
| `study` | string | yes | Study name. |
| `step` | integer | yes | Step number in the study, from 1. |
| `files` | array | yes | Files written by the step. |

### `warning`

Something legal but suspicious; the run goes on.

| Field | Type | Always | Meaning |
| --- | --- | --- | --- |
| `message` | string | yes | What happened. |
| `location` | array | no | Key path in the model file. |
| `line` | integer or null | no | 1-based line in the model file. |

### `error`

A problem that stops the run (validation, meshing or solving).

| Field | Type | Always | Meaning |
| --- | --- | --- | --- |
| `message` | string | yes | What is wrong. |
| `location` | array | no | Key path in the model file. |
| `line` | integer or null | no | 1-based line in the model file. |

### `done`

Last event of a run or a sweep.

| Field | Type | Always | Meaning |
| --- | --- | --- | --- |
| `ok` | boolean | yes | Whether it finished without problems. |
| `output_dir` | string or null | yes | Folder of the results. |
| `manifest` | string or null | no | Run: the manifest written; ``null`` on failure. |
| `summary` | string or null | no | Sweep: ``sweep.json``; ``null`` on failure. |
| `elapsed` | number | no | Run: seconds from start to done. |

### `sweep_start`

The sweep and every point validated; points are about to be solved.

| Field | Type | Always | Meaning |
| --- | --- | --- | --- |
| `points` | integer | yes | Number of points of the sweep. |
| `pending` | integer | yes | Points to solve (the others finished earlier). |
| `output_dir` | string | yes | Folder of the sweep. |

### `point_start`

A point of a sweep starts (points solved in this process only).

| Field | Type | Always | Meaning |
| --- | --- | --- | --- |
| `point` | integer | yes | Index of the point, from 0. |
| `points` | integer | yes | Number of points of the sweep. |
| `folder` | string | yes | Folder of the point's results. |
| `parameters` | object | yes | Swept values: SI ``value`` and ``unit`` by name. |

### `point_end`

A point of a sweep ended.

| Field | Type | Always | Meaning |
| --- | --- | --- | --- |
| `point` | integer | yes | Index of the point, from 0. |
| `points` | integer | yes | Number of points of the sweep. |
| `folder` | string | yes | Folder of the point's results. |
| `parameters` | object | yes | Swept values: SI ``value`` and ``unit`` by name. |
| `status` | string | yes | ``done``, ``skipped`` (finished earlier) or ``failed``. |
| `problems` | array | no | Why the point failed. |
