# ADR 0087: The linear solver may run on an NVIDIA graphics card, as an optional extra

- **Status:** Proposed (a draft: no code before version 2.0, by decision of the author on 2026-12-29)
- **Date:** 2026-12-31
- **Ticket:** `GPU_SOLVER`
- **Relates to:** ADR 0084, 0080 and 0077 (iterative solvers), ADR 0033 (flow), ADR 0050 (third-party tools by
  licence), ADR 0055 (performance study), ADR 0030 (installers), ADR 0056 (versions of the schema)

Every statement here is of one of three kinds: **confirmed** (with its source, all read on 2026-12-31, or measured
on the author's PC that day), **proposed**, or **to measure**. Nothing was installed and no solve was run on a card.

## Context

The author asked for models solved on a graphics card, NVIDIA with CUDA in particular. Omphys assembles with dolfinx
0.11 and solves with PETSc 3.25.6, both from conda-forge with MPICH, on the processor.

### What a faster solver could give

**Confirmed**, from the published series of ADR 0055
([2026-12-24, i7-8565U](https://github.com/janioanselmo/Omphys/tree/main/benchmarks/performance/results/2026-12-24-i7-8565U)),
one process, `linear_solver: iterative`, the largest 3D cases:

| Case | Unknowns | Whole run | Linear solver | Mesh | Ceiling |
| --- | --- | --- | --- | --- | --- |
| Heat, P2 | 404 918 | 26.6 s | 38 % | 45 % | 1.6 |
| Heat in time, P2, 10 steps | 404 918 | 46.1 s | 55 % | 29 % | 2.2 |
| Solid, P1 | 155 757 | 21.7 s | 27 % | 60 % | 1.4 |
| Solid, P2 | 164 838 | 30.9 s | 77 % | 15 % | 4.4 |

The *ceiling* is arithmetic, not a forecast: how many times faster the whole run would be if the linear solver took no
time at all. At these sizes it is low for heat, and the mesh is the larger part. **To measure:** the same fractions
from one million unknowns on, for Newton's method, long transients and a flow, none of which is in that series.

### PETSc on a card

**Confirmed:**

- The types are `aijcusparse` for matrices and `cuda` for vectors. All Krylov methods but `KSPIBCGS` run on the card,
  "parts of most preconditioners" do, and GAMG does "after setup" ([PETSc FAQ][faq]).
- Selecting these types does not move the assembly: the application's own code stays on the processor
  ([roadmap][roadmap]). For assembly on the card PETSc offers `MatSetValuesCOO`.
- PETSc recommends "millions of unknowns per GPU" when several cards are used ([FAQ][faq]).

What each solver of Omphys would do there, from the [source of PETSc 3.25.6][src]:

| Preconditioner | Used in Omphys by | On the card |
| --- | --- | --- |
| GAMG, default smoother (Chebyshev with Jacobi, `gamg.c`) | `iterative`, symmetric matrix | The cycles, yes. The graph of the setup is built on the processor ([Adams 2026][adams]), and so is the small LU of the coarsest level, by default |
| ILU(0) | smoothers of a flow (ADR 0077), one per process | Factorised and applied on the card, only in the natural ordering (`aijcusparse.cu`) |
| ILU(1) | matrix that is not symmetric (ADR 0084) | Factorised on the **processor**, applied on the card; the PETSc authors "observed better performance" solving these triangles on the processor, and say that more fill makes them worse |
| BoomerAMG (hypre) | `fieldsplit`, pressure of a flow | Only if hypre itself was compiled with CUDA ([PCHYPRE][pchypre]) |
| AmgX | not used | Yes, NVIDIA only; BSD-3-Clause ([AmgX][amgx]); compiled with PETSc |
| MUMPS | `direct`, the default | No, in the version installed (5.8.2). MUMPS 5.9.0 adds "possibility to expose activities on GPUs" ([changelog][mumps]); conda-forge is still at 5.8.2 |
| SuperLU_DIST | not used | Its factorisation, if compiled with CUDA (`superlu_dist.c`) |
| cuSPARSE LU | not used | PETSc's own page says it "does NOT support direct solver operations" |

NVIDIA has a direct solver, [cuDSS][cudss]. It is not open source, and no interface to it was found in the changes of
PETSc 3.25 and 3.26. **So the default solver of Omphys gains nothing**, and of the iterative ones the symmetric case
(heat, electric currents, small-strain solid) is the one that fits a card.

### Packages

**Confirmed**, from the [feedstock of PETSc][feedstock], the package index and `micromamba create --dry-run`:

- conda-forge has PETSc and petsc4py with CUDA, for MPICH and Open MPI, real and complex. PETSc 3.25.6, the version of
  Omphys, exists as `cuda12_real` (compiled with CUDA 12.9) and `cuda13_real`. The CUDA 13 build needs glibc 2.28.
- **They do not install beside dolfinx 0.11.** Its package requires `petsc * real_*`, which excludes `cuda12_real_*`;
  both dry runs ended with "Could not solve for environment specs". Without dolfinx, both resolve.
- The maintainers discuss that the exclusion may be needless
  ([petsc-feedstock 268](https://github.com/conda-forge/petsc-feedstock/issues/268), open): PETSc compiled with CUDA
  only adds symbols. Tests of petsc4py passed that way, on a machine without a card.
- hypre and SuperLU_DIST have no CUDA variant there, so with these packages only GAMG and the simple preconditioners
  would use the card.
- Until PETSc 3.25 a CUDA build needs a library of the driver to start; 3.26 no longer does ([changes][ch326]). With
  3.25, an environment with CUDA may therefore not even open on a PC without a card. dolfinx 0.12 came out on
  2026-12-11, and its feedstock has open pull requests for it and for PETSc 3.26.

### Assembly on the card

**Confirmed:** [cuDOLFINx][cudolfinx] is a separate Python package, LGPL-3.0, last release 0.10.0.post1 (2026-04-10; a tag post2 exists). It
asks for dolfinx **0.10.0**, a PETSc with CUDA and CUDA 12, says that the conda and Docker packages of dolfinx do not
serve, and only assembles: the solver is PETSc's. No version for dolfinx 0.11 was found. The FEniCS project has
[dolfinx-gpu-solvers][fgpu] (MIT; "under development", no release) and
[benchmark-dolfinx](https://github.com/ukri-bench/benchmark-dolfinx) (matrix-free Poisson on hexahedra, a benchmark
and not a library).

### WSL2, drivers and old cards

**Confirmed:**

- Only the **Windows** driver is installed; WSL2 receives it as `libcuda.so`. A Linux driver must not be installed
  inside WSL, because it overwrites that one. The CUDA libraries go inside WSL ([guide][wsl]).
- In WSL2 a GeForce or RTX card in WDDM mode works, a **data centre card does not**, managed memory is not complete and
  pinned memory is limited (same guide).
- CUDA 13 dropped Maxwell, Pascal and Volta, in the compiler and in the libraries, cuSPARSE among them
  ([notes of 13.0][cuda13]). The last series for them is 12; its latest is 12.9.2, of May 2026 ([archive][archive]).
- The author's PC: GeForce MX150, 2 GB, driver 581.80, compute capability 6.1 (Pascal), PCIe 3.0 x4, seen from Windows
  and from WSL2 by `nvidia-smi`. So it takes **CUDA 12.9 at most**, although `nvidia-smi` prints "CUDA Version: 13.0",
  which is what the driver accepts and not what the card can run.

### Licence and size

**Confirmed**, from the [EULA][eula] (version of 2026-01-26):

- Open source programs under a licence approved by the OSI may be developed and tested with the SDK (1.1.6).
- The libraries of Attachment A (the runtime, cuBLAS, cuSPARSE, cuSOLVER among them) may be distributed inside an
  application with "material additional functionality", if only that application uses them (1.1.2), and not as a
  stand-alone product, nor so that the SDK falls under an open source licence (1.2).
- Installing PETSc 3.25.6 with CUDA from conda-forge downloads about **1 GB**, most of it cuBLAS (468 MB), cuSPARSE
  (209 MB) and cuSOLVER (205 MB). The whole engine of today is 0.66 GB (ADR 0030). NVIDIA's installer of the full
  toolkit 12.9.1, needed only to compile, has 5.9 GB.

**Our reading, not legal advice:** BSD-3-Clause code of Omphys that calls PETSc is not affected. But CUDA is not open
source, and rule 4 of ADR 0050 says of such tools "not used, not bundled": the extra **needs an exception to that
rule**, which the author gave on 2026-12-31 (*Choices to confirm*, 1). Bundling the libraries is allowed under conditions that a WSL distribution,
whose user has a shell and may call them from anything, makes doubtful.

### Double precision and published gains

**Confirmed:** on consumer cards double precision runs at 1/64 of single precision (RTX 4090, [Ada][ada]; RTX 5090,
[Blackwell][blackwell]); a data centre A100 has 9.7 TFLOPS of it ([A100][a100]). Omphys solves in double precision.
That is less decisive than it seems: algebraic multigrid is limited by the memory, and all runs of [Adams 2026][adams]
used under 5 % of the peak of an A100. **Our estimate, to measure:** a sparse product moves 12 bytes for two
operations, so the 1008 GB/s of an RTX 4090 feed at most 0.17 TFLOPS, below its 1.3 of double precision.

Gains measured **by others, on their machines**. None says what Omphys would gain:

| Case | Card | Processor | Result |
| --- | --- | --- | --- |
| Heart tissue, bidomain, structured and ventricle meshes, BoomerAMG ([Centofanti and Scacchi 2023][bido]) | V100 16 GB, four per node | POWER9, 32 cores per node | elliptic system 3.6 and 3.2 times faster (their conclusion). GAMG on the cards: out of memory, "suboptimal use" |
| The same, 128 × 128 × 64 elements, whole beat (their table 10) | 4 V100 | 32 cores | 0.11 s against 0.24 s per solve, BoomerAMG on both |
| Heart cells, FEniCSx 0.9, P1, 3.39 million unknowns, realistic mesh, BoomerAMG ([Centofanti et al. 2026][emi]) | 1 GH200 | 144 Grace cores | solver 0.70 s against 1.57 s |
| The same work, regular mesh, 2.12 million | 1 GH200 | 144 Grace cores | solver **slower**: 1.41 s against 0.39 s |
| Assembly only, cuDOLFINx ([Pachev, Trotter and Baratta 2026][cubook]) | GH200 | "a multi-core CPU node" | "up to 40 times"; abstract read, not the chapter |

In the third work a mesh of 6.6 million unknowns did not fit in one card.

## Options

| | Option | For | Against |
| --- | --- | --- | --- |
| A | Nothing | No cost | Large 3D models stay on the processor |
| B | **PETSc with CUDA, assembly on the processor** | Same equations, same assembly, same Krylov methods; small change; cards of other makers later by the same way | The matrix is copied at each assembly; needs packages that do not install today |
| C | B and cuDOLFINx | Removes the copy and speeds up the assembly | Tied to dolfinx 0.10; the forms of every module would have to be checked; LGPL is fine |
| D | AmgX through PETSc | Setup on the card too | One more library to compile; NVIDIA only |
| E | cuDSS, a direct solver on the card | Helps `direct`, the default | Not open source, no PETSc interface found, factors of 3D models are what does not fit in a card |
| F | A matrix-free solver of our own | Best use of a card at high order | Another engine; against the use of FEniCSx (ADR 0002) |

## Proposed decision

**Option B, as an optional extra, after 2.0, by stages that may each end the work.** C is considered only if B is
adopted and the assembly is then what takes the time; D only if the setup of GAMG is.

**Without a card nothing changes:** the same packages, the same numbers, no new dependency of `omphys` or its modules.
The default installers do not carry CUDA. The extra is a second locked environment, for example `omphys-gpu`, that
downloads the CUDA packages from conda-forge on the user's request, so that Omphys distributes none of them.

**In the model file**, one optional key (compatible, ADR 0056):

```yaml
solver:
  linear_solver: iterative
  device: gpu        # cpu (default) or gpu
```

- `cpu` is the default, and what every existing file means.
- `gpu` is an order. If it cannot be obeyed the run **stops** before the mesh when it can, and never changes to the
  processor in silence.
- **No `auto` for now.** From which size a card pays is unknown, and depends on the card. If stage 3 finds a clear
  threshold, a *note* of the run may suggest `gpu`, as ADR 0080 does for `iterative`; `auto` would need its own decision.
- The validation refuses `device: gpu` with `direct`, and at first with `fieldsplit`, with a flow and on eigenvalue
  steps. A matrix found not to be symmetric (ADR 0084) stops the run with a message, until measured.

Messages, for example:

- *"`device: gpu` needs PETSc compiled with CUDA, and this environment has none. Install the GPU environment (link), or
  use `device: cpu`."*
- *"`device: gpu`: no NVIDIA card was found. `nvidia-smi` must list one; in WSL2 the driver is the one of Windows."*
- *"The card has 1.9 GB free and ran out of memory with 1 200 000 unknowns. Use `device: cpu` or a coarser mesh."*

The manifest records the device, the name and memory of the card, the driver and the version of CUDA. The report says it
in one line.

**In the layers:**

| Layer | What enters |
| --- | --- |
| `domain/study` | `Device` (`cpu`, `gpu`), a field of `SolverSettings`, and the refusals above. Pure Python |
| `application/dto` | The key `device` of `SolverDoc` and its conversion |
| `application/ports` | `AcceleratorProbe`: is there a card, its name, its free memory. A use case asks it before the mesh |
| `infrastructure/fenicsx` | `accelerator.py`: the probe through PETSc, and the copy of the system to the card. `petsc_options` in `backend.py` stays the one place that chooses the method |
| `interfaces/cli` | Connects the probe; shows the message |
| Modules | Nothing. No physics knows about the card |

The matrix is created today by dolfinx in many places (`backend.py`, `transient.py`, `coupled.py`, `nonlinear.py`,
`constraints.py`, `elimination.py`). dolfinx takes the PETSc type in `kind`, but several of these use the arrays of the
matrix or of its vectors on the processor. The proposal is **not** to change them: the system is assembled as today and
copied where the solver is prepared, in `prepare_linear_solver` (`krylov.py`). It costs one more matrix in the RAM or
one more copy, to be measured in stage 2.

**Not tested**, a sketch of that copy:

```python
# NOT TESTED. Assembled on the processor, solved on the card.
from petsc4py import PETSc

if not PETSc.Sys.hasExternalPackage("cuda"):
    raise SimulationError("`device: gpu` needs PETSc compiled with CUDA ...")

on_card = matrix.convert("aijcusparse", PETSc.Mat())  # a new matrix; `matrix` stays as it is
on_card.setNearNullSpace(matrix.getNearNullSpace())  # rigid motions of a solid, for GAMG
b, x = on_card.createVecs(side="left"), on_card.createVecs(side="right")  # of type cuda
solver.setOperators(on_card)

# At each solve; after a new assembly, first copy the values of `matrix` into `on_card`.
rhs.copy(b)
solver.solve(b, x)
x.copy(solution)
```

with the options of today (`ksp_type: cg`, `pc_type: gamg`) and, with the MPICH of conda-forge, probably
`use_gpu_aware_mpi: 0`.

## Stages

Each ends in a written result. The work **stops** at the first stage whose condition fails, and this ADR is then closed
with the reason.

| Stage | Work | Goes on if | Stops if |
| --- | --- | --- | --- |
| 0 | Survey of the test server (below) | It meets the minimum | It does not, and no other machine is at hand |
| 1 | Fraction of the linear solver in large 3D models, on the processor, with `benchmarks/performance`. No card needed | At least 60 % (ceiling 2.5) in two of the three physics, at a size users have | Less than 40 % (ceiling 1.7) in all: work on the mesh and the assembly instead |
| 2 | An environment with dolfinx and PETSc with CUDA, on its own prefix, not `omphys`. The sketch above in a script, first on the MX150 | A small heat model gives the result of the processor, and `-log_view` shows the products and the cycles on the card | It needs a dolfinx compiled by us for each release, with no fix in sight at conda-forge |
| 3 | The measurements below, on the server | The **whole run** is at least 1.5 times faster than the best run on the processor, in heat and in solid | Less than 1.2 times in both, or results that differ beyond the tolerance |
| 4 | The key, the probe, the messages, tests, docs, the second lock | Every test of `iterative` passes with `device: gpu`; the suite without a card is untouched | A module needs code for the card |
| 5 | Flow, matrices that are not symmetric, cuDOLFINx: each with its own decision | | |

The numbers 60, 40, 1.5 and 1.2 are proposals. Between the two columns the author decides.

## Plan of measurement

**Where.** The author has a server for these tests; its card, system and access are not known yet, and nothing here
assumes them. **The gains are measured there.** The MX150 only shows that it works: it has 2 GB, four lanes of PCIe 3.0,
and it shares a notebook with a processor of four cores, so a time measured on it says nothing about other cards.

### Before installing anything on the server

All commands only read. Windows (PowerShell):

```powershell
nvidia-smi
nvidia-smi --query-gpu=name,memory.total,memory.free,driver_version,compute_cap,pcie.link.gen.max,pcie.link.width.max,ecc.mode.current,driver_model.current --format=csv
Get-CimInstance Win32_VideoController | Format-List Name, DriverVersion
Get-CimInstance Win32_Processor | Format-List Name, NumberOfCores, NumberOfLogicalProcessors
Get-CimInstance Win32_PhysicalMemory | Format-List Capacity, Speed, DeviceLocator
Get-CimInstance Win32_OperatingSystem | Format-List Caption, BuildNumber, TotalVisibleMemorySize
Get-Volume
wsl.exe --version
wsl.exe --list --verbose
```

Linux:

```bash
nvidia-smi
nvidia-smi --query-gpu=name,memory.total,memory.free,driver_version,compute_cap,pcie.link.gen.max,pcie.link.width.max,ecc.mode.current --format=csv
lspci | grep -iE 'vga|3d|nvidia'     # if nvidia-smi is missing
cat /etc/os-release; uname -r
ldd --version | head -1              # glibc
lscpu
free -h
df -h
```

| To find | Why |
| --- | --- |
| Card and `compute_cap` | 7.5 or more: CUDA 13 or 12. From 5.0 to 7.2: CUDA 12.9 at most. `nvidia-smi` missing: no driver |
| Memory of the card, total and free | The largest model; whether another program uses the card |
| Driver | 580 or later for CUDA 13, 525 or later for 12 ([notes of 13.0][cuda13]) |
| System | Windows needs WSL2, and there a data centre card is not supported; Linux needs glibc 2.28 for CUDA 13 |
| Processor: cores, memory modules | The other side of the comparison, which must not be a weak one |
| RAM, disk | The model is assembled in the RAM; two environments and the results take tens of GB |
| Who else uses it | Times on a shared machine are an indication only |

**The least it must have for the numbers to count (proposed):**

- an NVIDIA card of compute capability 7.5 or more (Turing, 2018, or later), so that today's packages and the next ones
  serve it;
- 8 GB in the card. *Estimate:* the matrix of a P2 solid has about 80 entries per row at 12 bytes, 1 GB per million
  unknowns, and multigrid with its work space takes several times that. 16 GB lets the series reach where a card should
  pay; with 8 GB it ends near one million unknowns in a solid;
- the card in a slot of 16 lanes, or 8 of PCIe 4.0, because the matrix is copied;
- a processor of 8 physical cores or more, 32 GB of RAM, 60 GB free on disk;
- Linux, or Windows 11 with WSL2 and a GeForce or RTX card;
- nothing else running during the series.

### What is measured

| Physics | Model | Unknowns |
| --- | --- | --- |
| Heat, steady and 10 steps in time | cube of ADR 0055, P2 | 0.1, 0.4, 1, 3 million |
| Solid, small strain | the same, P2 | 0.15, 0.5, 1, 3 million |
| Flow | square duct of ADR 0077, P2-P1 | 0.1, 0.3, 1 million; stage 5, on the processor alone in stage 1 |

Up to the size that fits. For each one:

- **The same problem:** same mesh file, same `relative_tolerance` (10⁻⁸), same preconditioner and options.
- **The same result:** the residual computed again from the matrix on the processor meets the tolerance on both; the
  largest difference of the field, relative to its largest value, is at most 10⁻⁶, and so are the quantities of the
  report. Iterations are reported; they may differ by a few.
- **A fair processor:** the best of 1, 2, 4, 8 … processes up to the physical cores, and not one process. The direct
  solver is shown too where it fits.
- **Times:** the phases of ADR 0055, with the copy to the card, the setup of the multigrid and the iterations apart;
  five repetitions after one to warm up, median and range. `-log_view` with `-log_view_gpu_time`, in a run of its own,
  because waiting for the card changes the total.
- **Memory:** peak in the RAM and in the card.
- **Reported:** the whole run first, the solver alone after; the cases where the card loses, too.

## Risks

- **Packages.** The combination does not install today, and may be repaired by conda-forge or not. Compiling dolfinx or
  PETSc for each release is a cost that Omphys should not take.
- **Old cards leave.** CUDA 13 dropped three generations at once. Following conda-forge drops cards when it does.
- **Memory.** A card usually has less than the PC, and GAMG on cards ran out of it in both works above that tried it
  ([Adams 2026][adams], [Centofanti and Scacchi 2023][bido]).
- **It may be slower**, as in the regular mesh above, mainly in small models and with a setup at every step.
- **CI has no card.** The code would only be tested on the author's machines, by hand, before a release.
- **Results** are equal within the tolerance and not to the last digit; tests that compare digits do not hold there.
- **Expectations.** A key named `gpu` promises speed. The docs must show the cases where it does not pay.

## What this does not solve

- The default solver, `direct`; and the models that need it.
- The mesh, today the largest part of a run in P1.
- Flow, coupled groups, `fieldsplit`, eigenvalues, contact and matrices that are not symmetric.
- AMD and Intel cards, macOS, and several cards at once.
- More unknowns than the memory of the card.

## Alternatives considered

The options A and C to F above. Also:

- **A GPU build as the only engine:** 1 GB more for everyone, under a licence that is not open source.
- **Silent return to the processor** when there is no card: the user would wait hours without knowing why.
- **Single precision on the card:** faster, but not the same result; a mixed method would be another study.

## Consequences

If accepted: one key, one port, one adapter, a second lock to maintain and a machine with a card for each release. If a
stage fails: the reason is written here and nothing in Omphys has changed.

## Choices to confirm

1. **An exception to rule 4 of ADR 0050** for the CUDA libraries, as optional packages that the user downloads from
   conda-forge and Omphys never distributes. **Approved by the author on 2026-12-31.** The other choices are open.
2. **`device: gpu` stops the run** when there is no card, and there is no `auto`. Suggested.
3. **The key in the model file.** A file then says something about the machine; the alternative is an option of
   `omphys run`. Suggested: the key, with the option later if missed.
4. **The limits of the stages** (60 and 40 %, 1.5 and 1.2 times). Suggested.
5. **The server:** the result of the survey, and whether environments may be created there.

## References

- E. Centofanti, S. Scacchi, "A comparison of Algebraic Multigrid Bidomain solvers on hybrid CPU-GPU architectures",
  arXiv 2311.13914, 2023.
- E. Centofanti, B. Pachev, J. Steyer, J. D. Trotter, P. Benedusi, "Multi-GPU Acceleration of Interface Problems in
  FEniCS, with Application to Cardiac Modeling", arXiv 2611.03181, 2026 (tables 6 and 8).
- M. F. Adams, "A Natively Blocked, Device-Resident Algebraic Multigrid GPU Path in PETSc", arXiv 2606.24748, 2026.
- B. Pachev, J. D. Trotter, I. A. Baratta, "cuDOLFINx: A CUDA Extension for FEniCSx", in *The FEniCS Project*, Springer,
  2026 (abstract only).

[faq]: https://petsc.org/release/faq/#can-petsc-use-gpus-to-speed-up-computations
[roadmap]: https://petsc.org/main/overview/gpu_roadmap/
[src]: https://gitlab.com/petsc/petsc/-/tree/v3.25.6/src
[pchypre]: https://petsc.org/release/manualpages/PC/PCHYPRE/
[amgx]: https://github.com/NVIDIA/AMGX
[mumps]: https://mumps-solver.org/index.php?page=dwnld
[cudss]: https://docs.nvidia.com/cuda/cudss/latest/license.html
[feedstock]: https://github.com/conda-forge/petsc-feedstock
[ch326]: https://petsc.org/release/changes/326/
[cudolfinx]: https://github.com/bpachev/cuda-dolfinx
[fgpu]: https://github.com/FEniCS/dolfinx-gpu-solvers
[wsl]: https://docs.nvidia.com/cuda/wsl-user-guide/index.html
[cuda13]: https://docs.nvidia.com/cuda/archive/13.0.0/cuda-toolkit-release-notes/index.html
[archive]: https://developer.nvidia.com/cuda-toolkit-archive
[eula]: https://docs.nvidia.com/cuda/eula/index.html
[ada]: https://images.nvidia.com/aem-dam/Solutions/geforce/ada/nvidia-ada-gpu-architecture.pdf
[blackwell]: https://images.nvidia.com/aem-dam/Solutions/geforce/blackwell/nvidia-rtx-blackwell-gpu-architecture.pdf
[a100]: https://images.nvidia.com/aem-dam/en-zz/Solutions/data-center/nvidia-ampere-architecture-whitepaper.pdf
[adams]: https://arxiv.org/abs/2606.24748
[bido]: https://arxiv.org/abs/2311.13914
[emi]: https://arxiv.org/abs/2611.03181
[cubook]: https://doi.org/10.1007/978-3-032-17396-6_3
