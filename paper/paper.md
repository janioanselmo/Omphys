---
title: 'Omphys: open, modular and verified multiphysics simulation from a declarative model file'
tags:
  - Python
  - finite element method
  - multiphysics
  - FEniCSx
  - verification
  - reproducibility
authors:
  - name: Jânio Anselmo
    orcid: 0009-0000-3784-0204
    affiliation: 1
  - name: Afrânio de Castro Antônio Júnior
    affiliation: 1
  - name: Thiago Anselmo
    affiliation: 2
  - name: Guilherme Brasil Pintarelli
    corresponding: true
    affiliation: 1
  - name: Daniela Ota Hisayasu Suzuki
    affiliation: 1
affiliations:
  - name: Department of Electrical and Electronic Engineering, Federal University of Santa Catarina (UFSC), Florianópolis, SC, Brazil
    index: 1
  - name: MAPEX Solutions, Palhoça, SC, Brazil
    index: 2
date: 9 December 2026  # TODO(author): date of submission
bibliography: paper.bib
---

<!--
Draft of 2026-12-09. Every number in "Verification" is copied from the repository and
the file it comes from is named next to it; update both together. Items for the author
are marked TODO(author).
-->

# Summary

Omphys is an open-source multiphysics simulator for science and engineering. The user
describes a problem in a YAML model file (geometry, mesh, materials, physics, couplings
and studies, each quantity with an explicit unit) and Omphys meshes it with Gmsh
[@Geuzaine2009], assembles the weak forms in FEniCSx [@Baratta2023; @Alnaes2014;
@Scroggs2022Basix], solves them with PETSc [@Balay2023] (SLEPc [@Hernandez2005] for
eigenvalue studies), serially or with MPI, and writes the fields (XDMF) together with a
manifest of the run: hashes of the inputs, software versions, mesh, CAD mapping and field
summaries.

The software is split into a physics-agnostic core (the `omphys` package) and modules
distributed as separate packages that plug into it: heat transfer (conduction,
convection, radiation, sources, temperature-dependent properties), electric currents,
linear solid mechanics (static, natural frequencies and elastodynamics), transport of a
diluted species (diffusion, advection with SUPG stabilisation, linear and nonlinear
reactions), a coefficient-form PDE written directly in the model file, and couplings
(Joule heating and thermal expansion, solved monolithically or segregated). Each physics
ships with manufactured-solution and closed-form tests that run in continuous
integration; the command `omphys verify` lets a user run the same convergence check on an
equation of their own.

# Statement of need

Commercial suites such as COMSOL Multiphysics [@COMSOL] and Ansys [@ANSYS] make it easy
to set up coupled problems from a description of the physics, but they are closed,
licensed per seat, and their results are hard to reproduce outside the licence holder's
machine. Open finite element libraries are excellent and free, but they expect every user
to write the weak form, choose the function spaces and manage the solver, which keeps
them out of reach of many students and researchers in engineering, biomedicine or
geosciences who need simulation as a tool rather than as a subject.

Omphys targets that gap: a declarative model file on top of a modern finite element
engine, so that a heat, electric, mechanical or transport problem is described in terms
of regions, materials, boundary conditions and studies, with units checked before
anything is solved (`omphys validate` runs without the FEM engine, also on Windows). Two
requirements shape the project and are enforced by the repository rather than by
convention: every physics is verified before it is merged, and every run leaves a
manifest from which it can be reproduced. The intended users are students and teachers
who need reproducible teaching cases, researchers who currently depend on a commercial
licence for routine coupled problems, and developers of numerical methods who want to
publish a physics as a module on a common base.

# State of the field

FEniCSx [@Baratta2023], on which Omphys is built, and Firedrake [@Rathgeber2016] generate
efficient code from weak forms written in UFL [@Alnaes2014]. They are libraries for people
who write variational formulations; Omphys does not compete with them but adds a layer
above FEniCSx, so that its users never see a weak form unless they write a module.
FreeFEM [@Hecht2012] and SfePy [@Cimrman2019] also describe problems in a high-level
language or Python, but still at the level of the weak form.

MOOSE [@Giudicelli2024] is the closest in spirit: a mature, massively parallel
multiphysics framework with physics in modules ("applications") and an input-file
interface. It is written in C++, its kernels are compiled code, and new physics means C++
development; Omphys is pure Python on top of FEniCSx, with physics added as Python
packages discovered through entry points, and it is far younger and smaller. Elmer
[@Elmer] offers a broad set of coupled physics with a graphical interface, and OpenFOAM
[@Weller1998] is the reference open tool for finite volume CFD; Omphys does not aim at
either breadth or CFD, and leaves turbulent flow to coupling tools such as preCICE
[@Chourdakis2022]. Against COMSOL and Ansys, Omphys offers far less coverage today; what
it offers is open code, a text model file that can be versioned and reviewed, and
verification evidence published with the code.

# Software design

The core follows domain-driven design [@Evans2003] with a hexagonal (ports and adapters)
architecture [@Cockburn2005], in four layers: `domain` (pure Python: geometry, materials,
physics, couplings, studies, results and verification; it imports neither the FEM engine
nor the mesher, nor any I/O library), `application` (use cases and the ports, written as
`typing.Protocol`), `infrastructure` (the Gmsh, FEniCSx, FreeCAD [@FreeCAD] and file
adapters, which import their heavy dependencies inside functions, so the packages install
without them) and `interfaces` (the `omphys` command line and the Python API, the only
place where adapters are wired to use cases). These dependency rules are checked in CI by
import-linter, and every structural decision is recorded as an Architecture Decision
Record in `docs/adr/` (30 to date).

The core knows no concrete physics. A module declares a manifest and registers, through
Python entry points, the physics interfaces it provides (a domain object with its
variables, parameters and boundary conditions) and the FEniCSx formulation of each
(the weak forms, kept in the module's infrastructure layer). The same contract gives
mass and stiffness forms to the transient, adaptive time-stepping, generalized-$\alpha$
and eigenvalue studies, so a new physics gains every study type without changing the
core. Physics modules depend on no other module; coupling modules depend only on physics
modules.

The model file is validated against a versioned schema (Pydantic) and converted into
domain objects that check cross-references (regions, boundaries, materials) before
meshing. Every quantity is parsed with pint [@pint] and converted to SI at the domain
boundary, so `25 mm`, `20 degC` and `5.96e7 S/m` are written as they are and dimension
errors are reported at the key that caused them. Geometry comes from Gmsh primitives,
from CAD files (STEP, IGES, BREP, with regions taken from solid names and boundaries
selected by position) or from ready-made Gmsh meshes.

# Verification

Each physics page of the theory manual (`docs/theory/`) gives the strong and weak forms,
the assumptions and the verification. Convergence is measured with the method of
manufactured solutions [@Roache2002; @Salari2000; @Oberkampf2010] as the least-squares
slope of the $L^2$ error on three meshes (or time steps); the tests assert the expected
rate within $\pm 0.2$ in space and $\pm 0.15$ in time, and run serially and with two MPI
processes. Measured $L^2$ rates (expected $p+1$ for degree $p$):

| Physics (source in the repository)                    | P1   | P2   | P3   |
|-------------------------------------------------------|------|------|------|
| Heat, convection and radiation (`heat-transfer.md`)   | 2.09 | 3.10 |      |
| Heat, data from the model file (`heat-transfer.md`)   | 2.14 | 3.16 | 4.14 |
| Electric currents, plane 2D (`electric-currents.md`)  | 2.00 | 3.02 | 3.99 |
| Solid mechanics, 3D (`solid-mechanics.md`)            | 1.93 | 2.92 |      |
| Species transport with SUPG, 3D (`species-transport.md`) | 1.94 | 2.94 |   |
| Joule heating, coupled (`multiphysics.md`)            | 1.99 | 3.11 |      |
| Thermal stress, coupled (`multiphysics.md`)           | 1.96 | 3.09 |      |

In time, heat transfer converges at 1.01 (backward Euler) and 2.00 (Crank–Nicolson)
(`docs/theory/heat-transfer.md`), and the coupled Joule problem at 0.98 and 2.08
(`docs/theory/multiphysics.md`). The same pages also report plane, axisymmetric and 3D
variants, and closed-form checks (Fourier series for a cooling slab, lumped radiative
cooling, cantilever deflection and natural frequencies). For a user-written PDE,
`omphys verify` measured $L^2$/$H^1$ rates of 2.15/1.08 (P1) and 3.26/2.13 (P2), and a
weak form with one deliberately altered term gave an $L^2$ rate of $-0.19$ and failed
(`docs/theory/pde.md`).

Code verification does not show that the model of a real device is solved as an
established code would solve it, so Omphys is also compared with COMSOL Multiphysics 6.4
on a problem without a closed form (`benchmarks/validation/heat_plate_comsol/README.md`,
measured on 2026-12-08): a steel plate with a heated copper insert, an internal material
interface, a volume source, fixed temperature, convection and a 300 s transient. With
quadratic elements on a 2 mm mesh, Omphys's stationary temperature along a 101-point line
differs from COMSOL's finest mesh by at most 0.0033 K, while COMSOL's own difference
between its two finest meshes is 0.0092 K; the boundary heat flows agree within COMSOL's
mesh spread ($\le 9\times10^{-5}$ W of 20 W), and Omphys's flows balance the source to
within $10^{-10}$ W. In the transient, the point temperatures agree within 0.0017 K at
every output instant, about 1.5 times COMSOL's own spread.

# Research impact statement

<!-- TODO(author): replace with the real evidence available at submission (users,
courses, theses or papers that used Omphys, downloads, external contributors). Do not
submit with this placeholder. -->

Omphys is at an early stage: its first release, 0.1.0 (10 December 2026), is on PyPI as
seven packages and archived on Zenodo (doi:10.5281/zenodo.25076340; all versions:
doi:10.5281/zenodo.25076339).
Its immediate use is the authors' research and teaching (TODO(author): describe). The
COMSOL cross-comparison, the theory manual and the `omphys verify` command are written so
that a thesis committee or reviewer can audit a result without access to a commercial
licence.

# AI usage disclosure

<!-- TODO(author): confirm or rewrite this section; JOSS requires an accurate statement. -->

Generative AI (Anthropic's Claude, through Claude Code) was used extensively to write
code, tests, documentation and this draft of the paper, under the direction of the first author,
who set the requirements, the architecture decisions and the acceptance criteria,
and reviewed the changes. Correctness does not rest on that review alone: every change
reaches the main branch only through a pull request with linting, strict type checking,
the architecture rules, unit tests and the FEM integration tests (including the
convergence rates above) passing in CI, and the numbers in this paper are copied from
the repository's measured results.

# Acknowledgements

This work was supported in part by the Brazilian National Council for Scientific and
Technological Development (CNPq) under Grant 311610/2025-0, by the Coordenação de
Aperfeiçoamento de Pessoal de Nível Superior (CAPES), Finance Code 001, and by the Fundação
de Amparo à Pesquisa e Inovação do Estado de Santa Catarina (FAPESC) under Grants
TO 2024TR002224 and TO 2024TR002638. The authors acknowledge the Institute of Biomedical
Engineering (IEB-UFSC) at the Federal University of Santa Catarina for institutional
support. The project builds on the work of the FEniCS, Gmsh, PETSc, SLEPc, pint and
FreeCAD communities.

# References
