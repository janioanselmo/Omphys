# Use Omphys on Windows (WSL2)

FEniCSx does not run natively on Windows, so the solver runs inside WSL2
(Windows Subsystem for Linux). The core (`omphys validate`, `omphys modules`)
also runs natively on Windows with `uv`.

## 1. Install WSL2 with Ubuntu (once)

In PowerShell as administrator:

```powershell
wsl --install -d Ubuntu
```

Restart if asked and create a Linux user. Check with `wsl -l -v` (version 2).

## 2. Create the FEM environment

Open Ubuntu (or run `wsl` in a terminal), go to the repository, which Windows
drives expose under `/mnt` (e.g. `F:\Projects\Omphys` is `/mnt/f/Projects/Omphys`),
and run:

```bash
bash scripts/setup-wsl.sh
```

The script needs no `sudo`. It installs micromamba in `~/.local/bin`, creates
the conda-forge environment `omphys` (FEniCSx, PETSc, MPICH, Gmsh, PyVista;
about 1 GB) in `~/micromamba`, installs Omphys in editable mode and runs the
integration tests. Running it again updates the environment.

## 3. Use it

```bash
export MAMBA_ROOT_PREFIX=~/micromamba
eval "$(~/.local/bin/micromamba shell hook -s bash)"
micromamba activate omphys

omphys validate examples/thermal/copper_slab/model.yaml
omphys run examples/thermal/steel_wall/model.yaml   # see "Run a model"
pytest -m integration                 # FEM stack checks
mpirun -n 4 python -m pytest -m integration
```

Without activating, prefix single commands with
`~/.local/bin/micromamba run -n omphys`.

## Notes

- Files under `/mnt/c`, `/mnt/f`... are slower than the Linux file system. For
  large runs, write results to `~/` or copy the repository there.
- ParaView for Windows opens result files written inside WSL through
  `\wsl$\Ubuntu-26.04\home\<user>\...` (use your distribution's name).
- Checked on 2026-12-08 with Ubuntu 26.04 and dolfinx 0.11.0.
