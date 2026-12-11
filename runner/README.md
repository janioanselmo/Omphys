# omphys-runner

Runs the Omphys engine (`omphys run`, `omphys sweep`) as a separate process and follows
it: serial or `mpirun -n N`; natively, in the `Omphys` WSL distribution or the developer
environment, or in Docker, as the engine file an installer wrote says; the
`--progress jsonl` events read from standard error as typed objects; cancel and timeout
that stop the whole process tree; the final `done` event and the run manifest.

Standard library only, Python 3.11 or newer, no GUI toolkit: the FreeCAD add-on keeps a
copy of it and the Omphys GUI (ADR 0036) builds on it. Design: ADR 0036, section 5.
Guide: <https://janioanselmo.github.io/Omphys/how-to/run-the-engine-from-python.html>.

Not on PyPI yet (marked `Private :: Do Not Upload` until its trusted publisher is set
up); install from the repository: `pip install -e runner`.

```python
from omphys_runner import EngineRun, RunnerConfig, progress_arguments

run = EngineRun(RunnerConfig(mode="native"), progress_arguments("run", "model.yaml"), ".")
for item in run.start():
    print(item)
outcome = run.wait()
print(outcome.ok, outcome.manifest)
```
