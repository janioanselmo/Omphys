---
title: 'Omphys: open, modular and verified multiphysics simulation from a declarative model file'
tags:
  - Python
  - finite element method
  - multiphysics
  - FEniCSx
  - verification
  - reproducibility
  - bioheat transfer
authors:
  - name: Jânio Anselmo
    orcid: 0009-0000-3784-0204
    affiliation: 1
  - name: Afrânio de Castro Antônio Júnior
    orcid: 0000-0002-8436-7736
    affiliation: 1
  - name: Thiago Anselmo
    orcid: 0009-0009-1382-0335
    affiliation: 2
  - name: Guilherme Brasil Pintarelli
    orcid: 0000-0002-6920-0049
    corresponding: true
    email: guilherme.pintarelli@ufsc.br
    affiliation: 1
  - name: Daniela Ota Hisayasu Suzuki
    orcid: 0000-0001-6373-1677
    affiliation: 1
affiliations:
  - name: Department of Electrical and Electronic Engineering, Federal University of Santa Catarina (UFSC), Florianópolis, SC, Brazil
    index: 1
    ror: 041akq887
  - name: MAPEX Solutions, Palhoça, SC, Brazil
    index: 2
date: 28 December 2026
bibliography: paper.bib
---

<!--
Revision of 2026-12-28 for release 1.4.0 (draft for the authors' review; the published
preprint describes 1.0.0). Every number is copied from the repository and the file it comes
from is named next to it; update both together. Not in the text: `omphys-rf` (high frequency,
ADR 0072), which is in development and in no release. Before publishing: 1.4.0 on PyPI and
Zenodo, its version DOI in paper.bib (Omphys2026), and the date above.
-->

# Summary

Omphys is an open-source, equation-based multiphysics simulator. The user describes a
problem in a YAML model file (geometry, mesh, materials, physics, couplings and studies,
every quantity with its unit) or builds that file in a desktop interface. Omphys meshes it
with Gmsh [@Geuzaine2009], assembles the weak forms in FEniCSx
[@Baratta2023; @Alnaes2014; @Scroggs2022Basix], solves them with PETSc [@Balay2023]
(SLEPc [@Hernandez2005] for eigenvalues), serially or with MPI, and writes the fields with
a manifest of the run: input hashes, software versions, mesh and field summaries.

A physics-agnostic core (`omphys`) is extended by physics installed as separate packages:
heat transfer (conduction, convection, surface-to-surface radiation, contact resistance),
electric currents (optionally with the displacement current), electrostatics, solid
mechanics (linear and hyperelastic, up to incompressible; static, modal, dynamic and
buckling), transport of reacting species, bioheat transfer (Pennes equation [@Pennes1948],
Arrhenius thermal damage [@Pearce2013]) with electroporation laws, and a PDE written in the
model file in coefficient or general (flux, source, storage) form. Couplings such as Joule
heating and thermal expansion are solved monolithically or segregated. Material properties
are constants, tables, expressions of space, time and the fields, or anisotropic tensors;
ordinary differential equations at every point, and global variables set by events, are
written in the model file too.

<!-- 14 packages: PACKAGES in scripts/release.py. Previews: "Development Status :: 3 - Alpha"
in modules/{flow,battery,chemistry,cosim}/pyproject.toml. -->

Four further packages are previews: laminar flow, alone or coupled both ways with heat and
species; lithium-ion cells solved by PyBaMM [@Sulzer2021]; reaction mechanisms read with
Cantera [@Cantera]; and co-simulation through preCICE [@Chourdakis2022]. Release 1.4.0 is
on PyPI as 14 packages and archived on Zenodo [@Omphys2026].

# Statement of need

Commercial multiphysics suites let a user set
up coupled problems, and even new equations, from a description of the physics, but they
are closed and licensed per seat, so their results are hard to reproduce or audit without
the licence. Open finite element libraries expect each user to write weak forms and manage solvers, which many engineers, biomedical researchers and students who need simulation as a tool cannot do.

Omphys is an open, equation-based layer on a modern finite element engine. It differs from those libraries in five points: (i) a declarative, versionable model file in which equations of
the user's own can be written alongside the built-in
physics; (ii) units parsed with pint [@pint] and dimensions checked before anything is solved (`omphys
validate` needs no FEM engine); (iii) verification built in: every physics is merged with
manufactured-solution and closed-form tests, the command `omphys verify` runs the same
convergence check on a user's equation, and benchmarks compare Omphys with independent solutions; (iv) a
manifest from which every run can be reproduced; and (v) a command line, a Python API, a
desktop interface, parameter sweeps and MPI, with a FreeCAD [@FreeCAD] FEM add-on as one
entry point among others. The intended users are researchers who depend on a commercial licence for routine
coupled problems (the authors' case couples electric fields and heating), teachers who
need reproducible cases, and developers who want to publish a physics on a common,
verified base.

# State of the field

FEniCSx [@Baratta2023], on which Omphys is built, and Firedrake [@Rathgeber2016] generate
efficient code from weak forms written in UFL [@Alnaes2014]; FreeFEM [@Hecht2012] and
SfePy [@Cimrman2019] describe problems in a high-level language or in Python. All work at
the level of the weak form; Omphys adds a layer above FEniCSx, so that its users meet a
weak form only when they want to.

<!-- No turbulence model: docs/theory/laminar-flow.md (Limits). preCICE not run with a fluid
solver: ADR 0053, "Fluid solver: not run". -->

MOOSE [@Giudicelli2024] is the closest in spirit: a mature, massively parallel framework
with physics in modules and an input-file interface, in which new physics is compiled C++.
Omphys is pure Python, adds physics as packages discovered through entry points, and is
far younger and smaller. Elmer [@Elmer], CalculiX [@Dhondt2004] and OpenFOAM
[@Weller1998] offer broad coupled physics, thermomechanics and finite volume CFD; Omphys
aims at none of their breadth. Its flow is laminar only, and coupling it to an external
flow solver through preCICE has not been tried yet. Its contribution is the combination of the five points above.

# Software design

<!-- 72 ADRs: files docs/adr/0001 to 0073, without 0057. -->

The core follows domain-driven design [@Evans2003] with a hexagonal (ports and adapters)
architecture [@Cockburn2005] in four layers: `domain` (pure Python, without FEM engine,
mesher or I/O), `application` (use cases and ports), `infrastructure` (the Gmsh, FEniCSx,
FreeCAD and file adapters) and `interfaces` (command line and Python API, the only place where
adapters meet use cases). Import-linter checks these rules in CI, and each structural
decision is an Architecture Decision Record in `docs/adr/` (72 to date).

The core knows no concrete physics. A module declares a manifest and registers, through
entry points, its physics and the FEniCSx formulation of each.
The same contract gives mass and stiffness forms to the transient, adaptive time-stepping,
generalized-$\alpha$ and eigenvalue studies, so a new physics gains these studies without
changing the core. Quantities accumulated in time, such as thermal damage or a user's
ODE, are state variables, and events set global variables at instants on which the stepper lands.

<!-- Adaptive mesh: ADR 0062 (table "corner", P2: 1.03 against 0.34; "an estimate, not a
guaranteed bound") and ADR 0071 (transient). -->

The mesh can be refined adaptively from a hierarchical error estimate, in stationary steps
and, with one mesh for the whole step, in transient ones. On an L-shaped plate with
quadratic elements the energy-norm error falls with the unknowns at a rate of 1.03 (best
possible: 1), against 0.34 with uniform meshes. The estimate is not a bound.

The model file is validated against a versioned schema (Pydantic) and converted into domain
objects that check cross-references before meshing; the desktop interface (in beta)
generates its forms from the same schema. Geometry comes from Gmsh primitives combined by
booleans, CAD files (STEP, IGES, BREP), STL, FreeCAD documents or meshes of other programs.
Installers set up the FEM engine on Linux, macOS (Apple silicon) and, through WSL2, Windows.

<!-- docs/explanation/performance.md (Omphys 1.2.0, "Above 50 000 unknowns"). -->

The layer costs little: in 58 cases above 50 000 unknowns on a four-core notebook, Omphys 1.2.0
took a median of 8 % more wall time than a plain FEniCSx script with the same mesh, forms
and solver.

# Verification

Each physics page of the theory manual (`docs/theory/`) gives the strong and weak forms,
assumptions and verification. Convergence is measured with manufactured solutions
[@Roache2002; @Salari2000; @Oberkampf2010] as the least-squares slope of the $L^2$ error
on three meshes or time steps; the tests assert the expected rate within $\pm 0.2$ in
space and $\pm 0.15$ in time, serially and with two MPI processes. Measured $L^2$ rates
(expected $p+1$ for degree $p$):

| Physics (source in `docs/theory/`)                       | P1   | P2   | P3   |
|----------------------------------------------------------|------|------|------|
| Heat, data from the model file (`heat-transfer.md`)      | 2.14 | 3.16 | 4.14 |
| Electric currents, 2D (`electric-currents.md`); same for electrostatics | 2.00 | 3.02 | 3.99 |
| Solid mechanics, 3D (`solid-mechanics.md`)               | 1.93 | 2.92 |      |
| Species transport with SUPG, 3D (`species-transport.md`) | 1.94 | 2.94 |      |
| Bioheat, perfusion tabulated in $T$ (`bioheat.md`)       | 2.11 | 3.09 |      |
| Flow velocity, 2D (`laminar-flow.md`)                    |      | 3.00 | 4.00 |
| Joule heating, coupled (`multiphysics.md`)               | 1.99 | 3.11 |      |
| Thermal stress, coupled (`multiphysics.md`)              | 1.96 | 3.09 |      |

<!-- Heat in time: heat-transfer.md. Flow in time (bdf2, Taylor-Green): laminar-flow.md. User
ODEs: ADR 0042 (order 1 with `coupling: implicit` and backward Euler). -->

In time, heat transfer converges at 1.01 (backward Euler) and 2.00 (Crank–Nicolson), the
coupled Joule problem at 0.98 and 2.08, and the flow at 2.14 (BDF2); user ODEs converge at
order 2, or 1 when coupled implicitly under backward Euler. For a user-written PDE, `omphys
verify` measured $L^2$/$H^1$ rates of 2.15/1.08 (P1) and 3.26/2.13 (P2), and a weak form
with one deliberately altered term gave an $L^2$ rate of $-0.19$ and failed (`pde.md`).

<!-- laminar-flow.md, table against de Vahl Davis: 1.118/1.118, 2.246/2.243, 4.527/4.519,
8.825/8.800; the largest difference is 0.28 %. -->

Beyond code verification, natural convection in a square cavity gives mean Nusselt numbers
within 0.3 % of the benchmark of de Vahl Davis [-@deVahlDavis1983] for Rayleigh numbers from
$10^3$ to $10^6$.

<!-- benchmarks/validation/README.md (open references; FESTIM is left out of the text because
it is built on FEniCS too); heat_plate_reference (cut line: 4.5e-3 K, yardstick's own 7.3e-3 K),
capacitor_fringing_reference (1.4e-5) and plate_hole_reference (1.8e-5). -->

Five cases are also solved with independent open codes, with public scripts and values. For a steel plate with a heated copper insert, the
temperature along a line differs from the finest scikit-fem [@Gustafsson2020] solution by at
most 0.0045 K, below the 0.0073 K by which that code's two finest meshes differ. Against
NGSolve [@Schoberl1997], the capacitances of a disc capacitor agree within
$1.4 \times 10^{-5}$ and the reaction of a plate with a hole within $1.8 \times 10^{-5}$
(relative). Six cases are compared internally with an independent reference solution computed
with a commercial finite element code; only the relative differences are published
(`benchmarks/validation/`). On the same plate they stay within 0.0033 K along the line.

# Research impact statement

<!-- Before the JOSS submission: add any external use (courses, theses, papers,
presentations, requests from other groups). JOSS asks for
evidence that is "compelling and specific, not aspirational". The PEF flow-chamber
benchmark stays out of the text until its data are public (Jânio, 11/12/2026).
Electroporation: docs/theory/electroporation.md, "Comparison with measured currents". -->

Omphys has been public since December 2026. Its
first research use is the authors' work at the Institute of Biomedical Engineering
(IEB-UFSC) on pulsed electric field treatment, where electric currents and Joule heating
are coupled: a first cross-comparison with the authors' reference model of two electrodes in
saline in a Petri dish is described in the repository
(`benchmarks/validation/petri_electrodes_reference/`), so that results now obtained with a
commercial licence can be reproduced and audited with open code. A public example computes
the electroporation of banana tissue between needles against published measurements
[@Andrade2023]: the current is within the 95 % confidence interval at 200 V, but about 20 %
below the mean at 350 and 500 V, a difference still unexplained.

# AI usage disclosure

<!-- Models and share from the co-author trailers: `git log --no-merges` at d59000f4 has 989
commits, 977 with a Claude trailer (526 Opus 5.5, 450 Opus 5.6, 1 Fable 5.2). Standing
approval to merge with green CI: CLAUDE.md, "Pré-aprovação"; the text of the 1.0.0 preprint
said that the first author "approved every change". TO CONFIRM BY THE AUTHORS before
publishing: the sentence on what the first author did, and that all five reviewed and edited
THIS version. JOSS requires: tools and versions, where they were used, nature and scope of
the assistance, and confirmation that humans reviewed and validated the output and made the
core design decisions. -->

Generative AI was used in the development. Anthropic's Claude (Claude Opus 5.5 and 5.6, through the Claude Code agent) generated most of the source code, tests and documentation and the first draft of this paper, under the direction of the first author; almost all non-merge commits carry a Claude co-author trailer. The first author set the requirements and scope, made the architecture and modelling decisions (recorded in the ADRs), defined the acceptance criteria, directed the verification and the reference comparisons, and gave standing approval to merge changes that pass continuous integration; the authors reviewed and edited this paper and take responsibility for its content. Every change reaches the main branch only through continuous integration (linting, strict typing, architecture rules, unit and FEM integration tests, including the convergence rates above), and every number in this paper is copied from measured results in the repository.

# Acknowledgements

This work was supported in part by the Brazilian National Council for Scientific and
Technological Development (CNPq) under Grant 311610/2025-0, by the Coordenação de
Aperfeiçoamento de Pessoal de Nível Superior (CAPES), Finance Code 001, and by the Fundação
de Amparo à Pesquisa e Inovação do Estado de Santa Catarina (FAPESC) under Grants
TO 2024TR002224 and TO 2024TR002638. The authors acknowledge the Institute of Biomedical
Engineering (IEB-UFSC) for institutional support. The project builds on the work of the
FEniCS, Gmsh, PETSc, SLEPc, pint, FreeCAD, preCICE, PyBaMM and Cantera communities.

# References
