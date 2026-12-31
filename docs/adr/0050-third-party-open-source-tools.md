# ADR 0050: Third-party open-source tools are reused by licence class: permissive ones imported, LGPL ones as separate packages, GPL ones as separate processes

- **Status:** Accepted (Jânio, 2026-12-13: *"concordo com as três sugestões, pode aceitar a ADR 0050"*)
- **Date:** 2026-12-13
- **Ticket:** `OSS_TOOLS_POLICY`
- **Relates to:** ADR 0007 (licence), ADR 0008 (modules), ADR 0016 (maintenance),
  ADR 0021 (FreeCAD as a separate process), ADR 0030 (installer, licence inventory and
  source offer)

## Context

After 1.0.0 the plan is to add as many modules as possible (author, 2026-12-13). Many
of the needed capabilities already exist as validated open-source software: eigenvalue
solvers, multipoint constraints, chemical kinetics, fluid properties, battery models,
co-simulation with CFD and structural codes, mesh converters, sensitivity analysis.
Reusing them cuts development and verification time (author, 2026-12-13: *"quem sabe
até ajuda em reduzir tempo de desenvolvimento"*), but each tool comes with a licence,
a release cadence and an installation cost, and Omphys is BSD-3-Clause (ADR 0007).
Distributing Omphys free of charge does not lift any licence obligation: they apply
to the copies distributed, paid or not.

What the stack already does (measured from the conda metadata of the engine
environment, 2026-12-13):

| Package | Version | Licence | How Omphys uses it |
| --- | --- | --- | --- |
| dolfinx, UFL, FFCx | 0.11.0, 2026.1.0, 0.11.0 | LGPL-3.0-or-later | imported (late import in `infrastructure/`), installed as separate packages |
| Basix, PyVista, NumPy | 0.11.0, 0.49.3, 2.5.5 | MIT, MIT, BSD-3-Clause | imported |
| PETSc, petsc4py, SLEPc, slepc4py | 3.25.x | BSD-2-Clause | imported (SLEPc by the eigenvalue steps of ADR 0028, `infrastructure/fenicsx/eigen.py`) |
| MUMPS | 5.8.2 | CeCILL-C | through PETSc |
| Gmsh (library and Python API) | 4.15.2 | GPL-2.0-or-later | imported (late import, ADR 0003); bundled in the image and installers with a source offer (ADR 0030) |
| FreeCAD | 1.1 | LGPL-2.1-or-later | separate process (ADR 0021) |

So the project already follows an implicit rule: permissive and LGPL libraries are
imported from separately installed packages, the wheels on PyPI contain only
Omphys's own BSD-3-Clause code, and the bundles (WSL distribution, image, installers)
carry a licence inventory and a source offer. This ADR writes the rule down for new
tools and adds what reuse needs beyond licences.

## Decision

A third-party tool enters Omphys only through a module (or the core, for a generic
capability, with its own ADR) and under the rule of its licence class:

1. **Permissive (BSD, MIT, Apache-2.0, ISC, CeCILL-B):** may be
   imported by a module, as a required or optional dependency. Code may be copied
   (vendored) only with its copyright header kept, the licence text added under
   `licenses/third-party/<tool>/` and an entry in the module's README; Apache-2.0
   tools also bring their `NOTICE` file if they have one.
2. **Weak copyleft (LGPL, CeCILL-C, MPL-2.0):** imported from
   a separately installed package (pip or conda), never copied into the repository
   and never patched in place, so the user can replace it; as dolfinx and UFL are
   used today.
3. **Strong copyleft (GPL, AGPL):** only as a **separate program** that Omphys runs
   and talks to through files, standard streams or a network protocol (the FreeCAD
   pattern, ADR 0021). Omphys code never imports a new GPL library. **Gmsh** is the
   existing exception (ADR 0003): it stays an imported, optional engine dependency,
   never inside the Omphys wheels, and the bundles that carry it keep the licence
   inventory and source offer of ADR 0030. A second exception needs its own ADR.
4. **Not open source** (no OSI-approved licence, "academic use only", non-commercial,
   or no licence at all): not used, not bundled, not copied; a code under such terms
   can only be an independent reference for validation, run outside the repository
   (as the commercial reference code, rule 9 of `CLAUDE.md`).
   **One exception** (approved by the author, 2026-12-31): the CUDA libraries of NVIDIA, for the
   optional solver on a graphics card of ADR 0087. The user downloads them from conda-forge;
   Omphys never bundles or distributes them, and works in full without them. Any other
   exception needs its own ADR.

Every tool, whatever its class, also needs:

5. **Bundles:** if it is shipped in the WSL distribution, the image or an installer, it
   appears in the licence inventory (`docker/licence_inventory.py`), with its source in
   the source offer for copyleft licences (ADR 0030, section 5).
6. **Names:** no third-party trademark in a module, package, command or option name
   (`omphys-cosim`, not the external program's name); saying that Omphys works with a
   tool, in the docs, is fine.
7. **Availability:** a release on PyPI or conda-forge for `linux-64` (the engine
   platform; Windows runs through WSL, ADR 0030), Python 3.12 or later, a release in
   the last 12 months, and a version compatible with the locked FEM stack
   (`environment.yml`, `conda-lock.yml`); it is pinned and updated like the rest
   (ADR 0016).
8. **Verification still applies:** the upstream validation shortens ours but does not
   replace it; the Omphys side of the integration (the coupling, the conversion of
   units at the boundary, ADR 0005; the transfer of fields) has its own MMS or
   analytic test (rule 6 of `CLAUDE.md`), plus a comparison with one case published by
   the tool's authors.
9. **Optional where possible:** a heavy tool is an extra of the module
   (`pip install omphys-<module>[<extra>]`) and the module refuses, with a message that
   says what to install, a model that needs it when it is missing; the core never
   requires one.
10. **Record:** each tool gets a ticket (licence checked on the version adopted, with
    the link), and the module's ADR names the licence class.

This is not legal advice; a doubtful licence is asked to the author before the tool
is used.

### Candidates (2026-12-13), each a ticket in `governance/FILA.md`

Licences below are as published by each project; *to confirm* on the version adopted.

| Ticket | Tool | Licence (to confirm) | Class | Way in |
| --- | --- | --- | --- | --- |
| `EIGEN_SLEPC` | SLEPc / slepc4py | BSD-2-Clause (measured, in the lock) | 1 | already used since ADR 0028; extensions (buckling, prestress, mixed solid, second-order `pde`) in ADR 0051 |
| `PERIODIC_MPC` | dolfinx_mpc | MIT | 1 | periodic and multipoint constraints (own ADR) |
| `COSIM_PRECICE` | preCICE and its FEniCSx adapter | LGPL-3.0 | 2 | coupling module; CFD and structural codes as separate processes (3) |
| `CHEMISTRY_CANTERA` | Cantera | BSD-3-Clause | 1 | module (reactions) |
| `FLUID_PROPERTIES_COOLPROP` | CoolProp | MIT | 1 | material property source |
| `BATTERY_PYBAMM` | PyBaMM | BSD-3-Clause | 1 | application module |
| `MESH_IMPORT_MESHIO` | meshio | MIT | 1 | mesh reader in `infrastructure/io` |
| `UQ_SENSITIVITY` | SALib, chaospy | MIT | 1 | sensitivity and uncertainty study |
| `HYDROGEN_REFERENCE_FESTIM` | FESTIM | Apache-2.0 | 1 | independent open reference for `species` |

## Alternatives considered

- **Write everything in Omphys:** full control and one licence, but each capability
  costs its development and its verification; the plan of many modules would take
  years longer.
- **Accept GPL libraries as imports, like Gmsh:** simpler integration, but every new
  one widens the set of GPL obligations that a redistributor of Omphys plus its
  dependencies inherits, and blurs ADR 0007; Gmsh stays the single, documented
  exception.
- **Only permissive tools:** would shut out preCICE and the FEniCSx components that
  Omphys already depends on.
- **No rule, one decision per tool:** each module ADR would redo the same licence
  analysis, and a tool could slip in without a licence check.

## Consequences

- A module author knows in advance how a tool may enter, and the reviewer checks the
  licence class in the module's ADR.
- The PyPI wheels stay pure BSD-3-Clause; copyleft obligations stay where ADR 0030
  already handles them (bundles, licence inventory, source offer).
- Co-simulation through a separate process opens validated GPL codes (CFD, structural)
  without changing Omphys's licence, at the cost of a second program to install.
- New work: `licenses/third-party/` when the first code is vendored; the licence
  inventory must list each new bundled tool; the README of each module lists its
  third-party tools and licences.
- Answers of the author (2026-12-13), all three as suggested:
  1. **Gmsh** stays the single GPL import exception, as today; meshing is not moved to
     a separate process.
  2. **CeCILL-C and MPL-2.0** are class 2, with the LGPL.
  3. **Order:** `EIGEN_SLEPC` and `PERIODIC_MPC` first (generic, cheap, already in or
     next to the stack), then `COSIM_PRECICE`; the other candidates after them.
