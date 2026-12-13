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
date: 13 December 2026
bibliography: paper.bib
---

<!--
Revision of 2026-12-12 (proposal for the author's review; release 1.0.0 of 13/12/2026,
which includes ADRs 0042-0049 and `discretization.quadrature_degree`). Every number
is copied from the repository and the file it comes from is named next to it; update both
together. Before the JOSS submission, update the date and add any external use.
-->

# Summary

Omphys is an open-source, equation-based multiphysics simulator. The user describes a
problem in a YAML model file (geometry, mesh, materials, physics, couplings and studies,
every quantity with its unit) and Omphys meshes it with Gmsh [@Geuzaine2009], assembles
the weak forms in FEniCSx [@Baratta2023; @Alnaes2014; @Scroggs2022Basix], solves them
with PETSc [@Balay2023] (SLEPc [@Hernandez2005] for eigenvalues), serially or with MPI,
and writes the fields together with a manifest of the run: input hashes, software
versions, mesh and field summaries.

A physics-agnostic core (`omphys`) is extended by physics installed as separate packages:
heat transfer (conduction, convection, surface-to-surface radiation, contact resistance),
electric currents (optionally with the displacement current), electrostatics (charge
conditions, floating conductors, energy), solid mechanics (linear, hyperelastic and nearly
incompressible; static, modal and dynamic; thermal expansion), transport of reacting
species, bioheat transfer (Pennes equation [@Pennes1948], Arrhenius thermal damage
[@Pearce2013]), a PDE written in the model file in coefficient or general (flux, source,
storage) form, alone or as coupled systems, and couplings (Joule heating, thermal
expansion), solved monolithically or segregated. Material properties are constants,
tables, expressions of space, time and the fields, or anisotropic tensors; ordinary
differential equations at every point, and global variables set by events at given
instants, are written in the model file too. Release 1.0.0 is on PyPI as nine packages
and archived on Zenodo [@Omphys2026].

# Statement of need

Commercial multiphysics suites let a user set
up coupled problems, and even new equations, from a description of the physics, but they
are closed and licensed per seat, so their results are hard to reproduce or audit without
the licence. Open finite element libraries are excellent but expect each user to write
weak forms and manage solvers, out of reach of many engineers, biomedical researchers and
students who need simulation as a tool.

Omphys fills that gap with an open, equation-based layer on a modern finite element
engine, distinguished by: (i) a declarative, versionable model file in which equations of
the user's own (a PDE, or an ODE at every point) can be written alongside the built-in
physics; (ii) units parsed and dimensions checked before anything is solved (`omphys
validate` needs no FEM engine); (iii) verification built in: every physics is merged with
manufactured-solution and closed-form tests, the command `omphys verify` runs the same
convergence check on a user's equation, and benchmarks compare Omphys with an independent reference solution; (iv) a
manifest from which every run can be reproduced; and (v) a command line, a Python API,
parameter sweeps and MPI, with a FreeCAD [@FreeCAD] FEM add-on as one entry point among
others. The intended users are researchers who depend on a commercial licence for routine
coupled problems (the authors' case couples electric fields and heating), teachers who
need reproducible cases, and developers who want to publish a physics on a common,
verified base.

# State of the field

FEniCSx [@Baratta2023], on which Omphys is built, and Firedrake [@Rathgeber2016] generate
efficient code from weak forms written in UFL [@Alnaes2014]; FreeFEM [@Hecht2012] and
SfePy [@Cimrman2019] describe problems in a high-level language or in Python. All work at
the level of the weak form; Omphys adds a layer above FEniCSx, so that its users meet a
weak form only when they want to.

MOOSE [@Giudicelli2024] is the closest in spirit: a mature, massively parallel framework
with physics in modules and an input-file interface, in which new physics is compiled C++.
Omphys is pure Python, adds physics as packages discovered through entry points, and is
far younger and smaller. Elmer [@Elmer], CalculiX [@Dhondt2004] and OpenFOAM
[@Weller1998] offer broad coupled physics, thermomechanics and finite volume CFD; Omphys
aims at none of their breadth and has no flow solver, leaving turbulent flow to coupling
tools such as preCICE [@Chourdakis2022]. What it adds to these open tools is the
combination above. Against commercial multiphysics suites its
coverage is far smaller.

# Software design

The core follows domain-driven design [@Evans2003] with a hexagonal (ports and adapters)
architecture [@Cockburn2005] in four layers: `domain` (pure Python, without FEM engine,
mesher or I/O), `application` (use cases and ports written as `typing.Protocol`),
`infrastructure` (the Gmsh, FEniCSx, FreeCAD and file adapters, importing heavy
dependencies lazily) and `interfaces` (command line and Python API, the only place where
adapters meet use cases). Import-linter checks these rules in CI, and each structural
decision is an Architecture Decision Record in `docs/adr/` (49 to date).

The core knows no concrete physics. A module declares a manifest and registers, through
entry points, its physics (a domain object with variables, parameters and boundary
conditions) and the FEniCSx formulation of each, kept in the module's infrastructure layer.
The same contract gives mass and stiffness forms to the transient, adaptive time-stepping,
generalized-$\alpha$ and eigenvalue studies, so a new physics gains every study without
changing the core; quantities accumulated in time, such as thermal damage or a user's
ODE, are state variables advanced after each accepted step (exponential, explicit or
implicit scheme), and events set global variables at instants on which the stepper lands.

The model file is validated against a versioned schema (Pydantic), also exported as JSON
Schema for editors, and converted into domain objects that check cross-references before
meshing. Quantities are parsed with pint [@pint] and converted to SI at the domain
boundary, so `25 mm` and `20 degC` are written as they are. Geometry comes from Gmsh
primitives combined by union, difference and intersection (boundary names kept), CAD files
(STEP, IGES, BREP), STL or ready meshes, and `omphys mesh --preview` shows the named
regions and boundaries with Gmsh alone. A physics may fix its quadrature degree
(`discretization.quadrature_degree`), to bound the cost of nested non-polynomial
coefficients. `omphys report` writes a run's report from its manifest, and `omphys bench`
runs the benchmarks each module declares. A one-step Windows installer sets up the FEM
engine in WSL2.

# Verification

Each physics page of the theory manual (`docs/theory/`) gives the strong and weak forms,
assumptions and verification. Convergence is measured with manufactured solutions
[@Roache2002; @Salari2000; @Oberkampf2010] as the least-squares slope of the $L^2$ error
on three meshes or time steps; the tests assert the expected rate within $\pm 0.2$ in
space and $\pm 0.15$ in time, serially and with two MPI processes. Measured $L^2$ rates
(expected $p+1$ for degree $p$):

| Physics (source in `docs/theory/`)                       | P1   | P2   | P3   |
|----------------------------------------------------------|------|------|------|
| Heat, convection and radiation (`heat-transfer.md`)      | 2.09 | 3.10 |      |
| Heat, data from the model file (`heat-transfer.md`)      | 2.14 | 3.16 | 4.14 |
| Electric currents, plane 2D (`electric-currents.md`)     | 2.00 | 3.02 | 3.99 |
| Electrostatics, $\varepsilon_r(x)$, 2D (`electrostatics.md`) | 2.00 | 3.02 | 3.99 |
| Solid mechanics, 3D (`solid-mechanics.md`)               | 1.93 | 2.92 |      |
| Species transport with SUPG, 3D (`species-transport.md`) | 1.94 | 2.94 |      |
| Bioheat, perfusion tabulated in $T$ (`bioheat.md`)       | 2.11 | 3.09 |      |
| Joule heating, coupled (`multiphysics.md`)               | 1.99 | 3.11 |      |
| Thermal stress, coupled (`multiphysics.md`)              | 1.96 | 3.09 |      |

In time, heat transfer converges at 1.01 (backward Euler) and 2.00 (Crank–Nicolson), the
coupled Joule problem and the electroquasistatic potential (`electric-currents.md`) at
0.98 and 2.08. A conductivity written as an expression of position, potential and field
strength converges at 2.07 (P1) and 3.10 (P2), and a fixed quadrature degree keeps the P2
rate; rotated tensors (heat, electric, species) reach $L^2$ rates of at least
$p + 0.75$; user ODEs converge at order 2 in time; a sawtooth reset by events is exact to
$10^{-12}$ (`CHANGELOG.md`). Closed forms include a cooling slab, cantilever deflection and natural
frequencies, and the Arrhenius damage (`bioheat.md`). For a user-written PDE, `omphys
verify` measured $L^2$/$H^1$ rates of 2.15/1.08 (P1) and 3.26/2.13 (P2), and a weak form
with one deliberately altered term gave an $L^2$ rate of $-0.19$ and failed (`pde.md`).

Beyond code verification, five cases are compared internally with an independent reference
solution computed with a commercial finite element code; the repository publishes the
relative differences (`benchmarks/validation/`). In the first
(`heat_plate_reference/README.md`), a steel plate with a heated copper insert, Omphys's
stationary temperature along a 101-point line (quadratic elements, 2 mm mesh) differs from
the reference's finest mesh by at most 0.0033 K, while the reference's own difference
between its two finest meshes is 0.0092 K; boundary heat
flows agree within that spread and balance the 20 W source to $10^{-10}$ W; transient
point temperatures agree within 0.0017 K.

# Research impact statement

<!-- Before the JOSS submission: add any external use (courses, theses, papers,
presentations, requests from other groups). JOSS asks for
evidence that is "compelling and specific, not aspirational". The PEF flow-chamber
benchmark stays out of the text until its data are public (Jânio, 11/12/2026). -->

Omphys 1.0.0 (13 December 2026) is published on PyPI as nine packages and archived on
Zenodo [@Omphys2026], with documentation, a theory manual and continuous integration. Its
first research use is the authors' work at the Institute of Biomedical Engineering
(IEB-UFSC) on pulsed electric field treatment, where electric currents and Joule heating
are coupled: a first cross-comparison with the authors' reference model of two electrodes in
saline in a Petri dish is described in the repository
(`benchmarks/validation/petri_electrodes_reference/`), so that results now obtained with a
commercial licence can be reproduced and audited with open code. The theory manual, the analytical and
manufactured-solution tests and `omphys verify` are reproducible material that a reviewer or
thesis committee can rerun without a commercial licence.

# AI usage disclosure

<!-- Model version from the co-author trailers of the commits. JOSS requires: tools and versions, where
they were used, nature and scope of the assistance, and confirmation that humans reviewed
and validated the output and made the core design decisions. -->

Generative AI was used extensively. Anthropic's Claude (Claude Opus 5.5, through the
Claude Code agent) wrote most of the source code, tests and
documentation and the first drafts of this paper; almost all non-merge commits in the
repository carry a Claude co-author trailer. The first author directed the work: he set the
requirements and scope, made the architecture and modelling decisions (recorded in the
ADRs), defined the acceptance criteria and the verification and benchmark cases, ran the
reference comparisons, approved every change, and reviewed and edited this
paper; the authors take responsibility for the content. Correctness does not rest on review
alone: every change reaches the main branch only through a pull request with linting,
strict type checking, architecture rules, unit tests and FEM integration tests (including
the convergence rates above) passing in CI, and every number in this paper is copied from
measured results in the repository.

# Acknowledgements

This work was supported in part by the Brazilian National Council for Scientific and
Technological Development (CNPq) under Grant 311610/2025-0, by the Coordenação de
Aperfeiçoamento de Pessoal de Nível Superior (CAPES), Finance Code 001, and by the Fundação
de Amparo à Pesquisa e Inovação do Estado de Santa Catarina (FAPESC) under Grants
TO 2024TR002224 and TO 2024TR002638. The authors acknowledge the Institute of Biomedical
Engineering (IEB-UFSC) for institutional support. The project builds on the work of the
FEniCS, Gmsh, PETSc, SLEPc, pint and FreeCAD communities.

# References
