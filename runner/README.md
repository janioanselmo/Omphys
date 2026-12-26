# omphys-runner

Runs the Omphys engine (`omphys run`, `omphys sweep`) as a separate process and follows
it: serial or `mpirun -n N`; natively, in the `Omphys` WSL distribution or the developer
environment, or in Docker, as the engine file an installer wrote says; the
`--progress jsonl` events read from standard error as typed objects; cancel and timeout
that stop the whole process tree; those events summed up as a phase and a fraction
(`RunProgress`); the final `done` event and the run manifest.

Standard library only, Python 3.11 or newer, no GUI toolkit: the FreeCAD add-on keeps a
copy of it and the Omphys GUI (ADR 0036) builds on it. Design: ADR 0036, section 5.
Guide: <https://janioanselmo.github.io/Omphys/how-to/run-the-engine-from-python.html>.

On PyPI from release 1.0.0 (`pip install omphys-runner`); until then, install
it from the repository: `pip install -e runner`.

```python
from omphys_runner import EngineRun, RunnerConfig, progress_arguments

run = EngineRun(RunnerConfig(mode="native"), progress_arguments("run", "model.yaml"), ".")
for item in run.start():
    print(item)
outcome = run.wait()
print(outcome.ok, outcome.manifest)
```
