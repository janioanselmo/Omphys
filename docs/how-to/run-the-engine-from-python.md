# Run the engine from Python and follow its progress

`omphys-runner` (import `omphys_runner`) starts `omphys run` or `omphys sweep` as a
separate process, reads its [progress events](../reference/progress.md) while it goes on,
and gives back how it ended: the `done` event and the manifest written. It is what the
Omphys GUI (ADR 0036) and the FreeCAD add-on use; a script can use it too. It needs only
the standard library (Python 3.11 or newer) and no GUI toolkit, and works with every way
of reaching the engine: native (Linux, macOS), the `Omphys` WSL distribution or the
developer environment on Windows, and Docker.

Install it from PyPI (from release 1.0.0 on) or, before that, from the repository:

```console
$ pip install omphys-runner      # from release 1.0.0 on
$ pip install -e runner          # from a checkout of the repository
```

## 1. Say how to reach the engine

A `RunnerConfig` names the mode and the programs. An installer writes an
[engine file](use-on-windows.md) (`%APPDATA%\Omphys\engine.json` on Windows); read it and
turn it into a configuration:

```python
from omphys_runner import RunnerConfig, config_from_engine_file
from omphys_runner import engine_file

engine = engine_file.read()  # None when no installer ran
config = config_from_engine_file(engine) if engine else RunnerConfig()
```

`RunnerConfig()` alone is the developer setup: `wsl` mode with micromamba on Windows,
`native` elsewhere. `RunnerConfig(mode="native", executable="/path/to/omphys")` names a
conda environment; `timeout=` (s) stops runs that take longer.

## 2. Run and follow

`progress_arguments` builds the arguments with `--progress jsonl`; paths are relative to
the working folder. Iterate an `EngineRun` to get the events (typed dataclasses) and the
other output lines (`OutputLine`, for a log) as they come:

```python
from omphys_runner import EngineRun, OutputLine, progress_arguments
from omphys_runner.progress import Done, MeshEnd, RunError, TimeStep

run = EngineRun(config, progress_arguments("run", "model.yaml", "results"), r"F:\case")
for item in run.start():
    if isinstance(item, MeshEnd):
        print(f"mesh: {item.cells} cells")
    elif isinstance(item, TimeStep):
        print(f"t = {item.t:g} s ({item.fraction:.0%})")
    elif isinstance(item, RunError):
        print(f"error at {item.location}: {item.message}")
    elif isinstance(item, OutputLine):
        print(item.text)
outcome = run.wait()
print(outcome.ok, outcome.manifest)  # F:\case\results\manifest.json
```

`processes=2` runs `mpirun -n 2 omphys ...` in the engine's environment (only rank 0
writes events, so there is one stream). For a sweep, `progress_arguments("sweep", ...)`;
the events of each point carry `point`, and `outcome.manifest` is the sweep's
`sweep.json`.

The blocking form calls back in the calling thread, for a worker thread of a GUI:

```python
from omphys_runner import Cancellation, run_engine

cancel = Cancellation()  # cancel.cancel() from the GUI thread
outcome = run_engine(config, arguments, folder, on_event=show, on_output=log, cancellation=cancel)
```

## 3. Cancel and time out

`run.cancel()` (or `Cancellation.cancel()`), from any thread, stops the run's **own
process tree** and nothing else: on Linux and macOS the engine starts in a process group of
its own, which gets `SIGTERM` and, 5 s later, `SIGKILL`, so `mpirun` and every rank stop
together; on Windows the tree is ended from the started program down (`taskkill /T /F`),
and ending `wsl.exe` ends the Linux processes it started; a Docker container is stopped by
name (`docker stop`, then `docker rm -f`). A process from a `popen` factory of your own
that did not get a group of its own is stopped alone. A timeout stops the run the same way.

## 4. Read the outcome

| `RunOutcome` | Meaning |
| --- | --- |
| `ok` | exit code 0 and `done.ok` |
| `done` | the last `done` event (not a sweep point's); `None` if the engine ended without one |
| `crashed` | ended on its own without `done` (killed, a crash in PETSc): rely on the exit code |
| `process.cancelled`, `process.timed_out`, `process.code` | how the process ended |
| `errors`, `warnings` | the `error` and `warning` events, with their key path and line |
| `manifest`, `output_dir` | paths as the caller sees them (`/mnt/f/...` from WSL becomes `F:\...`) |
| `invalid` | lines that claimed to be events but broke the schema |

## What the reader does with odd lines

- Lines that are not JSON objects with a `progress` field (the human `ERR` lines, Python
  tracebacks, PETSc and MPI messages, a line cut off by a crash) are `OutputLine`s with
  `stream="stderr"`, never errors.
- An event name it does not know, in version 1, is an `UnknownEvent` (a newer engine:
  new events keep the version); fields it does not know are kept in `event.raw`.
- A line of another version, or a known event with a missing field or a field of the
  wrong type, is an `InvalidEvent` with the reason; it is collected in `outcome.invalid`.

The event classes mirror the core's definition (`omphys schema --progress`); a test
compares the two, so they change together.

## The copy in the FreeCAD add-on

FreeCAD's Python cannot install packages offline, so the add-on keeps a copy of the
runner in `omphys_freecad/_runner/`. After changing `runner/src/omphys_runner/`, refresh
it; a unit test fails while the two differ:

```console
$ uv run python scripts/vendor_runner.py
```
